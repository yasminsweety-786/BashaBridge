"""Pytest fixtures providing an isolated SQLite database per test."""

from __future__ import annotations

import io
import math
import struct
import sys
import wave
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

TESTS_DIR = Path(__file__).resolve().parent
BACKEND_DIR = TESTS_DIR.parent
PROJECT_ROOT = BACKEND_DIR.parent
for p in (str(TESTS_DIR), str(BACKEND_DIR), str(PROJECT_ROOT)):
    if p not in sys.path:
        sys.path.insert(0, p)

from app.config import get_settings, reset_settings_cache
from app.database import init_db
from app.main import create_app
from app.services.stt.factory import reset_recognizer_cache


@pytest.fixture()
def isolated_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    db_path = tmp_path / "test_bhashabridge.db"
    monkeypatch.setenv("DATABASE_PATH", str(db_path))
    monkeypatch.setenv("STT_PROVIDER", "disabled")
    monkeypatch.setenv("CONFIDENCE_AUTO_CONFIRM_THRESHOLD", "0.65")
    reset_settings_cache()
    reset_recognizer_cache()
    init_db(db_path, seed_demo_orders=True)
    yield get_settings()
    reset_settings_cache()
    reset_recognizer_cache()


@pytest.fixture()
def client(isolated_env):
    app = create_app()
    with TestClient(app) as c:
        yield c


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
