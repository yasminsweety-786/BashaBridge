"""Shared audio helper utilities for tests (avoids colliding with global `tests` package)."""

from __future__ import annotations

import io
import math
import struct
import wave


def make_wav_bytes(
    duration_sec: float = 1.5,
    sample_rate: int = 16000,
    amplitude: float = 0.4,
    freq_hz: float = 440.0,
) -> bytes:
    """Generate a valid mono 16-bit PCM WAV byte payload for testing."""
    buf = io.BytesIO()
    n_samples = int(duration_sec * sample_rate)
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        frames = bytearray()
        for i in range(n_samples):
            val = amplitude * math.sin(2.0 * math.pi * freq_hz * i / sample_rate)
            sample = max(-32768, min(32767, int(val * 32767)))
            frames.extend(struct.pack("<h", sample))
        wf.writeframes(bytes(frames))
    return buf.getvalue()
