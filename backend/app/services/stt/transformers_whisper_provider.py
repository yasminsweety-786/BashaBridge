"""HuggingFace Transformers Whisper / IndicWhisper STT provider.

Compatible with Python 3.13 + PyTorch CPU environments where `transformers`
and `torch` are installed (supports `openai/whisper-small`, `openai/whisper-base`,
`vasista22/whisper-telugu-base`, or any local Whisper checkpoint).
"""

from __future__ import annotations

import logging
import re
import threading
from typing import Optional

import numpy as np


_WHISPER_HALLUCINATION_RE = re.compile(
    r"^\s*(thank\s+you(?:\s+for\s+watching|\s+so\s+much|\s+very\s+much)?[.!]?|"
    r"thanks\s+for\s+watching[.!]?|"
    r"i'?ll\s+see\s+you\s+in\s+the\s+next\s+video[.!]?|"
    r"see\s+you\s+next\s+time[.!]?|"
    r"please\s+subscribe[.!]?|"
    r"sh+h+[.!]?|"
    r"subtitles\s+by\s+.+|"
    r"you)\s*$",
    flags=re.IGNORECASE,
)


def _collapse_repetition_loop(text: str) -> tuple[str, bool]:
    """Detect and collapse runaway Whisper phrase/sentence repetition loops (3+ exact repeats)."""
    cleaned = text.strip()
    if len(cleaned) < 24:
        return cleaned, False

    # Case 1: Same sentence/clause repeated 3+ times in a row (with punctuation/spaces)
    clause_re = re.compile(r"(.{8,120}?[.!?,;]?)\s*(?:\1\s*){2,}", re.IGNORECASE)
    match = clause_re.search(cleaned)
    if match:
        collapsed = clause_re.sub(r"\1 ", cleaned).strip()
        # Trim trailing truncated duplicate fragment left by max_new_tokens cutoff
        unit = match.group(1).strip().lower()
        tail_idx = collapsed.lower().rfind(unit)
        if tail_idx >= 0:
            after = collapsed[tail_idx + len(unit) :].strip()
            if after and len(after) < len(unit) and unit.startswith(after.lower()):
                collapsed = collapsed[: tail_idx + len(unit)].strip()
        return collapsed, True

    return cleaned, False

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


def _is_model_cached(model_name: str) -> bool:
    try:
        from pathlib import Path

        local = Path(model_name)
        if local.exists():
            return True
        from huggingface_hub import try_to_load_from_cache

        for fname in ("config.json", "model.safetensors", "pytorch_model.bin"):
            res = try_to_load_from_cache(repo_id=model_name, filename=fname)
            if isinstance(res, str):
                return True
        return False
    except Exception:
        return False


class TransformersWhisperRecognizer(SpeechRecognizer):
    """Loads a real Whisper/IndicWhisper model via HuggingFace Transformers."""

    def __init__(self, settings: Settings):
        self.settings = settings
        self.model_name = settings.stt_model_name
        self._lock = threading.Lock()
        self._model = None
        self._processor = None
        self._loading = False
        self._last_error: Optional[str] = None

    def get_status(self) -> STTStatus:
        try:
            import torch  # noqa: F401
            import transformers  # noqa: F401
        except ImportError as exc:
            return STTStatus(
                provider="transformers_whisper",
                model_name=self.model_name,
                available=False,
                detail=f"Missing required library: {exc}. Install torch and transformers.",
            )

        if self._loading:
            return STTStatus(
                provider="transformers_whisper",
                model_name=self.model_name,
                available=False,
                detail=f"Loading speech model '{self.model_name}' into memory...",
            )

        if self._model is not None and self._processor is not None:
            return STTStatus(
                provider="transformers_whisper",
                model_name=self.model_name,
                available=True,
                detail="Model loaded in memory and ready for transcription.",
            )

        if self._last_error:
            return STTStatus(
                provider="transformers_whisper",
                model_name=self.model_name,
                available=False,
                detail=f"Last model load failed: {self._last_error}",
            )

        cached = _is_model_cached(self.model_name)
        if cached:
            return STTStatus(
                provider="transformers_whisper",
                model_name=self.model_name,
                available=True,
                detail="Model weights found in local cache; ready to transcribe (loads into memory on first audio request or via Load Model).",
            )

        if self.settings.stt_allow_model_download:
            return STTStatus(
                provider="transformers_whisper",
                model_name=self.model_name,
                available=False,
                detail=(
                    f"Model '{self.model_name}' is not yet downloaded locally. "
                    "Click 'Load Speech Model' in Settings or submit audio with internet access."
                ),
            )

        return STTStatus(
            provider="transformers_whisper",
            model_name=self.model_name,
            available=False,
            detail=(
                f"Model '{self.model_name}' is not cached locally and "
                "STT_ALLOW_MODEL_DOWNLOAD=false."
            ),
        )

    def load(self) -> STTStatus:
        """Explicitly load the model into memory and return updated status."""
        self._ensure_loaded()
        return self.get_status()

    def _ensure_loaded(self) -> None:
        if self._model is not None and self._processor is not None:
            return
        with self._lock:
            if self._model is not None and self._processor is not None:
                return
            self._loading = True
            self._last_error = None
            try:
                import torch
                from transformers import AutoModelForSpeechSeq2Seq, AutoProcessor
            except ImportError as exc:
                self._loading = False
                self._last_error = f"transformers/torch not installed: {exc}"
                raise STTUnavailableError(
                    "STT_LIBRARY_MISSING",
                    self._last_error,
                ) from exc

            local_only = not self.settings.stt_allow_model_download
            try:
                logger.info("Loading Whisper model '%s' (local_files_only=%s)...", self.model_name, local_only)
                self._processor = AutoProcessor.from_pretrained(
                    self.model_name,
                    local_files_only=local_only,
                )
                dtype = torch.float16 if (self.settings.stt_device == "cuda" and torch.cuda.is_available()) else torch.float32
                try:
                    # transformers 5.x prefers `dtype=`
                    self._model = AutoModelForSpeechSeq2Seq.from_pretrained(
                        self.model_name,
                        local_files_only=local_only,
                        dtype=dtype,
                        low_cpu_mem_usage=True,
                    )
                except TypeError:
                    # Fallback for transformers 4.x
                    self._model = AutoModelForSpeechSeq2Seq.from_pretrained(
                        self.model_name,
                        local_files_only=local_only,
                        torch_dtype=dtype,
                        low_cpu_mem_usage=True,
                    )
                device = "cuda" if (self.settings.stt_device == "cuda" and torch.cuda.is_available()) else "cpu"
                self._model.to(device)
                self._model.eval()
                logger.info("Whisper model '%s' loaded successfully on %s.", self.model_name, device)
            except Exception as exc:
                self._model = None
                self._processor = None
                self._last_error = str(exc)
                raise STTUnavailableError(
                    "STT_MODEL_UNAVAILABLE",
                    f"Could not load speech model '{self.model_name}'. "
                    "Ensure the model is downloaded locally or internet access is available. "
                    f"Details: {exc}",
                    {"model_name": self.model_name},
                ) from exc
            finally:
                self._loading = False

    def transcribe(
        self,
        waveform: np.ndarray,
        sample_rate: int = 16000,
        language_hint: Optional[str] = None,
    ) -> TranscriptionResult:
        self._ensure_loaded()
        import torch

        duration = float(len(waveform) / sample_rate)
        lang = (language_hint or self.settings.stt_language or "auto").strip().lower()
        warnings: list[str] = []

        try:
            inputs = self._processor(
                waveform,
                sampling_rate=sample_rate,
                return_tensors="pt",
            )
            device = next(self._model.parameters()).device
            dtype = next(self._model.parameters()).dtype
            input_features = inputs.input_features.to(device=device, dtype=dtype)

            generate_kwargs: dict = {
                "task": "transcribe",
                "return_dict_in_generate": True,
                "output_scores": True,
                "max_new_tokens": 160,
                "num_beams": 3,
                "no_repeat_ngram_size": 4,
                "repetition_penalty": 1.15,
            }
            if lang and lang not in {"auto", "none"}:
                generate_kwargs["language"] = lang

            # Do NOT inject dish/item nouns into prompt_ids — small Whisper models hallucinate
            # prompt words (e.g. "Chicken biryani.") on soft/short/noisy clips!
            used_prompt_ids = None

            with torch.no_grad():
                outputs = self._model.generate(input_features, **generate_kwargs)

            sequences = outputs.sequences
            # transformers prepends prompt_ids to sequences; strip the prompt prefix before decoding
            decode_sequences = sequences
            if used_prompt_ids is not None:
                prompt_len = int(used_prompt_ids.shape[-1])
                if sequences.shape[-1] > prompt_len and torch.equal(
                    sequences[0, :prompt_len].cpu(), used_prompt_ids.cpu()
                ):
                    decode_sequences = sequences[:, prompt_len:]

            decoded = self._processor.batch_decode(decode_sequences, skip_special_tokens=True)
            raw_text = (decoded[0] if decoded else "").strip()
            text, had_loop = _collapse_repetition_loop(raw_text)
            if had_loop:
                warnings.append(
                    "Speech model entered a repetition loop on this recording; repeated text was collapsed. "
                    "Please review or edit the transcription before confirming."
                )

            # Compute genuine average token log-probability aligned to the winning beam
            avg_logprob: Optional[float] = None
            if outputs.scores:
                try:
                    transition_scores = self._model.compute_transition_scores(
                        sequences,
                        outputs.scores,
                        beam_indices=getattr(outputs, "beam_indices", None),
                        normalize_logits=True,
                    )
                    finite_scores = [
                        float(v)
                        for v in transition_scores[0].tolist()
                        if np.isfinite(v)
                    ]
                    if finite_scores:
                        avg_logprob = round(float(np.mean(finite_scores)), 4)
                except Exception:
                    seq_scores = getattr(outputs, "sequences_scores", None)
                    if seq_scores is not None and seq_scores.numel() > 0:
                        val = float(seq_scores[0].item())
                        if np.isfinite(val):
                            avg_logprob = round(val, 4)

            if not text:
                warnings.append("Model returned an empty transcription. Audio may be unclear or silent.")
            elif _WHISPER_HALLUCINATION_RE.match(text) and (avg_logprob is None or avg_logprob < -0.70):
                warnings.append(
                    f"Filtered likely Whisper background hallucination ({text!r}, logprob={avg_logprob}). "
                    "Please speak slightly closer to the mic, or use text input."
                )
                text = ""

            if avg_logprob is not None and avg_logprob < self.settings.min_stt_avg_logprob:
                warnings.append(
                    f"Low speech recognition token log-probability ({avg_logprob:.2f}). "
                    "Please verify or edit the transcription."
                )

            warnings.append(
                "Note: Standard Whisper models have limited accuracy on Telugu-English "
                "code-mixed Romanized speech and noisy audio; review the transcription before confirming."
            )

            metadata = STTMetadata(
                provider="transformers_whisper",
                model_name=self.model_name,
                language_detected=None if lang == "auto" else lang,
                language_probability=None,
                avg_logprob=avg_logprob,
                no_speech_prob=None,
                compression_ratio=None,
                duration_seconds=round(duration, 3),
                segments_count=1 if text else 0,
                warnings=warnings,
            )
            return TranscriptionResult(text=text, metadata=metadata, warnings=warnings)
        except STTUnavailableError:
            raise
        except Exception as exc:
            raise STTProcessingError(
                "STT_INFERENCE_FAILED",
                f"Speech recognition failed during inference: {exc}",
            ) from exc
