"""Deterministic, label-anchored extractor: the no-model baseline.

For each line of text, every known field label is located; a field's value is
the text between its label and the next label on the same line (or the line
end). A value is kept only if, once normalised, it matches the field's
pattern (an NPI must be 10 digits, a date must parse) and passes the field's
domain check (an NPI's check digit), so the extractor abstains instead of
guessing. Labels preceded by "previous", "former", "old"
or "prior" are ignored, so a superseded member ID is not taken for the
current one, and the first acceptable value wins.

An insurance card's payer is its unlabelled first line. The document type is
chosen from keyword cues. This is what a careful
engineer would ship without a model: it is fast, free and auditable, and it
fails on OCR-garbled labels, unusual layouts and free text, which is what the
evaluation measures.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from app.extraction.fields import (
    FIELDS,
    DocumentType,
    FieldKind,
    FieldSpec,
    normalize_value,
)
from app.extraction.schemas import ExtractedDocument, ExtractedFields

NAME = "rules"
_NEGATING_PREFIX = re.compile(r"(previous|former|old|prior|replaced)\W*$", re.IGNORECASE)
_SEPARATOR = re.compile(r"^[\s)\]]*[:#.\-]?\s*")
# A label counts only when a separator follows it ("Member ID: ...", "ID # ...",
# "(ICD-10): ..."), so words inside headers and sentences are not taken for labels.
_FOLLOWED_BY_SEPARATOR = re.compile(r"[\s)\]]*[:#]")

_TYPE_CUES: dict[DocumentType, tuple[str, ...]] = {
    DocumentType.PRIOR_AUTHORIZATION: (
        "prior authorization",
        "authorization request",
        "pre-authorization",
        "precertification",
        "cpt",
    ),
    DocumentType.REFERRAL: ("referral", "referring provider", "reason for referral"),
    DocumentType.INSURANCE_CARD: ("rxbin", "rx bin", "rxpcn", "copay", "group", "member id"),
}


@dataclass(frozen=True)
class _Hit:
    start: int
    end: int
    spec: FieldSpec


def classify(text: str) -> DocumentType | None:
    lowered = text.casefold()
    scores = {
        doc_type: sum(lowered.count(cue) for cue in cues) for doc_type, cues in _TYPE_CUES.items()
    }
    # Authorization and referral cues are specific; card cues also appear on the others.
    for doc_type in (DocumentType.PRIOR_AUTHORIZATION, DocumentType.REFERRAL):
        if scores[doc_type] >= 2:
            return doc_type
    best = max(scores, key=lambda t: scores[t])
    return best if scores[best] > 0 else None


def _label_pattern(label: str) -> re.Pattern[str]:
    words = [re.escape(w) for w in label.split()]
    return re.compile(r"(?<![\w])" + r"\s*".join(words) + r"(?![\w])", re.IGNORECASE)


_PATTERNS: dict[str, re.Pattern[str]] = {}


def _compiled(label: str) -> re.Pattern[str]:
    pattern = _PATTERNS.get(label)
    if pattern is None:
        pattern = _PATTERNS[label] = _label_pattern(label)
    return pattern


def _hits(line: str, specs: tuple[FieldSpec, ...]) -> list[_Hit]:
    hits: list[_Hit] = []
    # Longest labels first, so "member id" wins over "member" at the same position.
    labels = sorted(((label, s) for s in specs for label in s.labels), key=lambda x: -len(x[0]))
    taken: list[tuple[int, int]] = []
    for label, spec in labels:
        for match in _compiled(label).finditer(line):
            start, end = match.span()
            if not label.endswith("#") and not _FOLLOWED_BY_SEPARATOR.match(line, end):
                continue
            if any(start < t_end and end > t_start for t_start, t_end in taken):
                continue
            taken.append((start, end))
            hits.append(_Hit(start, end, spec))
    return sorted(hits, key=lambda h: h.start)


def _candidates(spec: FieldSpec, raw: str) -> list[str]:
    """Plausible values in the text after a label, most specific first."""
    value = raw.strip(" :#;,|")
    tokens = value.split()
    if not tokens:
        return []
    match spec.kind:
        case FieldKind.DIGITS:
            run = re.match(r"\d[\d \-]*\d|\d", value)
            return [run.group(0)] if run else []
        case FieldKind.CODE | FieldKind.IDENTIFIER | FieldKind.MONEY | FieldKind.ENUM:
            return [tokens[0]]
        case FieldKind.DATE:
            return [" ".join(tokens[:n]) for n in range(min(4, len(tokens)), 0, -1)]
        case _:
            return [value]


def _accept(spec: FieldSpec, raw: str) -> str | None:
    for value in _candidates(spec, raw):
        normalised = normalize_value(spec.kind, value)
        if normalised is None:
            continue
        if spec.kind is FieldKind.ENUM and normalised not in spec.choices:
            continue
        if spec.kind is FieldKind.NAME and not re.fullmatch(r"[a-z' \-]{3,80}", normalised):
            continue
        if spec.pattern and not re.fullmatch(spec.pattern, normalised):
            continue
        if spec.validator is not None and not spec.validator(normalised):
            continue
        return value
    return None


def extract_fields(text: str, document_type: DocumentType) -> ExtractedFields:
    specs = FIELDS[document_type]
    found: dict[str, str] = {}
    for line in text.splitlines():
        hits = _hits(line, specs)
        for index, hit in enumerate(hits):
            if hit.spec.name in found or _NEGATING_PREFIX.search(line[: hit.start]):
                continue
            end = hits[index + 1].start if index + 1 < len(hits) else len(line)
            raw = _SEPARATOR.sub("", line[hit.end : end], count=1)
            value = _accept(hit.spec, raw)
            if value is not None:
                found[hit.spec.name] = value
    if document_type is DocumentType.INSURANCE_CARD and "payer_name" not in found:
        # Cards print the payer as an unlabelled header: take the first line, if it
        # is not itself a labelled field.
        header = next((line.strip() for line in text.splitlines() if line.strip()), "")
        if header and ":" not in header and re.fullmatch(r"[A-Za-z&'.\- ]{4,60}", header):
            found["payer_name"] = header
    return ExtractedFields.model_validate(found)


def extract(text: str) -> ExtractedDocument:
    document_type = classify(text)
    if document_type is None:
        return ExtractedDocument()
    return ExtractedDocument(
        document_type=document_type, fields=extract_fields(text, document_type)
    )
