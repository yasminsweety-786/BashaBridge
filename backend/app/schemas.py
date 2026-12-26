"""Pydantic v2 schemas for BhashaBridge AI REST API and structured outputs."""

from __future__ import annotations

from enum import Enum
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field, field_validator


class IntentType(str, Enum):
    BOOK_APPOINTMENT = "BOOK_APPOINTMENT"
    CHECK_ORDER_STATUS = "CHECK_ORDER_STATUS"
    REGISTER_COMPLAINT = "REGISTER_COMPLAINT"
    UNKNOWN = "UNKNOWN"


class RequestStatus(str, Enum):
    PROCESSING = "PROCESSING"
    NEEDS_CLARIFICATION = "NEEDS_CLARIFICATION"
    AWAITING_CONFIRMATION = "AWAITING_CONFIRMATION"
    CONFIRMED = "CONFIRMED"
    EXECUTED = "EXECUTED"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"
    UNKNOWN = "UNKNOWN"


class InputType(str, Enum):
    TEXT = "text"
    AUDIO = "audio"


# --- Request payloads ---

class TextProcessRequest(BaseModel):
    text: str = Field(..., min_length=1, max_length=2000, description="Telugu-English instruction text")
    session_id: str = Field(
        default="default-session",
        min_length=1,
        max_length=128,
        pattern=r"^[a-zA-Z0-9_\-:.]+$",
        description="Session identifier used to scope conversational context",
    )
    use_context: bool = Field(default=True, description="Whether to apply session context")
    stt_metadata: Optional[Dict[str, Any]] = Field(
        default=None,
        description="Optional metadata if submitting a user-corrected transcription",
    )

    @field_validator("text")
    @classmethod
    def strip_and_require_text(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Input text cannot be empty or whitespace only.")
        return cleaned


class EntityUpdate(BaseModel):
    date: Optional[str] = None
    time: Optional[str] = None
    service_or_person: Optional[str] = None
    order_id: Optional[str] = None
    complaint_description: Optional[str] = None
    category: Optional[str] = None


class ConfirmRequest(BaseModel):
    entities: Optional[Dict[str, Any]] = Field(
        default=None,
        description="Optional user-edited entity overrides applied before validation & execution",
    )
    idempotency_key: Optional[str] = Field(
        default=None,
        max_length=128,
        description="Client idempotency token to guard against duplicate action execution",
    )
    explicit_confirmation: bool = Field(
        default=True,
        description="Must be true to execute the action",
    )


class ClarifyRequest(BaseModel):
    text: Optional[str] = Field(default=None, max_length=1000)
    entities: Optional[Dict[str, Any]] = Field(default=None)
    session_id: Optional[str] = Field(default=None, max_length=128)


class CancelRequest(BaseModel):
    reason: Optional[str] = Field(default=None, max_length=300)


# --- Structured output components ---

class ConfidenceBreakdown(BaseModel):
    final_score: float = Field(..., ge=0.0, le=1.0)
    intent_score: float = Field(..., ge=0.0, le=1.0)
    entity_completeness: float = Field(..., ge=0.0, le=1.0)
    stt_score: Optional[float] = Field(default=None, ge=0.0, le=1.0)
    method: str
    is_calibrated: bool = False
    disclaimer: str = (
        "Heuristic uncalibrated score combining available NLP and speech signals; "
        "not a guaranteed probability."
    )
    factors: List[str] = Field(default_factory=list)


class AudioQualityReport(BaseModel):
    is_acceptable: bool
    filename: Optional[str] = None
    content_type: Optional[str] = None
    file_size_bytes: int = 0
    original_format: Optional[str] = None
    sample_rate_hz: Optional[int] = None
    channels: Optional[int] = None
    duration_seconds: float = 0.0
    rms_energy: float = 0.0
    peak_amplitude: float = 0.0
    estimated_snr_db: Optional[float] = None
    silence_ratio: float = 0.0
    clipping_ratio: float = 0.0
    denoise_applied: bool = False
    gain_applied_db: float = 0.0
    trimmed_seconds: float = 0.0
    is_low_volume: bool = False
    is_likely_noise_only: bool = False
    issues: List[str] = Field(default_factory=list)
    recommendations: List[str] = Field(default_factory=list)


class STTMetadata(BaseModel):
    provider: str
    model_name: str
    language_detected: Optional[str] = None
    language_probability: Optional[float] = None
    avg_logprob: Optional[float] = None
    no_speech_prob: Optional[float] = None
    compression_ratio: Optional[float] = None
    duration_seconds: Optional[float] = None
    segments_count: int = 0
    warnings: List[str] = Field(default_factory=list)


class ExtractedEntityRecord(BaseModel):
    entity_type: str
    entity_value: str
    normalized_value: Optional[str] = None
    source: str = "auto"
    is_valid: bool = True
    validation_note: Optional[str] = None


class StructuredActionResponse(BaseModel):
    request_id: str
    session_id: str
    group_id: Optional[str] = None
    segment_index: int = 0
    input_type: InputType
    original_input: str
    recognized_transcription: Optional[str] = None
    normalized_text: Optional[str] = None
    intent: IntentType
    entities: Dict[str, Any] = Field(default_factory=dict)
    entity_details: List[ExtractedEntityRecord] = Field(default_factory=list)
    missing_entities: List[str] = Field(default_factory=list)
    confidence: float = Field(..., ge=0.0, le=1.0)
    confidence_breakdown: Optional[ConfidenceBreakdown] = None
    status: RequestStatus
    requires_clarification: bool
    requires_confirmation: bool
    clarification_prompt: Optional[str] = None
    confirmation_prompt: Optional[str] = None
    assistant_message: Optional[str] = None
    audio_quality: Optional[AudioQualityReport] = None
    stt_metadata: Optional[STTMetadata] = None
    execution_result: Optional[Dict[str, Any]] = None
    error_message: Optional[str] = None
    processing_time_ms: Optional[float] = None
    context_applied: bool = False
    context_note: Optional[str] = None
    created_at: str
    updated_at: str
    executed_at: Optional[str] = None


class ProcessPipelineResponse(BaseModel):
    group_id: Optional[str] = None
    session_id: str
    input_type: InputType
    original_input: str
    recognized_transcription: Optional[str] = None
    audio_quality: Optional[AudioQualityReport] = None
    stt_metadata: Optional[STTMetadata] = None
    is_multi_intent: bool = False
    multi_intent_note: Optional[str] = None
    context_note: Optional[str] = None
    assistant_message: Optional[str] = None
    conversation_action: Optional[str] = None
    requests: List[StructuredActionResponse]


class TranscribeOnlyResponse(BaseModel):
    transcription: str
    audio_quality: AudioQualityReport
    stt_metadata: STTMetadata


class RequestListResponse(BaseModel):
    total: int
    limit: int
    offset: int
    items: List[StructuredActionResponse]


class DashboardStatsResponse(BaseModel):
    total_requests: int
    executed_requests: int
    needs_clarification: int
    awaiting_confirmation: int
    failed_requests: int
    unknown_requests: int
    cancelled_requests: int
    intent_distribution: Dict[str, int]
    status_distribution: Dict[str, int]
    recent_activity: List[StructuredActionResponse]


class AnalyticsResponse(BaseModel):
    total_requests: int
    by_intent: Dict[str, int]
    by_status: Dict[str, int]
    by_input_type: Dict[str, int]
    action_outcomes: Dict[str, int]
    clarification_count: int
    clarification_rate: Optional[float] = None
    avg_processing_time_ms: Optional[float] = None
    min_processing_time_ms: Optional[float] = None
    max_processing_time_ms: Optional[float] = None
    avg_confidence_by_intent: Dict[str, float]
    confidence_disclaimer: str
    appointments_count: int
    complaints_count: int
    demo_orders_count: int
    evaluation_status: str = (
        "PENDING_DATASET_COLLECTION — no fabricated accuracy/WER figures are reported."
    )


class HealthResponse(BaseModel):
    status: str
    app_name: str
    version: str
    database_connected: bool
    supported_language_pair: str
    supported_intents: List[str]
    intent_classifier_type: str
    stt_provider: str
    stt_model_name: str
    stt_available: bool
    stt_status_detail: str
    ffmpeg_available: bool
    soundfile_available: bool
    thresholds: Dict[str, float]
    audio_limits: Dict[str, float]
    privacy_note: str


class SampleOrderRecord(BaseModel):
    order_id: str
    customer_label: str
    item_name: str
    status: str
    estimated_delivery: Optional[str] = None
    last_update: str
    location: Optional[str] = None
    is_demo_data: bool = True
    updated_at: str


class ErrorResponse(BaseModel):
    error_code: str
    message: str
    details: Optional[Dict[str, Any]] = None
