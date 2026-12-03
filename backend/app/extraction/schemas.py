"""Structured output of an extractor (the schema an LLM is constrained to)."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from app.extraction.fields import DocumentType

_VALUE = Field(default=None, max_length=300)


class ExtractedFields(BaseModel):
    """Every field of every document type; fields that do not apply stay null."""

    model_config = ConfigDict(extra="forbid")

    payer_name: str | None = _VALUE
    member_name: str | None = _VALUE
    member_id: str | None = _VALUE
    group_number: str | None = _VALUE
    plan_name: str | None = _VALUE
    rx_bin: str | None = _VALUE
    effective_date: str | None = _VALUE
    copay_primary_care: str | None = _VALUE
    patient_name: str | None = _VALUE
    patient_dob: str | None = _VALUE
    referring_provider: str | None = _VALUE
    referring_npi: str | None = _VALUE
    specialty: str | None = _VALUE
    diagnosis_code: str | None = _VALUE
    reason_for_referral: str | None = Field(default=None, max_length=1000)
    urgency: str | None = _VALUE
    referral_date: str | None = _VALUE
    procedure_code: str | None = _VALUE
    ordering_npi: str | None = _VALUE
    service_date: str | None = _VALUE
    units_requested: str | None = _VALUE


class ExtractedDocument(BaseModel):
    model_config = ConfigDict(extra="forbid")

    document_type: DocumentType | None = None
    fields: ExtractedFields = Field(default_factory=ExtractedFields)
