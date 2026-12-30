"""Company playbook retrieval and validation endpoints."""

from typing import Any

from fastapi import APIRouter, Body, HTTPException

from app.config import get_settings
from app.models.playbook import Playbook, PlaybookValidationResponse
from app.services.playbook_service import (
    load_default_playbook,
    validate_playbook_payload,
)

router = APIRouter(prefix="/playbook", tags=["playbook"])


@router.get("/default", response_model=Playbook)
def get_default_playbook() -> Playbook:
    """Return the structured default procurement playbook."""
    settings = get_settings()
    path = settings.default_playbook_path
    if not path.is_file():
        raise HTTPException(status_code=404, detail="Default playbook file not found.")
    return load_default_playbook(path)


@router.post("/validate", response_model=PlaybookValidationResponse)
def validate_playbook(payload: Any = Body(...)) -> PlaybookValidationResponse:
    """Validate a proposed playbook and return structured validation errors."""
    return validate_playbook_payload(payload)
