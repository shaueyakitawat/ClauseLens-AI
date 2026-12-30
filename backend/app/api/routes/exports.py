"""Review export endpoints (DOCX, JSON, Markdown)."""

from fastapi import APIRouter, HTTPException, Request, Response, status

from app.models.review import ExportRequest
from app.services.export_service import export_review as build_export_bytes

router = APIRouter(prefix="/reviews", tags=["exports"])


@router.post("/{review_id}/export")
def export_review(
    request: Request,
    review_id: str,
    payload: ExportRequest,
) -> Response:
    """Export a review draft report (DOCX, JSON, or Markdown) with proper MIME type."""
    review = request.app.state.session_store.get_review(review_id)
    if review is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "REVIEW_NOT_FOUND", "message": f"Review '{review_id}' not found."},
        )

    content, media_type, filename = build_export_bytes(review, payload)
    return Response(
        content=content,
        media_type=media_type,
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
        },
    )
