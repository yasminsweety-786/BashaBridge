"""Tests for session-scoped context management, corrections, isolation, and multi-intent."""

from __future__ import annotations

from app.schemas import IntentType, RequestStatus
from app.services.request_service import process_text_pipeline


def test_context_slot_filling_and_correction(isolated_env):
    sid = "sess-appt-1"
    # Turn 1: missing time
    r1 = process_text_pipeline("Tomorrow appointment book cheyyali.", session_id=sid, settings=isolated_env)
    req1 = r1.requests[0]
    assert req1.intent == IntentType.BOOK_APPOINTMENT
    assert req1.status == RequestStatus.NEEDS_CLARIFICATION
    assert "time" in req1.missing_entities

    # Turn 2: follow-up supplies time -> associates with pending appointment
    r2 = process_text_pipeline("10 AM", session_id=sid, settings=isolated_env)
    req2 = r2.requests[0]
    assert req2.request_id == req1.request_id
    assert req2.context_applied is True
    assert req2.entities["time"] == "10:00 AM"
    assert req2.status == RequestStatus.AWAITING_CONFIRMATION

    # Turn 3: correction changes date
    r3 = process_text_pipeline("Actually change date to 2027-01-15", session_id=sid, settings=isolated_env)
    req3 = r3.requests[0]
    assert req3.request_id == req1.request_id
    assert req3.entities["date"] == "2027-01-15"
    assert req3.entities["time"] == "10:00 AM"


def test_context_does_not_leak_across_sessions(isolated_env):
    # Session A starts an incomplete appointment
    r_a = process_text_pipeline("Tomorrow appointment book cheyyali.", session_id="session-A", settings=isolated_env)
    assert r_a.requests[0].status == RequestStatus.NEEDS_CLARIFICATION

    # Session B sends "10 AM" -> must NOT mutate Session A's appointment
    r_b = process_text_pipeline("10 AM", session_id="session-B", settings=isolated_env)
    assert r_b.requests[0].request_id != r_a.requests[0].request_id
    assert r_b.requests[0].context_applied is False
    assert r_b.requests[0].intent == IntentType.UNKNOWN


def test_ambiguous_correction_asks_for_disambiguation(isolated_env):
    sid = "sess-multi-pending"
    # Create two separate pending appointments in the same session
    process_text_pipeline("Tomorrow appointment book cheyyali.", session_id=sid, settings=isolated_env)
    process_text_pipeline("2027-02-10 appointment book cheyyali.", session_id=sid, settings=isolated_env)

    # Now send a bare correction "change time to 11 AM"
    r3 = process_text_pipeline("change time to 11 AM", session_id=sid, settings=isolated_env)
    assert r3.requests[0].status == RequestStatus.NEEDS_CLARIFICATION
    assert "multiple pending requests" in (r3.requests[0].clarification_prompt or "").lower()


def test_multi_intent_creates_two_distinct_requests(isolated_env):
    resp = process_text_pipeline(
        "Appointment book cheyyali tomorrow 10 AM ki and order ORD-1001 status kuda check cheyyali.",
        session_id="sess-multi",
        settings=isolated_env,
    )
    assert resp.is_multi_intent is True
    assert len(resp.requests) == 2
    assert resp.requests[0].intent == IntentType.BOOK_APPOINTMENT
    assert resp.requests[0].entities["time"] == "10:00 AM"
    assert "order_id" not in resp.requests[0].entities
    assert resp.requests[1].intent == IntentType.CHECK_ORDER_STATUS
    assert resp.requests[1].entities["order_id"] == "ORD-1001"
