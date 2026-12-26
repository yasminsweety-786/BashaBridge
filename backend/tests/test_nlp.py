"""Unit tests for Telugu-English normalization, intent detection, entity extraction, and confidence."""

from __future__ import annotations

from datetime import date, timedelta

from app.schemas import IntentType
from app.services.nlp.confidence import compute_confidence
from app.services.nlp.entity_extractor import extract_entities, validate_entity_overrides
from app.services.nlp.intent_detector import detect_intent
from app.services.nlp.multi_intent import split_multi_intent
from app.services.nlp.normalizer import normalize_text
from evaluation.metrics import compute_entity_metrics, compute_intent_metrics, compute_wer


def test_normalizer_roman_and_telugu_script():
    res1 = normalize_text("Naaku repu 10 AM ki apointment book cheyyali.")
    assert "tomorrow" in res1.normalized_text
    assert "appointment" in res1.normalized_text
    assert res1.detected_script == "roman"

    res2 = normalize_text("రేపు అపాయింట్‌మెంట్ బుక్ చేయాలి")
    assert "tomorrow" in res2.normalized_text
    assert "appointment" in res2.normalized_text
    assert res2.detected_script == "telugu"


def test_intent_detection_supported_and_unknown():
    cases = [
        ("Naaku tomorrow 10 AM ki appointment book cheyyali", IntentType.BOOK_APPOINTMENT),
        ("My order ORD-1001 status enti?", IntentType.CHECK_ORDER_STATUS),
        ("Complaint register cheyyandi delivery late ayindi", IntentType.REGISTER_COMPLAINT),
        ("What is the weather in Hyderabad today?", IntentType.UNKNOWN),
        ("Tell me a funny joke anna", IntentType.UNKNOWN),
        ("random gibberish words xyz", IntentType.UNKNOWN),
    ]
    for text, expected in cases:
        norm = normalize_text(text)
        pred = detect_intent(norm.normalized_text)
        assert pred.intent == expected, f"Failed for '{text}': got {pred.intent} ({pred.raw_scores})"


def test_entity_extraction_never_invents_missing_slots():
    today = date(2027, 1, 9)
    # Full appointment
    t1 = "Naaku tomorrow 10 AM ki Dr. Rao appointment book cheyyali"
    r1 = extract_entities(IntentType.BOOK_APPOINTMENT, t1, normalize_text(t1).normalized_text, ref_date=today)
    assert r1.entities["date"] == (today + timedelta(days=1)).isoformat()
    assert r1.entities["time"] == "10:00 AM"
    assert r1.entities["service_or_person"] == "Dr. Rao"
    assert r1.missing_entities == []

    # Missing time must stay missing
    t2 = "Tomorrow appointment book cheyyali"
    r2 = extract_entities(IntentType.BOOK_APPOINTMENT, t2, normalize_text(t2).normalized_text, ref_date=today)
    assert r2.entities["date"] == (today + timedelta(days=1)).isoformat()
    assert "time" not in r2.entities
    assert "time" in r2.missing_entities

    # Ambiguous hour without AM/PM must NOT guess AM or PM
    t3 = "Repu 10 ki appointment book cheyyali"
    r3 = extract_entities(IntentType.BOOK_APPOINTMENT, t3, normalize_text(t3).normalized_text, ref_date=today)
    assert "time" in r3.missing_entities
    assert any("AM/PM" in err for err in r3.validation_errors)

    # Invalid calendar date rejected
    t4 = "Appointment book cheyyali on 2027-02-30 at 10 AM"
    r4 = extract_entities(IntentType.BOOK_APPOINTMENT, t4, normalize_text(t4).normalized_text, ref_date=today)
    assert "date" in r4.missing_entities
    assert r4.validation_errors


def test_order_and_complaint_entity_extraction():
    t1 = "My order ORD-1001 status enti?"
    r1 = extract_entities(IntentType.CHECK_ORDER_STATUS, t1, normalize_text(t1).normalized_text)
    assert r1.entities["order_id"] == "ORD-1001"
    assert r1.missing_entities == []

    # Missing order id must remain missing
    t2 = "My order status enti?"
    r2 = extract_entities(IntentType.CHECK_ORDER_STATUS, t2, normalize_text(t2).normalized_text)
    assert "order_id" in r2.missing_entities

    # Complaint without description must remain missing
    t3 = "Complaint register cheyyandi"
    r3 = extract_entities(IntentType.REGISTER_COMPLAINT, t3, normalize_text(t3).normalized_text)
    assert "complaint_description" in r3.missing_entities

    # Complaint with description & order id
    t4 = "Complaint register cheyyandi order ORD-1005 damaged item received"
    r4 = extract_entities(IntentType.REGISTER_COMPLAINT, t4, normalize_text(t4).normalized_text)
    assert r4.entities["order_id"] == "ORD-1005"
    assert "damaged" in r4.entities["complaint_description"].lower()
    assert r4.entities["category"] == "damaged_item"
    assert r4.missing_entities == []


def test_multi_intent_splitting_keeps_entities_separate():
    text = "Tomorrow 10 AM ki appointment book cheyyali and order ORD-1002 status kuda check cheyyali"
    split = split_multi_intent(text)
    assert split.is_multi_intent is True
    assert len(split.clauses) == 2

    c1, c2 = split.clauses
    e1 = extract_entities(IntentType.BOOK_APPOINTMENT, c1, normalize_text(c1).normalized_text)
    e2 = extract_entities(IntentType.CHECK_ORDER_STATUS, c2, normalize_text(c2).normalized_text)
    assert "order_id" not in e1.entities
    assert e2.entities["order_id"] == "ORD-1002"
    assert "time" not in e2.entities


def test_confidence_scoring_is_uncalibrated_and_caps_unknown(isolated_env):
    cb_unknown = compute_confidence(
        intent=IntentType.UNKNOWN,
        intent_score=0.25,
        missing_entities=[],
        is_ambiguous=False,
        validation_errors=[],
        settings=isolated_env,
    )
    assert cb_unknown.is_calibrated is False
    assert cb_unknown.final_score <= 0.35

    cb_ok = compute_confidence(
        intent=IntentType.BOOK_APPOINTMENT,
        intent_score=0.88,
        missing_entities=[],
        is_ambiguous=False,
        validation_errors=[],
        settings=isolated_env,
    )
    assert cb_ok.final_score >= isolated_env.confidence_auto_confirm_threshold


def test_validate_entity_overrides():
    merged, details, missing, errors = validate_entity_overrides(
        IntentType.BOOK_APPOINTMENT,
        {"date": "2027-01-10"},
        {"time": "10:30 AM"},
    )
    assert merged["date"] == "2027-01-10"
    assert merged["time"] == "10:30 AM"
    assert missing == []
    assert errors == []


def test_evaluation_metrics_functions():
    assert compute_wer(["hello world"], ["hello world"]) == 0.0
    assert compute_wer(["naaku tomorrow appointment"], ["naaku appointment"]) == round(1 / 3, 4)

    im = compute_intent_metrics(
        ["BOOK_APPOINTMENT", "CHECK_ORDER_STATUS", "UNKNOWN"],
        ["BOOK_APPOINTMENT", "CHECK_ORDER_STATUS", "BOOK_APPOINTMENT"],
    )
    assert im["accuracy"] == round(2 / 3, 4)

    em = compute_entity_metrics(
        [{"order_id": "ORD-1001"}, {"date": "2027-01-10", "time": "10:00 AM"}],
        [{"order_id": "ORD-1001"}, {"date": "2027-01-10"}],
    )
    assert em["micro_precision"] == 1.0
    assert em["micro_recall"] == round(2 / 3, 4)
