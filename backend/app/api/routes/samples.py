"""Sample contract endpoints."""

from datetime import datetime, timezone
import hashlib
import re

from fastapi import APIRouter, HTTPException

from app.config import get_settings
from app.models.contract import SourceType

router = APIRouter(prefix="/samples", tags=["samples"])

SECTION_PATTERN = re.compile(r"^\d+\.\s+[A-Z][^.\n]+\.", re.MULTILINE)


@router.get("/contract")
def get_sample_contract() -> dict:
    """Return the sample Vendor Services Agreement and document metadata."""
    settings = get_settings()
    path = settings.sample_contract_path
    if not path.is_file():
        raise HTTPException(status_code=404, detail="Sample contract file not found.")

    text = path.read_text(encoding="utf-8")
    content_hash = hashlib.sha256(text.encode("utf-8")).hexdigest()
    sections = SECTION_PATTERN.findall(text)
    stat = path.stat()
    modified_at = datetime.fromtimestamp(stat.st_mtime, tz=timezone.utc).isoformat()

    return {
        "title": "Vendor Services Agreement",
        "contract_text": text,
        "metadata": {
            "id": "sample-vendor-services-agreement",
            "source_type": SourceType.SAMPLE.value,
            "filename": path.name,
            "content_hash": content_hash,
            "char_count": len(text),
            "line_count": len(text.splitlines()),
            "section_count": len(sections),
            "updated_at": modified_at,
        },
    }
