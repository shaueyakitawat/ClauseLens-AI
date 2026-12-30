"""Contract review, human decision, preview, and deterministic simulation endpoints."""

from fastapi import APIRouter, BackgroundTasks, HTTPException, Request, status

from app.config import get_settings
from app.models.execution import ExecutionEvent
from app.models.finding import Finding
from app.models.review import (
    HumanDecisionUpdateRequest,
    ReviewAcceptedResponse,
    ReviewPreviewResponse,
    ReviewRequest,
    ReviewResult,
    ReviewSummary,
    SimulationRequest,
    SimulationResponse,
)
from app.services.contract_chat_service import (
    ContractChatRequest,
    ContractChatResponse,
    ask_contract_question,
)
from app.services.llm_service import GeminiService, LLMServiceError
from app.services.redline_service import (
    RedlineConflictError,
    apply_human_decision,
    build_review_preview,
)
from app.services.review_service import (
    execute_review_pipeline,
    prepare_review_session,
    refresh_review_metrics,
)
from app.services.simulator_service import SimulationError, simulate_playbook_changes
from app.tools.document_parser import DocumentParseError

router = APIRouter(prefix="/reviews", tags=["reviews"])


async def _run_background_review(
    app,
    review_id: str,
    document,
    playbook,
    review_request: ReviewRequest,
) -> None:
    settings = get_settings()
    llm_service = GeminiService(settings)
    result = await execute_review_pipeline(
        review_id=review_id,
        document=document,
        playbook=playbook,
        request=review_request,
        session_store=app.state.session_store,
        llm_service=llm_service,
        settings=settings,
    )
    if result.usage_metadata and result.usage_metadata.api_request_count > 0:
        if result.status.value in ("COMPLETED", "PARTIAL"):
            app.state.ai_provider_verified = True


def _get_review_or_404(request: Request, review_id: str) -> ReviewResult:
    review = request.app.state.session_store.get_review(review_id)
    if review is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "REVIEW_NOT_FOUND", "message": f"Review '{review_id}' not found."},
        )
    return review


@router.post(
    "",
    response_model=ReviewAcceptedResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
async def create_review(
    request: Request,
    payload: ReviewRequest,
    background_tasks: BackgroundTasks,
) -> ReviewAcceptedResponse:
    """Queue an asynchronous Gemini-powered contract review and return HTTP 202."""
    settings = get_settings()
    try:
        review, document, playbook = prepare_review_session(
            request=payload,
            session_store=request.app.state.session_store,
            settings=settings,
        )
    except DocumentParseError as err:
        raise HTTPException(
            status_code=err.status_code,
            detail={"code": err.code, "message": err.message},
        ) from None

    background_tasks.add_task(
        _run_background_review,
        request.app,
        review.review_id,
        document,
        playbook,
        payload,
    )
    return ReviewAcceptedResponse(
        review_id=review.review_id,
        status=review.status,
    )


@router.get("/{review_id}", response_model=ReviewResult)
def get_review(request: Request, review_id: str) -> ReviewResult:
    """Return the current structured review state and findings."""
    return _get_review_or_404(request, review_id)


@router.get("/{review_id}/trace", response_model=list[ExecutionEvent])
def get_review_trace(request: Request, review_id: str) -> list[ExecutionEvent]:
    """Return observable execution trace events in chronological order."""
    review = _get_review_or_404(request, review_id)
    return sorted(review.execution_trace, key=lambda evt: evt.sequence_number)


@router.get("/{review_id}/summary", response_model=ReviewSummary)
def get_review_summary(request: Request, review_id: str) -> ReviewSummary:
    """Return computed review counts strictly derived from actual findings."""
    review = _get_review_or_404(request, review_id)
    return review.summary


@router.get("/{review_id}/preview", response_model=ReviewPreviewResponse)
def get_review_preview(request: Request, review_id: str) -> ReviewPreviewResponse:
    """Return immutable original text alongside reconstructed accepted-edit preview."""
    review = _get_review_or_404(request, review_id)
    preview = build_review_preview(review)
    request.app.state.session_store.save_review(review)
    return preview


@router.patch(
    "/{review_id}/findings/{finding_id}",
    response_model=Finding,
)
def update_finding_decision(
    request: Request,
    review_id: str,
    finding_id: str,
    payload: HumanDecisionUpdateRequest,
) -> Finding:
    """Record human decision (ACCEPT, REJECT, EDIT, ESCALATE, RESET) with strict checks."""
    review = _get_review_or_404(request, review_id)
    try:
        updated = apply_human_decision(review, finding_id, payload)
    except LookupError as err:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "FINDING_NOT_FOUND", "message": str(err)},
        ) from None
    except ValueError as err:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"code": "INVALID_ACTION", "message": str(err)},
        ) from None
    except RedlineConflictError as err:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": err.code, "message": err.message, "details": err.details},
        ) from None

    refresh_review_metrics(review)
    request.app.state.session_store.save_review(review)
    return updated


@router.post("/{review_id}/simulate", response_model=SimulationResponse)
def simulate_review_policy(
    request: Request,
    review_id: str,
    payload: SimulationRequest,
) -> SimulationResponse:
    """Deterministic what-if threshold simulation (zero Gemini calls; non-mutating)."""
    review = _get_review_or_404(request, review_id)
    try:
        return simulate_playbook_changes(review, payload)
    except SimulationError as err:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"code": err.code, "message": err.message},
        ) from None


@router.post("/{review_id}/chat", response_model=ContractChatResponse)
async def chat_with_review(
    request: Request,
    review_id: str,
    payload: ContractChatRequest,
) -> ContractChatResponse:
    """Evidence-grounded Q&A over a completed or partial review (non-mutating)."""
    review = _get_review_or_404(request, review_id)
    settings = get_settings()
    llm_service = GeminiService(settings)
    if not llm_service.is_configured():
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={
                "code": "PROVIDER_NOT_CONFIGURED",
                "message": "AI provider is not configured for Ask ClauseLens.",
            },
        )
    try:
        return await ask_contract_question(
            review=review,
            payload=payload,
            llm_service=llm_service,
        )
    except LLMServiceError as err:
        code_status = (
            status.HTTP_504_GATEWAY_TIMEOUT
            if err.code.value == "TIMEOUT"
            else status.HTTP_503_SERVICE_UNAVAILABLE
        )
        raise HTTPException(
            status_code=code_status,
            detail={"code": err.code.value, "message": err.message},
        ) from None
