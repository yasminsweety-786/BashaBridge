"""Unit tests for audio validation, quality checks, denoising, and STT failure handling."""

from __future__ import annotations

import pytest

from app.services.audio_processor import AudioValidationError, validate_and_process_audio
from app.services.stt.base import STTUnavailableError
from app.services.stt.factory import get_speech_recognizer
from audio_helpers import make_wav_bytes


def test_valid_wav_passes_and_applies_denoise(isolated_env):
    wav = make_wav_bytes(duration_sec=1.5, amplitude=0.35)
    processed = validate_and_process_audio(wav, "sample.wav", "audio/wav", isolated_env)
    assert processed.sample_rate == 16000
    assert processed.quality.is_acceptable is True
    assert processed.quality.original_format == "wav"
    assert processed.quality.duration_seconds == pytest.approx(1.5, abs=0.05)
    assert processed.quality.denoise_applied is True


def test_empty_audio_bytes_rejected(isolated_env):
    with pytest.raises(AudioValidationError) as exc:
        validate_and_process_audio(b"", "empty.wav", "audio/wav", isolated_env)
    assert exc.value.error_code == "EMPTY_FILE"


def test_unsupported_extension_and_bad_header_rejected(isolated_env):
    with pytest.raises(AudioValidationError) as exc:
        validate_and_process_audio(b"not audio", "notes.txt", "text/plain", isolated_env)
    assert exc.value.error_code == "UNSUPPORTED_FORMAT"

    with pytest.raises(AudioValidationError) as exc2:
        validate_and_process_audio(b"RIFF0000FAKE_PAYLOAD", "fake.wav", "audio/wav", isolated_env)
    assert exc2.value.error_code == "INVALID_AUDIO_FORMAT"


def test_silent_and_too_short_audio_flagged_unacceptable(isolated_env):
    silent = make_wav_bytes(duration_sec=1.2, amplitude=0.0)
    res_silent = validate_and_process_audio(silent, "silent.wav", "audio/wav", isolated_env)
    assert res_silent.quality.is_acceptable is False
    assert any("silent" in i.lower() for i in res_silent.quality.issues)

    short = make_wav_bytes(duration_sec=0.2, amplitude=0.4)
    res_short = validate_and_process_audio(short, "short.wav", "audio/wav", isolated_env)
    assert res_short.quality.is_acceptable is False
    assert any("short" in i.lower() for i in res_short.quality.issues)


def test_clipping_detected(isolated_env):
    clipped = make_wav_bytes(duration_sec=1.0, amplitude=1.0)
    res = validate_and_process_audio(clipped, "loud.wav", "audio/wav", isolated_env)
    assert any("clipping" in i.lower() for i in res.quality.issues)


def test_disabled_stt_never_fabricates_transcript(isolated_env):
    wav = make_wav_bytes(duration_sec=1.0, amplitude=0.35)
    processed = validate_and_process_audio(wav, "voice.wav", "audio/wav", isolated_env)
    rec = get_speech_recognizer(isolated_env)
    with pytest.raises(STTUnavailableError):
        rec.transcribe(processed.waveform, processed.sample_rate)
