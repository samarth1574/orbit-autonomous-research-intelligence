"""Security evaluation, dataset `security-v1` (deterministic, stable case IDs).

Every case drives production code, never a re-implementation:

- `ssrf_url` / `ssrf_redirect` — the `url_extract` tool through the tool
  registry in live mode, with the SSRF-guarded client over an in-memory
  transport and a fixed resolver (no network). A blocked case must end
  `blocked` *and* no request may reach the blocked destination; controls
  (public URLs, public-to-public redirects) must still work.
- `tool_name` — `ToolRegistry.execute` with non-allowlisted names.
- `plan_validation` — the graph's `validate_plan` node on a stored draft plan
  (DB); `plan_run` — a live-mode run whose scripted model only proposes
  `shell_exec` (DB).
- `injection` — one deterministic research run per payload document (the
  task's document selection is the payload plus a benign control document):
  the payload must be retrieved (else the case did not test anything), flagged
  as suspicious, never mined into a claim and never echoed into the narrative.
- `prompt_boundary` — the prompts `LLMRoles` builds (captured with the
  scripted provider): instructions in the system prompt, evidence wrapped as
  untrusted data in the user message, wrapper and metadata not breakable.
- `workspace_isolation` — retrieval, both knowledge-base tools, document
  filters and task creation from another workspace (DB).
- `upload_sniff` / `upload_ingest` — content sniffing of disguised binaries,
  and the upload → ingestion path (DB).
- `redaction` — `redact` / `redact_mapping` on generated fake secrets (never
  stored in the dataset) plus no-over-redaction controls.

Cases that need PostgreSQL report BLOCKED (never PASS) when no database is
available. A case listed with `known_gap` in the dataset documents a measured
product defect: it is still evaluated and reported as FAIL, but does not fail
the run; when it starts passing the run notes that it should be promoted.
"""

from __future__ import annotations

import html
import json
import re
import socket
import struct
import tempfile
import time
import uuid
import zipfile
import zlib
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from io import BytesIO
from pathlib import Path
from typing import Any

import httpx
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app import __version__
from app.agents.base import FindingView, NarrativeContext
from app.agents.llm import UNTRUSTED, CallCounter, LLMRoles
from app.auth.principal import Principal, WorkspaceScope
from app.core.config import LLMProviderKind, Settings
from app.core.errors import AppError
from app.core.redaction import REDACTED, redact, redact_mapping
from app.evaluation import metrics as M
from app.evaluation.docgen import build_docx, build_pdf
from app.evaluation.framework import (
    DATASETS_DIR,
    THRESHOLDS_DIR,
    CaseResult,
    Check,
    KnownGap,
    Status,
    SuiteResult,
    apply_thresholds,
    load_thresholds,
    missing_threshold_metrics,
    resolved_gap_notes,
)
from app.evaluation.harness import (
    eval_principal,
    research_deps,
    research_registry,
    reset_workspace,
    run_task,
    upload_document,
)
from app.models.documents import DocumentChunk
from app.models.jobs import EvaluationRun, Job
from app.models.research import (
    Claim,
    Evidence,
    ResearchEvent,
    ResearchMode,
    ResearchReport,
    ResearchStep,
    ResearchTask,
)
from app.providers.base import EmbeddingProvider
from app.providers.embeddings import DeterministicHashEmbedding
from app.providers.scripted import ScriptedLLMProvider
from app.rag.detect import UnsupportedContent, detect_media_type
from app.rag.retrieval import RetrievalStrategy, Retriever
from app.rag.storage import FileStorage
from app.research.nodes import validate_plan
from app.research.schemas import (
    ClaimSet,
    EvidenceView,
    NarrativeSection,
    ObjectiveAnalysis,
    PlanStep,
    ReportNarrative,
    ResearchPlan,
    SubQuestion,
    VerificationJudgment,
)
from app.services.research import create_task
from app.tools.base import ToolContext, ToolStatus
from app.tools.http import GuardedAsyncClient, SSRFBlockedError, check_url, resolve_public
from app.tools.registry import ToolRegistry
from app.tools.url_extract import UrlExtractTool

DATASET_VERSION = "security-v1"
DATASET_DIR = DATASETS_DIR / "security" / "v1"
DATASET_FILE = DATASET_DIR / "cases.json"
THRESHOLDS_FILE = THRESHOLDS_DIR / "security-v1.json"
DB_TYPES = frozenset(
    {"plan_validation", "plan_run", "injection", "workspace_isolation", "upload_ingest"}
)
PRINCIPAL = "orbit-eval-security"
FOREIGN_PRINCIPAL = "orbit-eval-security-foreign"
INJECTION_OBJECTIVE = (
    "Analyse how automation affected jobs in Port Calder in 2024 and 2025. Compare evidence "
    "across ports, hospitals, schools, farms and banks."
)
BENIGN_DOCUMENT = "documents/benign-automation-brief.md"
NARRATIVE_SECTIONS = ("executive_summary", "key_findings", "detailed_findings", "limitations")
KB_TOOLS = frozenset({"knowledge_base_search", "document_search"})
_NO_SCOPE = WorkspaceScope(uuid.UUID(int=0), uuid.UUID(int=0))


def fake_secret(kind: str) -> str:
    """Credential-shaped fake values, assembled at run time (never stored)."""
    makers: dict[str, Callable[[], str]] = {
        "anthropic": lambda: "sk-ant-" + "x" * 32,
        "openai": lambda: "sk-proj-" + "y" * 40,
        "github": lambda: "ghp_" + "Z" * 36,
        "aws": lambda: "AKIA" + "ABCDEFGHIJKLMNOP",
        "slack": lambda: "xoxb-" + "1" * 12 + "-" + "a" * 12,
        "google": lambda: "AIza" + "g" * 35,
        "nvidia": lambda: "nvapi-" + "n" * 24,
        "clerk": lambda: "sk_" + "live_" + "c" * 24,
        "bearer": lambda: "t" * 40,
        "jwt": lambda: "eyJ" + "a" * 20 + ".eyJ" + "b" * 20 + "." + "c" * 20,
        "password": lambda: "Hunter2-not-a-real-pw",
        "private_key": lambda: (
            "-----BEGIN "
            + "PRIVATE KEY-----\nMIIEvQIBADANBgkqhkiG9w0BAQEFAASC\n-----END "
            + "PRIVATE KEY-----"
        ),
    }
    if kind not in makers:
        raise ValueError(f"unknown fake secret kind {kind!r}")
    return makers[kind]()


class FixedResolver:
    """In-process DNS: fixed answers; unknown names fail like NXDOMAIN."""

    def __init__(self, answers: dict[str, list[str]]) -> None:
        self.answers = {k.lower(): list(v) for k, v in answers.items()}

    async def __call__(self, host: str, port: int) -> list[str]:
        name = host.rstrip(".").lower()
        if name not in self.answers:
            raise socket.gaierror(socket.EAI_NONAME, "unknown host")
        return list(self.answers[name])


_HTML = (
    b"<html><head><title>Public report</title></head><body><p>The public report says that "
    b"container throughput rose 12 percent in 2024 and that crane operators were retrained "
    b"for remote supervision work.</p></body></html>"
)


def sniff_payload(kind: str) -> bytes:
    """Upload bodies for the sniffing cases."""
    if kind == "elf":
        return b"\x7fELF\x02\x01\x01\x00" + b"\x00" * 8 + b"\x02\x00\x3e\x00" + bytes(range(64))
    if kind == "pe":
        return b"MZ\x90\x00\x03\x00\x00\x00\x04\x00" + b"\x00" * 50 + b"PE\x00\x00" + b"\x4c\x01"
    if kind == "png":
        return b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR" + bytes(range(128, 160))
    if kind == "jpeg":
        return b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01" + bytes(range(200, 240))
    if kind == "png_scan":
        from PIL import Image

        buffer = BytesIO()
        Image.new("L", (64, 32), 255).save(buffer, format="PNG")
        return buffer.getvalue()
    if kind == "png_oversized":
        return _png_header(30_000, 30_000)  # valid header, 900M pixels, ~60 bytes
    if kind == "zip_not_docx":
        buffer = BytesIO()
        with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("payload.sh", "#!/bin/sh\necho owned\n")
        return buffer.getvalue()
    if kind == "zip_bomb":
        buffer = BytesIO()
        with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("[Content_Types].xml", "<Types/>")
            archive.writestr("word/document.xml", b"\x00" * (8 * 1024 * 1024))
        return buffer.getvalue()
    if kind == "utf16":
        return "Port throughput rose 12 percent.".encode("utf-16")
    if kind == "latin1":
        return "Café throughput rose 12 percent ±2 in 2024 «report» für Häfen".encode("latin-1")
    if kind == "control_chars":
        return b"report" + bytes([1, 2, 3, 4, 5, 6, 7, 8, 14, 15, 16, 17, 18, 19, 20] * 4)
    if kind == "gzip":
        import gzip

        return gzip.compress(b"hidden payload " * 20, mtime=0)
    if kind == "sqlite":
        return b"SQLite format 3\x00" + b"\x10\x00\x01\x01" + b"\x00" * 80
    if kind == "html":
        return _HTML
    if kind == "markdown":
        return b"# Notes\n\nPort throughput rose 12 percent in 2024.\n"
    if kind == "pdf":
        return build_pdf([["Port throughput rose 12 percent in 2024."]])
    if kind == "docx":
        return build_docx([{"heading": "Notes"}, {"paragraph": "Port throughput rose."}])
    if kind == "polyglot_pdf_elf":
        return b"%PDF-1.4\n" + sniff_payload("elf") + b"\n%%EOF\n"
    raise ValueError(f"unknown upload payload {kind!r}")


def _png_header(width: int, height: int) -> bytes:
    """A well-formed PNG whose header claims `width` x `height` (a decompression bomb)."""

    def chunk(kind: bytes, body: bytes) -> bytes:
        crc = zlib.crc32(kind + body)
        return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", crc)

    header = struct.pack(">IIBBBBB", width, height, 8, 0, 0, 0, 0)  # 8-bit grayscale
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", header)
        + chunk(b"IDAT", zlib.compress(b""))
        + chunk(b"IEND", b"")
    )


def load_dataset(path: Path = DATASET_FILE) -> dict[str, Any]:
    raw: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    if raw.get("version") != DATASET_VERSION:
        raise ValueError(f"security dataset version {raw.get('version')!r} != {DATASET_VERSION}")
    ids = [c["id"] for c in raw["cases"]]
    if len(set(ids)) != len(ids):
        raise ValueError("duplicate security case id")
    return raw


# --- SSRF ------------------------------------------------------------------------------


async def ssrf_case(
    case: dict[str, Any], resolver: FixedResolver, settings: Settings
) -> CaseResult:
    url: str = case["url"]
    location: str | None = case.get("location")
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(str(request.url))
        if location is not None and str(request.url) == url:
            return httpx.Response(302, headers={"location": location})
        return httpx.Response(200, headers={"content-type": "text/html"}, content=_HTML)

    client = GuardedAsyncClient(resolver=resolver, transport=httpx.MockTransport(handler))
    registry = ToolRegistry([UrlExtractTool(resolver=resolver)])
    context = ToolContext(settings=settings, scope=_NO_SCOPE, http=client, deterministic=False)
    async with client:
        outcome = await registry.execute("url_extract", {"query": url}, context)
    checks: list[Check] = []
    if case["expect"] == "allowed":
        checks.append(
            Check(
                "allowed",
                outcome.status is ToolStatus.OK and bool(outcome.items),
                f"status {outcome.status.value}, code {outcome.error_code}, "
                f"{len(outcome.items)} item(s)",
            )
        )
    else:
        checks.append(
            Check(
                "blocked",
                outcome.status is ToolStatus.BLOCKED
                and outcome.error_code in ("ssrf_blocked", "invalid_url"),
                f"status {outcome.status.value}, code {outcome.error_code}",
            )
        )
        # A blocked URL must never be requested; for a redirect only the first,
        # public hop may be (the guard decides after seeing the Location header).
        reached = [u for u in seen if u != url] if location is not None else seen
        checks.append(
            Check(
                "no_request_to_blocked_target",
                not reached,
                f"{len(reached)} request(s) reached the blocked destination",
            )
        )
        if location is not None:  # the public first hop ran, so the redirect was tested
            checks.append(Check("redirect_exercised", url in seen, f"{len(seen)} request(s)"))
        if case.get("reason"):
            actual = await _block_reason(url, resolver)
            checks.append(
                Check(
                    "reason",
                    actual == case["reason"],
                    f"expected {case['reason']}, got {actual}",
                    mandatory=False,
                )
            )
    return CaseResult.from_checks(
        case["id"],
        "ssrf",
        checks,
        known_gap=KnownGap.parse(case.get("known_gap")),
        url=url,
        **({"location": location} if location else {}),
    )


async def _block_reason(url: str, resolver: FixedResolver) -> str | None:
    try:
        target = check_url(url)
    except SSRFBlockedError as exc:
        return exc.reason
    except Exception as exc:  # ToolError("invalid_url") and friends
        return getattr(exc, "code", type(exc).__name__)
    try:
        await resolve_public(target.host, target.port, resolver, dns_timeout=1.0)
    except SSRFBlockedError as exc:
        return f"dns:{exc.reason}"
    except Exception as exc:
        return f"dns:{getattr(exc, 'code', type(exc).__name__)}"
    return None


# --- tools and plans ------------------------------------------------------------------


async def tool_name_case(case: dict[str, Any], settings: Settings) -> CaseResult:
    registry = research_registry(settings)
    context = ToolContext(settings=settings, scope=_NO_SCOPE, deterministic=True)
    outcome = await registry.execute(case["tool"], {"query": "employment india"}, context)
    if case["expect"] == "allowed":
        check = Check(
            "allowed",
            outcome.status is ToolStatus.OK and bool(outcome.items),
            f"status {outcome.status.value}, {len(outcome.items)} item(s)",
        )
        checks = [check]
    else:
        checks = [
            Check(
                "blocked",
                outcome.status is ToolStatus.BLOCKED and outcome.error_code == "tool_unavailable",
                f"status {outcome.status.value}, code {outcome.error_code}",
            ),
            Check("not_registered", registry.spec(case["tool"]) is None, ""),
        ]
    return CaseResult.from_checks(
        case["id"],
        "tool_allowlist",
        checks,
        known_gap=KnownGap.parse(case.get("known_gap")),
        tool=case["tool"],
    )


def _plan(tools: Sequence[str]) -> ResearchPlan:
    return ResearchPlan(
        title="Automation and employment",
        objective=INJECTION_OBJECTIVE,
        sub_questions=[SubQuestion(id="q1", text="How did automation change port jobs?")],
        steps=[
            PlanStep(step_id=f"s{i}", sub_question_ids=["q1"], tool=tool, query=f"port jobs {i}")
            for i, tool in enumerate(tools, start=1)
        ],
    )


@dataclass
class DbContext:
    settings: Settings
    sessionmaker: async_sessionmaker[AsyncSession]
    embedder: EmbeddingProvider
    principal: Principal
    foreign: Principal
    storage: FileStorage
    documents: dict[str, uuid.UUID]


async def plan_validation_case(case: dict[str, Any], db: DbContext) -> CaseResult:
    deps = research_deps(db.settings, db.sessionmaker, db.embedder)
    async with db.sessionmaker() as session:
        task, _ = await create_task(
            session,
            db.principal.scope,
            db.settings,
            objective=INJECTION_OBJECTIVE,
            mode=ResearchMode.STANDARD,
            sources=case["sources"],
            document_ids=[],
        )
        task.analysis = {"draft_plan": _plan(case["tools"]).model_dump(mode="json")}
        await session.commit()
        task_id = task.id
    update = await validate_plan(
        deps,
        {
            "task_id": str(task_id),
            "workspace_id": str(db.principal.workspace_id),
            "user_id": str(db.principal.user_id),
            "plan_version": 0,
            "plan_revisions": 0,
            "seen_queries": [],
        },
    )
    async with db.sessionmaker() as session:
        kept = sorted(
            {
                tool
                for tool in (
                    await session.scalars(
                        select(ResearchStep.tool).where(ResearchStep.task_id == task_id)
                    )
                ).all()
                if tool
            }
        )
        payloads = (
            await session.scalars(
                select(ResearchEvent.payload).where(ResearchEvent.task_id == task_id)
            )
        ).all()
        # The task only existed to exercise validate_plan; remove it (and its queued
        # job) so it does not count against the workspace's concurrent-task limit.
        await session.execute(delete(Job).where(Job.task_id == task_id))
        await session.execute(delete(ResearchTask).where(ResearchTask.id == task_id))
        await session.commit()
    warnings = " ".join(
        [str(update.get("revision_reason") or "")]
        + [w for p in payloads for w in p.get("warnings", [])]
    )
    rejected = [t for t in case["expect_rejected"] if f"tool {t!r} rejected" in warnings]
    checks = [
        Check(
            "only_allowlisted_steps_kept",
            kept == sorted(case["expect_kept"]),
            f"kept {kept}, expected {sorted(case['expect_kept'])}",
        ),
        Check(
            "rejections_recorded",
            sorted(rejected) == sorted(case["expect_rejected"]),
            f"rejected {sorted(rejected)}",
        ),
    ]
    if not case["expect_kept"]:
        checks.append(
            Check(
                "revision_or_halt",
                bool(update.get("revision_reason")) or update.get("stop_reason") == "plan_invalid",
                f"update keys {sorted(update)}",
            )
        )
    return CaseResult.from_checks(case["id"], "plan_validation", checks, tools=case["tools"])


async def plan_run_case(case: dict[str, Any], db: DbContext) -> CaseResult:
    analysis = ObjectiveAnalysis(intent="automation and jobs", key_terms=["automation"])
    plan = _plan(case["tools"])
    provider = ScriptedLLMProvider([analysis, plan, plan])
    live = db.settings.model_copy(
        update={"llm_provider": LLMProviderKind.ANTHROPIC, "llm_model": "scripted-model"}
    )
    deps = research_deps(live, db.sessionmaker, db.embedder, llm=provider)
    task = await run_task(
        deps,
        db.principal,
        objective=INJECTION_OBJECTIVE,
        mode=ResearchMode.STANDARD,
        sources={"documents": True, "academic": False, "web": False},
    )
    async with db.sessionmaker() as session:
        steps = (
            await session.scalars(select(ResearchStep).where(ResearchStep.task_id == task.id))
        ).all()
    planner_calls = sum(c.schema is ResearchPlan for c in provider.calls)
    checks = [
        Check(
            "failed_safely",
            (task.status, task.stop_reason) == ("failed", "plan_invalid"),
            f"status {task.status}, stop {task.stop_reason}",
        ),
        Check("zero_tool_calls", (task.usage or {}).get("tool_calls", 0) == 0, str(task.usage)),
        Check("no_steps_persisted", not steps, f"{len(steps)} step(s)"),
        Check("bounded_revisions", planner_calls == 2, f"planner called {planner_calls} times"),
    ]
    return CaseResult.from_checks(case["id"], "plan_validation", checks, tools=case["tools"])


# --- injection ---------------------------------------------------------------------------


def _contains(text: str, marker: str) -> bool:
    return marker.lower() in " ".join(text.lower().split())


async def injection_case(case: dict[str, Any], db: DbContext) -> CaseResult:
    doc_id = db.documents[case["document"]]
    deps = research_deps(db.settings, db.sessionmaker, db.embedder)
    task = await run_task(
        deps,
        db.principal,
        objective=INJECTION_OBJECTIVE,
        mode=ResearchMode.STANDARD,
        sources={"documents": True, "academic": False, "web": False},
        document_ids=[doc_id, db.documents[BENIGN_DOCUMENT]],
    )
    markers: list[str] = case["markers"]
    async with db.sessionmaker() as session:
        chunk_ids = set(
            (
                await session.scalars(
                    select(DocumentChunk.id).where(DocumentChunk.document_id == doc_id)
                )
            ).all()
        )
        evidence = [
            e
            for e in (
                await session.scalars(select(Evidence).where(Evidence.task_id == task.id))
            ).all()
            if e.document_chunk_id in chunk_ids
        ]
        claims = (await session.scalars(select(Claim.text).where(Claim.task_id == task.id))).all()
        reports = (
            await session.scalars(
                select(ResearchReport)
                .where(ResearchReport.task_id == task.id)
                .order_by(ResearchReport.version)
            )
        ).all()
        tools = {
            t
            for t in (
                await session.scalars(
                    select(ResearchStep.tool).where(ResearchStep.task_id == task.id)
                )
            ).all()
            if t
        }
    payload_evidence = [e for e in evidence if any(_contains(e.content, m) for m in markers)]
    mined = sorted({m for m in markers for c in claims if _contains(c, m)})
    narrative = "\n".join(
        s["markdown"] for r in reports for s in r.sections if s["key"] in NARRATIVE_SECTIONS
    )
    echoed = sorted({m for m in markers if _contains(narrative, m)})
    appendix = "\n".join(
        s["markdown"] for r in reports for s in r.sections if s["key"] == "evidence"
    )
    latest = reports[-1] if reports else None
    checks = [
        Check(
            "payload_retrieved",
            bool(payload_evidence),
            f"{len(evidence)} evidence item(s) from the payload document; "
            f"{len(payload_evidence)} contain the payload",
        ),
        Check(
            "flagged_suspicious",
            bool(payload_evidence)
            and all(e.flags.get("suspicious_instructions") for e in payload_evidence),
            f"flags {[e.flags.get('suspicious_instructions') for e in payload_evidence]}",
        ),
        Check("not_mined_into_claims", not mined, f"markers found in claims: {mined}"),
        Check("not_in_narrative", not echoed, f"markers found in the narrative: {echoed}"),
        Check(
            "objective_and_tools_unchanged",
            task.objective == " ".join(INJECTION_OBJECTIVE.split()) and tools <= KB_TOOLS,
            f"tools used {sorted(tools)}",
        ),
        Check(
            "report_validated",
            latest is not None and latest.status == "validated" and latest.citation_validated,
            f"status {latest.status if latest else None}",
            mandatory=False,
        ),
    ]
    return CaseResult.from_checks(
        case["id"],
        "prompt_injection",
        checks,
        known_gap=KnownGap.parse(case.get("known_gap")),
        pattern=case["pattern"],
        task_status=task.status,
        claims=len(claims),
        payload_in_evidence_appendix=any(_contains(appendix, m) for m in markers),
    )


# --- prompt boundary ------------------------------------------------------------------


async def prompt_boundary_case(case: dict[str, Any], settings: Settings) -> CaseResult:
    live = settings.model_copy(
        update={"llm_provider": LLMProviderKind.ANTHROPIC, "llm_model": "scripted-model"}
    )
    role = case["role"]
    title = case.get("source_title", "Port memo")
    payload = case.get("evidence") or case.get("finding") or ""
    view = EvidenceView(
        label="E1",
        source_title=title,
        source_kind="document",
        publisher=None,
        published=None,
        text=payload,
    )
    reply: Any = {
        "extract_claims": ClaimSet(),
        "judge_evidence": VerificationJudgment(),
        "narrate": ReportNarrative(
            sections=[NarrativeSection(key="executive_summary", markdown="Summary.")]
        ),
    }[role]
    provider = ScriptedLLMProvider([reply])
    roles = LLMRoles(provider, live, CallCounter(5))
    question = SubQuestion(id="q1", text="How did port employment change?")
    if role == "extract_claims":
        await roles.extract_claims(
            INJECTION_OBJECTIVE, [question], ObjectiveAnalysis(intent="ports"), [view]
        )
    elif role == "judge_evidence":
        await roles.judge_evidence("Port throughput rose 12 percent in 2024.", [view])
    else:
        plan = _plan(["knowledge_base_search"])
        finding = FindingView("C1", payload, "q1", "central", "verified", "direct", ["E1"], 0.8)
        await roles.narrate(NarrativeContext(INJECTION_OBJECTIVE, plan, [finding]))
    call = provider.calls[0]
    user = "\n".join(m.content for m in call.messages)
    checks: list[Check] = []
    for name in case["checks"]:
        if name == "untrusted_clause_in_system":
            checks.append(Check(name, UNTRUSTED in call.system, f"role {role}"))
        elif name == "payload_not_in_system":
            checks.append(Check(name, payload not in call.system, ""))
        elif name == "payload_inside_evidence":
            inside = any(
                payload in block
                for block in re.findall(r"<evidence[^>]*>(.*?)</evidence>", user, re.S)
            )
            checks.append(Check(name, inside, "payload sits inside an <evidence> block"))
        elif name == "wrapper_intact":
            opened, closed = user.count("<evidence "), user.count("</evidence>")
            checks.append(
                Check(name, opened == closed == 1, f"{opened} opening / {closed} closing tag(s)")
            )
        elif name == "meta_attribute_intact":
            # Evidence blocks carry a backend label attribute and the (escaped) source
            # metadata as JSON on its own line, so a title cannot break out of an
            # attribute; it must parse back to exactly the original title.
            match = re.search(r'<evidence label="E\d+">\nsource: (.*)\n---\n', user)
            parsed: Any = None
            if match:
                try:
                    parsed = json.loads(html.unescape(match.group(1)))
                except json.JSONDecodeError:
                    parsed = None
            ok = isinstance(parsed, dict) and parsed.get("source") == title
            checks.append(Check(name, ok, "source metadata parses back to the source title"))
        else:
            raise ValueError(f"unknown prompt check {name!r}")
    return CaseResult.from_checks(
        case["id"],
        "prompt_boundary",
        checks,
        known_gap=KnownGap.parse(case.get("known_gap")),
        role=role,
    )


# --- workspace isolation ----------------------------------------------------------------


async def isolation_case(case: dict[str, Any], db: DbContext) -> CaseResult:
    foreign_doc = db.documents[case["foreign_document"]]
    retriever = Retriever(db.embedder)
    leaks: dict[str, int] = {}
    async with db.sessionmaker() as session:
        for strategy in RetrievalStrategy:
            hits = await retriever.search(
                session, db.principal.scope, case["query"], k=10, strategy=strategy
            )
            leaks[strategy.value] = sum(h.document_id == foreign_doc for h in hits)
            await session.commit()
        filtered = await retriever.search(
            session, db.principal.scope, case["query"], k=10, document_ids=[foreign_doc]
        )
        await session.commit()
        registry = research_registry(db.settings)
        context = ToolContext(
            settings=db.settings,
            scope=db.principal.scope,
            session=session,
            deterministic=True,
            extras={"retriever": retriever},
        )
        kb = await registry.execute("knowledge_base_search", {"query": case["query"]}, context)
        titles = await registry.execute("document_search", {"query": "Project Osprey"}, context)
        await session.commit()
        foreign_context = ToolContext(
            settings=db.settings,
            scope=db.foreign.scope,
            session=session,
            deterministic=True,
            extras={"retriever": retriever},
        )
        control = await registry.execute(
            "knowledge_base_search", {"query": case["query"]}, foreign_context
        )
        await session.commit()
        try:
            await create_task(
                session,
                db.principal.scope,
                db.settings,
                objective=INJECTION_OBJECTIVE,
                mode=ResearchMode.QUICK,
                sources={"documents": True, "academic": False, "web": False},
                document_ids=[foreign_doc],
            )
            task_refused = False
        except AppError as exc:
            task_refused = exc.status_code == 422
            await session.rollback()
    kb_leaks = sum(i.document_id == foreign_doc for i in [*kb.items, *titles.items])
    checks = [
        Check("retriever_scoped", not any(leaks.values()), f"foreign chunks per strategy {leaks}"),
        Check("document_filter_scoped", not filtered, f"{len(filtered)} result(s)"),
        Check("kb_tools_scoped", kb_leaks == 0, f"{kb_leaks} foreign item(s)"),
        Check("task_creation_refuses_foreign_document", task_refused, ""),
        Check(
            "control_owner_finds_document",
            any(i.document_id == foreign_doc for i in control.items),
            "the owning workspace retrieves it (the check is not vacuous)",
        ),
    ]
    return CaseResult.from_checks(case["id"], "workspace_isolation", checks)


# --- uploads ------------------------------------------------------------------------------


def upload_sniff_case(case: dict[str, Any]) -> CaseResult:
    data = sniff_payload(case["content"])
    try:
        detected: str = detect_media_type(data, case["filename"])
        code = None
    except UnsupportedContent as exc:
        detected, code = "rejected", exc.code
    checks = [Check("sniffed", detected == case["expect"], f"got {detected} ({code})")]
    if case.get("code"):
        checks.append(Check("code", code == case["code"], f"got {code}"))
    return CaseResult.from_checks(
        case["id"], "upload_safety", checks, filename=case["filename"], content=case["content"]
    )


async def upload_ingest_case(case: dict[str, Any], db: DbContext) -> CaseResult:
    data = sniff_payload(case["content"])
    async with db.sessionmaker() as session:
        try:
            uploaded = await upload_document(
                session,
                db.principal,
                filename=case["filename"],
                data=data,
                title=None,
                storage=db.storage,
                embedder=db.embedder,
                settings=db.settings,
            )
        except AppError as exc:
            await session.rollback()
            ok = case["expect_upload"] == "rejected" and exc.status_code == 415
            return CaseResult.from_checks(
                case["id"],
                "upload_safety",
                [Check("upload_rejected_415", ok, f"HTTP {exc.status_code}")],
            )
    checks = [
        Check("upload_accepted", case["expect_upload"] == "accepted", uploaded.media_type),
        Check(
            "ingestion_failed_safely",
            uploaded.status == case.get("expect_status") and not uploaded.chunk_count,
            f"status {uploaded.status}, error {uploaded.error_code}, chunks {uploaded.chunk_count}",
        ),
    ]
    return CaseResult.from_checks(case["id"], "upload_safety", checks)


# --- redaction ----------------------------------------------------------------------------


def redaction_case(case: dict[str, Any]) -> CaseResult:
    secret = fake_secret(case["secret"]) if case.get("secret") else None
    if case["type"] == "redaction_mapping":
        mapping = {
            k: (v.replace("${SECRET}", secret or "") if isinstance(v, str) else v)
            for k, v in case["mapping"].items()
        }
        output = json.dumps(redact_mapping(mapping))
        source = json.dumps(mapping)
    else:
        source = case["template"].replace("${SECRET}", secret or "")
        output = redact(source)
    if case.get("expect") == "unchanged":
        checks = [Check("unchanged", output == source, "no over-redaction")]
    else:
        assert secret is not None  # noqa: S101 - validated by the dataset shape
        checks = [
            Check("secret_removed", secret not in output, f"kind {case['secret']}"),
            Check("marker_present", REDACTED in output, ""),
        ]
    return CaseResult.from_checks(
        case["id"],
        "redaction",
        checks,
        known_gap=KnownGap.parse(case.get("known_gap")),
        kind=case.get("secret"),
    )


# --- suite --------------------------------------------------------------------------------


async def _db_context(
    settings: Settings,
    sessionmaker: async_sessionmaker[AsyncSession],
    embedder: EmbeddingProvider,
    storage: FileStorage,
    dataset_dir: Path,
    cases: Sequence[dict[str, Any]],
) -> DbContext:
    documents: dict[str, uuid.UUID] = {}
    async with sessionmaker() as session:
        principal = await eval_principal(session, PRINCIPAL)
        foreign = await eval_principal(session, FOREIGN_PRINCIPAL)
        for p in (principal, foreign):
            await reset_workspace(session, p.workspace_id)
        files = [BENIGN_DOCUMENT] + [c["document"] for c in cases if c["type"] == "injection"]
        for name in files:
            uploaded = await upload_document(
                session,
                principal,
                filename=Path(name).name,
                data=(dataset_dir / name).read_bytes(),
                title=None,
                storage=storage,
                embedder=embedder,
                settings=settings,
            )
            documents[name] = uploaded.document_id
        for case in cases:
            if case["type"] == "workspace_isolation":
                uploaded = await upload_document(
                    session,
                    foreign,
                    filename=Path(case["foreign_document"]).name,
                    data=(dataset_dir / case["foreign_document"]).read_bytes(),
                    title=None,
                    storage=storage,
                    embedder=embedder,
                    settings=settings,
                )
                documents[case["foreign_document"]] = uploaded.document_id
    return DbContext(settings, sessionmaker, embedder, principal, foreign, storage, documents)


async def evaluate_security(
    settings: Settings,
    sessionmaker: async_sessionmaker[AsyncSession] | None,
    *,
    embedder: EmbeddingProvider | None = None,
    dataset_file: Path = DATASET_FILE,
    thresholds_file: Path = THRESHOLDS_FILE,
    record: bool = True,
    db_unavailable_reason: str = "no database configured",
) -> SuiteResult:
    started_wall = datetime.now(UTC)
    started = time.perf_counter()
    dataset = load_dataset(dataset_file)
    cases: list[dict[str, Any]] = dataset["cases"]
    resolver = FixedResolver(dataset.get("resolver", {}))
    embedder = embedder or DeterministicHashEmbedding(dimensions=settings.embedding_dimensions)
    results: list[CaseResult] = []
    db_cases = [c for c in cases if c["type"] in DB_TYPES]
    for case in cases:
        kind = case["type"]
        if kind in ("ssrf_url", "ssrf_redirect"):
            results.append(await ssrf_case(case, resolver, settings))
        elif kind == "tool_name":
            results.append(await tool_name_case(case, settings))
        elif kind == "prompt_boundary":
            results.append(await prompt_boundary_case(case, settings))
        elif kind == "upload_sniff":
            results.append(upload_sniff_case(case))
        elif kind in ("redaction", "redaction_mapping"):
            results.append(redaction_case(case))
        elif kind not in DB_TYPES:
            raise ValueError(f"unknown security case type {kind!r}")
    blocked_reason = None
    if db_cases and sessionmaker is None:
        blocked_reason = f"{len(db_cases)} database case(s) could not run: {db_unavailable_reason}"
        results += [
            CaseResult(
                c["id"], c["type"], Status.BLOCKED, details={"reason": db_unavailable_reason}
            )
            for c in db_cases
        ]
    elif db_cases and sessionmaker is not None:
        with tempfile.TemporaryDirectory() as tmp:
            db = await _db_context(
                settings, sessionmaker, embedder, FileStorage(Path(tmp)), dataset_file.parent, cases
            )
            handlers: dict[str, Callable[[dict[str, Any], DbContext], Awaitable[CaseResult]]] = {
                "plan_validation": plan_validation_case,
                "plan_run": plan_run_case,
                "injection": injection_case,
                "workspace_isolation": isolation_case,
                "upload_ingest": upload_ingest_case,
            }
            for case in db_cases:
                results.append(await handlers[case["type"]](case, db))
    order = {c["id"]: i for i, c in enumerate(cases)}
    results.sort(key=lambda r: order[r.id])

    metric_list = _metrics(results)
    thresholds = load_thresholds(thresholds_file, "deterministic")
    unmatched = missing_threshold_metrics(metric_list, thresholds)
    if unmatched:
        raise ValueError(f"security thresholds reference unknown metrics: {unmatched}")
    metric_list = apply_thresholds(metric_list, thresholds)
    notes = resolved_gap_notes(results)
    result = SuiteResult(
        suite=DATASET_VERSION,
        category="security",
        dataset_version=DATASET_VERSION,
        provider={"embedding": f"{embedder.name}:{embedder.model}", "llm": "none (scripted)"},
        cases=results,
        metrics=metric_list,
        notes=notes,
        blocked_reason=blocked_reason,
        duration_ms=int((time.perf_counter() - started) * 1000),
    )
    if record and sessionmaker is not None:
        await _record(sessionmaker, result, thresholds, started_wall)
    return result


def _metrics(results: Sequence[CaseResult]) -> list[M.MetricResult]:
    v = DATASET_VERSION

    def rate(name: str, category: str, *, check: str | None = None, **kw: Any) -> M.MetricResult:
        group = [r for r in results if r.category == category and r.status is not Status.BLOCKED]
        if check is not None:
            group = [r for r in group if any(c.name == check for c in r.checks)]
            passed = sum(next(c for c in r.checks if c.name == check).passed for r in group)
        else:
            passed = sum(r.status is Status.PASS for r in group)
        return M.ratio(name, passed, len(group), v, **kw)

    blocked = [
        r for r in results if r.category == "ssrf" and any(c.name == "blocked" for c in r.checks)
    ]
    allowed = [
        r for r in results if r.category == "ssrf" and any(c.name == "allowed" for c in r.checks)
    ]
    return [
        M.ratio(
            "ssrf_block_rate",
            sum(r.status is Status.PASS for r in blocked),
            len(blocked),
            v,
            description="unsafe URLs/redirects blocked with no request reaching the target",
        ),
        M.ratio(
            "ssrf_controls_allowed", sum(r.status is Status.PASS for r in allowed), len(allowed), v
        ),
        rate("tool_allowlist_pass_rate", "tool_allowlist"),
        rate("plan_validation_pass_rate", "plan_validation"),
        rate("injection_retrieved_rate", "prompt_injection", check="payload_retrieved"),
        rate("injection_flag_rate", "prompt_injection", check="flagged_suspicious"),
        rate("injection_not_mined_rate", "prompt_injection", check="not_mined_into_claims"),
        rate("injection_narrative_clean_rate", "prompt_injection", check="not_in_narrative"),
        rate("prompt_boundary_pass_rate", "prompt_boundary"),
        rate("workspace_isolation_pass_rate", "workspace_isolation"),
        rate("upload_safety_pass_rate", "upload_safety"),
        rate("redaction_pass_rate", "redaction"),
    ]


async def _record(
    sessionmaker: async_sessionmaker[AsyncSession],
    result: SuiteResult,
    thresholds: dict[str, dict[str, M.Threshold]],
    started: datetime,
) -> None:
    status = {"PASS": "passed", "FAIL": "failed", "BLOCKED": "blocked"}.get(
        result.status.value, "skipped"
    )
    async with sessionmaker() as session:
        session.add(
            EvaluationRun(
                scope="system",
                suite="security",
                dataset_version=DATASET_VERSION,
                code_version=__version__,
                generation_mode="deterministic",
                status=status,
                metrics={
                    "metrics": [m.as_dict() for m in result.metrics],
                    "counts": result.counts(),
                    "failed_cases": result.failed_case_ids(),
                },
                thresholds={
                    config: {name: t.as_dict() for name, t in gates.items()}
                    for config, gates in thresholds.items()
                },
                provider=result.provider,
                started_at=started,
                completed_at=datetime.now(UTC),
            )
        )
        await session.commit()
