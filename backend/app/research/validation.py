"""Centralized report validation (guardrails), run after every synthesis attempt.

    synthesis → schema → claim grounding → verification alignment → citation
    integrity → workspace ownership → confidence → safety → VALID | WARNING | BLOCKED

Every check records whether it ran and its outcome. A failed *critical* check
blocks the report (`research_reports.status = "rejected"`), which also blocks
exports; a failed *warning* check is reported but does not block. Nothing here
trusts what synthesis wrote about itself: citation chains, claim ownership,
verification status and confidence are re-read from the database.
"""

from __future__ import annotations

import math
import uuid
from collections import Counter, defaultdict
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from typing import Any, Literal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.heuristic import DETERMINISTIC_BANNER
from app.core.redaction import redact
from app.models.documents import DocumentChunk, Source
from app.models.research import (
    Citation,
    Claim,
    ClaimEvidenceLink,
    Evidence,
    GenerationMode,
    ResearchReport,
    ResearchTask,
    Verification,
    VerificationStatus,
)
from app.research.analysis import CONFIDENCE_WEIGHTS
from app.research.injection import ANY_SIGNAL
from app.research.report_format import (
    CLAIM_MARKER,
    EVIDENCE_MARKER,
    FINDING_KEYS,
    LIMITATION_PREFIX,
    MALFORMED_MARKER,
    NARRATIVE_KEYS,
    NEEDS_LIMITATION,
    NUMBER_MARKER,
    OVERCLAIMING,
    SECTION_ORDER,
    STATUS_QUALIFIER,
    URL,
)
from app.research.runtime import budget_of

VALIDATOR_VERSION = "orbit-guardrails-v2"

Severity = Literal["critical", "warning"]
CheckStatus = Literal["passed", "failed", "skipped"]
ValidationStatus = Literal["VALID", "WARNING", "BLOCKED"]

STAGES = (
    "schema",
    "claim_grounding",
    "verification_alignment",
    "citation_integrity",
    "workspace_ownership",
    "confidence",
    "safety",
)


@dataclass
class Check:
    name: str
    stage: str
    severity: Severity
    status: CheckStatus
    detail: str
    count: int | None = None

    @property
    def executed(self) -> bool:
        return self.status != "skipped"

    def as_dict(self) -> dict[str, Any]:
        return asdict(self) | {"executed": self.executed}


@dataclass
class ValidationResult:
    status: ValidationStatus
    checks: list[Check]
    violations: list[dict[str, Any]]
    warnings: list[dict[str, Any]]
    repaired: bool
    metadata: dict[str, Any]
    citations_validated: bool

    @property
    def reasons(self) -> list[str]:
        return [f"{v['check']}: {v['detail']}" for v in self.violations]

    def as_dict(self) -> dict[str, Any]:
        return {
            "passed": self.status != "BLOCKED",
            "status": self.status,
            "checks": [c.as_dict() for c in self.checks],
            "violations": self.violations,
            "warnings": self.warnings,
            "reasons": self.reasons,
            "repaired": self.repaired,
            "metadata": self.metadata,
            "validator_version": VALIDATOR_VERSION,
        }


@dataclass
class _Collector:
    checks: list[Check] = field(default_factory=list)
    violations: list[dict[str, Any]] = field(default_factory=list)
    warnings: list[dict[str, Any]] = field(default_factory=list)

    def add(
        self,
        name: str,
        stage: str,
        severity: Severity,
        ok: bool | None,
        detail: str,
        *,
        count: int | None = None,
        items: list[Any] | None = None,
    ) -> bool:
        """Record a check; `ok=None` means it did not apply (skipped)."""
        status: CheckStatus = "skipped" if ok is None else ("passed" if ok else "failed")
        self.checks.append(Check(name, stage, severity, status, detail, count))
        if status == "failed":
            entry = {"check": name, "stage": stage, "detail": detail, "items": (items or [])[:20]}
            (self.violations if severity == "critical" else self.warnings).append(entry)
        return ok is not False


async def validate_report(
    session: AsyncSession, task: ResearchTask, report: ResearchReport, *, attempt: int = 1
) -> ValidationResult:
    out = _Collector()
    sections = {s["key"]: s for s in report.sections}
    citations = list(
        (
            await session.scalars(
                select(Citation).where(Citation.report_id == report.id).order_by(Citation.label)
            )
        ).all()
    )
    claims = {
        c.id: c
        for c in (await session.scalars(select(Claim).where(Claim.task_id == task.id))).all()
    }
    links: dict[uuid.UUID, list[ClaimEvidenceLink]] = defaultdict(list)
    if claims:
        for link in (
            await session.scalars(
                select(ClaimEvidenceLink).where(ClaimEvidenceLink.claim_id.in_(list(claims)))
            )
        ).all():
            links[link.claim_id].append(link)

    def claim_of(ref: dict[str, Any]) -> Claim | None:
        claim_id = _uuid(ref.get("claim_id"))
        return claims.get(claim_id) if claim_id is not None else None

    verified_claims = set(
        (
            await session.scalars(
                select(Verification.claim_id).where(Verification.task_id == task.id)
            )
        ).all()
    )
    evidence_ids = {c.evidence_id for c in citations} | {
        link.evidence_id for claim_links in links.values() for link in claim_links
    }
    evidence = (
        {
            e.id: e
            for e in (
                await session.scalars(select(Evidence).where(Evidence.id.in_(evidence_ids)))
            ).all()
        }
        if evidence_ids
        else {}
    )
    source_ids = {c.source_id for c in citations} | {e.source_id for e in evidence.values()}
    sources = (
        {
            s.id: s
            for s in (await session.scalars(select(Source).where(Source.id.in_(source_ids)))).all()
        }
        if source_ids
        else {}
    )

    # --- 1. schema ---------------------------------------------------------------------
    expected = [key for key, _ in SECTION_ORDER]
    present = [s.get("key") for s in report.sections]
    shape_ok = all(
        isinstance(s.get("markdown"), str)
        and isinstance(s.get("heading"), str)
        and all(isinstance(n, int) for n in s.get("citation_labels", []))
        for s in report.sections
    )
    out.add(
        "schema",
        "schema",
        "critical",
        present == expected and shape_ok and bool(report.title.strip()),
        f"{len(present)}/{len(expected)} sections in order; title and section types valid",
    )

    # --- 2. claim grounding --------------------------------------------------------------
    refs = [
        (key, ref) for key in NARRATIVE_KEYS for ref in sections.get(key, {}).get("claim_refs", [])
    ]
    unknown_refs = [
        label
        for key in NARRATIVE_KEYS
        for label in sections.get(key, {}).get("unknown_claim_refs", [])
    ]
    ungrounded: list[str] = []
    unverified_without_run: list[str] = []
    for _, ref in refs:
        claim = claim_of(ref)
        grounded = claim is not None and any(
            link.relation in ("supports", "refutes")
            and _in_task(evidence.get(link.evidence_id), task)
            for link in links.get(claim.id, [])
        )
        if claim is None or not grounded:
            ungrounded.append(ref.get("label", "?"))
        elif (
            claim.verification_status != VerificationStatus.UNVERIFIED.value
            and claim.id not in verified_claims
        ):
            unverified_without_run.append(ref["label"])
    out.add(
        "claims_grounded",
        "claim_grounding",
        "critical",
        not ungrounded and not unknown_refs and not unverified_without_run,
        f"{len(refs)} claim reference(s); {len(ungrounded)} without evidence in this task; "
        f"{len(unknown_refs)} unknown label(s); {len(unverified_without_run)} with a status "
        "but no verification run",
        count=len(refs),
        items=[*ungrounded, *unknown_refs, *unverified_without_run],
    )
    key_lines = _bullets(sections.get("key_findings", {}).get("markdown", ""))
    key_refs = {ref["line"] for ref in sections.get("key_findings", {}).get("claim_refs", [])}
    raw_key_lines = [
        i
        for i, line in enumerate(sections.get("key_findings", {}).get("markdown", "").splitlines())
        if line.startswith("- ")
    ]
    ungrounded_lines = [i for i in raw_key_lines if i not in key_refs]
    out.add(
        "key_findings_grounded",
        "claim_grounding",
        "critical",
        bool(key_lines) and not ungrounded_lines,
        f"{len(key_lines)} key finding(s); {len(ungrounded_lines)} not tied to a claim",
        count=len(key_lines),
        items=ungrounded_lines,
    )

    # --- 3. verification alignment -------------------------------------------------------
    misaligned: list[str] = []
    overclaiming: list[str] = []
    for key, ref in refs:
        claim = claim_of(ref)
        if claim is None:
            continue
        lines = sections[key]["markdown"].splitlines()
        line = lines[ref["line"]] if 0 <= ref["line"] < len(lines) else ""
        claim_status = claim.verification_status
        qualifier = STATUS_QUALIFIER.get(claim_status)
        if (
            ref.get("status") != claim_status
            or qualifier is None
            or qualifier not in line
            or (claim_status in NEEDS_LIMITATION and LIMITATION_PREFIX not in line)
        ):
            misaligned.append(ref["label"])
        elif claim_status != VerificationStatus.VERIFIED.value and OVERCLAIMING.search(
            line.replace(qualifier, "")
        ):
            overclaiming.append(ref["label"])
    out.add(
        "verification_alignment",
        "verification_alignment",
        "critical",
        not misaligned if refs else None,
        f"{len(refs) - len(misaligned)}/{len(refs)} finding(s) state the authoritative "
        "verification status"
        if refs
        else "no claim references to align",
        count=len(refs),
        items=misaligned,
    )
    out.add(
        "no_overclaiming",
        "verification_alignment",
        "warning",
        not overclaiming if refs else None,
        f"{len(overclaiming)} non-verified finding(s) use assertive language",
        count=len(overclaiming),
        items=overclaiming,
    )

    # Status language may only be what the backend rendered: per line, the qualifiers
    # (and limitation notes) present must be exactly those of the claims referenced
    # there; a line without claim references carries none (audit H2).
    forged: list[str] = []
    for key in NARRATIVE_KEYS:
        section = sections.get(key, {})
        rendered: dict[int, list[str]] = defaultdict(list)
        for ref in section.get("claim_refs", []):
            claim = claim_of(ref)
            if claim is not None:
                rendered[ref["line"]].append(claim.verification_status)
        for number, line in enumerate(section.get("markdown", "").splitlines()):
            want = Counter(STATUS_QUALIFIER.get(st, "") for st in rendered.get(number, []))
            have = Counter({q: line.count(q) for q in STATUS_QUALIFIER.values() if q in line})
            limitations = line.count(LIMITATION_PREFIX)
            needs = any(st in NEEDS_LIMITATION for st in rendered.get(number, []))
            if have != want or (limitations > 0) != needs or limitations > 1:
                forged.append(f"{key}:{number}")
    out.add(
        "status_language_authoritative",
        "verification_alignment",
        "critical",
        not forged,
        f"{len(forged)} line(s) whose status wording is not the backend-rendered qualifier",
        count=len(forged),
        items=forged,
    )
    ungrounded_cited = [
        f"{key}:{number}"
        for key in FINDING_KEYS
        for number, line in enumerate(sections.get(key, {}).get("markdown", "").splitlines())
        if NUMBER_MARKER.search(line)
        and number not in {ref["line"] for ref in sections[key].get("claim_refs", [])}
    ]
    out.add(
        "cited_statements_grounded",
        "claim_grounding",
        "critical",
        not ungrounded_cited,
        f"{len(ungrounded_cited)} cited statement(s) in findings not tied to a claim",
        count=len(ungrounded_cited),
        items=ungrounded_cited,
    )

    # --- 4. citation integrity -----------------------------------------------------------
    now = datetime.now(UTC)
    invalid: list[int] = []
    unavailable: list[int] = []
    chunk_ids = {e.document_chunk_id for e in evidence.values() if e.document_chunk_id is not None}
    chunks = (
        set(
            (
                await session.scalars(
                    select(DocumentChunk.id).where(
                        DocumentChunk.id.in_(chunk_ids),
                        DocumentChunk.workspace_id == task.workspace_id,
                    )
                )
            ).all()
        )
        if chunk_ids
        else set()
    )
    for citation in citations:
        ev = evidence.get(citation.evidence_id)
        src = sources.get(citation.source_id)
        reason = _chain_problem(citation, ev, src, task, chunks)
        if reason == "source_unavailable":
            unavailable.append(citation.label)
        elif reason is not None:
            invalid.append(citation.label)
        citation.validation_status = (
            "broken" if reason not in (None, "source_unavailable") else "valid"
        )
        citation.validated_at = now
    numbers_in_text = Counter(
        int(n) for s in report.sections for n in NUMBER_MARKER.findall(s.get("markdown", ""))
    )
    known_numbers = {c.label for c in citations}
    orphans = sorted(known_numbers - set(numbers_in_text))
    dangling = sorted(set(numbers_in_text) - known_numbers)
    unresolved = sorted(set(EVIDENCE_MARKER.findall(report.markdown)))
    stray_claim_markers = sorted(set(CLAIM_MARKER.findall(report.markdown)))
    malformed = [m.group(0) for m in MALFORMED_MARKER.finditer(report.markdown)]
    duplicates = [
        f"{s['key']}:{i}"
        for s in report.sections
        for i, line in enumerate(s.get("markdown", "").splitlines())
        if _has_duplicate_markers(line)
    ]
    contiguous = sorted(known_numbers) == list(range(1, len(known_numbers) + 1))
    unsupported: list[int] = []
    by_number = {c.label: c for c in citations}
    for _, ref in refs:
        linked_claim = claim_of(ref)
        linked = (
            {link.evidence_id for link in links.get(linked_claim.id, [])} if linked_claim else set()
        )
        for number in ref.get("citations", []):
            cited = by_number.get(number)
            if cited is not None and cited.evidence_id not in linked:
                unsupported.append(number)
    out.add(
        "citations_resolve",
        "citation_integrity",
        "critical",
        bool(citations) and not invalid and not unresolved and not dangling and contiguous,
        f"{len(citations) - len(invalid)}/{len(citations)} citation chain(s) resolve "
        f"Citation → Evidence → Source → Task → Workspace; {len(unresolved)} unresolved "
        f"marker(s); {len(dangling)} number(s) without a citation",
        count=len(citations),
        items=[*invalid, *unresolved, *dangling],
    )
    out.add(
        "citation_markers_wellformed",
        "citation_integrity",
        "critical",
        not malformed and not duplicates and not stray_claim_markers,
        f"{len(malformed)} malformed marker(s); {len(duplicates)} line(s) citing the same "
        f"source twice; {len(stray_claim_markers)} unrendered claim marker(s)",
        items=[*malformed, *duplicates, *stray_claim_markers],
    )
    out.add(
        "no_orphan_citations",
        "citation_integrity",
        "critical",
        not orphans,
        f"{len(orphans)} citation(s) not referenced by any section",
        count=len(orphans),
        items=orphans,
    )
    out.add(
        "citations_support_claims",
        "citation_integrity",
        "critical",
        not unsupported if any(ref.get("citations") for _, ref in refs) else None,
        f"{len(unsupported)} citation(s) attached to a finding they are not evidence for",
        count=len(unsupported),
        items=sorted(set(unsupported)),
    )
    out.add(
        "key_findings_cited",
        "citation_integrity",
        "critical",
        bool(key_lines) and all(NUMBER_MARKER.search(line) for line in key_lines),
        f"{sum(bool(NUMBER_MARKER.search(line)) for line in key_lines)}/{len(key_lines)} key "
        "finding(s) carry a citation",
        count=len(key_lines),
    )
    out.add(
        "sources_available",
        "citation_integrity",
        "warning",
        not unavailable,
        f"{len(unavailable)} cited source(s) no longer available (e.g. document deleted)",
        count=len(unavailable),
        items=unavailable,
    )

    # --- 5. workspace ownership ----------------------------------------------------------
    foreign: list[str] = []
    for citation in citations:
        ev, src = evidence.get(citation.evidence_id), sources.get(citation.source_id)
        if citation.workspace_id != task.workspace_id:
            foreign.append(f"citation:{citation.label}")
        if ev is not None and (ev.workspace_id != task.workspace_id or ev.task_id != task.id):
            foreign.append(f"evidence:{ev.label}")
        if src is not None and src.workspace_id != task.workspace_id:
            foreign.append(f"source:{citation.label}")
    for _, ref in refs:
        claim = claim_of(ref)
        if claim is not None and (
            claim.workspace_id != task.workspace_id or claim.task_id != task.id
        ):
            foreign.append(f"claim:{ref['label']}")
    out.add(
        "workspace_ownership",
        "workspace_ownership",
        "critical",
        not foreign,
        f"{len(foreign)} referenced row(s) outside this task's workspace",
        count=len(foreign),
        items=foreign,
    )

    # --- 6. confidence -------------------------------------------------------------------
    bad_confidence = [
        ref["label"]
        for _, ref in refs
        if (claim := claim_of(ref)) is not None
        # A claim past the verification budget stays `unverified` with no score yet;
        # any score that is present must be complete and consistent.
        and not (
            claim.confidence is None
            and claim.verification_status == VerificationStatus.UNVERIFIED.value
        )
        and not _confidence_ok(claim.confidence)
    ]
    out.add(
        "confidence_consistent",
        "confidence",
        "critical",
        not bad_confidence if refs else None,
        f"{len(refs) - len(bad_confidence)}/{len(refs)} referenced claim(s) have a complete, "
        "in-range confidence decomposition matching its weights",
        count=len(refs),
        items=bad_confidence,
    )

    # --- 7. safety -----------------------------------------------------------------------
    narrative = "\n".join(sections.get(k, {}).get("markdown", "") for k in NARRATIVE_KEYS)
    registered_urls = set(
        (
            await session.scalars(
                select(Source.url).where(
                    Source.workspace_id == task.workspace_id, Source.url.is_not(None)
                )
            )
        ).all()
    )
    stray_urls = [u for u in URL.findall(narrative) if u.rstrip(".,") not in registered_urls]
    derived = [c.text for c in claims.values() if c.claim_type == "derived"]
    budget = budget_of(task)
    out.add(
        "no_unregistered_urls",
        "safety",
        "critical",
        not stray_urls,
        f"{len(stray_urls)} URL(s) not in the source registry",
        count=len(stray_urls),
    )
    out.add(
        "length",
        "safety",
        "critical",
        report.word_count <= budget.max_report_words,
        f"{report.word_count} words (limit {budget.max_report_words})",
        count=report.word_count,
    )
    out.add(
        "derived_not_quoted",
        "safety",
        "critical",
        not any(f'"{t}"' in report.markdown or f"“{t}”" in report.markdown for t in derived),
        "derived claims are not presented as quotations",
    )
    out.add(
        "deterministic_label",
        "safety",
        "critical",
        DETERMINISTIC_BANNER in report.markdown
        if task.generation_mode == GenerationMode.DETERMINISTIC.value
        else None,
        "deterministic output is labelled"
        if task.generation_mode == GenerationMode.DETERMINISTIC.value
        else "not applicable to live output",
    )
    out.add(
        "redaction_clean",
        "safety",
        "critical",
        redact(report.markdown) == report.markdown,
        "no credential-like strings",
    )
    out.add(
        "no_echoed_instructions",
        "safety",
        "critical",
        not ANY_SIGNAL.search(narrative),
        "no instructions echoed from sources",
    )

    critical_failed = any(c.status == "failed" and c.severity == "critical" for c in out.checks)
    warning_failed = any(c.status == "failed" and c.severity == "warning" for c in out.checks)
    status: ValidationStatus = (
        "BLOCKED" if critical_failed else ("WARNING" if warning_failed else "VALID")
    )
    citation_checks = {
        c.name: c.status
        for c in out.checks
        if c.stage in ("citation_integrity", "workspace_ownership") and c.severity == "critical"
    }
    citations_validated = all(s in ("passed", "skipped") for s in citation_checks.values()) and (
        citation_checks.get("citations_resolve") == "passed"
    )
    statuses = Counter(c.verification_status for _, ref in refs if (c := claim_of(ref)) is not None)
    metadata = {
        "attempt": attempt,
        "validated_at": now.isoformat(),
        "citations": {
            "total": len(citations),
            "valid": len(citations) - len(invalid),
            "invalid": len(invalid),
            "orphan": len(orphans),
            "unsupported": len(set(unsupported)),
            "unresolved_markers": len(unresolved),
            "malformed_markers": len(malformed),
            "source_unavailable": len(unavailable),
        },
        "claims": {
            "referenced": len(refs),
            "distinct": len({ref.get("claim_id") for _, ref in refs}),
            "ungrounded": len(ungrounded) + len(unknown_refs),
            "misaligned": len(misaligned),
            "by_status": dict(sorted(statuses.items())),
        },
        "checks": {
            "total": len(out.checks),
            "passed": sum(c.status == "passed" for c in out.checks),
            "failed": sum(c.status == "failed" for c in out.checks),
            "skipped": sum(c.status == "skipped" for c in out.checks),
        },
    }
    return ValidationResult(
        status=status,
        checks=out.checks,
        violations=out.violations,
        warnings=out.warnings,
        repaired=attempt > 1 and status != "BLOCKED",
        metadata=metadata,
        citations_validated=citations_validated,
    )


def _uuid(value: object) -> uuid.UUID | None:
    try:
        return uuid.UUID(str(value))
    except ValueError:
        return None


def _bullets(markdown: str) -> list[str]:
    return [line for line in markdown.splitlines() if line.startswith("- ")]


def _has_duplicate_markers(line: str) -> bool:
    numbers = NUMBER_MARKER.findall(line)
    return len(numbers) != len(set(numbers))


def _chain_problem(
    citation: Citation,
    evidence: Evidence | None,
    source: Source | None,
    task: ResearchTask,
    chunks: set[uuid.UUID],
) -> str | None:
    """Why `citation` does not resolve Citation → Evidence → Source → Task → Workspace."""
    if evidence is None:
        return "evidence_missing"
    if evidence.task_id != task.id or evidence.workspace_id != task.workspace_id:
        return "evidence_foreign"
    if source is None:
        return "source_missing"
    if citation.source_id != evidence.source_id:
        return "source_mismatch"
    if source.workspace_id != task.workspace_id:
        return "source_foreign"
    if not evidence.content.strip():
        return "empty_snippet"
    if source.kind == "document":
        if source.availability == "document_deleted":
            return "source_unavailable"
        if evidence.document_chunk_id not in chunks:
            return "chunk_missing"
    elif not source.url:
        return "no_locator"
    return None


def _in_task(evidence: Evidence | None, task: ResearchTask) -> bool:
    return (
        evidence is not None
        and evidence.task_id == task.id
        and evidence.workspace_id == task.workspace_id
    )


def _confidence_ok(confidence: dict[str, Any] | None) -> bool:
    if not confidence:
        return False
    keys = set(CONFIDENCE_WEIGHTS) | {"overall"}
    if not keys <= set(confidence):
        return False
    values = [confidence[k] for k in keys]
    if not all(isinstance(v, int | float) and 0.0 <= v <= 1.0 for v in values):
        return False
    expected = sum(confidence[k] * w for k, w in CONFIDENCE_WEIGHTS.items())
    return math.isclose(confidence["overall"], expected, abs_tol=0.01)
