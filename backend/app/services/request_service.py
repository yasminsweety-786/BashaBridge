"""End-to-end request orchestration service for BhashaBridge AI.

Both text and audio submissions flow through the exact same normalization,
multi-intent splitting, context handling, intent detection, entity extraction,
confidence scoring, persistence, clarification, and confirmation pipeline.
"""

from __future__ import annotations

import json
import sqlite3
import time
import uuid
from typing import Any, Dict, List, Optional

from app.config import Settings, get_settings
from app.database import get_db, utc_now_iso
from app.schemas import (
    AudioQualityReport,
    ClarifyRequest,
    ConfidenceBreakdown,
    ConfirmRequest,
    ExtractedEntityRecord,
    InputType,
    IntentType,
    ProcessPipelineResponse,
    RequestStatus,
    STTMetadata,
    StructuredActionResponse,
    TranscribeOnlyResponse,
)
from app.services.action_executor import ActionExecutionError, execute_intent_action
from app.services.audio_processor import (
    AudioValidationError,
    validate_and_process_audio,
)
from app.services.context_manager import (
    evaluate_context_followup,
    remove_request_from_context,
    save_session_context,
)
from app.services.nlp.confidence import compute_confidence
from app.services.nlp.entity_extractor import (
    EntityExtractionItem,
    build_clarification_prompt,
    build_confirmation_prompt,
    extract_entities,
    validate_entity_overrides,
)
from app.services.nlp.intent_detector import detect_intent
from app.services.nlp.multi_intent import split_multi_intent
from app.services.nlp.normalizer import is_tenglish_style, normalize_text
from app.services.stt.factory import get_speech_recognizer


class RequestNotFoundError(Exception):
    pass


class RequestStateError(Exception):
    def __init__(self, error_code: str, message: str):
        super().__init__(message)
        self.error_code = error_code
        self.message = message


def _serialize_entities(
    conn: sqlite3.Connection,
    request_id: str,
    details: List[EntityExtractionItem],
) -> None:
    now = utc_now_iso()
    conn.execute("DELETE FROM extracted_entities WHERE request_id = ?", (request_id,))
    for item in details:
        conn.execute(
            """
            INSERT INTO extracted_entities (
                request_id, entity_type, entity_value, normalized_value,
                source, is_valid, validation_note, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                request_id,
                item.entity_type,
                str(item.entity_value),
                str(item.normalized_value) if item.normalized_value is not None else None,
                item.source,
                1 if item.is_valid else 0,
                item.validation_note,
                now,
                now,
            ),
        )


def _row_to_response(
    conn: sqlite3.Connection,
    row: sqlite3.Row,
    context_applied: bool = False,
    context_note: Optional[str] = None,
) -> StructuredActionResponse:
    ent_rows = conn.execute(
        "SELECT * FROM extracted_entities WHERE request_id = ? ORDER BY id ASC",
        (row["id"],),
    ).fetchall()
    entities: Dict[str, Any] = {}
    entity_details: List[ExtractedEntityRecord] = []
    for er in ent_rows:
        entities[er["entity_type"]] = er["normalized_value"] if (er["is_valid"] and er["normalized_value"] is not None) else er["entity_value"]
        entity_details.append(
            ExtractedEntityRecord(
                entity_type=er["entity_type"],
                entity_value=er["entity_value"],
                normalized_value=er["normalized_value"],
                source=er["source"],
                is_valid=bool(er["is_valid"]),
                validation_note=er["validation_note"],
            )
        )

    conf_bd = (
        ConfidenceBreakdown(**json.loads(row["confidence_breakdown_json"]))
        if row["confidence_breakdown_json"]
        else None
    )
    aq = (
        AudioQualityReport(**json.loads(row["audio_quality_json"]))
        if row["audio_quality_json"]
        else None
    )
    stt = (
        STTMetadata(**json.loads(row["stt_metadata_json"]))
        if row["stt_metadata_json"]
        else None
    )
    exec_res = json.loads(row["execution_result_json"]) if row["execution_result_json"] else None
    missing = json.loads(row["missing_entities_json"] or "[]")

    status_val = RequestStatus(row["status"])
    intent_val = IntentType(row["detected_intent"])
    use_tenglish = is_tenglish_style(row["original_input"] or "")
    confirmation_prompt = (
        build_confirmation_prompt(intent_val, entities, tenglish=use_tenglish)
        if status_val == RequestStatus.AWAITING_CONFIRMATION
        else None
    )
    if status_val == RequestStatus.EXECUTED and exec_res:
        assistant_msg = str(exec_res.get("message") or "Action completed successfully.")
    elif status_val == RequestStatus.CANCELLED:
        assistant_msg = row["error_message"] or "Okay, I've cancelled that request."
    elif status_val == RequestStatus.AWAITING_CONFIRMATION:
        assistant_msg = confirmation_prompt
    elif status_val in {RequestStatus.NEEDS_CLARIFICATION, RequestStatus.UNKNOWN}:
        assistant_msg = row["clarification_prompt"] or "Could you provide more details about your request?"
    elif status_val == RequestStatus.FAILED:
        assistant_msg = row["error_message"] or "The action failed. Please try again."
    else:
        assistant_msg = None

    return StructuredActionResponse(
        request_id=row["id"],
        session_id=row["session_id"],
        group_id=row["group_id"],
        segment_index=row["segment_index"],
        input_type=InputType(row["input_type"]),
        original_input=row["original_input"],
        recognized_transcription=row["recognized_transcription"],
        normalized_text=row["normalized_text"],
        intent=intent_val,
        entities=entities,
        entity_details=entity_details,
        missing_entities=missing,
        confidence=float(row["confidence"]),
        confidence_breakdown=conf_bd,
        status=status_val,
        requires_clarification=bool(row["requires_clarification"]),
        requires_confirmation=bool(row["requires_confirmation"]),
        clarification_prompt=row["clarification_prompt"],
        confirmation_prompt=confirmation_prompt,
        assistant_message=assistant_msg,
        audio_quality=aq,
        stt_metadata=stt,
        execution_result=exec_res,
        error_message=row["error_message"],
        processing_time_ms=row["processing_time_ms"],
        context_applied=context_applied,
        context_note=context_note,
        created_at=row["created_at"],
        updated_at=row["updated_at"],
        executed_at=row["executed_at"],
    )


def _decide_status(
    intent: IntentType,
    confidence: float,
    missing_entities: List[str],
    is_ambiguous: bool,
    validation_errors: List[str],
    settings: Settings,
    audio_quality: Optional[AudioQualityReport] = None,
    stt_metadata: Optional[STTMetadata] = None,
) -> tuple[RequestStatus, bool, bool]:
    """Return (status, requires_clarification, requires_confirmation)."""
    if intent == IntentType.UNKNOWN:
        return RequestStatus.UNKNOWN, True, False

    if missing_entities or validation_errors or is_ambiguous:
        return RequestStatus.NEEDS_CLARIFICATION, True, False

    if audio_quality is not None and not audio_quality.is_acceptable:
        return RequestStatus.NEEDS_CLARIFICATION, True, False

    if stt_metadata is not None:
        if stt_metadata.no_speech_prob is not None and stt_metadata.no_speech_prob > settings.max_no_speech_prob:
            return RequestStatus.NEEDS_CLARIFICATION, True, False
        if stt_metadata.avg_logprob is not None and stt_metadata.avg_logprob < settings.min_stt_avg_logprob:
            return RequestStatus.NEEDS_CLARIFICATION, True, False

    if confidence < settings.confidence_auto_confirm_threshold:
        return RequestStatus.NEEDS_CLARIFICATION, True, False

    return RequestStatus.AWAITING_CONFIRMATION, False, True


def _apply_context_update(
    conn: sqlite3.Connection,
    request_id: str,
    entity_updates: Dict[str, Any],
    settings: Settings,
    context_note: str,
) -> StructuredActionResponse:
    row = conn.execute("SELECT * FROM requests WHERE id = ?", (request_id,)).fetchone()
    if not row:
        raise RequestNotFoundError(f"Request '{request_id}' not found.")

    existing_rows = conn.execute(
        "SELECT entity_type, entity_value, normalized_value, is_valid FROM extracted_entities WHERE request_id = ?",
        (request_id,),
    ).fetchall()
    existing_entities = {
        r["entity_type"]: (r["normalized_value"] if (r["is_valid"] and r["normalized_value"] is not None) else r["entity_value"])
        for r in existing_rows
    }

    intent = IntentType(row["detected_intent"])
    merged, details, missing, errors = validate_entity_overrides(
        intent, existing_entities, entity_updates
    )
    # Mark newly added/changed entities as 'context' when appropriate
    for d in details:
        if d.entity_type in entity_updates:
            d.source = "context"

    old_conf = json.loads(row["confidence_breakdown_json"] or "{}")
    intent_score = float(old_conf.get("intent_score", 0.75))
    aq = AudioQualityReport(**json.loads(row["audio_quality_json"])) if row["audio_quality_json"] else None
    stt = STTMetadata(**json.loads(row["stt_metadata_json"])) if row["stt_metadata_json"] else None

    conf_bd = compute_confidence(
        intent=intent,
        intent_score=intent_score,
        missing_entities=missing,
        is_ambiguous=False,
        validation_errors=errors,
        settings=settings,
        stt_metadata=stt,
        audio_quality=aq,
    )
    status, req_clar, req_conf = _decide_status(
        intent=intent,
        confidence=conf_bd.final_score,
        missing_entities=missing,
        is_ambiguous=False,
        validation_errors=errors,
        settings=settings,
        audio_quality=aq,
        stt_metadata=stt,
    )
    low_conf_reason = None
    if req_clar and not missing and not errors:
        low_conf_reason = (
            f"I have all details for {intent.value}, but confidence ({conf_bd.final_score:.2f}) is below the "
            f"auto-confirmation threshold ({settings.confidence_auto_confirm_threshold:.2f}). "
            "Please review the details and confirm, edit, or rephrase."
        )
    clar_prompt = (
        build_clarification_prompt(
            intent,
            missing,
            errors,
            entities=merged,
            previous_prompt=row["clarification_prompt"],
            is_low_confidence=bool(low_conf_reason),
            confidence_reason=low_conf_reason,
            tenglish=is_tenglish_style(row["original_input"] or ""),
        )
        if req_clar
        else None
    )
    now = utc_now_iso()

    conn.execute(
        """
        UPDATE requests SET
            confidence = ?,
            confidence_breakdown_json = ?,
            status = ?,
            requires_clarification = ?,
            requires_confirmation = ?,
            missing_entities_json = ?,
            clarification_prompt = ?,
            updated_at = ?
        WHERE id = ?
        """,
        (
            conf_bd.final_score,
            conf_bd.model_dump_json(),
            status.value,
            1 if req_clar else 0,
            1 if req_conf else 0,
            json.dumps(missing),
            clar_prompt,
            now,
            request_id,
        ),
    )
    _serialize_entities(conn, request_id, details)

    save_session_context(
        conn,
        session_id=row["session_id"],
        active_request_id=request_id,
        pending_intent=intent,
        pending_slots=merged,
        candidate_request_ids=[request_id],
        summary=context_note,
        ttl_minutes=settings.session_context_ttl_minutes,
    )

    updated_row = conn.execute("SELECT * FROM requests WHERE id = ?", (request_id,)).fetchone()
    return _row_to_response(conn, updated_row, context_applied=True, context_note=context_note)


def process_text_pipeline(
    text: str,
    session_id: str,
    input_type: InputType = InputType.TEXT,
    original_input: Optional[str] = None,
    recognized_transcription: Optional[str] = None,
    audio_quality: Optional[AudioQualityReport] = None,
    stt_metadata: Optional[STTMetadata] = None,
    use_context: bool = True,
    settings: Optional[Settings] = None,
    started_at: Optional[float] = None,
) -> ProcessPipelineResponse:
    """Shared downstream NLP, context, confidence, and persistence pipeline."""
    cfg = settings or get_settings()
    t0 = started_at if started_at is not None else time.perf_counter()
    raw_input = original_input if original_input is not None else text
    norm_full = normalize_text(text)

    with get_db(cfg.database_path) as conn:
        # 1. Check session-scoped context follow-up / correction for single-clause replies
        if use_context:
            ctx_match = evaluate_context_followup(conn, session_id, text, norm_full.normalized_text)
            if ctx_match.needs_disambiguation:
                req_id = uuid.uuid4().hex
                now = utc_now_iso()
                elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
                conf_bd = ConfidenceBreakdown(
                    final_score=0.30,
                    intent_score=0.30,
                    entity_completeness=0.0,
                    method="context_disambiguation_required",
                    is_calibrated=False,
                    factors=["Multiple pending requests could match this follow-up/correction."],
                )
                conn.execute(
                    """
                    INSERT INTO requests (
                        id, session_id, input_type, original_input, recognized_transcription,
                        normalized_text, detected_intent, confidence, confidence_breakdown_json,
                        audio_quality_json, stt_metadata_json, status,
                        requires_clarification, requires_confirmation, missing_entities_json,
                        clarification_prompt, processing_time_ms, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, 'UNKNOWN', ?, ?, ?, ?, 'NEEDS_CLARIFICATION', 1, 0, '[]', ?, ?, ?, ?)
                    """,
                    (
                        req_id,
                        session_id,
                        input_type.value,
                        raw_input,
                        recognized_transcription,
                        norm_full.normalized_text,
                        conf_bd.final_score,
                        conf_bd.model_dump_json(),
                        audio_quality.model_dump_json() if audio_quality else None,
                        stt_metadata.model_dump_json() if stt_metadata else None,
                        ctx_match.disambiguation_prompt,
                        elapsed_ms,
                        now,
                        now,
                    ),
                )
                row = conn.execute("SELECT * FROM requests WHERE id = ?", (req_id,)).fetchone()
                return ProcessPipelineResponse(
                    session_id=session_id,
                    input_type=input_type,
                    original_input=raw_input,
                    recognized_transcription=recognized_transcription,
                    audio_quality=audio_quality,
                    stt_metadata=stt_metadata,
                    context_note=ctx_match.disambiguation_prompt,
                    assistant_message=ctx_match.disambiguation_prompt,
                    conversation_action="disambiguate",
                    requests=[_row_to_response(conn, row, context_applied=True, context_note=ctx_match.note)],
                )

            if ctx_match.matched_request_id and ctx_match.is_confirmation:
                # Commit current read context before invoking confirm_and_execute_request
                target_id = ctx_match.matched_request_id
                note = ctx_match.note
            elif ctx_match.matched_request_id and ctx_match.is_cancellation:
                target_id = ctx_match.matched_request_id
                note = ctx_match.note
            else:
                target_id = None
                note = None

            if ctx_match.matched_request_id and ctx_match.is_confirmation and target_id:
                pass
            elif ctx_match.matched_request_id and ctx_match.is_cancellation and target_id:
                pass
            elif ctx_match.matched_request_id and ctx_match.entity_updates:
                updated_resp = _apply_context_update(
                    conn,
                    ctx_match.matched_request_id,
                    ctx_match.entity_updates,
                    cfg,
                    ctx_match.note or "Applied follow-up context.",
                )
                return ProcessPipelineResponse(
                    session_id=session_id,
                    input_type=input_type,
                    original_input=raw_input,
                    recognized_transcription=recognized_transcription,
                    audio_quality=audio_quality,
                    stt_metadata=stt_metadata,
                    context_note=ctx_match.note,
                    assistant_message=updated_resp.assistant_message,
                    conversation_action="updated_slot",
                    requests=[updated_resp],
                )
        else:
            target_id = None
            note = None
            ctx_match = None

    # Execute conversational Yes/No OUTSIDE the first `with get_db` block to avoid SQLite write-lock contention!
    if use_context and ctx_match is not None and ctx_match.matched_request_id:
        if ctx_match.is_confirmation:
            executed = confirm_and_execute_request(
                ctx_match.matched_request_id,
                ConfirmRequest(explicit_confirmation=True, idempotency_key=f"chat-confirm-{ctx_match.matched_request_id}"),
                settings=cfg,
            )
            executed.context_applied = True
            executed.context_note = note
            return ProcessPipelineResponse(
                session_id=session_id,
                input_type=input_type,
                original_input=raw_input,
                recognized_transcription=recognized_transcription,
                audio_quality=audio_quality,
                stt_metadata=stt_metadata,
                context_note=note,
                assistant_message=executed.assistant_message,
                conversation_action="executed",
                requests=[executed],
            )
        if ctx_match.is_cancellation:
            cancelled = cancel_request(
                ctx_match.matched_request_id,
                reason="Cancelled via conversation.",
                settings=cfg,
            )
            cancelled.context_applied = True
            cancelled.context_note = note
            return ProcessPipelineResponse(
                session_id=session_id,
                input_type=input_type,
                original_input=raw_input,
                recognized_transcription=recognized_transcription,
                audio_quality=audio_quality,
                stt_metadata=stt_metadata,
                context_note=note,
                assistant_message="Okay, I've cancelled that request. Let me know if you need anything else.",
                conversation_action="cancelled",
                requests=[cancelled],
            )

    with get_db(cfg.database_path) as conn:

        # 2. Controlled multi-intent splitting
        split_res = split_multi_intent(text)
        group_id = uuid.uuid4().hex if split_res.is_multi_intent else None
        responses: List[StructuredActionResponse] = []
        pending_ids: List[str] = []

        for idx, clause in enumerate(split_res.clauses):
            norm = normalize_text(clause)
            pred = detect_intent(norm.normalized_text)
            ent_res = extract_entities(pred.intent, clause, norm.normalized_text)
            conf_bd = compute_confidence(
                intent=pred.intent,
                intent_score=pred.score,
                missing_entities=ent_res.missing_entities,
                is_ambiguous=pred.is_ambiguous,
                validation_errors=ent_res.validation_errors,
                settings=cfg,
                stt_metadata=stt_metadata,
                audio_quality=audio_quality,
            )
            status, req_clar, req_conf = _decide_status(
                intent=pred.intent,
                confidence=conf_bd.final_score,
                missing_entities=ent_res.missing_entities,
                is_ambiguous=pred.is_ambiguous,
                validation_errors=ent_res.validation_errors,
                settings=cfg,
                audio_quality=audio_quality,
                stt_metadata=stt_metadata,
            )

            clar_prompt: Optional[str] = None
            if req_clar:
                low_conf_reason = None
                if not ent_res.missing_entities and not ent_res.validation_errors and not pred.ambiguity_note:
                    if stt_metadata is not None and conf_bd.final_score < cfg.confidence_auto_confirm_threshold:
                        low_conf_reason = (
                            f"Speech recognition confidence ({conf_bd.final_score:.2f}) is below the "
                            f"confirmation threshold ({cfg.confidence_auto_confirm_threshold:.2f}). "
                            "Please review/edit the transcription above or record again."
                        )
                    elif audio_quality is not None and not audio_quality.is_acceptable:
                        low_conf_reason = " ".join(audio_quality.issues) or "Audio quality is too low to confirm automatically."
                    else:
                        low_conf_reason = (
                            f"I extracted the details for {pred.intent.value}, but confidence "
                            f"({conf_bd.final_score:.2f}) is below the threshold "
                            f"({cfg.confidence_auto_confirm_threshold:.2f}). Please review and confirm, edit, or rephrase."
                        )
                clar_prompt = build_clarification_prompt(
                    pred.intent,
                    ent_res.missing_entities,
                    ent_res.validation_errors,
                    ambiguity_note=pred.ambiguity_note,
                    entities=ent_res.entities,
                    is_low_confidence=bool(low_conf_reason),
                    confidence_reason=low_conf_reason,
                    tenglish=is_tenglish_style(clause),
                )

            req_id = uuid.uuid4().hex
            now = utc_now_iso()
            elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)

            conn.execute(
                """
                INSERT INTO requests (
                    id, session_id, group_id, segment_index, input_type,
                    original_input, recognized_transcription, normalized_text,
                    detected_intent, confidence, confidence_breakdown_json,
                    audio_quality_json, stt_metadata_json, status,
                    requires_clarification, requires_confirmation,
                    missing_entities_json, clarification_prompt,
                    processing_time_ms, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    req_id,
                    session_id,
                    group_id,
                    idx,
                    input_type.value,
                    raw_input if not split_res.is_multi_intent else clause,
                    recognized_transcription,
                    norm.normalized_text,
                    pred.intent.value,
                    conf_bd.final_score,
                    conf_bd.model_dump_json(),
                    audio_quality.model_dump_json() if audio_quality else None,
                    stt_metadata.model_dump_json() if stt_metadata else None,
                    status.value,
                    1 if req_clar else 0,
                    1 if req_conf else 0,
                    json.dumps(ent_res.missing_entities),
                    clar_prompt,
                    elapsed_ms,
                    now,
                    now,
                ),
            )
            _serialize_entities(conn, req_id, ent_res.details)

            if status in {RequestStatus.NEEDS_CLARIFICATION, RequestStatus.AWAITING_CONFIRMATION}:
                pending_ids.append(req_id)

            row = conn.execute("SELECT * FROM requests WHERE id = ?", (req_id,)).fetchone()
            responses.append(_row_to_response(conn, row))

        # 3. Update session context with newly created pending request(s) OR ambiguous booking/ticket clarification
        if use_context and pending_ids:
            first_pending = next((r for r in responses if r.request_id == pending_ids[0]), responses[0])
            save_session_context(
                conn,
                session_id=session_id,
                active_request_id=first_pending.request_id,
                pending_intent=first_pending.intent,
                pending_slots=first_pending.entities,
                candidate_request_ids=pending_ids,
                summary=f"Pending {len(pending_ids)} request(s): {', '.join(r.intent.value for r in responses if r.request_id in pending_ids)}",
                ttl_minutes=cfg.session_context_ttl_minutes,
            )
        elif use_context and len(responses) == 1 and responses[0].intent == IntentType.UNKNOWN:
            # Preserve ambiguous ticket/booking clarification state without overwriting an active pending appointment!
            last_norm = normalize_text(responses[0].original_input)
            last_pred = detect_intent(last_norm.normalized_text)
            if last_pred.unsupported_category in {"generic_ticket", "ambiguous_booking"}:
                save_session_context(
                    conn,
                    session_id=session_id,
                    active_request_id=responses[0].request_id,
                    pending_intent=IntentType.UNKNOWN,
                    pending_slots={"_clarify_category": last_pred.unsupported_category},
                    candidate_request_ids=[],
                    summary=f"Awaiting clarification for {last_pred.unsupported_category}",
                    ttl_minutes=cfg.session_context_ttl_minutes,
                )

        if len(responses) == 1:
            combined_msg = responses[0].assistant_message
        else:
            parts = []
            for i, r in enumerate(responses, start=1):
                parts.append(f"Request {i} ({r.intent.value}): {r.assistant_message or r.status.value}")
            combined_msg = f"I found {len(responses)} separate requests:\n" + "\n".join(parts)

        return ProcessPipelineResponse(
            group_id=group_id,
            session_id=session_id,
            input_type=input_type,
            original_input=raw_input,
            recognized_transcription=recognized_transcription,
            audio_quality=audio_quality,
            stt_metadata=stt_metadata,
            is_multi_intent=split_res.is_multi_intent,
            multi_intent_note=split_res.note,
            assistant_message=combined_msg,
            conversation_action="created",
            requests=responses,
        )


def transcribe_audio_only(
    audio_bytes: bytes,
    filename: Optional[str],
    content_type: Optional[str],
    apply_denoise: Optional[bool] = None,
    language_hint: Optional[str] = None,
    settings: Optional[Settings] = None,
) -> TranscribeOnlyResponse:
    """Validate audio, run basic quality/noise processing, and invoke modular STT."""
    cfg = settings or get_settings()
    processed = validate_and_process_audio(
        audio_bytes,
        filename=filename,
        content_type=content_type,
        settings=cfg,
        apply_denoise=apply_denoise,
    )
    if not processed.quality.is_acceptable:
        raise AudioValidationError(
            "POOR_AUDIO_QUALITY",
            " ".join(processed.quality.issues) or "Audio quality is insufficient for speech recognition.",
            {"audio_quality": processed.quality.model_dump()},
        )

    recognizer = get_speech_recognizer(cfg)
    result = recognizer.transcribe(
        processed.waveform,
        sample_rate=processed.sample_rate,
        language_hint=language_hint,
    )
    return TranscribeOnlyResponse(
        transcription=result.text,
        audio_quality=processed.quality,
        stt_metadata=result.metadata,
    )


def process_audio_pipeline(
    audio_bytes: bytes,
    filename: Optional[str],
    content_type: Optional[str],
    session_id: str,
    use_context: bool = True,
    apply_denoise: Optional[bool] = None,
    language_hint: Optional[str] = None,
    settings: Optional[Settings] = None,
) -> ProcessPipelineResponse:
    """Full voice pipeline: validate audio -> denoise -> STT -> shared NLP pipeline."""
    cfg = settings or get_settings()
    t0 = time.perf_counter()
    processed = validate_and_process_audio(
        audio_bytes,
        filename=filename,
        content_type=content_type,
        settings=cfg,
        apply_denoise=apply_denoise,
    )

    # Record failed/unsuitable audio attempts cleanly without fabricating transcripts
    if not processed.quality.is_acceptable:
        req_id = uuid.uuid4().hex
        now = utc_now_iso()
        elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        msg = " ".join(processed.quality.issues) or "Audio quality is unsuitable for speech recognition."
        with get_db(cfg.database_path) as conn:
            conn.execute(
                """
                INSERT INTO requests (
                    id, session_id, input_type, original_input, recognized_transcription,
                    normalized_text, detected_intent, confidence, audio_quality_json,
                    status, requires_clarification, requires_confirmation,
                    missing_entities_json, clarification_prompt, error_message,
                    processing_time_ms, created_at, updated_at
                ) VALUES (?, ?, 'audio', ?, NULL, NULL, 'UNKNOWN', 0.05, ?, 'NEEDS_CLARIFICATION', 1, 0, '[]', ?, ?, ?, ?, ?)
                """,
                (
                    req_id,
                    session_id,
                    filename or "audio_upload",
                    processed.quality.model_dump_json(),
                    msg + " Please record again or use text input.",
                    msg,
                    elapsed_ms,
                    now,
                    now,
                ),
            )
            row = conn.execute("SELECT * FROM requests WHERE id = ?", (req_id,)).fetchone()
            resp = _row_to_response(conn, row)
        return ProcessPipelineResponse(
            session_id=session_id,
            input_type=InputType.AUDIO,
            original_input=filename or "audio_upload",
            audio_quality=processed.quality,
            assistant_message=msg + " Please record again or use text input.",
            conversation_action="audio_rejected",
            requests=[resp],
        )

    recognizer = get_speech_recognizer(cfg)
    stt_result = recognizer.transcribe(
        processed.waveform,
        sample_rate=processed.sample_rate,
        language_hint=language_hint,
    )

    if not stt_result.text.strip():
        req_id = uuid.uuid4().hex
        now = utc_now_iso()
        elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        msg = (
            "Speech recognition returned an empty transcription. "
            "The recording may be unclear or noisy — please try again or use text input."
        )
        with get_db(cfg.database_path) as conn:
            conn.execute(
                """
                INSERT INTO requests (
                    id, session_id, input_type, original_input, recognized_transcription,
                    normalized_text, detected_intent, confidence, audio_quality_json,
                    stt_metadata_json, status, requires_clarification, requires_confirmation,
                    missing_entities_json, clarification_prompt, error_message,
                    processing_time_ms, created_at, updated_at
                ) VALUES (?, ?, 'audio', ?, '', '', 'UNKNOWN', 0.05, ?, ?, 'NEEDS_CLARIFICATION', 1, 0, '[]', ?, ?, ?, ?, ?)
                """,
                (
                    req_id,
                    session_id,
                    filename or "audio_upload",
                    processed.quality.model_dump_json(),
                    stt_result.metadata.model_dump_json(),
                    msg,
                    "Empty transcription returned by STT model.",
                    elapsed_ms,
                    now,
                    now,
                ),
            )
            row = conn.execute("SELECT * FROM requests WHERE id = ?", (req_id,)).fetchone()
            resp = _row_to_response(conn, row)
        return ProcessPipelineResponse(
            session_id=session_id,
            input_type=InputType.AUDIO,
            original_input=filename or "audio_upload",
            recognized_transcription="",
            audio_quality=processed.quality,
            stt_metadata=stt_result.metadata,
            assistant_message=msg,
            conversation_action="empty_transcription",
            requests=[resp],
        )

    return process_text_pipeline(
        text=stt_result.text,
        session_id=session_id,
        input_type=InputType.AUDIO,
        original_input=filename or "microphone_recording",
        recognized_transcription=stt_result.text,
        audio_quality=processed.quality,
        stt_metadata=stt_result.metadata,
        use_context=use_context,
        settings=cfg,
        started_at=t0,
    )


def get_request_by_id(request_id: str, settings: Optional[Settings] = None) -> StructuredActionResponse:
    cfg = settings or get_settings()
    with get_db(cfg.database_path) as conn:
        row = conn.execute("SELECT * FROM requests WHERE id = ?", (request_id,)).fetchone()
        if not row:
            raise RequestNotFoundError(f"Request '{request_id}' not found.")
        return _row_to_response(conn, row)


def list_requests(
    limit: int = 50,
    offset: int = 0,
    status: Optional[str] = None,
    intent: Optional[str] = None,
    session_id: Optional[str] = None,
    settings: Optional[Settings] = None,
) -> tuple[int, List[StructuredActionResponse]]:
    cfg = settings or get_settings()
    clauses: List[str] = []
    params: List[Any] = []
    if status:
        clauses.append("status = ?")
        params.append(status)
    if intent:
        clauses.append("detected_intent = ?")
        params.append(intent)
    if session_id:
        clauses.append("session_id = ?")
        params.append(session_id)

    where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    with get_db(cfg.database_path) as conn:
        total = int(conn.execute(f"SELECT COUNT(*) FROM requests {where_sql}", params).fetchone()[0])
        rows = conn.execute(
            f"SELECT * FROM requests {where_sql} ORDER BY created_at DESC, segment_index ASC LIMIT ? OFFSET ?",
            [*params, limit, offset],
        ).fetchall()
        items = [_row_to_response(conn, r) for r in rows]
        return total, items


def clarify_request(
    request_id: str,
    payload: ClarifyRequest,
    settings: Optional[Settings] = None,
) -> StructuredActionResponse:
    cfg = settings or get_settings()
    with get_db(cfg.database_path) as conn:
        row = conn.execute("SELECT * FROM requests WHERE id = ?", (request_id,)).fetchone()
        if not row:
            raise RequestNotFoundError(f"Request '{request_id}' not found.")

        if row["status"] in {RequestStatus.EXECUTED.value, RequestStatus.CANCELLED.value}:
            raise RequestStateError(
                "REQUEST_CLOSED",
                f"Cannot clarify a request that is already {row['status']}.",
            )

        intent = IntentType(row["detected_intent"])
        ent_rows = conn.execute(
            "SELECT entity_type, entity_value, normalized_value, is_valid FROM extracted_entities WHERE request_id = ?",
            (request_id,),
        ).fetchall()
        existing_entities = {
            r["entity_type"]: (r["normalized_value"] if (r["is_valid"] and r["normalized_value"] is not None) else r["entity_value"])
            for r in ent_rows
        }

        overrides: Dict[str, Any] = dict(payload.entities or {})
        if payload.text and payload.text.strip():
            norm = normalize_text(payload.text.strip())
            if intent == IntentType.UNKNOWN:
                # Re-run full intent detection if user rephrased an UNKNOWN request
                pred = detect_intent(norm.normalized_text)
                ent_res = extract_entities(pred.intent, payload.text.strip(), norm.normalized_text)
                conf_bd = compute_confidence(
                    intent=pred.intent,
                    intent_score=pred.score,
                    missing_entities=ent_res.missing_entities,
                    is_ambiguous=pred.is_ambiguous,
                    validation_errors=ent_res.validation_errors,
                    settings=cfg,
                )
                status, req_clar, req_conf = _decide_status(
                    intent=pred.intent,
                    confidence=conf_bd.final_score,
                    missing_entities=ent_res.missing_entities,
                    is_ambiguous=pred.is_ambiguous,
                    validation_errors=ent_res.validation_errors,
                    settings=cfg,
                )
                clar_prompt = build_clarification_prompt(
                    pred.intent, ent_res.missing_entities, ent_res.validation_errors, pred.ambiguity_note
                ) if req_clar else None
                now = utc_now_iso()
                conn.execute(
                    """
                    UPDATE requests SET
                        original_input = ?, recognized_transcription = ?, normalized_text = ?,
                        detected_intent = ?, confidence = ?, confidence_breakdown_json = ?,
                        status = ?, requires_clarification = ?, requires_confirmation = ?,
                        missing_entities_json = ?, clarification_prompt = ?, error_message = NULL,
                        updated_at = ?
                    WHERE id = ?
                    """,
                    (
                        payload.text.strip(),
                        payload.text.strip(),
                        norm.normalized_text,
                        pred.intent.value,
                        conf_bd.final_score,
                        conf_bd.model_dump_json(),
                        status.value,
                        1 if req_clar else 0,
                        1 if req_conf else 0,
                        json.dumps(ent_res.missing_entities),
                        clar_prompt,
                        now,
                        request_id,
                    ),
                )
                _serialize_entities(conn, request_id, ent_res.details)
                updated = conn.execute("SELECT * FROM requests WHERE id = ?", (request_id,)).fetchone()
                return _row_to_response(conn, updated, context_applied=True, context_note="Re-evaluated clarified text.")

            # Extract entities from clarification text for the known intent
            extracted = extract_entities(intent, payload.text.strip(), norm.normalized_text)
            for k, v in extracted.entities.items():
                overrides.setdefault(k, v)
            if intent == IntentType.REGISTER_COMPLAINT and "complaint_description" not in overrides:
                overrides["complaint_description"] = payload.text.strip()

        merged, details, missing, errors = validate_entity_overrides(intent, existing_entities, overrides)
        old_conf = json.loads(row["confidence_breakdown_json"] or "{}")
        intent_score = float(old_conf.get("intent_score", 0.78))

        conf_bd = compute_confidence(
            intent=intent,
            intent_score=intent_score,
            missing_entities=missing,
            is_ambiguous=False,
            validation_errors=errors,
            settings=cfg,
        )
        status, req_clar, req_conf = _decide_status(
            intent=intent,
            confidence=conf_bd.final_score,
            missing_entities=missing,
            is_ambiguous=False,
            validation_errors=errors,
            settings=cfg,
        )
        low_conf_reason = None
        if req_clar and not missing and not errors:
            low_conf_reason = (
                f"I have all details for {intent.value}, but confidence ({conf_bd.final_score:.2f}) is below "
                f"the threshold ({cfg.confidence_auto_confirm_threshold:.2f}). "
                "Please review the details and confirm, edit, or rephrase."
            )
        clar_prompt = (
            build_clarification_prompt(
                intent,
                missing,
                errors,
                entities=merged,
                previous_prompt=row["clarification_prompt"],
                is_low_confidence=bool(low_conf_reason),
                confidence_reason=low_conf_reason,
            )
            if req_clar
            else None
        )
        now = utc_now_iso()

        conn.execute(
            """
            UPDATE requests SET
                confidence = ?, confidence_breakdown_json = ?,
                status = ?, requires_clarification = ?, requires_confirmation = ?,
                missing_entities_json = ?, clarification_prompt = ?, error_message = NULL,
                updated_at = ?
            WHERE id = ?
            """,
            (
                conf_bd.final_score,
                conf_bd.model_dump_json(),
                status.value,
                1 if req_clar else 0,
                1 if req_conf else 0,
                json.dumps(missing),
                clar_prompt,
                now,
                request_id,
            ),
        )
        _serialize_entities(conn, request_id, details)
        save_session_context(
            conn,
            session_id=row["session_id"],
            active_request_id=request_id,
            pending_intent=intent,
            pending_slots=merged,
            candidate_request_ids=[request_id],
            summary=f"Clarified {intent.value} ({status.value})",
            ttl_minutes=cfg.session_context_ttl_minutes,
        )
        updated = conn.execute("SELECT * FROM requests WHERE id = ?", (request_id,)).fetchone()
        return _row_to_response(conn, updated, context_applied=True, context_note="Clarification applied.")


def confirm_and_execute_request(
    request_id: str,
    payload: ConfirmRequest,
    settings: Optional[Settings] = None,
) -> StructuredActionResponse:
    """Confirm and execute a validated request in SQLite, preventing duplicate actions."""
    if not payload.explicit_confirmation:
        raise RequestStateError(
            "EXPLICIT_CONFIRMATION_REQUIRED",
            "Explicit user confirmation is required before executing an action.",
        )

    cfg = settings or get_settings()
    with get_db(cfg.database_path) as conn:
        row = conn.execute("SELECT * FROM requests WHERE id = ?", (request_id,)).fetchone()
        if not row:
            raise RequestNotFoundError(f"Request '{request_id}' not found.")

        # Idempotent duplicate-submission handling
        if row["status"] == RequestStatus.EXECUTED.value:
            resp = _row_to_response(conn, row)
            if resp.execution_result is not None:
                resp.execution_result["duplicate_prevented"] = True
            return resp

        if payload.idempotency_key:
            dup = conn.execute(
                "SELECT * FROM requests WHERE idempotency_key = ? AND id != ?",
                (payload.idempotency_key, request_id),
            ).fetchone()
            if dup and dup["status"] == RequestStatus.EXECUTED.value:
                resp = _row_to_response(conn, dup)
                if resp.execution_result is not None:
                    resp.execution_result["duplicate_prevented"] = True
                return resp

        if row["status"] == RequestStatus.CANCELLED.value:
            raise RequestStateError("REQUEST_CANCELLED", "Cannot execute a cancelled request.")

        intent = IntentType(row["detected_intent"])
        if intent == IntentType.UNKNOWN:
            raise RequestStateError(
                "UNSUPPORTED_INTENT",
                "Cannot execute an UNKNOWN request. Please clarify with a supported action.",
            )

        # Load current entities & apply any user edits provided at confirmation time
        ent_rows = conn.execute(
            "SELECT entity_type, entity_value, normalized_value, is_valid FROM extracted_entities WHERE request_id = ?",
            (request_id,),
        ).fetchall()
        existing_entities = {
            r["entity_type"]: (r["normalized_value"] if (r["is_valid"] and r["normalized_value"] is not None) else r["entity_value"])
            for r in ent_rows
        }
        overrides = payload.entities or {}
        merged, details, missing, errors = validate_entity_overrides(intent, existing_entities, overrides)
        _serialize_entities(conn, request_id, details)

        if missing or errors:
            clar_prompt = build_clarification_prompt(intent, missing, errors)
            now = utc_now_iso()
            conn.execute(
                """
                UPDATE requests SET
                    status = 'NEEDS_CLARIFICATION',
                    requires_clarification = 1,
                    requires_confirmation = 0,
                    missing_entities_json = ?,
                    clarification_prompt = ?,
                    updated_at = ?
                WHERE id = ?
                """,
                (json.dumps(missing), clar_prompt, now, request_id),
            )
            raise RequestStateError(
                "MISSING_OR_INVALID_ENTITIES",
                clar_prompt or "Required information is missing or invalid.",
            )

        # Execute action atomically inside the same SQLite transaction
        now = utc_now_iso()
        conn.execute(
            """
            UPDATE requests SET
                status = 'CONFIRMED',
                requires_clarification = 0,
                requires_confirmation = 0,
                missing_entities_json = '[]',
                clarification_prompt = NULL,
                idempotency_key = COALESCE(?, idempotency_key),
                updated_at = ?
            WHERE id = ?
            """,
            (payload.idempotency_key, now, request_id),
        )

        try:
            exec_result = execute_intent_action(conn, request_id, intent, merged)
        except ActionExecutionError as exc:
            conn.execute(
                """
                UPDATE requests SET
                    status = 'FAILED',
                    error_message = ?,
                    updated_at = ?
                WHERE id = ?
                """,
                (exc.message, utc_now_iso(), request_id),
            )
            raise RequestStateError(exc.error_code, exc.message) from exc

        done_at = utc_now_iso()
        conn.execute(
            """
            UPDATE requests SET
                status = 'EXECUTED',
                execution_result_json = ?,
                error_message = NULL,
                executed_at = ?,
                updated_at = ?
            WHERE id = ?
            """,
            (json.dumps(exec_result), done_at, done_at, request_id),
        )
        remove_request_from_context(conn, row["session_id"], request_id)
        updated = conn.execute("SELECT * FROM requests WHERE id = ?", (request_id,)).fetchone()
        return _row_to_response(conn, updated)


def cancel_request(
    request_id: str,
    reason: Optional[str] = None,
    settings: Optional[Settings] = None,
) -> StructuredActionResponse:
    cfg = settings or get_settings()
    with get_db(cfg.database_path) as conn:
        row = conn.execute("SELECT * FROM requests WHERE id = ?", (request_id,)).fetchone()
        if not row:
            raise RequestNotFoundError(f"Request '{request_id}' not found.")
        if row["status"] == RequestStatus.EXECUTED.value:
            raise RequestStateError(
                "ALREADY_EXECUTED",
                "Executed requests cannot be cancelled through this endpoint.",
            )
        now = utc_now_iso()
        conn.execute(
            """
            UPDATE requests SET
                status = 'CANCELLED',
                requires_clarification = 0,
                requires_confirmation = 0,
                error_message = ?,
                updated_at = ?
            WHERE id = ?
            """,
            (reason or "Cancelled by user.", now, request_id),
        )
        remove_request_from_context(conn, row["session_id"], request_id)
        updated = conn.execute("SELECT * FROM requests WHERE id = ?", (request_id,)).fetchone()
        return _row_to_response(conn, updated)
