"""Verification tests for repaired conversational flows, Tenglish, noise handling, and DB failures."""

from __future__ import annotations

import io
import math
import sqlite3
import struct
import wave
from unittest.mock import patch

import numpy as np

from app.schemas import IntentType, RequestStatus
from app.services.audio_processor import validate_and_process_audio
from app.services.request_service import process_text_pipeline


def _make_speech_like_wav(
    duration_sec: float = 2.0,
    sr: int = 16000,
    speech_amp: float = 0.04,
    noise_amp: float = 0.001,
) -> bytes:
    """Create a deterministic modulated tone with quiet gaps + noise floor (mimics speech envelope)."""
    rng = np.random.default_rng(42)
    n = int(duration_sec * sr)
    t = np.arange(n, dtype=np.float32) / sr
    # Alternate speech bursts and pauses so SNR reflects real speech dynamics
    envelope = ((np.sin(2.0 * np.pi * 1.5 * t) > 0.0).astype(np.float32))
    sig = speech_amp * envelope * (
        0.6 * np.sin(2.0 * np.pi * 220.0 * t) + 0.4 * np.sin(2.0 * np.pi * 520.0 * t)
    )
    noise = noise_amp * rng.standard_normal(n).astype(np.float32)
    pcm = np.clip((sig + noise) * 32767.0, -32768, 32767).astype("<i2")

    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(pcm.tobytes())
    return buf.getvalue()


def _make_flat_noise_wav(duration_sec: float = 2.0, sr: int = 16000, noise_amp: float = 0.08) -> bytes:
    rng = np.random.default_rng(7)
    n = int(duration_sec * sr)
    noise = noise_amp * rng.standard_normal(n).astype(np.float32)
    pcm = np.clip(noise * 32767.0, -32768, 32767).astype("<i2")
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(pcm.tobytes())
    return buf.getvalue()


def test_full_single_question_conversation_and_yes_confirmation(client):
    sid = "conv-full-1"

    # Turn 1: missing date AND time -> must ask ONLY for date first
    r1 = client.post(
        "/api/requests/process-text",
        json={"text": "Naaku appointment book cheyyali.", "session_id": sid},
    )
    assert r1.status_code == 200
    b1 = r1.json()
    req1 = b1["requests"][0]
    assert req1["intent"] == "BOOK_APPOINTMENT"
    assert req1["status"] == "NEEDS_CLARIFICATION"
    assert "date" in req1["clarification_prompt"].lower()
    assert "time" not in req1["clarification_prompt"].lower()  # ONE question at a time!

    # Turn 2: reply with date -> remembers appointment, asks ONLY for time
    r2 = client.post(
        "/api/requests/process-text",
        json={"text": "Friday.", "session_id": sid},
    )
    assert r2.status_code == 200
    req2 = r2.json()["requests"][0]
    assert req2["request_id"] == req1["request_id"]
    assert req2["status"] == "NEEDS_CLARIFICATION"
    assert "time" in req2["clarification_prompt"].lower()
    assert "which date" not in req2["clarification_prompt"].lower()

    # Turn 3: reply with time -> asks natural confirmation prompt
    r3 = client.post(
        "/api/requests/process-text",
        json={"text": "10 AM.", "session_id": sid},
    )
    assert r3.status_code == 200
    b3 = r3.json()
    req3 = b3["requests"][0]
    assert req3["request_id"] == req1["request_id"]
    assert req3["status"] == "AWAITING_CONFIRMATION"
    assert "confirm" in (req3["confirmation_prompt"] or "").lower()
    assert "10:00 AM" in (req3["confirmation_prompt"] or "")

    # Turn 4: reply "Yes." -> actually saves to SQLite as local demo appointment!
    r4 = client.post(
        "/api/requests/process-text",
        json={"text": "Yes.", "session_id": sid},
    )
    assert r4.status_code == 200
    b4 = r4.json()
    assert b4["conversation_action"] == "executed"
    assert b4["requests"][0]["status"] == "EXECUTED"
    assert b4["requests"][0]["execution_result"]["is_simulated"] is True
    assert b4["requests"][0]["execution_result"]["integration_status"] == "NOT_CONNECTED"
    assert "local draft saved" in b4["assistant_message"].lower()
    assert "not connected" in b4["assistant_message"].lower()

    apts = client.get("/api/records/appointments").json()["items"]
    assert len(apts) == 1
    assert apts[0]["appointment_time"] == "10:00 AM"


def test_conversational_cancel_and_ampm_resolution(isolated_env):
    sid = "conv-ampm"
    # Ambiguous hour without AM/PM
    r1 = process_text_pipeline("Repu 10 ki appointment book cheyyali.", session_id=sid, settings=isolated_env)
    assert r1.requests[0].status == RequestStatus.NEEDS_CLARIFICATION
    assert "am or pm" in (r1.requests[0].clarification_prompt or "").lower()

    # Reply with just "AM"
    r2 = process_text_pipeline("AM", session_id=sid, settings=isolated_env)
    assert r2.requests[0].entities["time"] == "10:00 AM"
    assert r2.requests[0].status == RequestStatus.AWAITING_CONFIRMATION

    # Reply with Telugu "Voddu" -> cancels cleanly
    r3 = process_text_pipeline("Voddu", session_id=sid, settings=isolated_env)
    assert r3.conversation_action == "cancelled"
    assert r3.requests[0].status == RequestStatus.CANCELLED


def test_unsupported_tenglish_inputs_return_specific_explanations(isolated_env):
    # Delivery address update
    r_addr = process_text_pipeline(
        "Naku delivery address update cheyali.",
        session_id="unsup-1",
        settings=isolated_env,
    )
    assert r_addr.requests[0].intent == IntentType.UNKNOWN
    assert "delivery address" in (r_addr.requests[0].clarification_prompt or "").lower()

    # Train ticket booking must NOT be wrongly forced into BOOK_APPOINTMENT
    r_train = process_text_pipeline(
        "Nakr repu morning 10 AM ki samalakota nunchi vizag ki train ticket book chey",
        session_id="unsup-2",
        settings=isolated_env,
    )
    assert r_train.requests[0].intent == IntentType.UNKNOWN
    assert "ticket" in (r_train.requests[0].clarification_prompt or "").lower()


def test_needs_clarification_always_has_prompt(isolated_env):
    # Bare "booking" without appointment context must NOT be forced into BOOK_APPOINTMENT!
    r = process_text_pipeline("booking", session_id="clar-check", settings=isolated_env)
    req = r.requests[0]
    assert req.intent == IntentType.UNKNOWN
    assert "what would you like to book" in (req.clarification_prompt or "").lower()


def test_generic_book_and_unsupported_domains_never_create_appointments(client):
    unsupported_cases = [
        ("Train ticket book cheyyali.", "train"),
        ("Vizag ki bus ticket book chey.", "bus"),
        ("Flight ticket tomorrow 10 AM ki book cheyyandi.", "flight"),
        ("Movie ticket book chey repu evening.", "movie"),
        ("Hotel room book cheyyali Hyderabad lo.", "hotel"),
        ("Cab book cheyyali airport ki.", "cab"),
        ("I want to book something.", "what would you like to book"),
        ("Naku booking kavali.", "what would you like to book"),
        ("Naaku oka help kavali.", "what would you like help with"),
        ("Namaskaram", "how can i help"),
        ("Hi there", "how can i help"),
        ("Thank you", "welcome"),
    ]
    for idx, (text, expected_keyword) in enumerate(unsupported_cases):
        resp = client.post(
            "/api/requests/process-text",
            json={"text": text, "session_id": f"unsup-dom-{idx}"},
        )
        assert resp.status_code == 200
        req = resp.json()["requests"][0]
        assert req["intent"] == "UNKNOWN", f"Wrongly classified '{text}' as {req['intent']}"
        assert expected_keyword in (req["assistant_message"] or "").lower(), (
            f"Unexpected reply for '{text}': {req['assistant_message']}"
        )

    # Confirm zero false appointments were saved!
    apts = client.get("/api/records/appointments").json()["items"]
    assert len(apts) == 0


def test_mixed_supported_and_unsupported_multi_intent_keeps_separate(isolated_env):
    resp = process_text_pipeline(
        "Naaku tomorrow 10 AM ki appointment book cheyyali and train ticket kuda book cheyyali",
        session_id="mix-multi",
        settings=isolated_env,
    )
    assert resp.is_multi_intent is True
    assert len(resp.requests) == 2
    assert resp.requests[0].intent == IntentType.BOOK_APPOINTMENT
    assert resp.requests[1].intent == IntentType.UNKNOWN
    assert "train" in (resp.requests[1].clarification_prompt or "").lower()


def test_unrelated_request_does_not_corrupt_pending_appointment(isolated_env):
    sid = "sep-ctx"
    r1 = process_text_pipeline("Naaku appointment book cheyyali.", session_id=sid, settings=isolated_env)
    appt_id = r1.requests[0].request_id

    # User asks something unrelated in between
    r2 = process_text_pipeline("Train ticket book cheyyali.", session_id=sid, settings=isolated_env)
    assert r2.requests[0].request_id != appt_id
    assert r2.requests[0].intent == IntentType.UNKNOWN
    assert "train" in (r2.requests[0].clarification_prompt or "").lower()

    # Now user supplies date -> must still attach to the pending appointment!
    r3 = process_text_pipeline("Tomorrow.", session_id=sid, settings=isolated_env)
    assert r3.requests[0].request_id == appt_id
    assert r3.requests[0].intent == IntentType.BOOK_APPOINTMENT
    assert "time" in (r3.requests[0].clarification_prompt or "").lower()


def test_tenglish_clarification_style(isolated_env):
    sid = "tenglish-style"
    r1 = process_text_pipeline("Naaku appointment book cheyyali.", session_id=sid, settings=isolated_env)
    assert "date" in (r1.requests[0].clarification_prompt or "").lower()
    assert "kavali" in (r1.requests[0].clarification_prompt or "").lower()

    r2 = process_text_pipeline("Tomorrow.", session_id=sid, settings=isolated_env)
    assert "time" in (r2.requests[0].clarification_prompt or "").lower()
    assert "kavali" in (r2.requests[0].clarification_prompt or "").lower()


def test_ticket_clarification_followup_and_fuzzy_typos(client):
    # Turn 1: vague ticket -> must ask WHICH ticket!
    sid = "ticket-clar-1"
    r1 = client.post(
        "/api/requests/process-text",
        json={"text": "Naaku oka ticket book cheyyali.", "session_id": sid},
    )
    assert r1.status_code == 200
    msg1 = (r1.json()["assistant_message"] or "").lower()
    assert "train" in msg1 and "bus" in msg1 and "flight" in msg1
    assert r1.json()["requests"][0]["intent"] == "UNKNOWN"

    # Turn 2: reply "Train ticket." -> honest unsupported train message
    r2 = client.post(
        "/api/requests/process-text",
        json={"text": "Train ticket.", "session_id": sid},
    )
    assert r2.status_code == 200
    msg2 = (r2.json()["assistant_message"] or "").lower()
    assert "train ticket booking is not currently supported" in msg2
    assert r2.json()["requests"][0]["intent"] == "UNKNOWN"

    # Fuzzy unseen spelling mistakes
    r_typo = client.post(
        "/api/requests/process-text",
        json={"text": "Naaku tomorow 10 AM ki apointmnt book cheyali", "session_id": "typo-1"},
    )
    assert r_typo.status_code == 200
    assert r_typo.json()["requests"][0]["intent"] == "BOOK_APPOINTMENT"
    assert r_typo.json()["requests"][0]["entities"]["time"] == "10:00 AM"

    r_typo_cmp = client.post(
        "/api/requests/process-text",
        json={"text": "compalnt regster cheyandi delivry late", "session_id": "typo-2"},
    )
    assert r_typo_cmp.status_code == 200
    assert r_typo_cmp.json()["requests"][0]["intent"] == "REGISTER_COMPLAINT"

    # Two distinct unclear inputs produce distinct responses (not identical generic paragraph!)
    u1 = client.post("/api/requests/process-text", json={"text": "purple giraffe dancing", "session_id": "u-1"}).json()["assistant_message"]
    u2 = client.post("/api/requests/process-text", json={"text": "quantum toaster humming softly", "session_id": "u-2"}).json()["assistant_message"]
    assert u1 != u2
    assert "purple giraffe" in u1.lower()
    assert "quantum toaster" in u2.lower()


def test_defense_in_depth_executor_blocks_train_ticket_in_appointments(isolated_env):
    from app.database import get_db, utc_now_iso
    from app.services.action_executor import ActionExecutionError, execute_intent_action

    with get_db(isolated_env.database_path) as conn:
        now = utc_now_iso()
        conn.execute(
            """
            INSERT INTO requests (
                id, session_id, input_type, original_input, normalized_text,
                detected_intent, confidence, status, missing_entities_json, created_at, updated_at
            ) VALUES ('forced-train', 's1', 'text', 'samalakota to vizag train ticket book chey',
                      'samalakota to vizag train_ticket book', 'BOOK_APPOINTMENT', 0.9, 'CONFIRMED', '[]', ?, ?)
            """,
            (now, now),
        )
        try:
            execute_intent_action(conn, "forced-train", IntentType.BOOK_APPOINTMENT, {"date": "2026-12-25", "time": "10:00 AM"})
            assert False, "Expected ActionExecutionError for unsupported train ticket!"
        except ActionExecutionError as exc:
            assert exc.error_code == "UNSUPPORTED_BOOKING_TYPE"


def test_tenglish_change_appointment_date_in_context(isolated_env):
    sid = "conv-chg"
    process_text_pipeline("Naaku tomorrow 10 AM ki appointment book cheyyali.", session_id=sid, settings=isolated_env)
    r2 = process_text_pipeline("Naa appointment Friday ki change cheyyi.", session_id=sid, settings=isolated_env)
    assert r2.requests[0].context_applied is True
    assert r2.requests[0].entities["time"] == "10:00 AM"
    assert r2.requests[0].status == RequestStatus.AWAITING_CONFIRMATION


def test_low_volume_recovery_and_noise_detection(isolated_env):
    # Low-volume speech-like WAV should be accepted AND receive gentle gain lift
    quiet_speech = _make_speech_like_wav(duration_sec=2.0, speech_amp=0.02, noise_amp=0.0005)
    res_quiet = validate_and_process_audio(quiet_speech, "quiet.wav", "audio/wav", isolated_env)
    assert res_quiet.quality.is_acceptable is True
    assert res_quiet.quality.is_low_volume is True
    assert res_quiet.quality.gain_applied_db > 0.0
    assert res_quiet.quality.denoise_applied is True

    # Continuous flat loud noise should warn likely_noise_only
    flat_noise = _make_flat_noise_wav(duration_sec=2.0, noise_amp=0.08)
    res_noise = validate_and_process_audio(flat_noise, "noise.wav", "audio/wav", isolated_env)
    assert res_noise.quality.is_likely_noise_only is True
    assert any("noise" in i.lower() for i in res_noise.quality.issues)

    # Slow, soft speech with room noise should STILL be accepted and boosted for Whisper
    soft_slow_speech = _make_speech_like_wav(duration_sec=4.0, speech_amp=0.012, noise_amp=0.004)
    res_slow = validate_and_process_audio(soft_slow_speech, "slow_soft.wav", "audio/wav", isolated_env)
    assert res_slow.quality.is_acceptable is True
    assert res_slow.quality.gain_applied_db > 0.0


def test_whisper_repetition_loop_collapse():
    from app.services.stt.transformers_whisper_provider import _collapse_repetition_loop

    looped = ("I'm going to go see the cat, or open chase. " * 10) + "I'm going to"
    collapsed, had_loop = _collapse_repetition_loop(looped)
    assert had_loop is True
    assert collapsed == "I'm going to go see the cat, or open chase."

    normal = "Naaku tomorrow 10 AM ki appointment book cheyyali."
    unchanged, had_loop2 = _collapse_repetition_loop(normal)
    assert had_loop2 is False
    assert unchanged == normal


def test_database_failure_returns_safe_500_json(client):
    from fastapi.testclient import TestClient
    from app.main import create_app

    # raise_server_exceptions=False verifies the registered sqlite3.Error handler response
    safe_client = TestClient(create_app(), raise_server_exceptions=False)
    with patch("app.services.request_service.get_db", side_effect=sqlite3.OperationalError("disk I/O error")):
        resp = safe_client.post(
            "/api/requests/process-text",
            json={"text": "Naaku tomorrow 10 AM ki appointment book cheyyali.", "session_id": "dbfail"},
        )
    assert resp.status_code == 500
    body = resp.json()
    assert body["error_code"] == "DATABASE_ERROR"
