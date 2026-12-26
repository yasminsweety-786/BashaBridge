"""End-to-end API, confirmation, SQLite action, idempotency, audio, and stats tests."""

from __future__ import annotations

from unittest.mock import patch

from app.schemas import STTMetadata
from app.services.stt.base import TranscriptionResult
from audio_helpers import make_wav_bytes


def test_health_and_empty_dashboard(client):
    h = client.get("/api/health")
    assert h.status_code == 200
    body = h.json()
    assert body["database_connected"] is True
    assert body["intent_classifier_type"] == "rule_based_weighted_baseline"

    stats = client.get("/api/dashboard/stats")
    assert stats.status_code == 200
    s = stats.json()
    assert s["total_requests"] == 0
    assert s["executed_requests"] == 0


def test_book_appointment_confirm_and_duplicate_prevention(client):
    r = client.post(
        "/api/requests/process-text",
        json={
            "text": "Naaku 2027-01-10 10 AM ki Dr. Rao appointment book cheyyali.",
            "session_id": "e2e-appt",
        },
    )
    assert r.status_code == 200
    req = r.json()["requests"][0]
    assert req["intent"] == "BOOK_APPOINTMENT"
    assert req["status"] == "AWAITING_CONFIRMATION"
    assert req["entities"]["date"] == "2027-01-10"
    assert req["entities"]["time"] == "10:00 AM"
    req_id = req["request_id"]

    # Confirm requires explicit_confirmation=true
    bad = client.post(f"/api/requests/{req_id}/confirm", json={"explicit_confirmation": False})
    assert bad.status_code == 409

    # First confirmation executes and writes to SQLite appointments table
    c1 = client.post(
        f"/api/requests/{req_id}/confirm",
        json={"explicit_confirmation": True, "idempotency_key": f"key-{req_id}"},
    )
    assert c1.status_code == 200
    exec1 = c1.json()
    assert exec1["status"] == "EXECUTED"
    assert exec1["execution_result"]["duplicate_prevented"] is False

    # Second confirmation must NOT create a duplicate appointment
    c2 = client.post(
        f"/api/requests/{req_id}/confirm",
        json={"explicit_confirmation": True, "idempotency_key": f"key-{req_id}"},
    )
    assert c2.status_code == 200
    assert c2.json()["execution_result"]["duplicate_prevented"] is True

    apts = client.get("/api/records/appointments").json()["items"]
    assert len(apts) == 1
    assert apts[0]["appointment_date"] == "2027-01-10"


def test_order_status_demo_lookup_and_not_found(client):
    r = client.post(
        "/api/requests/process-text",
        json={"text": "My order ORD-1001 status enti?", "session_id": "e2e-ord"},
    )
    req_id = r.json()["requests"][0]["request_id"]
    c = client.post(f"/api/requests/{req_id}/confirm", json={"explicit_confirmation": True})
    assert c.status_code == 200
    res = c.json()["execution_result"]
    assert res["order_found"] is True
    assert res["is_demo_data"] is True
    assert res["order_status"] == "SHIPPED"

    # Unknown order ID reports order_found=False cleanly
    r2 = client.post(
        "/api/requests/process-text",
        json={"text": "My order ORD-9999 status enti?", "session_id": "e2e-ord2"},
    )
    req2 = r2.json()["requests"][0]["request_id"]
    c2 = client.post(f"/api/requests/{req2}/confirm", json={"explicit_confirmation": True})
    assert c2.status_code == 200
    assert c2.json()["execution_result"]["order_found"] is False


def test_complaint_clarify_then_execute_and_cancel(client):
    r = client.post(
        "/api/requests/process-text",
        json={"text": "Complaint register cheyyandi", "session_id": "e2e-cmp"},
    )
    req = r.json()["requests"][0]
    assert req["status"] == "NEEDS_CLARIFICATION"
    assert "complaint_description" in req["missing_entities"]
    req_id = req["request_id"]

    # Attempting to confirm while missing description must fail with 409
    fail = client.post(f"/api/requests/{req_id}/confirm", json={"explicit_confirmation": True})
    assert fail.status_code == 409

    # Clarify with actual issue description
    clar = client.post(
        f"/api/requests/{req_id}/clarify",
        json={"text": "order ORD-1005 delivery chala late ayindi"},
    )
    assert clar.status_code == 200
    assert clar.json()["status"] == "AWAITING_CONFIRMATION"

    # Now confirm & execute
    ok = client.post(f"/api/requests/{req_id}/confirm", json={"explicit_confirmation": True})
    assert ok.status_code == 200
    assert ok.json()["status"] == "EXECUTED"
    assert ok.json()["execution_result"]["ticket_number"].startswith("CMP-")

    # Cancel flow on another request
    r_cancel = client.post(
        "/api/requests/process-text",
        json={"text": "My order ORD-1002 status enti?", "session_id": "e2e-cancel"},
    )
    cancel_id = r_cancel.json()["requests"][0]["request_id"]
    cancelled = client.post(f"/api/requests/{cancel_id}/cancel", json={"reason": "Changed mind"})
    assert cancelled.status_code == 200
    assert cancelled.json()["status"] == "CANCELLED"


def test_audio_endpoint_validation_and_stt_pipeline(client):
    # 1. Invalid format rejected with 400
    bad = client.post(
        "/api/requests/process-audio",
        files={"file": ("bad.txt", b"hello world", "text/plain")},
        data={"session_id": "aud-1"},
    )
    assert bad.status_code == 400

    # 2. Valid audio with disabled STT returns honest 503 (never fabricated text)
    wav = make_wav_bytes(duration_sec=1.2, amplitude=0.35)
    unavail = client.post(
        "/api/requests/process-audio",
        files={"file": ("speech.wav", wav, "audio/wav")},
        data={"session_id": "aud-2"},
    )
    assert unavail.status_code == 503
    assert unavail.json()["detail"]["error_code"] == "STT_DISABLED"

    # 3. Silent audio is intercepted by quality checks before STT
    silent = make_wav_bytes(duration_sec=1.2, amplitude=0.0)
    sil_resp = client.post(
        "/api/requests/process-audio",
        files={"file": ("silent.wav", silent, "audio/wav")},
        data={"session_id": "aud-3"},
    )
    assert sil_resp.status_code == 200
    assert sil_resp.json()["audio_quality"]["is_acceptable"] is False
    assert sil_resp.json()["requests"][0]["status"] == "NEEDS_CLARIFICATION"

    # 4. Audio with mocked real STT adapter flows through shared NLP pipeline
    fake_stt = TranscriptionResult(
        text="My order ORD-1003 status enti?",
        metadata=STTMetadata(
            provider="mock_whisper",
            model_name="test-whisper",
            language_detected="te",
            avg_logprob=-0.25,
            no_speech_prob=0.05,
            duration_seconds=1.2,
            segments_count=1,
        ),
    )
    with patch("app.services.stt.factory.DisabledRecognizer.transcribe", return_value=fake_stt):
        ok = client.post(
            "/api/requests/process-audio",
            files={"file": ("order.wav", wav, "audio/wav")},
            data={"session_id": "aud-4"},
        )
        assert ok.status_code == 200
        body = ok.json()
        assert body["input_type"] == "audio"
        assert body["recognized_transcription"] == "My order ORD-1003 status enti?"
        assert body["requests"][0]["intent"] == "CHECK_ORDER_STATUS"
        assert body["requests"][0]["entities"]["order_id"] == "ORD-1003"


def test_history_analytics_and_error_handling(client):
    client.post(
        "/api/requests/process-text",
        json={"text": "What is the capital of France?", "session_id": "hist-1"},
    )
    r = client.post(
        "/api/requests/process-text",
        json={"text": "My order ORD-1004 status enti?", "session_id": "hist-2"},
    )
    req_id = r.json()["requests"][0]["request_id"]
    client.post(f"/api/requests/{req_id}/confirm", json={"explicit_confirmation": True})

    hist = client.get("/api/requests?intent=CHECK_ORDER_STATUS")
    assert hist.status_code == 200
    assert hist.json()["total"] == 1

    stats = client.get("/api/dashboard/stats").json()
    assert stats["total_requests"] == 2
    assert stats["executed_requests"] == 1
    assert stats["unknown_requests"] == 1

    analytics = client.get("/api/analytics").json()
    assert analytics["total_requests"] == 2
    assert analytics["evaluation_status"].startswith("PENDING_DATASET_COLLECTION")

    # 404 for unknown request id
    assert client.get("/api/requests/does-not-exist").status_code == 404

    # 422 for whitespace-only text
    empty_txt = client.post(
        "/api/requests/process-text",
        json={"text": "   ", "session_id": "hist-3"},
    )
    assert empty_txt.status_code == 422
