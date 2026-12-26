"""Stateful multi-turn task-specific workflow runner backed by SQLite session_context.

Follows the mandatory sequence:
Understand -> Collect Details (one question at a time) -> Validate -> Show Summary
-> Explicit Confirmation -> Real External Adapter Execution (or honest NOT_CONNECTED) -> Verify Result.
"""

from __future__ import annotations

import json
import uuid
from typing import Any, Dict, List, Optional

from app.config import Settings, get_settings
from app.database import get_db
from app.schemas import IntentType
from app.services.commerce_workflows import _extract_biryani_or_food_type, detect_commerce_domain, run_commerce_turn
from app.services.universal_actions import build_official_handoffs, resolve_allowed_site
from app.services.universal_workflows import detect_extended_workflow, run_extended_workflow_turn
from app.services.context_manager import (
    clear_session_context,
    is_affirmative_reply,
    is_negative_reply,
    load_session_context,
    save_session_context,
)
from app.services.integrations.base import IntegrationConnectionStatus
from app.services.integrations.registry import get_integration_adapter
from app.services.nlp.intent_detector import detect_intent
from app.services.nlp.normalizer import is_tenglish_style, normalize_text
from app.services.workflows import (
    WORKFLOWS,
    build_workflow_summary,
    extract_travel_mode,
    extract_workflow_slots,
    get_missing_slot_keys,
    get_next_missing_slot,
)

WF_KEY = "_workflow_state"


def _detect_workflow_type(raw_text: str, normalized_text: str) -> Optional[str]:
    ext = detect_extended_workflow(raw_text, normalized_text)
    if ext:
        return ext
    commerce = detect_commerce_domain(raw_text, normalized_text)
    if commerce:
        return commerce
    if extract_travel_mode(normalized_text) or extract_travel_mode(raw_text):
        return "TRAVEL_BOOKING"
    pred = detect_intent(normalized_text)
    if pred.intent == IntentType.BOOK_APPOINTMENT:
        return "BOOK_APPOINTMENT"
    if pred.intent == IntentType.CHECK_ORDER_STATUS:
        return "CHECK_ORDER_STATUS"
    if pred.intent == IntentType.REGISTER_COMPLAINT:
        return "REGISTER_COMPLAINT"
    return None


def _attach_handoffs(result: Dict[str, Any]) -> Dict[str, Any]:
    """Attach real official web/app handoff links whenever an external API is NOT_CONNECTED."""
    if result.get("handoff_links"):
        return result
    wf_type = result.get("workflow_type")
    integ = result.get("integration_status")
    stage = result.get("stage")
    if wf_type in {"FOOD_ORDER", "GROCERY_ORDER", "SHOPPING_ORDER", "TRAVEL_BOOKING"} and (
        integ == "NOT_CONNECTED" and stage in {"NOT_CONNECTED", "AWAITING_CONFIRMATION"}
    ):
        details = dict(result.get("collected_details") or {})
        if result.get("location"):
            loc = result["location"]
            details["location_label"] = loc.get("address") or ""
        if result.get("cart_items"):
            details["cart_items"] = result["cart_items"]
        links = build_official_handoffs(wf_type, details)
        if links:
            result["handoff_links"] = links
            result["execution_status"] = "OFFICIAL_HANDOFF"
            if "official" not in (result.get("assistant_message") or "").lower():
                result["assistant_message"] = (
                    (result.get("assistant_message") or "")
                    + "\n\nYou can continue directly on the official app/website using the pre-filled handoff links below."
                )
    return result


def run_workflow_turn(
    text: str,
    session_id: str,
    location: Optional[Dict[str, Any]] = None,
    settings: Optional[Settings] = None,
) -> Dict[str, Any]:
    """Advance a task-specific multi-turn workflow cleanly by one user message."""
    cfg = settings or get_settings()
    cleaned = (text or "").strip()
    norm = normalize_text(cleaned)
    use_te = is_tenglish_style(cleaned)

    with get_db(cfg.database_path) as conn:
        ctx = load_session_context(conn, session_id)
        wf_state: Optional[Dict[str, Any]] = None
        if ctx and isinstance(ctx.pending_slots.get(WF_KEY), dict):
            wf_state = dict(ctx.pending_slots[WF_KEY])

    # Dispatch extended universal workflows (fashion, movie, ride, reminder, calendar, note, timer, search, open site, drafts)
    detected_new_top = _detect_workflow_type(cleaned, norm.normalized_text)
    active_type = wf_state.get("workflow_type") if wf_state else None
    extended_types = {
        "FASHION_ORDER", "MOVIE_TICKET", "RIDE_BOOKING",
        "REMINDER", "CALENDAR_EVENT", "NOTE", "TIMER",
        "MESSAGE_DRAFT", "WEB_SEARCH", "OPEN_SITE", "PAYMENT_HANDOFF",
    }

    if detected_new_top == "PAYMENT_HANDOFF":
        carry_state = None
        if wf_state:
            carry_state = {
                "workflow_type": "PAYMENT_HANDOFF",
                "cart_items": wf_state.get("cart_items") or [],
                "collected": wf_state.get("collected") or {},
            }
        return run_extended_workflow_turn(
            "PAYMENT_HANDOFF",
            cleaned,
            session_id=session_id,
            wf_state=carry_state,
            location=location,
            settings=cfg,
        )

    # Allow bare app replies like "swiggy" / "zomato" / "flipkart" during an active ordering workflow
    if active_type in {"FOOD_ORDER", "GROCERY_ORDER", "SHOPPING_ORDER", "FASHION_ORDER", "TRAVEL_BOOKING", "MOVIE_TICKET", "RIDE_BOOKING"}:
        bare_site = resolve_allowed_site(cleaned)
        if bare_site and len(cleaned.split()) <= 4 and any(
            word in cleaned.lower() for word in (bare_site, "app", "open", "launch", "flip card", "flip cart")
        ):
            detected_new_top = "OPEN_SITE"

    if detected_new_top == "OPEN_SITE":
        carry_state = None
        if wf_state and active_type in {"FOOD_ORDER", "GROCERY_ORDER", "SHOPPING_ORDER", "FASHION_ORDER", "TRAVEL_BOOKING", "MOVIE_TICKET", "RIDE_BOOKING"}:
            carry_collected = dict(wf_state.get("collected") or {})
            if active_type == "FOOD_ORDER" and not carry_collected.get("dish"):
                dish = _extract_biryani_or_food_type(cleaned)
                if not dish and "biryani" in cleaned.lower():
                    dish = "Biryani"
                elif not dish and "biriyani" in cleaned.lower():
                    dish = "Biryani"
                if dish:
                    carry_collected["dish"] = dish
            if wf_state.get("location") and not carry_collected.get("location_label"):
                carry_collected["location_label"] = wf_state["location"].get("address") or ""
            carry_state = {
                "workflow_type": "OPEN_SITE",
                "previous_workflow_type": active_type,
                "collected": carry_collected,
            }
        return run_extended_workflow_turn(
            "OPEN_SITE",
            cleaned,
            session_id=session_id,
            wf_state=carry_state,
            location=location,
            settings=cfg,
        )

    if detected_new_top in extended_types and (active_type != detected_new_top or wf_state is None):
        return run_extended_workflow_turn(
            detected_new_top,
            cleaned,
            session_id=session_id,
            wf_state=None,
            location=location,
            settings=cfg,
        )
    if active_type in extended_types and wf_state is not None and not (detected_new_top and detected_new_top != active_type and len(cleaned.split()) >= 4):
        return run_extended_workflow_turn(
            active_type,
            cleaned,
            session_id=session_id,
            wf_state=wf_state,
            location=location,
            settings=cfg,
        )

    # Dispatch Food, Grocery, and Shopping workflows to the dedicated commerce engine
    # (which supports real search, location awareness, interactive cart, and quote verification).
    commerce_types = {"FOOD_ORDER", "GROCERY_ORDER", "SHOPPING_ORDER"}

    if detected_new_top in commerce_types and (active_type != detected_new_top or wf_state is None):
        return _attach_handoffs(run_commerce_turn(
            detected_new_top,
            cleaned,
            session_id=session_id,
            wf_state=None,
            location=location,
            settings=cfg,
        ))
    if active_type in commerce_types and wf_state is not None and not (detected_new_top and detected_new_top not in commerce_types and len(cleaned.split()) >= 4):
        return _attach_handoffs(run_commerce_turn(
            active_type,
            cleaned,
            session_id=session_id,
            wf_state=wf_state,
            location=location,
            settings=cfg,
        ))

    with get_db(cfg.database_path) as conn:

        # Cancel command at any stage
        if wf_state and (is_negative_reply(cleaned) or is_negative_reply(norm.normalized_text)):
            clear_session_context(conn, session_id)
            return {
                "session_id": session_id,
                "workflow_type": wf_state.get("workflow_type"),
                "stage": "CANCELLED",
                "collected_details": wf_state.get("collected", {}),
                "missing_details": [],
                "integration_status": wf_state.get("integration_status", "NOT_CONNECTED"),
                "assistant_message": "Okay, I've cancelled this workflow. What would you like to do next?",
                "execution_result": None,
            }

        # Confirmation turn when all details have been collected and summarized!
        if wf_state and wf_state.get("stage") == "AWAITING_CONFIRMATION":
            if is_affirmative_reply(cleaned) or is_affirmative_reply(norm.normalized_text):
                wf_type = wf_state["workflow_type"]
                wf_def = WORKFLOWS[wf_type]
                collected = wf_state.get("collected", {})
                adapter = get_integration_adapter(wf_def.integration_key)
                req_id = wf_state.get("draft_id") or uuid.uuid4().hex
                ext_res = adapter.execute(req_id, collected)
                clear_session_context(conn, session_id)
                if not ext_res.success and ext_res.integration_status == IntegrationConnectionStatus.NOT_CONNECTED:
                    handoffs = build_official_handoffs(wf_type, collected)
                    if handoffs:
                        return {
                            "session_id": session_id,
                            "workflow_type": wf_type,
                            "stage": "OFFICIAL_HANDOFF",
                            "execution_status": "OFFICIAL_HANDOFF",
                            "collected_details": collected,
                            "missing_details": [],
                            "integration_status": "NOT_CONNECTED",
                            "handoff_links": handoffs,
                            "assistant_message": (
                                f"{ext_res.message}\n\n"
                                "Use the official pre-filled links below to check real availability and complete your booking."
                            ),
                            "execution_result": ext_res.to_dict(),
                        }
                return {
                    "session_id": session_id,
                    "workflow_type": wf_type,
                    "stage": "EXECUTED" if ext_res.success else ext_res.integration_status.value,
                    "execution_status": "CONNECTED_API" if ext_res.success else ext_res.integration_status.value,
                    "collected_details": collected,
                    "missing_details": [],
                    "integration_status": ext_res.integration_status.value,
                    "assistant_message": ext_res.message,
                    "execution_result": ext_res.to_dict(),
                }

        # Detect if user switched to a completely unrelated workflow mid-conversation
        detected_new = _detect_workflow_type(cleaned, norm.normalized_text)
        if wf_state is None or (detected_new and detected_new != wf_state.get("workflow_type") and len(cleaned.split()) >= 3):
            if not detected_new:
                pred = detect_intent(norm.normalized_text)
                return {
                    "session_id": session_id,
                    "workflow_type": None,
                    "stage": "NEEDS_INTENT",
                    "collected_details": {},
                    "missing_details": [],
                    "integration_status": "NOT_APPLICABLE",
                    "assistant_message": pred.ambiguity_note
                    or "I can help with: Hospital/Service Appointment, Travel Reservation (train/bus/flight), Order Status, or Complaint Registration. Which one do you need?",
                    "execution_result": None,
                }
            wf_state = {
                "draft_id": uuid.uuid4().hex,
                "workflow_type": detected_new,
                "collected": {},
                "asking": None,
                "stage": "COLLECTING_DETAILS",
            }

        wf_type = wf_state["workflow_type"]
        wf_def = WORKFLOWS[wf_type]
        collected = dict(wf_state.get("collected", {}))
        asking = wf_state.get("asking")

        # Extract task-specific slots (never mixing appointment fields with travel fields!)
        new_slots = extract_workflow_slots(wf_type, cleaned, norm.normalized_text, currently_asking=asking)
        updated_keys: List[str] = []
        for k, v in new_slots.items():
            if v is not None and str(v).strip() != "":
                collected[k] = v
                updated_keys.append(k)

        missing_keys = get_missing_slot_keys(wf_type, collected)
        next_slot = get_next_missing_slot(wf_type, collected)
        adapter = get_integration_adapter(wf_def.integration_key)
        desc = adapter.get_descriptor()

        # Check real availability when travel/appointment details are ready before showing summary!
        availability_info: Optional[Dict[str, Any]] = None
        if next_slot is None:
            stage = "AWAITING_CONFIRMATION"
            summary = build_workflow_summary(wf_type, collected)
            if desc.status == IntegrationConnectionStatus.CONNECTED:
                avail = adapter.check_availability(collected)
                availability_info = {
                    "status": avail.status.value,
                    "available": avail.available,
                    "options": avail.options,
                    "message": avail.message,
                }
                summary = f"{avail.message}\n\n{summary}"
            wf_state.update(
                {
                    "collected": collected,
                    "asking": None,
                    "stage": stage,
                    "integration_status": desc.status.value,
                }
            )
            save_session_context(
                conn,
                session_id=session_id,
                active_request_id=None,
                pending_intent=IntentType.UNKNOWN,
                pending_slots={WF_KEY: wf_state},
                candidate_request_ids=[],
                summary=f"Workflow {wf_type} awaiting confirmation",
                ttl_minutes=cfg.session_context_ttl_minutes,
            )
            return _attach_handoffs({
                "session_id": session_id,
                "workflow_type": wf_type,
                "stage": stage,
                "collected_details": collected,
                "missing_details": [],
                "updated_fields": updated_keys,
                "integration_status": desc.status.value,
                "availability": availability_info,
                "assistant_message": summary,
                "execution_result": None,
            })

        # Ask EXACTLY ONE next missing question
        prompt = next_slot.question_te if use_te else next_slot.question_en
        if updated_keys:
            ack = ", ".join(f"{k.replace('_', ' ')}={collected[k]}" for k in updated_keys)
            prompt = f"Got it ({ack}). {prompt}"

        wf_state.update(
            {
                "collected": collected,
                "asking": next_slot.key,
                "stage": "COLLECTING_DETAILS",
                "integration_status": desc.status.value,
            }
        )
        save_session_context(
            conn,
            session_id=session_id,
            active_request_id=None,
            pending_intent=IntentType.UNKNOWN,
            pending_slots={WF_KEY: wf_state},
            candidate_request_ids=[],
            summary=f"Workflow {wf_type} collecting {next_slot.key}",
            ttl_minutes=cfg.session_context_ttl_minutes,
        )
        return {
            "session_id": session_id,
            "workflow_type": wf_type,
            "stage": "COLLECTING_DETAILS",
            "collected_details": collected,
            "missing_details": missing_keys,
            "asking_field": next_slot.key,
            "updated_fields": updated_keys,
            "integration_status": desc.status.value,
            "assistant_message": prompt,
            "execution_result": None,
        }
