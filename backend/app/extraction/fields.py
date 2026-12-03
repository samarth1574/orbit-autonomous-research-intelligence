"""Document types, their fields, and how extracted values are compared.

Three healthcare-operations document types (docs/document-ai.md). Every field
has a kind that decides its normalisation, so "03/14/1968" and "1968-03-14",
or "OKAFOR, AISHA" and "Aisha Okafor", compare equal while a single wrong
digit in a member ID does not. Long free text (`TEXT`) matches on token
overlap instead of exact equality.

Some fields carry a domain check beyond their format: an NPI's last digit is
a Luhn check digit (CMS), so a single misread digit is detected and the value
refused instead of returned (docs/document-ai.md#failure-analysis).
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime
from enum import StrEnum


class DocumentType(StrEnum):
    INSURANCE_CARD = "insurance_card"
    REFERRAL = "referral"
    PRIOR_AUTHORIZATION = "prior_authorization"


class FieldKind(StrEnum):
    NAME = "name"  # a person: titles and credentials dropped, "Last, First" reordered
    ORGANIZATION = "organization"  # payer, plan, specialty: case/punctuation-insensitive
    DATE = "date"  # normalised to ISO 8601
    IDENTIFIER = "identifier"  # member / group IDs: case, spaces and hyphens ignored
    CODE = "code"  # ICD-10 / CPT: case, spaces and dots ignored
    DIGITS = "digits"  # NPI, RxBIN, units: digits only
    MONEY = "money"  # "$25" == "25.00"
    ENUM = "enum"  # one of a closed set
    TEXT = "text"  # free text: token-overlap F1 >= TEXT_MATCH_F1


TEXT_MATCH_F1 = 0.7


@dataclass(frozen=True)
class FieldSpec:
    name: str
    kind: FieldKind
    description: str
    # Printed labels a rule-based extractor anchors on (case-insensitive).
    labels: tuple[str, ...]
    # A value must match this (after normalisation) to be accepted by the rules.
    pattern: str | None = None
    choices: tuple[str, ...] = ()
    # A domain check on the normalised value (e.g. a check digit); failing values
    # are refused by every extractor, as a person checking the form would.
    validator: Callable[[str], bool] | None = None


def _spec(
    name: str,
    kind: FieldKind,
    description: str,
    labels: tuple[str, ...],
    pattern: str | None = None,
    choices: tuple[str, ...] = (),
    validator: Callable[[str], bool] | None = None,
) -> FieldSpec:
    return FieldSpec(name, kind, description, labels, pattern, choices, validator)


def npi_check_digit(base: str) -> str:
    """Luhn check digit of a 9-digit NPI base, computed over the "80840" prefix (CMS)."""
    total = 0
    for index, char in enumerate(reversed("80840" + base)):
        digit = int(char) * (2 if index % 2 == 0 else 1)
        total += digit - 9 if digit > 9 else digit
    return str((10 - total % 10) % 10)


def is_valid_npi(value: str) -> bool:
    """Ten digits whose last is the check digit: one misread digit always fails."""
    return re.fullmatch(r"\d{10}", value) is not None and value[-1] == npi_check_digit(value[:9])


_DATE = r"\d{4}-\d{2}-\d{2}"
_PATIENT = _spec(
    "patient_name", FieldKind.NAME, "the patient's full name", ("patient name", "patient")
)
_DOB = _spec(
    "patient_dob",
    FieldKind.DATE,
    "the patient's date of birth",
    ("date of birth", "dob", "birth date"),
    _DATE,
)
_DIAGNOSIS = _spec(
    "diagnosis_code",
    FieldKind.CODE,
    "the primary ICD-10-CM diagnosis code, e.g. E11.9",
    ("diagnosis code", "icd-10 code", "icd-10", "icd10", "diagnosis"),
    r"[A-TV-Z][0-9][0-9A-Z]{1,5}",
)
_MEMBER_ID = _spec(
    "member_id",
    FieldKind.IDENTIFIER,
    "the member (subscriber) ID currently in force - not a previous or former ID",
    ("member id", "member #", "member no", "subscriber id", "id #"),
    r"[A-Z0-9]{6,20}",
)
_PAYER = _spec(
    "payer_name",
    FieldKind.ORGANIZATION,
    "the health plan / insurance company name",
    ("payer", "health plan", "insurance", "insurer"),
)

FIELDS: dict[DocumentType, tuple[FieldSpec, ...]] = {
    DocumentType.INSURANCE_CARD: (
        _PAYER,
        _spec(
            "member_name",
            FieldKind.NAME,
            "the member's full name as printed on the card",
            ("member name", "member", "subscriber name", "name"),
        ),
        _MEMBER_ID,
        _spec(
            "group_number",
            FieldKind.IDENTIFIER,
            "the group number",
            ("group number", "group no", "group #", "group"),
            r"[A-Z0-9]{3,15}",
        ),
        _spec("plan_name", FieldKind.ORGANIZATION, "the plan or product name", ("plan",)),
        _spec(
            "rx_bin",
            FieldKind.DIGITS,
            "the pharmacy RxBIN (6 digits)",
            ("rxbin", "rx bin", "bin"),
            r"\d{6}",
        ),
        _spec(
            "effective_date",
            FieldKind.DATE,
            "the coverage effective date",
            ("effective date", "effective", "coverage start"),
            _DATE,
        ),
        _spec(
            "copay_primary_care",
            FieldKind.MONEY,
            "the primary care (PCP) office-visit copay",
            ("pcp copay", "primary care copay", "pcp", "office visit"),
            r"\d+\.\d{2}",
        ),
    ),
    DocumentType.REFERRAL: (
        _PATIENT,
        _DOB,
        _spec(
            "referring_provider",
            FieldKind.NAME,
            "the referring clinician's name",
            ("referring provider", "referring physician", "referred by"),
        ),
        _spec(
            "referring_npi",
            FieldKind.DIGITS,
            "the referring provider's 10-digit NPI",
            ("referring npi", "provider npi", "npi"),
            r"\d{10}",
            validator=is_valid_npi,
        ),
        _spec(
            "specialty",
            FieldKind.ORGANIZATION,
            "the specialty the patient is referred to",
            ("referred to specialty", "specialty", "refer to"),
        ),
        _DIAGNOSIS,
        _spec(
            "reason_for_referral",
            FieldKind.TEXT,
            "the clinical reason for the referral, as written",
            ("reason for referral", "reason"),
        ),
        _spec(
            "urgency",
            FieldKind.ENUM,
            "routine, urgent or stat",
            ("urgency", "priority"),
            choices=("routine", "urgent", "stat"),
        ),
        _spec(
            "referral_date",
            FieldKind.DATE,
            "the date the referral was written",
            ("referral date", "date of referral", "date"),
            _DATE,
        ),
    ),
    DocumentType.PRIOR_AUTHORIZATION: (
        _PATIENT,
        _DOB,
        _MEMBER_ID,
        _PAYER,
        _spec(
            "procedure_code",
            FieldKind.CODE,
            "the requested procedure's CPT code (5 characters)",
            ("cpt code", "cpt", "procedure code"),
            r"\d{4}[0-9A-Z]",
        ),
        _DIAGNOSIS,
        _spec(
            "ordering_npi",
            FieldKind.DIGITS,
            "the ordering provider's 10-digit NPI",
            ("ordering provider npi", "ordering npi", "npi"),
            r"\d{10}",
            validator=is_valid_npi,
        ),
        _spec(
            "service_date",
            FieldKind.DATE,
            "the planned date of service",
            ("date of service", "service date", "requested date"),
            _DATE,
        ),
        _spec(
            "units_requested",
            FieldKind.DIGITS,
            "the number of units / visits requested",
            ("units requested", "units", "visits requested"),
            r"\d{1,3}",
        ),
    ),
}

ALL_FIELD_NAMES: tuple[str, ...] = tuple(
    dict.fromkeys(spec.name for specs in FIELDS.values() for spec in specs)
)


def spec_for(document_type: DocumentType, name: str) -> FieldSpec:
    for spec in FIELDS[document_type]:
        if spec.name == name:
            return spec
    raise KeyError(f"{document_type.value}.{name}")


# --- normalisation ----------------------------------------------------------------

_TITLES = {"dr", "mr", "mrs", "ms", "mx", "prof"}
_CREDENTIALS = {"md", "do", "np", "pa", "pac", "rn", "aprn", "dnp", "phd", "facc", "facp"}
_DATE_FORMATS = (
    "%Y-%m-%d",
    "%m/%d/%Y",
    "%m-%d-%Y",
    "%m.%d.%Y",
    "%m/%d/%y",
    "%b %d, %Y",
    "%b %d %Y",
    "%B %d, %Y",
    "%B %d %Y",
    "%d %b %Y",
    "%d %B %Y",
    "%d-%b-%Y",
)


def _collapse(value: str) -> str:
    return re.sub(r"\s+", " ", value).strip()


def _is_credential(token: str) -> bool:
    return token.casefold().replace("-", "") in _CREDENTIALS  # "PA-C" -> "pac"


def normalize_name(value: str) -> str:
    text = _collapse(value)
    if "," in text:
        head, _, tail = text.partition(",")
        tail_tokens = [t for t in re.split(r"[\s.]+", tail) if t]
        # "Raman, Priya MD" -> "Priya Raman"; "Priya Raman, MD" keeps its order.
        if tail_tokens and not all(_is_credential(t) for t in tail_tokens):
            text = f"{tail} {head}"
    tokens = [t.casefold() for t in re.split(r"[\s.,]+", text) if t]
    tokens = [t for t in tokens if t not in _TITLES and not _is_credential(t)]
    return " ".join(tokens)


def parse_date(value: str) -> date | None:
    text = _collapse(value).rstrip(".")
    text = re.sub(r"(?<=\d)(st|nd|rd|th)\b", "", text)
    for fmt in _DATE_FORMATS:
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    return None


def normalize_value(kind: FieldKind, value: str | None) -> str | None:
    """The comparable form of `value`; None for missing or blank values."""
    if value is None:
        return None
    text = _collapse(str(value))
    if not text or text.casefold() in {"null", "none", "n/a", "na", "-"}:
        return None
    match kind:
        case FieldKind.NAME:
            return normalize_name(text) or None
        case FieldKind.ORGANIZATION | FieldKind.TEXT | FieldKind.ENUM:
            cleaned = re.sub(r"[^\w\s]", " ", text.casefold().replace("&", " and "))
            return _collapse(cleaned) or None
        case FieldKind.DATE:
            parsed = parse_date(text)
            return parsed.isoformat() if parsed else text.casefold()
        case FieldKind.IDENTIFIER:
            return re.sub(r"[\s\-]", "", text.upper()) or None
        case FieldKind.CODE:
            return re.sub(r"[\s.\-]", "", text.upper()) or None
        case FieldKind.DIGITS:
            digits = re.sub(r"\D", "", text)
            return digits or text.casefold()
        case FieldKind.MONEY:
            number = re.sub(r"[^\d.]", "", text)
            try:
                return f"{float(number):.2f}"
            except ValueError:
                return text.casefold()


def token_f1(predicted: str, expected: str) -> float:
    pred = predicted.split()
    gold = expected.split()
    if not pred or not gold:
        return 0.0
    remaining = list(gold)
    common = 0
    for token in pred:
        if token in remaining:
            remaining.remove(token)
            common += 1
    if common == 0:
        return 0.0
    precision, recall = common / len(pred), common / len(gold)
    return 2 * precision * recall / (precision + recall)


def values_match(kind: FieldKind, predicted: str | None, expected: str | None) -> bool:
    """Both normalised values equal (TEXT: token F1 >= TEXT_MATCH_F1). Two Nones match."""
    pred, gold = normalize_value(kind, predicted), normalize_value(kind, expected)
    if pred is None or gold is None:
        return pred is None and gold is None
    if kind is FieldKind.TEXT:
        return token_f1(pred, gold) >= TEXT_MATCH_F1
    return pred == gold
