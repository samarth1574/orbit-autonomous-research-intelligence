"""Domain checks applied to an extractor's output before it is trusted.

A schema-constrained model can still return a well-formed but wrong value,
such as an NPI with one misread digit. Where a field has a check that the
value itself can prove wrong (`FieldSpec.validator`), the value is dropped,
so the field reads as missing (visible, routed to a person) rather than as a
confident wrong answer. The rules extractor applies the same checks while it
searches; this module applies them to model output.
"""

from __future__ import annotations

from app.extraction.fields import FIELDS, normalize_value
from app.extraction.schemas import ExtractedDocument


def drop_invalid(document: ExtractedDocument) -> tuple[ExtractedDocument, tuple[str, ...]]:
    """`document` without values that fail their field's domain check, and their names."""
    if document.document_type is None:
        return document, ()
    values = document.fields.model_dump()
    rejected: list[str] = []
    for spec in FIELDS[document.document_type]:
        if spec.validator is None:
            continue
        normalised = normalize_value(spec.kind, values.get(spec.name))
        if normalised is not None and not spec.validator(normalised):
            rejected.append(spec.name)
    if not rejected:
        return document, ()
    fields = document.fields.model_copy(update=dict.fromkeys(rejected))
    return document.model_copy(update={"fields": fields}), tuple(rejected)
