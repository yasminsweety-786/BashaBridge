"""Factory for selecting the configured Speech-to-Text provider."""

from __future__ import annotations

import numpy as np

from app.config import Settings, get_settings
from app.services.stt.base import (
    SpeechRecognizer,
    STTStatus,
    STTUnavailableError,
    TranscriptionResult,
)
from app.services.stt.faster_whisper_provider import FasterWhisperRecognizer
from app.services.stt.transformers_whisper_provider import TransformersWhisperRecognizer


class DisabledRecognizer(SpeechRecognizer):
    """Explicitly disabled STT provider (never returns fabricated text)."""

    def __init__(self, reason: str = "STT_PROVIDER is set to 'disabled'."):
        self.reason = reason

    def get_status(self) -> STTStatus:
        return STTStatus(
            provider="disabled",
            model_name="none",
            available=False,
            detail=self.reason,
        )

    def transcribe(
        self,
        waveform: np.ndarray,
        sample_rate: int = 16000,
        language_hint: str | None = None,
    ) -> TranscriptionResult:
        raise STTUnavailableError("STT_DISABLED", self.reason)


_recognizer_cache: SpeechRecognizer | None = None
_recognizer_key: tuple[str, str, str, str] | None = None


def get_speech_recognizer(settings: Settings | None = None) -> SpeechRecognizer:
    global _recognizer_cache, _recognizer_key
    cfg = settings or get_settings()
    key = (cfg.stt_provider, cfg.stt_model_name, cfg.stt_device, cfg.stt_compute_type)
    if _recognizer_cache is not None and _recognizer_key == key:
        return _recognizer_cache

    if cfg.stt_provider == "faster_whisper":
        rec: SpeechRecognizer = FasterWhisperRecognizer(cfg)
    elif cfg.stt_provider in {"transformers_whisper", "whisper", "indic_whisper"}:
        rec = TransformersWhisperRecognizer(cfg)
    elif cfg.stt_provider == "disabled":
        rec = DisabledRecognizer()
    else:
        rec = DisabledRecognizer(
            f"Unsupported STT_PROVIDER='{cfg.stt_provider}'. "
            "Use 'transformers_whisper', 'faster_whisper', or 'disabled'."
        )

    _recognizer_cache = rec
    _recognizer_key = key
    return rec


def reset_recognizer_cache() -> None:
    global _recognizer_cache, _recognizer_key
    _recognizer_cache = None
    _recognizer_key = None
