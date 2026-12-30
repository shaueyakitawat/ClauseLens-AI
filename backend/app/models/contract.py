"""Contract document, clause, parsing, and factual extraction models."""

from datetime import datetime, timezone
from enum import Enum
import hashlib
from typing import Any, List, Optional, Union

from pydantic import BaseModel, Field, model_validator


class SourceType(str, Enum):
    TEXT = "text"
    SAMPLE = "sample"
    PDF = "pdf"
    DOCX = "docx"


class ContractDocument(BaseModel):
    """Represents an uploaded or pasted counterparty contract."""

    id: str = Field(..., min_length=1)
    title: str = Field(..., min_length=1)
    original_text: str = Field(..., min_length=1)
    source_type: SourceType = Field(default=SourceType.TEXT)
    filename: Optional[str] = Field(default=None)
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    content_hash: str = Field(default="")

    @model_validator(mode="after")
    def populate_content_hash(self) -> "ContractDocument":
        if not self.content_hash:
            self.content_hash = hashlib.sha256(
                self.original_text.encode("utf-8")
            ).hexdigest()
        return self


class ContractClause(BaseModel):
    """Represents a segmented clause extracted from a ContractDocument."""

    id: str = Field(..., min_length=1)
    section_number: Optional[str] = Field(default=None)
    title: str = Field(..., min_length=1)
    original_text: str = Field(..., min_length=1)
    start_offset: int = Field(..., ge=0)
    end_offset: int = Field(..., ge=0)
    document_id: str = Field(..., min_length=1)

    @model_validator(mode="after")
    def validate_offsets(self) -> "ContractClause":
        if self.end_offset < self.start_offset:
            raise ValueError("end_offset must be greater than or equal to start_offset")
        return self


class ParsedSection(BaseModel):
    """Deterministically segmented section pointing into original_text."""

    clause_id: str
    section_number: Optional[str] = None
    heading: str
    original_text: str
    start_offset: int = Field(..., ge=0)
    end_offset: int = Field(..., ge=0)
    segmentation_method: str = "heading"


class DocumentParseResult(BaseModel):
    """API response and internal output from document_parser."""

    document_id: str
    title: str
    filename: Optional[str] = None
    extracted_text: str
    source_type: SourceType
    character_count: int = Field(..., ge=0)
    content_hash: str
    parsed_sections: List[ParsedSection] = Field(default_factory=list)
    extraction_warnings: List[str] = Field(default_factory=list)


class ExtractedParty(BaseModel):
    """Party identified from contract preamble/body without hardcoding roles."""

    name: str
    role: Optional[str] = None
    aliases: List[str] = Field(default_factory=list)
    source_quote: Optional[str] = None


class ExtractedObligation(BaseModel):
    """Single factual contractual obligation extracted from a clause."""

    obligation_id: str
    clause_id: str
    category: str
    obligation_type: str = "UNKNOWN"
    raw_obligation_type: Optional[str] = None
    subject_party: Optional[str] = None
    beneficiary_party: Optional[str] = None
    action: str
    value: Optional[Union[float, int, bool, str]] = None
    unit: Optional[str] = None
    comparison_context: Optional[str] = None
    condition: Optional[str] = None
    exceptions: List[str] = Field(default_factory=list)
    source_quote: Optional[str] = None
    source_start: Optional[int] = Field(default=None, ge=0)
    source_end: Optional[int] = Field(default=None, ge=0)
    evidence_verified: bool = False
    ambiguity_notes: List[str] = Field(default_factory=list)
    numeric_conflict: bool = False
    numeric_conflict_detail: Optional[str] = None


class ExtractedClause(BaseModel):
    """Factual structured representation of a contract clause."""

    clause_id: str
    section_number: Optional[str] = None
    heading: str
    category: str = "General"
    summary: Optional[str] = None
    original_text: str = ""
    start_offset: Optional[int] = Field(default=None, ge=0)
    end_offset: Optional[int] = Field(default=None, ge=0)
    cross_references: List[str] = Field(default_factory=list)
    ambiguity_notes: List[str] = Field(default_factory=list)
    obligations: List[ExtractedObligation] = Field(default_factory=list)


class ContractExtraction(BaseModel):
    """Full factual extraction output for a ContractDocument."""

    document_id: str
    title: str
    parties: List[ExtractedParty] = Field(default_factory=list)
    clauses: List[ExtractedClause] = Field(default_factory=list)
    extraction_warnings: List[str] = Field(default_factory=list)
    raw_metadata: dict[str, Any] = Field(default_factory=dict)
