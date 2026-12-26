"""Abstract base interface for modular Speech-to-Text providers."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import List, Optional

import numpy as np

from app.schemas import STTMetadata


class STTError(Exception):
    """Base error for speech recognition failures."""

    def __init__(self, error_code: str, message: str, details: Optional[dict] = None):
        super().__init__(message)
        self.error_code = error_code
        self.message = message
        self.details = details or {}


class STTUnavailableError(STTError):
    """Raised when the configured STT backend or model weights are unavailable."""


class STTProcessingError(STTError):
    """Raised when speech recognition fails during inference."""


@dataclass
class STTStatus:
    provider: str
    model_name: str
    available: bool
    detail: str


@dataclass
class TranscriptionResult:
    text: str
    metadata: STTMetadata
    warnings: List[str] = field(default_factory=list)


class SpeechRecognizer(ABC):
    """Common interface so Whisper / IndicWhisper / faster-whisper can be swapped cleanly."""

    @abstractmethod
    def get_status(self) -> STTStatus:
        """Report readiness without downloading weights or blocking startup."""

    @abstractmethod
    def transcribe(
        self,
        waveform: np.ndarray,
        sample_rate: int = 16000,
        language_hint: Optional[str] = None,
    ) -> TranscriptionResult:
        """Run actual speech recognition on 16 kHz mono float32 audio."""
