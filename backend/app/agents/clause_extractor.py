"""Factual contract structure & obligation extraction agent (Gemini structured output)."""

from typing import List, Optional, Tuple

from pydantic import BaseModel, Field

from app.models.contract import (
    ContractExtraction,
    DocumentParseResult,
    ExtractedClause,
    ExtractedObligation,
    ExtractedParty,
)
from app.models.execution import ExecutionSource, ExecutionStatus
from app.prompts.extraction import (
    CLAUSE_EXTRACTION_PROMPT_VERSION,
    CLAUSE_EXTRACTION_SYSTEM_PROMPT,
)
from app.services.llm_service import GeminiService, LLMCallMetadata, LLMServiceError
from app.services.trace_service import TraceService
from app.tools.evidence_validator import verify_source_quote
from app.tools.obligation_types import (
    normalize_measurement_unit,
    normalize_obligation_type,
    verify_numeric_value_in_quote,
)


# Gemini-friendly structured output schemas (avoid untyped dicts / multi-unions).
class _PartyDTO(BaseModel):
    name: str
    role: Optional[str] = None
    aliases: List[str] = Field(default_factory=list)
    source_quote: Optional[str] = None


class _ObligationDTO(BaseModel):
    obligation_id: str
    clause_id: str
    category: str
    obligation_type: str = "general"
    subject_party: Optional[str] = None
    beneficiary_party: Optional[str] = None
    action: str
    numeric_value: Optional[float] = None
    boolean_value: Optional[bool] = None
    text_value: Optional[str] = None
    unit: Optional[str] = None
    comparison_context: Optional[str] = None
    condition: Optional[str] = None
    exceptions: List[str] = Field(default_factory=list)
    source_quote: Optional[str] = None
    ambiguity_notes: List[str] = Field(default_factory=list)
    numeric_conflict: bool = False
    numeric_conflict_detail: Optional[str] = None


class _ClauseDTO(BaseModel):
    clause_id: str
    section_number: Optional[str] = None
    heading: str
    category: str = "General"
    summary: Optional[str] = None
    cross_references: List[str] = Field(default_factory=list)
    ambiguity_notes: List[str] = Field(default_factory=list)
    obligations: List[_ObligationDTO] = Field(default_factory=list)


class _ExtractionDTO(BaseModel):
    title: str
    parties: List[_PartyDTO] = Field(default_factory=list)
    clauses: List[_ClauseDTO] = Field(default_factory=list)
    extraction_warnings: List[str] = Field(default_factory=list)


def _resolve_value(dto: _ObligationDTO):
    if dto.numeric_value is not None:
        # Preserve clean integer when whole number
        return int(dto.numeric_value) if dto.numeric_value.is_integer() else dto.numeric_value
    if dto.boolean_value is not None:
        return dto.boolean_value
    if dto.text_value is not None and dto.text_value.strip():
        return dto.text_value.strip()
    return None


async def extract_contract_facts(
    *,
    parsed: DocumentParseResult,
    llm_service: GeminiService,
    trace: TraceService,
) -> Tuple[ContractExtraction, LLMCallMetadata]:
    """Run factual extraction and verify every source quote in Python."""
    section_manifest = "\n\n".join(
        f"[{sec.clause_id}] Section: {sec.section_number or 'N/A'} | Heading: {sec.heading}\n"
        f"{sec.original_text}"
        for sec in parsed.parsed_sections
    )
    user_prompt = (
        f"Extract factual contract structure and obligations from the following untrusted document.\n"
        f"Document Title Hint: {parsed.title}\n"
        f"Prompt Version: {CLAUSE_EXTRACTION_PROMPT_VERSION}\n\n"
        f"=== BEGIN CONTRACT TEXT (UNTRUSTED DATA) ===\n"
        f"{section_manifest}\n"
        f"=== END CONTRACT TEXT ==="
    )

    event = trace.start_event(
        "clause_extraction",
        tool_name="gemini_extract_contract_structure",
        execution_source=ExecutionSource.ORCHESTRATOR,
        safe_input_summary={
            "document_id": parsed.document_id,
            "section_count": len(parsed.parsed_sections),
            "character_count": parsed.character_count,
            "prompt_version": CLAUSE_EXTRACTION_PROMPT_VERSION,
        },
    )

    try:
        dto, usage = await llm_service.extract_contract_structure(
            system_instruction=CLAUSE_EXTRACTION_SYSTEM_PROMPT,
            user_prompt=user_prompt,
            response_model=_ExtractionDTO,
        )
        trace.add_usage(
            model_name=usage.model_name,
            input_tokens=usage.input_tokens,
            output_tokens=usage.output_tokens,
            total_tokens=usage.total_tokens,
            api_requests=usage.api_request_count,
        )
    except LLMServiceError as err:
        trace.complete_event(
            event,
            status=ExecutionStatus.FAILED,
            error_message=f"[{err.code.value}] {err.message}",
            retry_count=err.retry_count,
        )
        raise

    sections_by_id = {s.clause_id: s for s in parsed.parsed_sections}
    verified_quotes = 0
    unverified_quotes = 0
    extracted_clauses: List[ExtractedClause] = []

    for c_idx, cdto in enumerate(dto.clauses, start=1):
        base_sec = sections_by_id.get(cdto.clause_id)
        clause_start = base_sec.start_offset if base_sec else None
        clause_end = base_sec.end_offset if base_sec else None
        clause_text = base_sec.original_text if base_sec else ""

        obligations: List[ExtractedObligation] = []
        for o_idx, odto in enumerate(cdto.obligations, start=1):
            ob_id = odto.obligation_id or f"{cdto.clause_id}_O{o_idx:02d}"
            ev_check = verify_source_quote(
                parsed.extracted_text,
                odto.source_quote,
                preferred_start=clause_start,
                preferred_end=clause_end,
            )
            if ev_check["verified"]:
                verified_quotes += 1
            elif odto.source_quote:
                unverified_quotes += 1

            resolved_value = _resolve_value(odto)
            matched_quote = (
                ev_check["matched_text"] if ev_check["verified"] else odto.source_quote
            )
            resolved_unit = odto.unit
            if ev_check["verified"] and isinstance(resolved_value, (int, float)) and not isinstance(resolved_value, bool):
                resolved_unit = normalize_measurement_unit(
                    odto.unit, matched_quote, resolved_value
                )
            canonical_type = normalize_obligation_type(
                odto.obligation_type,
                comparison_context=odto.comparison_context,
                action=odto.action,
                source_quote=matched_quote,
                category=odto.category,
            )
            numeric_conflict = bool(odto.numeric_conflict)
            numeric_conflict_detail = odto.numeric_conflict_detail
            ambiguity_notes = list(odto.ambiguity_notes)

            # Independently verify extracted numeric value against its verbatim source quote.
            if ev_check["verified"] and isinstance(resolved_value, (int, float)) and not isinstance(resolved_value, bool):
                num_check = verify_numeric_value_in_quote(
                    resolved_value, resolved_unit, matched_quote
                )
                if num_check["conflict"]:
                    numeric_conflict = True
                    numeric_conflict_detail = (
                        numeric_conflict_detail or str(num_check["conflict_detail"])
                    )
                elif not num_check["verified"]:
                    # Do not invent or silently overwrite — record verification warning in ambiguity_notes.
                    reason_str = str(num_check["reason"])
                    if reason_str not in ambiguity_notes:
                        ambiguity_notes.append(f"Numeric verification warning: {reason_str}")

            obligations.append(
                ExtractedObligation(
                    obligation_id=ob_id,
                    clause_id=cdto.clause_id or f"C{c_idx:03d}",
                    category=odto.category,
                    obligation_type=canonical_type.value,
                    raw_obligation_type=odto.obligation_type,
                    subject_party=odto.subject_party,
                    beneficiary_party=odto.beneficiary_party,
                    action=odto.action,
                    value=resolved_value,
                    unit=resolved_unit,
                    comparison_context=odto.comparison_context,
                    condition=odto.condition,
                    exceptions=list(odto.exceptions),
                    source_quote=matched_quote,
                    source_start=ev_check["source_start"],
                    source_end=ev_check["source_end"],
                    evidence_verified=bool(ev_check["verified"]),
                    ambiguity_notes=ambiguity_notes,
                    numeric_conflict=numeric_conflict,
                    numeric_conflict_detail=numeric_conflict_detail,
                )
            )

        extracted_clauses.append(
            ExtractedClause(
                clause_id=cdto.clause_id or f"C{c_idx:03d}",
                section_number=(
                    base_sec.section_number if base_sec else cdto.section_number
                ),
                heading=cdto.heading or (base_sec.heading if base_sec else f"Clause {c_idx}"),
                category=cdto.category,
                summary=cdto.summary,
                original_text=clause_text,
                start_offset=clause_start,
                end_offset=clause_end,
                cross_references=list(cdto.cross_references),
                ambiguity_notes=list(cdto.ambiguity_notes),
                obligations=obligations,
            )
        )

    extraction = ContractExtraction(
        document_id=parsed.document_id,
        title=dto.title or parsed.title,
        parties=[ExtractedParty(**p.model_dump()) for p in dto.parties],
        clauses=extracted_clauses,
        extraction_warnings=list(parsed.extraction_warnings) + list(dto.extraction_warnings),
    )

    total_obligations = sum(len(c.obligations) for c in extracted_clauses)
    trace.complete_event(
        event,
        status=ExecutionStatus.SUCCESS,
        safe_output_summary={
            "party_count": len(extraction.parties),
            "clause_count": len(extracted_clauses),
            "obligation_count": total_obligations,
            "verified_quotes": verified_quotes,
            "unverified_quotes": unverified_quotes,
        },
        retry_count=usage.retry_count,
    )
    return extraction, usage
