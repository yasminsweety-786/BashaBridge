"""Environment-based configuration for BhashaBridge AI."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import List

from dotenv import load_dotenv

BACKEND_DIR = Path(__file__).resolve().parent.parent
PROJECT_ROOT = BACKEND_DIR.parent

# Load backend/.env if present (never commit secrets)
load_dotenv(BACKEND_DIR / ".env", override=False)


def _get_bool(key: str, default: bool) -> bool:
    raw = os.getenv(key)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _get_int(key: str, default: int) -> int:
    raw = os.getenv(key)
    if raw is None or raw.strip() == "":
        return default
    return int(raw)


def _get_float(key: str, default: float) -> float:
    raw = os.getenv(key)
    if raw is None or raw.strip() == "":
        return default
    return float(raw)


def _resolve_db_path() -> Path:
    raw = os.getenv("DATABASE_PATH", "data/bhashabridge.db")
    p = Path(raw)
    if not p.is_absolute():
        p = BACKEND_DIR / p
    return p


@dataclass
class Settings:
    """Application settings loaded from environment variables."""

    app_name: str = "BhashaBridge AI"
    app_version: str = "1.0.0"
    host: str = field(default_factory=lambda: os.getenv("HOST", "127.0.0.1"))
    port: int = field(default_factory=lambda: _get_int("PORT", 8000))
    debug: bool = field(default_factory=lambda: _get_bool("DEBUG", False))
    cors_origins: List[str] = field(
        default_factory=lambda: [
            origin.strip()
            for origin in os.getenv(
                "CORS_ORIGINS",
                "http://localhost:5173,http://127.0.0.1:5173,http://localhost:4173,http://127.0.0.1:4173",
            ).split(",")
            if origin.strip()
        ]
    )

    database_path: Path = field(default_factory=_resolve_db_path)

    # Modular Speech-to-Text settings
    stt_provider: str = field(
        default_factory=lambda: os.getenv("STT_PROVIDER", "transformers_whisper").strip().lower()
    )
    stt_model_name: str = field(
        default_factory=lambda: os.getenv("STT_MODEL_NAME", "openai/whisper-small").strip()
    )
    stt_device: str = field(
        default_factory=lambda: os.getenv("STT_DEVICE", "cpu").strip().lower()
    )
    stt_compute_type: str = field(
        default_factory=lambda: os.getenv("STT_COMPUTE_TYPE", "int8").strip().lower()
    )
    stt_language: str = field(
        default_factory=lambda: os.getenv("STT_LANGUAGE", "auto").strip().lower()
    )
    stt_timeout_seconds: int = field(default_factory=lambda: _get_int("STT_TIMEOUT_SECONDS", 120))
    stt_allow_model_download: bool = field(
        default_factory=lambda: _get_bool("STT_ALLOW_MODEL_DOWNLOAD", True)
    )

    # Audio validation & quality thresholds
    max_audio_upload_mb: float = field(default_factory=lambda: _get_float("MAX_AUDIO_UPLOAD_MB", 15.0))
    min_audio_duration_sec: float = field(
        default_factory=lambda: _get_float("MIN_AUDIO_DURATION_SEC", 0.5)
    )
    max_audio_duration_sec: float = field(
        default_factory=lambda: _get_float("MAX_AUDIO_DURATION_SEC", 120.0)
    )
    silence_rms_threshold: float = field(
        default_factory=lambda: _get_float("SILENCE_RMS_THRESHOLD", 0.008)
    )
    min_snr_db_warn: float = field(default_factory=lambda: _get_float("MIN_SNR_DB_WARN", 6.0))
    enable_basic_denoise: bool = field(
        default_factory=lambda: _get_bool("ENABLE_BASIC_DENOISE", True)
    )

    # Confidence & uncertainty thresholds (heuristic, uncalibrated scores)
    confidence_auto_confirm_threshold: float = field(
        default_factory=lambda: _get_float("CONFIDENCE_AUTO_CONFIRM_THRESHOLD", 0.65)
    )
    confidence_clarification_threshold: float = field(
        default_factory=lambda: _get_float("CONFIDENCE_CLARIFICATION_THRESHOLD", 0.45)
    )
    min_stt_avg_logprob: float = field(default_factory=lambda: _get_float("MIN_STT_AVG_LOGPROB", -1.2))
    max_no_speech_prob: float = field(default_factory=lambda: _get_float("MAX_NO_SPEECH_PROB", 0.65))

    # Session context expiry
    session_context_ttl_minutes: int = field(
        default_factory=lambda: _get_int("SESSION_CONTEXT_TTL_MINUTES", 30)
    )

    @property
    def max_audio_upload_bytes(self) -> int:
        return int(self.max_audio_upload_mb * 1024 * 1024)


_settings_instance: Settings | None = None


def get_settings() -> Settings:
    global _settings_instance
    if _settings_instance is None:
        _settings_instance = Settings()
    return _settings_instance


def reset_settings_cache() -> None:
    global _settings_instance
    _settings_instance = None
