"""FastAPI REST API routes for BhashaBridge AI."""

from __future__ import annotations

import re
from typing import Optional

from fastapi import APIRouter, File, Form, HTTPException, Query, UploadFile, status

from app.config import get_settings
from app.database import get_db
from app.schemas import (
    AnalyticsResponse,
    CancelRequest,
    ClarifyRequest,
    ConfirmRequest,
    DashboardStatsResponse,
    HealthResponse,
    InputType,
    IntentType,
    ProcessPipelineResponse,
    RequestListResponse,
    StructuredActionResponse,
    TextProcessRequest,
    TranscribeOnlyResponse,
)
from app.services.analytics_service import (
    get_analytics,
    get_dashboard_stats,
    list_appointments,
    list_complaints,
    list_demo_orders,
)
from app.services.audio_processor import (
    AudioValidationError,
    is_ffmpeg_available,
    is_soundfile_available,
)
from app.services.context_manager import clear_session_context
from app.services.nlp.intent_detector import CLASSIFIER_TYPE
from app.services.request_service import (
    RequestNotFoundError,
    RequestStateError,
    cancel_request,
    clarify_request,
    confirm_and_execute_request,
    get_request_by_id,
    list_requests,
    process_audio_pipeline,
    process_text_pipeline,
    transcribe_audio_only,
)
from app.services.stt.base import STTProcessingError, STTUnavailableError
from app.services.stt.factory import get_speech_recognizer

router = APIRouter(prefix="/api", tags=["BhashaBridge AI"])

SESSION_ID_RE = re.compile(r"^[a-zA-Z0-9_\-:.]{1,128}$")


def _validate_session_id(session_id: str) -> str:
    cleaned = (session_id or "default-session").strip()
    if not SESSION_ID_RE.match(cleaned):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={
                "error_code": "INVALID_SESSION_ID",
                "message": "Session ID contains invalid characters or exceeds 128 characters.",
            },
        )
    return cleaned


@router.get("/health", response_model=HealthResponse)
def health_check() -> HealthResponse:
    settings = get_settings()
    db_ok = False
    try:
        with get_db(settings.database_path) as conn:
            conn.execute("SELECT 1").fetchone()
            db_ok = True
    except Exception:
        db_ok = False

    recognizer = get_speech_recognizer(settings)
    stt_status = recognizer.get_status()

    return HealthResponse(
        status="ok" if db_ok else "degraded",
        app_name=settings.app_name,
        version=settings.app_version,
        database_connected=db_ok,
        supported_language_pair="Telugu-English (code-mixed, Roman script + key Telugu script terms)",
        supported_intents=[i.value for i in IntentType],
        intent_classifier_type=CLASSIFIER_TYPE,
        stt_provider=stt_status.provider,
        stt_model_name=stt_status.model_name,
        stt_available=stt_status.available,
        stt_status_detail=stt_status.detail,
        ffmpeg_available=is_ffmpeg_available(),
        soundfile_available=is_soundfile_available(),
        thresholds={
            "confidence_auto_confirm_threshold": settings.confidence_auto_confirm_threshold,
            "confidence_clarification_threshold": settings.confidence_clarification_threshold,
            "min_stt_avg_logprob": settings.min_stt_avg_logprob,
            "max_no_speech_prob": settings.max_no_speech_prob,
            "silence_rms_threshold": settings.silence_rms_threshold,
            "min_snr_db_warn": settings.min_snr_db_warn,
        },
        audio_limits={
            "max_audio_upload_mb": settings.max_audio_upload_mb,
            "min_audio_duration_sec": settings.min_audio_duration_sec,
            "max_audio_duration_sec": settings.max_audio_duration_sec,
        },
        privacy_note=(
            "Microphone recordings and uploaded audio files are processed transiently and "
            "are NOT permanently stored by default."
        ),
    )


@router.post("/requests/process-text", response_model=ProcessPipelineResponse)
def process_text(payload: TextProcessRequest) -> ProcessPipelineResponse:
    settings = get_settings()
    stt_meta = None
    if payload.stt_metadata:
        try:
            from app.schemas import STTMetadata
            stt_meta = STTMetadata(**payload.stt_metadata)
        except Exception:
            stt_meta = None

    return process_text_pipeline(
        text=payload.text,
        session_id=payload.session_id,
        input_type=InputType.AUDIO if stt_meta else InputType.TEXT,
        original_input=payload.text,
        recognized_transcription=payload.text if stt_meta else None,
        stt_metadata=stt_meta,
        use_context=payload.use_context,
        settings=settings,
    )


@router.post("/audio/transcribe", response_model=TranscribeOnlyResponse)
async def transcribe_audio(
    file: UploadFile = File(...),
    apply_denoise: Optional[bool] = Form(default=None),
    language_hint: Optional[str] = Form(default=None),
) -> TranscribeOnlyResponse:
    settings = get_settings()
    raw = await file.read(settings.max_audio_upload_bytes + 1)
    if len(raw) > settings.max_audio_upload_bytes:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail={
                "error_code": "FILE_TOO_LARGE",
                "message": f"Audio file exceeds {settings.max_audio_upload_mb:.0f} MB limit.",
            },
        )
    try:
        return transcribe_audio_only(
            audio_bytes=raw,
            filename=file.filename,
            content_type=file.content_type,
            apply_denoise=apply_denoise,
            language_hint=language_hint,
            settings=settings,
        )
    except AudioValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"error_code": exc.error_code, "message": exc.message, "details": exc.details},
        ) from exc
    except STTUnavailableError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={"error_code": exc.error_code, "message": exc.message, "details": exc.details},
        ) from exc
    except STTProcessingError as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail={"error_code": exc.error_code, "message": exc.message, "details": exc.details},
        ) from exc


@router.post("/requests/process-audio", response_model=ProcessPipelineResponse)
async def process_audio(
    file: UploadFile = File(...),
    session_id: str = Form(default="default-session"),
    use_context: bool = Form(default=True),
    apply_denoise: Optional[bool] = Form(default=None),
    language_hint: Optional[str] = Form(default=None),
) -> ProcessPipelineResponse:
    sid = _validate_session_id(session_id)
    settings = get_settings()
    raw = await file.read(settings.max_audio_upload_bytes + 1)
    if len(raw) > settings.max_audio_upload_bytes:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail={
                "error_code": "FILE_TOO_LARGE",
                "message": f"Audio file exceeds {settings.max_audio_upload_mb:.0f} MB limit.",
            },
        )
    try:
        return process_audio_pipeline(
            audio_bytes=raw,
            filename=file.filename,
            content_type=file.content_type,
            session_id=sid,
            use_context=use_context,
            apply_denoise=apply_denoise,
            language_hint=language_hint,
            settings=settings,
        )
    except AudioValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"error_code": exc.error_code, "message": exc.message, "details": exc.details},
        ) from exc
    except STTUnavailableError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={"error_code": exc.error_code, "message": exc.message, "details": exc.details},
        ) from exc
    except STTProcessingError as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail={"error_code": exc.error_code, "message": exc.message, "details": exc.details},
        ) from exc


@router.get("/requests", response_model=RequestListResponse)
def get_requests(
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    status_filter: Optional[str] = Query(default=None, alias="status"),
    intent: Optional[str] = Query(default=None),
    session_id: Optional[str] = Query(default=None),
) -> RequestListResponse:
    total, items = list_requests(
        limit=limit,
        offset=offset,
        status=status_filter,
        intent=intent,
        session_id=session_id,
    )
    return RequestListResponse(total=total, limit=limit, offset=offset, items=items)


@router.get("/requests/{request_id}", response_model=StructuredActionResponse)
def get_request(request_id: str) -> StructuredActionResponse:
    try:
        return get_request_by_id(request_id)
    except RequestNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"error_code": "REQUEST_NOT_FOUND", "message": str(exc)},
        ) from exc


@router.post("/requests/{request_id}/confirm", response_model=StructuredActionResponse)
def confirm_request(request_id: str, payload: ConfirmRequest) -> StructuredActionResponse:
    try:
        return confirm_and_execute_request(request_id, payload)
    except RequestNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"error_code": "REQUEST_NOT_FOUND", "message": str(exc)},
        ) from exc
    except RequestStateError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"error_code": exc.error_code, "message": exc.message},
        ) from exc


@router.post("/requests/{request_id}/clarify", response_model=StructuredActionResponse)
def clarify_request_route(request_id: str, payload: ClarifyRequest) -> StructuredActionResponse:
    try:
        return clarify_request(request_id, payload)
    except RequestNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"error_code": "REQUEST_NOT_FOUND", "message": str(exc)},
        ) from exc
    except RequestStateError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"error_code": exc.error_code, "message": exc.message},
        ) from exc


@router.post("/requests/{request_id}/cancel", response_model=StructuredActionResponse)
def cancel_request_route(
    request_id: str,
    payload: Optional[CancelRequest] = None,
) -> StructuredActionResponse:
    try:
        return cancel_request(request_id, payload.reason if payload else None)
    except RequestNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"error_code": "REQUEST_NOT_FOUND", "message": str(exc)},
        ) from exc
    except RequestStateError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"error_code": exc.error_code, "message": exc.message},
        ) from exc


@router.get("/dashboard/stats", response_model=DashboardStatsResponse)
def dashboard_stats() -> DashboardStatsResponse:
    return get_dashboard_stats()


@router.get("/analytics", response_model=AnalyticsResponse)
def analytics() -> AnalyticsResponse:
    return get_analytics()


@router.get("/demo-orders")
def demo_orders() -> dict:
    return {
        "is_demo_data": True,
        "disclaimer": (
            "These sample order records are stored locally in SQLite for demonstration only. "
            "No external order or delivery service is connected."
        ),
        "orders": [o.model_dump() for o in list_demo_orders()],
    }


@router.get("/records/appointments")
def appointments() -> dict:
    return {"items": list_appointments()}


@router.get("/records/complaints")
def complaints() -> dict:
    return {"items": list_complaints()}


@router.post("/stt/load")
def load_stt_model() -> dict:
    """Explicitly load the configured speech-recognition model into memory."""
    settings = get_settings()
    recognizer = get_speech_recognizer(settings)
    if hasattr(recognizer, "load"):
        try:
            st = recognizer.load()
        except STTUnavailableError as exc:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail={"error_code": exc.error_code, "message": exc.message, "details": exc.details},
            ) from exc
        return {
            "provider": st.provider,
            "model_name": st.model_name,
            "available": st.available,
            "detail": st.detail,
        }
    st = recognizer.get_status()
    return {
        "provider": st.provider,
        "model_name": st.model_name,
        "available": st.available,
        "detail": st.detail,
    }


from app.services.integrations.registry import (
    get_integration_adapter,
    get_integration_status_report,
)
from app.services.workflow_runner import run_workflow_turn


@router.get("/integrations/status")
def integrations_status() -> dict:
    """Report honest connection status for every external service integration."""
    return {
        "integrations": get_integration_status_report(),
        "note": (
            "SQLite is used strictly for conversation history, drafts, and local audit records — "
            "NOT as a real external booking or reservation service."
        ),
    }


@router.post("/integrations/{service_key}/availability")
def check_integration_availability(service_key: str, payload: dict) -> dict:
    """Check real availability from a connected external provider (never fabricated)."""
    try:
        adapter = get_integration_adapter(service_key)
    except KeyError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"error_code": "UNKNOWN_INTEGRATION", "message": str(exc)},
        ) from exc
    avail = adapter.check_availability(payload or {})
    return {
        "service_key": service_key,
        "status": avail.status.value,
        "available": avail.available,
        "options": avail.options,
        "message": avail.message,
        "raw_error": avail.raw_error,
    }


from pydantic import BaseModel, Field
from app.services.commerce_workflows import mutate_workflow_cart


class WorkflowTurnRequest(BaseModel):
    text: str = Field(..., min_length=1, max_length=2000)
    session_id: str = Field(default="default-session", min_length=1, max_length=128)
    location: Optional[dict] = None


class WorkflowCartRequest(BaseModel):
    session_id: str = Field(default="default-session", min_length=1, max_length=128)
    action: str = Field(..., pattern=r"^(add|update_qty|remove|clear)$")
    item: Optional[dict] = None
    item_index: Optional[int] = None
    quantity: Optional[int] = None


@router.post("/integrations/{service_key}/search")
def search_integration(service_key: str, payload: dict) -> dict:
    """Search real options from a connected external provider (never fabricated)."""
    try:
        adapter = get_integration_adapter(service_key)
    except KeyError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"error_code": "UNKNOWN_INTEGRATION", "message": str(exc)},
        ) from exc
    return adapter.search(payload or {}).to_dict()


@router.post("/integrations/{service_key}/quote")
def quote_integration(service_key: str, payload: dict) -> dict:
    """Retrieve a real itemized quote from a connected external provider (never fabricated)."""
    try:
        adapter = get_integration_adapter(service_key)
    except KeyError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"error_code": "UNKNOWN_INTEGRATION", "message": str(exc)},
        ) from exc
    return adapter.quote(payload or {}).to_dict()


@router.post("/workflow/turn")
def workflow_turn(payload: WorkflowTurnRequest) -> dict:
    """Advance a dynamic, task-specific multi-turn workflow (food/grocery/shopping/appointment/travel)."""
    sid = _validate_session_id(payload.session_id)
    return run_workflow_turn(
        text=payload.text,
        session_id=sid,
        location=payload.location,
        settings=get_settings(),
    )


@router.post("/workflow/cart")
def workflow_cart(payload: WorkflowCartRequest) -> dict:
    """Update the active ordering shopping cart (add/update_qty/remove/clear)."""
    sid = _validate_session_id(payload.session_id)
    return mutate_workflow_cart(
        session_id=sid,
        action=payload.action,
        item=payload.item,
        item_index=payload.item_index,
        quantity=payload.quantity,
        settings=get_settings(),
    )


from fastapi.responses import Response
from app.services.universal_actions import (
    build_ics_content,
    delete_note,
    delete_reminder,
    list_notes,
    list_reminders,
)


@router.get("/utilities/reminders")
def get_reminders() -> dict:
    settings = get_settings()
    with get_db(settings.database_path) as conn:
        return {"items": list_reminders(conn)}


@router.delete("/utilities/reminders/{reminder_id}")
def remove_reminder(reminder_id: str) -> dict:
    settings = get_settings()
    with get_db(settings.database_path) as conn:
        ok = delete_reminder(conn, reminder_id)
    if not ok:
        raise HTTPException(status_code=404, detail={"error_code": "NOT_FOUND", "message": "Reminder not found."})
    return {"deleted": True, "id": reminder_id}


@router.get("/utilities/notes")
def get_notes() -> dict:
    settings = get_settings()
    with get_db(settings.database_path) as conn:
        return {"items": list_notes(conn)}


@router.delete("/utilities/notes/{note_id}")
def remove_note(note_id: str) -> dict:
    settings = get_settings()
    with get_db(settings.database_path) as conn:
        ok = delete_note(conn, note_id)
    if not ok:
        raise HTTPException(status_code=404, detail={"error_code": "NOT_FOUND", "message": "Note not found."})
    return {"deleted": True, "id": note_id}


@router.get("/utilities/calendar-ics")
def download_calendar_ics(
    title: str = Query(..., min_length=1, max_length=200),
    date: str = Query(..., min_length=8, max_length=20),
    time: str = Query(default="09:00 AM", max_length=20),
    description: str = Query(default="", max_length=500),
) -> Response:
    ics = build_ics_content(title=title, event_date=date, event_time=time, description=description)
    safe_name = re.sub(r"[^A-Za-z0-9_\-]", "_", title)[:40] or "event"
    return Response(
        content=ics,
        media_type="text/calendar; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{safe_name}.ics"'},
    )


@router.delete("/context/{session_id}")
def reset_session_context(session_id: str) -> dict:
    sid = _validate_session_id(session_id)
    settings = get_settings()
    with get_db(settings.database_path) as conn:
        clear_session_context(conn, sid)
    return {"session_id": sid, "cleared": True}
