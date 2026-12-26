"""Session-scoped context management for follow-ups and corrections.

Guarantees:
- Context is strictly isolated by `session_id`.
- Context expires after configurable TTL (`SESSION_CONTEXT_TTL_MINUTES`).
- Only stores minimal pending state needed to resolve active requests.
- Ambiguous corrections across multiple pending requests ask for disambiguation.
"""

from __future__ import annotations

import json
import re
import sqlite3
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from app.database import utc_now_iso
from app.schemas import IntentType
from app.services.nlp.entity_extractor import (
    extract_date,
    extract_order_id,
    extract_service_or_person,
    extract_time,
)
from app.services.nlp.intent_detector import detect_intent
from app.services.nlp.normalizer import normalize_text

CORRECTION_RE = re.compile(
    r"\b(change|update|modify|actually|instead|not|wrong|correct|make\s+it|switch|shift|reschedule|marchu|marchi|marchandi)\b",
    flags=re.IGNORECASE,
)

AFFIRMATIVE_CONFIRM_RE = re.compile(
    r"^\s*(?:yes|yep|yeah|yup|sure|ok|okay|confirm|confirmed|go\s+ahead|proceed|do\s+it|book\s+it|submit\s+it|save\s+it|please\s+confirm|avunu|avnu|sare|ha|haa|correct|right|looks\s+good|fine)(?:\s+(?:please|confirm|proceed|book|submit|cheyyandi|cheyyi|cheyandi|andi|anna))?\s*[.!]*\s*$",
    flags=re.IGNORECASE,
)

NEGATIVE_CANCEL_RE = re.compile(
    r"^\s*(?:no|nope|nah|cancel|stop|abort|don'?t|dont|never\s*mind|voddu|vaddu|oddu|vaddhu|cancel\s+cheyyi|cancel\s+cheyyandi|cancel\s+it)(?:\s+(?:please|thanks|thank\s+you|andi))?\s*[.!]*\s*$",
    flags=re.IGNORECASE,
)

# Bare time/AM/PM reply when prior turn asked "Did you mean AM or PM?"
AMPM_ONLY_RE = re.compile(r"^\s*(a\.?m\.?|p\.?m\.?|morning|podunna|afternoon|madhyanam|evening|sayantram|night|ratri)\s*[.!]*\s*$", flags=re.IGNORECASE)


def is_affirmative_reply(text: str) -> bool:
    return bool(AFFIRMATIVE_CONFIRM_RE.match((text or "").strip()))


def is_negative_reply(text: str) -> bool:
    return bool(NEGATIVE_CANCEL_RE.match((text or "").strip()))


@dataclass
class SessionContextState:
    session_id: str
    active_request_id: Optional[str] = None
    pending_intent: Optional[IntentType] = None
    pending_slots: Dict[str, Any] = field(default_factory=dict)
    candidate_request_ids: List[str] = field(default_factory=list)
    last_turn_summary: Optional[str] = None
    updated_at: Optional[str] = None
    expires_at: Optional[str] = None


def _is_expired(expires_at_iso: Optional[str]) -> bool:
    if not expires_at_iso:
        return True
    try:
        dt = datetime.fromisoformat(expires_at_iso)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return datetime.now(timezone.utc) >= dt
    except ValueError:
        return True


def load_session_context(conn: sqlite3.Connection, session_id: str) -> Optional[SessionContextState]:
    row = conn.execute(
        "SELECT * FROM session_context WHERE session_id = ?",
        (session_id,),
    ).fetchone()
    if not row:
        return None
    if _is_expired(row["expires_at"]):
        conn.execute("DELETE FROM session_context WHERE session_id = ?", (session_id,))
        return None

    intent_val = IntentType(row["pending_intent"]) if row["pending_intent"] else None
    return SessionContextState(
        session_id=row["session_id"],
        active_request_id=row["active_request_id"],
        pending_intent=intent_val,
        pending_slots=json.loads(row["pending_slots_json"] or "{}"),
        candidate_request_ids=json.loads(row["candidate_request_ids_json"] or "[]"),
        last_turn_summary=row["last_turn_summary"],
        updated_at=row["updated_at"],
        expires_at=row["expires_at"],
    )


def save_session_context(
    conn: sqlite3.Connection,
    session_id: str,
    active_request_id: Optional[str],
    pending_intent: Optional[IntentType],
    pending_slots: Dict[str, Any],
    candidate_request_ids: List[str],
    summary: str,
    ttl_minutes: int = 30,
) -> None:
    now = datetime.now(timezone.utc).replace(microsecond=0)
    expires = now + timedelta(minutes=ttl_minutes)
    conn.execute(
        """
        INSERT INTO session_context (
            session_id, active_request_id, pending_intent, pending_slots_json,
            candidate_request_ids_json, last_turn_summary, updated_at, expires_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(session_id) DO UPDATE SET
            active_request_id = excluded.active_request_id,
            pending_intent = excluded.pending_intent,
            pending_slots_json = excluded.pending_slots_json,
            candidate_request_ids_json = excluded.candidate_request_ids_json,
            last_turn_summary = excluded.last_turn_summary,
            updated_at = excluded.updated_at,
            expires_at = excluded.expires_at
        """,
        (
            session_id,
            active_request_id,
            pending_intent.value if pending_intent else None,
            json.dumps(pending_slots),
            json.dumps(candidate_request_ids),
            summary[:300],
            now.isoformat(),
            expires.isoformat(),
        ),
    )


def clear_session_context(conn: sqlite3.Connection, session_id: str) -> None:
    conn.execute("DELETE FROM session_context WHERE session_id = ?", (session_id,))


def remove_request_from_context(conn: sqlite3.Connection, session_id: str, request_id: str) -> None:
    ctx = load_session_context(conn, session_id)
    if not ctx:
        return
    remaining = [rid for rid in ctx.candidate_request_ids if rid != request_id]
    if ctx.active_request_id == request_id:
        if not remaining:
            clear_session_context(conn, session_id)
            return
        # Keep remaining candidates without guessing a new active intent
        save_session_context(
            conn,
            session_id=session_id,
            active_request_id=remaining[0],
            pending_intent=None,
            pending_slots={},
            candidate_request_ids=remaining,
            summary=f"Request {request_id} closed; {len(remaining)} pending request(s) remain.",
        )
    elif remaining != ctx.candidate_request_ids:
        save_session_context(
            conn,
            session_id=session_id,
            active_request_id=ctx.active_request_id,
            pending_intent=ctx.pending_intent,
            pending_slots=ctx.pending_slots,
            candidate_request_ids=remaining,
            summary=ctx.last_turn_summary or "",
        )


def list_pending_requests_for_session(conn: sqlite3.Connection, session_id: str) -> List[sqlite3.Row]:
    return conn.execute(
        """
        SELECT id, detected_intent, status, missing_entities_json, created_at
        FROM requests
        WHERE session_id = ?
          AND status IN ('NEEDS_CLARIFICATION', 'AWAITING_CONFIRMATION')
        ORDER BY updated_at DESC
        LIMIT 5
        """,
        (session_id,),
    ).fetchall()


@dataclass
class ContextMatchResult:
    matched_request_id: Optional[str] = None
    matched_intent: Optional[IntentType] = None
    entity_updates: Dict[str, Any] = field(default_factory=dict)
    is_correction: bool = False
    is_confirmation: bool = False
    is_cancellation: bool = False
    needs_disambiguation: bool = False
    disambiguation_prompt: Optional[str] = None
    note: Optional[str] = None


def evaluate_context_followup(
    conn: sqlite3.Connection,
    session_id: str,
    raw_text: str,
    normalized_text: str,
) -> ContextMatchResult:
    """Determine whether input confirms, cancels, fills slots, or corrects a pending request in this session."""
    ctx = load_session_context(conn, session_id)
    pending_rows = list_pending_requests_for_session(conn, session_id)
    # 0. Check if we are waiting for a clarification answer on an ambiguous ticket or booking type
    # (e.g., User: "Naaku oka ticket book cheyyali" -> Bot: "Which ticket?" -> User: "Train ticket")
    if ctx and ctx.pending_slots.get("_clarify_category") in {"generic_ticket", "ambiguous_booking"}:
        clear_session_context(conn, session_id)
        # No mutation needed; let the main pipeline classify the reply cleanly —
        # for bare "train", "bus", "flight", "movie", "hotel", "cab", detect_intent already gives the exact honest message!
        # And for "doctor appointment" or "appointment", detect_intent starts BOOK_APPOINTMENT and asks for the date!
        return ContextMatchResult()

    if not pending_rows:
        return ContextMatchResult()

    active_row = None
    if ctx and ctx.active_request_id:
        for r in pending_rows:
            if r["id"] == ctx.active_request_id:
                active_row = r
                break
    if active_row is None:
        active_row = pending_rows[0]

    active_missing = json.loads(active_row["missing_entities_json"] or "[]")
    active_intent = IntentType(active_row["detected_intent"])

    # 1. Conversational confirmation ("Yes", "Avunu", "Sare", "Confirm", "OK")
    if is_affirmative_reply(raw_text) or is_affirmative_reply(normalized_text):
        awaiting = [r for r in pending_rows if r["status"] == "AWAITING_CONFIRMATION"]
        if len(awaiting) == 1:
            t_row = awaiting[0]
            return ContextMatchResult(
                matched_request_id=t_row["id"],
                matched_intent=IntentType(t_row["detected_intent"]),
                is_confirmation=True,
                note=f"Confirmed {t_row['detected_intent']} request ({t_row['id'][:8]}).",
            )
        if active_row["status"] == "AWAITING_CONFIRMATION":
            return ContextMatchResult(
                matched_request_id=active_row["id"],
                matched_intent=active_intent,
                is_confirmation=True,
                note=f"Confirmed {active_intent.value} request ({active_row['id'][:8]}).",
            )
        if len(awaiting) > 1:
            options = ", ".join(f"{r['detected_intent']} ({r['id'][:8]})" for r in awaiting[:3])
            return ContextMatchResult(
                needs_disambiguation=True,
                disambiguation_prompt=f"I have multiple requests waiting for confirmation: {options}. Please click Confirm on the one you want to execute.",
                note="Multiple requests await confirmation.",
            )

    # 2. Conversational cancellation ("No", "Voddu", "Cancel")
    if is_negative_reply(raw_text) or is_negative_reply(normalized_text):
        return ContextMatchResult(
            matched_request_id=active_row["id"],
            matched_intent=active_intent,
            is_cancellation=True,
            note=f"Cancelled pending {active_intent.value} request ({active_row['id'][:8]}).",
        )

    # 3. Bare "AM" / "PM" / "morning" / "evening" reply completing a previously ambiguous time!
    m_ampm = AMPM_ONLY_RE.match(raw_text.strip())
    if m_ampm and active_intent == IntentType.BOOK_APPOINTMENT and "time" in active_missing:
        ent_row = conn.execute(
            "SELECT entity_value FROM extracted_entities WHERE request_id = ? AND entity_type = 'time'",
            (active_row["id"],),
        ).fetchone()
        if ent_row:
            hour_match = re.search(r"(\d{1,2}(?::\d{2})?)", str(ent_row["entity_value"]))
            if hour_match:
                token = m_ampm.group(1).lower().replace(".", "")
                suffix = "AM" if token in {"am", "morning", "podunna"} else "PM"
                parsed_t = extract_time(f"{hour_match.group(1)} {suffix}", f"{hour_match.group(1)} {suffix.lower()}")
                if parsed_t and parsed_t.is_valid:
                    return ContextMatchResult(
                        matched_request_id=active_row["id"],
                        matched_intent=active_intent,
                        entity_updates={"time": parsed_t.normalized_value},
                        is_correction=False,
                        note=f"Resolved ambiguous time to {parsed_t.normalized_value}.",
                    )

    # Run independent intent detection to avoid hijacking a brand-new full command or unsupported request
    new_pred = detect_intent(normalized_text)
    if new_pred.unsupported_category and new_pred.unsupported_category != "unclear":
        # Never swallow "Train ticket book cheyyali", greetings, or "Naaku oka help kavali" into a pending appointment!
        return ContextMatchResult()

    is_correction = bool(CORRECTION_RE.search(normalized_text) or CORRECTION_RE.search(raw_text))

    # Extract candidate slot values from this short follow-up / correction
    d = extract_date(raw_text, normalized_text)
    t = extract_time(raw_text, normalized_text)
    oid = extract_order_id(raw_text)
    svc = extract_service_or_person(raw_text)

    updates: Dict[str, Any] = {}
    if d and d.is_valid:
        updates["date"] = d.normalized_value
    elif d and not d.is_valid:
        updates["date"] = d.entity_value
    if t and t.is_valid:
        updates["time"] = t.normalized_value
    elif t and not t.is_valid:
        updates["time"] = t.entity_value
    if oid:
        updates["order_id"] = oid.normalized_value if oid.is_valid else oid.entity_value
    if svc:
        updates["service_or_person"] = svc.normalized_value or svc.entity_value

    # If the user clearly started a brand-new request (strong intent keyword, NOT correction)
    if new_pred.intent != IntentType.UNKNOWN and new_pred.score >= 0.48 and not is_correction:
        return ContextMatchResult()

    # Check if input is a complaint description reply when active request needs complaint_description
    is_complaint_reply = (
        active_intent == IntentType.REGISTER_COMPLAINT
        and "complaint_description" in active_missing
        and new_pred.intent == IntentType.UNKNOWN
        and len(raw_text.strip()) >= 4
        and not updates
    )
    if is_complaint_reply:
        return ContextMatchResult(
            matched_request_id=active_row["id"],
            matched_intent=active_intent,
            entity_updates={"complaint_description": raw_text.strip()},
            is_correction=False,
            note="Attached complaint description to your pending complaint request.",
        )

    if not updates:
        return ContextMatchResult()

    # Match update against pending requests in this session
    matching_rows = []
    for row in pending_rows:
        row_intent = IntentType(row["detected_intent"])
        if row_intent == IntentType.BOOK_APPOINTMENT and any(k in updates for k in ("date", "time", "service_or_person")):
            matching_rows.append(row)
        elif row_intent == IntentType.CHECK_ORDER_STATUS and "order_id" in updates:
            matching_rows.append(row)
        elif row_intent == IntentType.REGISTER_COMPLAINT and "order_id" in updates:
            matching_rows.append(row)

    # If the active pending request clearly matches & has a missing slot being filled right now,
    # prefer it over older unrelated stale requests ONLY when there's a single active slot-fill!
    if len(matching_rows) > 1:
        if new_pred.intent != IntentType.UNKNOWN:
            narrowed = [r for r in matching_rows if IntentType(r["detected_intent"]) == new_pred.intent]
            if len(narrowed) == 1:
                matching_rows = narrowed
        elif not is_correction:
            # Prefer active_row if user is literally answering the active question we just asked
            fills_active = any(k in active_missing for k in updates)
            other_fill = any(
                any(k in json.loads(r["missing_entities_json"] or "[]") for k in updates)
                for r in matching_rows
                if r["id"] != active_row["id"]
            )
            if fills_active and not other_fill:
                matching_rows = [active_row]

    if len(matching_rows) > 1:
        options = ", ".join(
            f"{r['detected_intent']} ({r['id'][:8]})" for r in matching_rows[:3]
        )
        return ContextMatchResult(
            needs_disambiguation=True,
            disambiguation_prompt=(
                f"Your update ({', '.join(updates.keys())}) could apply to multiple pending requests: "
                f"{options}. Please clarify which request you want to update."
            ),
            note="Multiple pending requests could match this update.",
        )

    if len(matching_rows) == 1:
        target = matching_rows[0]
        target_intent = IntentType(target["detected_intent"])
        target_missing = json.loads(target["missing_entities_json"] or "[]")
        fills_missing = any(k in target_missing for k in updates)
        if not is_correction and not fills_missing and new_pred.intent != IntentType.UNKNOWN:
            return ContextMatchResult()
        if not is_correction and not fills_missing and target["status"] == "AWAITING_CONFIRMATION":
            is_correction = True

        action_word = "Updated" if is_correction else "Added"
        slot_desc = ", ".join(f"{k}={v}" for k, v in updates.items())
        return ContextMatchResult(
            matched_request_id=target["id"],
            matched_intent=target_intent,
            entity_updates=updates,
            is_correction=is_correction,
            note=f"{action_word} {slot_desc} on pending {target_intent.value} request ({target['id'][:8]}).",
        )

    return ContextMatchResult()
