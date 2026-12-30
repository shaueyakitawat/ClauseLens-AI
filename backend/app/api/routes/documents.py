"""Document upload and text parsing endpoints."""

from typing import Optional

from fastapi import APIRouter, File, HTTPException, Request, UploadFile
from pydantic import BaseModel, Field

from app.config import get_settings
from app.models.contract import ContractDocument, DocumentParseResult, SourceType
from app.tools.document_parser import (
    DocumentParseError,
    parse_text_document,
    parse_uploaded_file,
)

router = APIRouter(prefix="/documents", tags=["documents"])


class ParseTextRequest(BaseModel):
    contract_text: str = Field(..., min_length=1)
    title: Optional[str] = None
    filename: Optional[str] = None


@router.post("/upload", response_model=DocumentParseResult)
async def upload_document(
    request: Request,
    file: UploadFile = File(...),
) -> DocumentParseResult:
    """Validate, parse, and store an uploaded TXT, PDF, or DOCX contract."""
    settings = get_settings()
    try:
        data = await file.read()
        result = parse_uploaded_file(
            file.filename or "",
            data,
            max_upload_size_mb=settings.max_upload_size_mb,
        )
    except DocumentParseError as err:
        raise HTTPException(
            status_code=err.status_code,
            detail={"code": err.code, "message": err.message},
        ) from None

    doc = ContractDocument(
        id=result.document_id,
        title=result.title,
        original_text=result.extracted_text,
        source_type=result.source_type,
        filename=result.filename,
        content_hash=result.content_hash,
    )
    request.app.state.session_store.save_document(doc)
    return result


@router.post("/parse", response_model=DocumentParseResult)
def parse_document_text(
    request: Request,
    payload: ParseTextRequest,
) -> DocumentParseResult:
    """Parse and store raw contract text preserving original source offsets."""
    try:
        result = parse_text_document(
            payload.contract_text,
            title=payload.title,
            filename=payload.filename,
            source_type=SourceType.TEXT,
        )
    except DocumentParseError as err:
        raise HTTPException(
            status_code=err.status_code,
            detail={"code": err.code, "message": err.message},
        ) from None

    doc = ContractDocument(
        id=result.document_id,
        title=result.title,
        original_text=result.extracted_text,
        source_type=result.source_type,
        filename=result.filename,
        content_hash=result.content_hash,
    )
    request.app.state.session_store.save_document(doc)
    return result
