"""Optional faster-whisper (CTranslate2) STT provider.

Provides faster CPU int8 inference than PyTorch Transformers when `faster-whisper`
is installed (`pip install faster-whisper`). Supports standard Whisper models and
CTranslate2-converted IndicWhisper models.
"""

from __future__ import annotations

import logging
import threading
from typing import Optional

import numpy as np

from app.config import Settings
from app.schemas import STTMetadata
from app.services.stt.base import (
    SpeechRecognizer,
    STTProcessingError,
    STTStatus,
    STTUnavailableError,
    TranscriptionResult,
)

logger = logging.getLogger(__name__)


class FasterWhisperRecognizer(SpeechRecognizer):
    """Modular adapter around `faster_whisper.WhisperModel`."""

    def __init__(self, settings: Settings):
        self.settings = settings
        self.model_name = settings.stt_model_name
        self._lock = threading.Lock()
        self._model = None

    def get_status(self) -> STTStatus:
        try:
            import faster_whisper  # noqa: F401
        except ImportError:
            return STTStatus(
                provider="faster_whisper",
                model_name=self.model_name,
                available=False,
                detail=(
                    "Package 'faster-whisper' is not installed. "
                    "Install with `pip install faster-whisper` or switch STT_PROVIDER=transformers_whisper."
                ),
            )

        if self._model is not None:
            return STTStatus(
                provider="faster_whisper",
                model_name=self.model_name,
                available=True,
                detail="faster-whisper model loaded and ready.",
            )

        return STTStatus(
            provider="faster_whisper",
            model_name=self.model_name,
            available=True,
            detail=(
                f"faster-whisper installed. Model '{self.model_name}' "
                f"({self.settings.stt_device}/{self.settings.stt_compute_type}) loads on first audio request."
            ),
        )

    def _ensure_loaded(self) -> None:
        if self._model is not None:
            return
        with self._lock:
            if self._model is not None:
                return
            try:
                from faster_whisper import WhisperModel
            except ImportError as exc:
                raise STTUnavailableError(
                    "STT_LIBRARY_MISSING",
                    "Package 'faster-whisper' is not installed. Run `pip install faster-whisper`.",
                ) from exc

            try:
                logger.info(
                    "Loading faster-whisper '%s' on %s (%s)...",
                    self.model_name,
                    self.settings.stt_device,
                    self.settings.stt_compute_type,
                )
                self._model = WhisperModel(
                    self.model_name,
                    device=self.settings.stt_device,
                    compute_type=self.settings.stt_compute_type,
                )
            except Exception as exc:
                raise STTUnavailableError(
                    "STT_MODEL_UNAVAILABLE",
                    f"Failed to load faster-whisper model '{self.model_name}': {exc}",
                ) from exc

    def transcribe(
        self,
        waveform: np.ndarray,
        sample_rate: int = 16000,
        language_hint: Optional[str] = None,
    ) -> TranscriptionResult:
        self._ensure_loaded()
        lang = (language_hint or self.settings.stt_language or "auto").strip().lower()
        language_arg = None if lang in {"auto", "none", ""} else lang
        duration = float(len(waveform) / sample_rate)

        try:
            segments_iter, info = self._model.transcribe(
                waveform.astype(np.float32),
                language=language_arg,
                task="transcribe",
                vad_filter=True,
                beam_size=5,
                initial_prompt=(
                    "Telugu-English code-mixed speech: Naaku tomorrow 10 AM ki appointment book cheyyali. "
                    "My order ORD-1001 status enti? Complaint register cheyyandi."
                ),
            )
            segments = list(segments_iter)
            text = " ".join(seg.text.strip() for seg in segments if seg.text.strip()).strip()
            avg_logprob = (
                round(float(np.mean([s.avg_logprob for s in segments])), 4) if segments else None
            )
            no_speech_prob = (
                round(float(np.mean([s.no_speech_prob for s in segments])), 4) if segments else None
            )
            compression_ratio = (
                round(float(np.mean([s.compression_ratio for s in segments])), 4) if segments else None
            )

            warnings: list[str] = []
            if not text:
                warnings.append("No speech text was decoded from the audio clip.")
            if avg_logprob is not None and avg_logprob < self.settings.min_stt_avg_logprob:
                warnings.append(
                    f"Low STT avg_logprob ({avg_logprob:.2f}). Please inspect or re-record."
                )
            if no_speech_prob is not None and no_speech_prob > self.settings.max_no_speech_prob:
                warnings.append(
                    f"High no_speech_prob ({no_speech_prob:.2f}). Audio may contain mostly noise."
                )

            metadata = STTMetadata(
                provider="faster_whisper",
                model_name=self.model_name,
                language_detected=getattr(info, "language", None),
                language_probability=round(float(getattr(info, "language_probability", 0.0)), 4)
                if getattr(info, "language_probability", None) is not None
                else None,
                avg_logprob=avg_logprob,
                no_speech_prob=no_speech_prob,
                compression_ratio=compression_ratio,
                duration_seconds=round(duration, 3),
                segments_count=len(segments),
                warnings=warnings,
            )
            return TranscriptionResult(text=text, metadata=metadata, warnings=warnings)
        except Exception as exc:
            raise STTProcessingError(
                "STT_INFERENCE_FAILED",
                f"faster-whisper transcription failed: {exc}",
            ) from exc
