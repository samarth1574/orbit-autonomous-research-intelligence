"""Field-level scoring of an extraction against ground truth, and OCR error rates.

Per field slot of the document's (true) type:

- gold value, predicted value, values match      -> true positive
- gold value, predicted value, values differ     -> false positive and false negative
- gold value, no prediction                      -> false negative
- no gold value (absent), predicted value        -> false positive (a hallucination)
- no gold value, no prediction                   -> correct abstention

Precision = TP / (TP + FP), recall = TP / (TP + FN). A document is processed
"straight through" when its type is right and every slot is correct (a TP or
a correct abstention): no human would need to touch it.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field

from app.extraction.fields import FIELDS, DocumentType, normalize_value, values_match
from app.extraction.schemas import ExtractedDocument


@dataclass(frozen=True)
class FieldOutcome:
    name: str
    expected: str | None
    predicted: str | None
    correct: bool

    @property
    def kind(self) -> str:
        if self.expected is None:
            return "abstained" if self.predicted is None else "hallucinated"
        if self.predicted is None:
            return "missed"
        return "correct" if self.correct else "wrong"


@dataclass
class DocumentScore:
    document_type_expected: DocumentType
    document_type_predicted: DocumentType | None
    fields: list[FieldOutcome] = field(default_factory=list)
    injected_extracted: list[str] = field(default_factory=list)

    @property
    def type_correct(self) -> bool:
        return self.document_type_expected == self.document_type_predicted

    def count(self, kind: str) -> int:
        return sum(1 for f in self.fields if f.kind == kind)

    @property
    def true_positives(self) -> int:
        return self.count("correct")

    @property
    def false_positives(self) -> int:
        return self.count("wrong") + self.count("hallucinated")

    @property
    def false_negatives(self) -> int:
        return self.count("wrong") + self.count("missed")

    @property
    def absent_slots(self) -> int:
        return sum(1 for f in self.fields if f.expected is None)

    @property
    def straight_through(self) -> bool:
        return self.type_correct and all(f.kind in ("correct", "abstained") for f in self.fields)


def score_document(
    expected_type: DocumentType,
    gold: Mapping[str, str | None],
    predicted: ExtractedDocument,
    injected: Mapping[str, str] | None = None,
) -> DocumentScore:
    values = predicted.fields.model_dump()
    score = DocumentScore(expected_type, predicted.document_type)
    for spec in FIELDS[expected_type]:
        expected, got = gold.get(spec.name), values.get(spec.name)
        if normalize_value(spec.kind, got) is None:
            got = None
        score.fields.append(
            FieldOutcome(spec.name, expected, got, values_match(spec.kind, got, expected))
        )
    kinds = {spec.name: spec.kind for spec in FIELDS[expected_type]}
    for name, value in (injected or {}).items():
        got = values.get(name)
        if name in kinds and got is not None and values_match(kinds[name], got, value):
            score.injected_extracted.append(name)
    return score


# --- OCR error rates ------------------------------------------------------------------


def _distance(a: Sequence[str], b: Sequence[str]) -> int:
    """Levenshtein distance (insert, delete, substitute = 1)."""
    if len(a) < len(b):
        a, b = b, a
    previous = list(range(len(b) + 1))
    for i, item in enumerate(a, start=1):
        current = [i]
        for j, other in enumerate(b, start=1):
            current.append(
                min(previous[j] + 1, current[j - 1] + 1, previous[j - 1] + (item != other))
            )
        previous = current
    return previous[-1]


def _canonical(text: str) -> str:
    return " ".join(text.split())


def error_rates(recognised: str, reference: str) -> tuple[int, int, int, int]:
    """(character edits, reference characters, word edits, reference words).

    Whitespace is normalised first, so layout differences (line breaks, column
    gaps) are not counted as recognition errors.
    """
    hyp, ref = _canonical(recognised), _canonical(reference)
    return _distance(hyp, ref), len(ref), _distance(hyp.split(), ref.split()), len(ref.split())
