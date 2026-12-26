"""Universal action workflows for BhashaBridge AI (all everyday mobile & laptop actions).

Covers:
- Fashion & Apparel (`FASHION_ORDER`)
- Movie / Concert / Event Tickets (`MOVIE_TICKET`)
- Rides & Local Transport (`RIDE_BOOKING`)
- Local Utilities: `REMINDER`, `CALENDAR_EVENT` (.ics), `NOTE`, `TIMER`
- Device / Web Handoffs: `MESSAGE_DRAFT` (tel/sms/whatsapp/email), `WEB_SEARCH`, `OPEN_SITE`

Every response includes an honest `execution_status`:
- `CONNECTED_API`: real authorized REST API responded
- `OFFICIAL_HANDOFF`: real pre-filled official web/app deep-link generated (no fake booking)
- `LOCAL_ACTION`: saved/executed locally in SQLite, .ics download, or browser timer
- `NOT_CONNECTED`: external booking API not configured
"""

from __future__ import annotations

import re
import uuid
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import quote_plus

from app.config import Settings, get_settings
from app.database import get_db
from app.schemas import IntentType
from app.services.context_manager import (
    clear_session_context,
    is_affirmative_reply,
    is_negative_reply,
    load_session_context,
    save_session_context,
)
from app.services.integrations.base import IntegrationConnectionStatus
from app.services.integrations.registry import get_integration_adapter
from app.services.nlp.entity_extractor import extract_date, extract_time
from app.services.nlp.normalizer import is_tenglish_style, normalize_text
from app.services.universal_actions import (
    ALLOWED_SITES,
    build_ics_content,
    build_official_handoffs,
    resolve_allowed_site,
    save_note,
    save_reminder,
)

WF_KEY = "_workflow_state"

FASHION_RE = re.compile(
    r"\b(dress|dresses|frock|saree|sari|kurta|kurti|lehenga|chudidar|shirt|t[\-\s]?shirt|"
    r"jeans|trousers?|pants?|jacket|hoodie|sweater|blazer|suit|skirt|top|tops|footwear|"
    r"shoes?|sandals?|heels?|slippers?|sneakers?|clothes|clothing|apparel|outfit|battalu|chira|cheera)\b",
    flags=re.IGNORECASE,
)
MOVIE_RE = re.compile(
    r"\b(movie|cinema|film|showtime|show\s+time|concert|event\s+ticket|theatre|theater|"
    r"multiplex|imax|pvr|inox|bookmyshow|bms)\b",
    flags=re.IGNORECASE,
)
RIDE_RE = re.compile(
    r"\b(cab|taxi|uber|ola|rapido|auto\s+rickshaw|auto\s+book|book\s+(?:a\s+|an\s+)?auto|"
    r"bike\s+taxi|ride|drop\s+me)\b",
    flags=re.IGNORECASE,
)
REMINDER_RE = re.compile(r"\b(remind\s+me|reminder|gurthu\s+chey|gurtu\s+chey|alert\s+me)\b", flags=re.IGNORECASE)
CALENDAR_RE = re.compile(r"\b(calendar\s+event|add\s+to\s+calendar|create\s+event|save\s+event|schedule\s+event)\b", flags=re.IGNORECASE)
NOTE_RE = re.compile(r"\b(save\s+(?:a\s+)?note|take\s+(?:a\s+)?note|write\s+(?:a\s+)?note|note\s+down|create\s+note|note\s+chey)\b", flags=re.IGNORECASE)
TIMER_RE = re.compile(r"\b(set\s+(?:a\s+)?timer|start\s+(?:a\s+)?timer|timer|alarm\s+in|countdown)\b", flags=re.IGNORECASE)
SEARCH_RE = re.compile(r"\b(search\s+(?:for|google|web)|google\s+(?:for)?|look\s+up|find\s+info\s+about)\b", flags=re.IGNORECASE)
PAYMENT_HANDOFF_RE = re.compile(
    r"\b(make\s+payment|open\s+(?:the\s+)?(?:payment\s+)?scanner|payment\s+scanner|upi\s+scanner|"
    r"scan\s+(?:and|&)\s+pay|pay\s+(?:in|on|via|through)\s+(?:swiggy|zomato|flipkart|amazon)|"
    r"pay\s+now|do\s+payment|complete\s+payment|proceed\s+to\s+pay|checkout|payment\s+chey|payment\s+cheyyi|pay\s+chey)\b",
    flags=re.IGNORECASE,
)
OPEN_SITE_RE = re.compile(
    r"\b(?:open|launch|go\s+to|start|teeyu|teeyi|teeyandi)\s+([a-z][a-z\s]{1,24})\b"
    r"|\b([a-z][a-z\s]{1,20}?)\s+(?:app\s+)?(?:open|launch|teeyu|teeyi|teeyandi)(?:\s+(?:chey|cheyyi|cheyyandi|chesi|chei|please))?\b",
    flags=re.IGNORECASE,
)
MSG_DRAFT_RE = re.compile(r"\b(send\s+(?:an?\s+)?email|draft\s+(?:an?\s+)?email|email\s+to|send\s+(?:a\s+)?whatsapp|whatsapp\s+message|send\s+(?:an?\s+)?sms|text\s+message|call\s+(?:to\s+)?(?:my\s+)?[a-z0-9+]{2,20}|dial\s+\+?\d{10})\b", flags=re.IGNORECASE)

COLORS = ["red", "blue", "black", "white", "green", "yellow", "pink", "purple", "orange", "maroon", "navy", "grey", "gray", "brown", "gold", "silver", "beige", "teal"]
SIZES_RE = re.compile(r"\b(xxxl|xxl|xl|xs|2xl|3xl|small|medium|large|free\s*size|[sml]|uk\s*\d{1,2})\b", flags=re.IGNORECASE)
BUDGET_RE = re.compile(r"(?:under|below|around|budget|max|upto|up\s+to)\s*(?:rs\.?|inr|₹)?\s*(\d{3,7})", flags=re.IGNORECASE)
PHONE_RE = re.compile(r"\b(?:\+91[\-\s]?)?([6-9]\d{9})\b")
EMAIL_RE = re.compile(r"\b([A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,})\b")


def detect_extended_workflow(raw_text: str, normalized_text: str = "") -> Optional[str]:
    """Detect Fashion, Movie/Event, Ride, and Everyday Utility actions."""
    text = f"{raw_text or ''}".strip()
    lower = text.lower()
    if TIMER_RE.search(lower):
        return "TIMER"
    if REMINDER_RE.search(lower):
        return "REMINDER"
    if CALENDAR_RE.search(lower):
        return "CALENDAR_EVENT"
    if NOTE_RE.search(lower):
        return "NOTE"
    if MSG_DRAFT_RE.search(lower):
        return "MESSAGE_DRAFT"
    if SEARCH_RE.search(lower):
        return "WEB_SEARCH"
    if PAYMENT_HANDOFF_RE.search(lower):
        return "PAYMENT_HANDOFF"
    m_open = OPEN_SITE_RE.search(lower)
    if m_open and resolve_allowed_site(lower):
        return "OPEN_SITE"
    if RIDE_RE.search(lower):
        return "RIDE_BOOKING"
    if MOVIE_RE.search(lower):
        return "MOVIE_TICKET"
    if FASHION_RE.search(lower):
        return "FASHION_ORDER"
    return None


def _parse_timer_seconds(text: str) -> Optional[int]:
    lower = (text or "").lower()
    m = re.search(r"(\d+)\s*(h|hr|hrs|hour|hours|ganta|gantalu|m|min|mins|minute|minutes|nimisham|nimishalu|s|sec|secs|second|seconds)\b", lower)
    if not m:
        return None
    val = int(m.group(1))
    unit = m.group(2)
    if unit.startswith(("h", "ganta")):
        return val * 3600
    if unit.startswith(("m", "nimish")):
        return val * 60
    return val


def _extract_fashion_slots(text: str, asking: Optional[str]) -> Dict[str, Any]:
    out: Dict[str, Any] = {}
    cleaned = (text or "").strip()
    lower = cleaned.lower()

    m_item = FASHION_RE.search(lower)
    if m_item:
        out["item_type"] = m_item.group(1).title()
    for c in COLORS:
        if re.search(rf"\b{c}\b", lower):
            out["color"] = c.title()
            break
    if re.search(r"\b(women|woman|womens|ladies|girls|female)\b", lower):
        out["style_gender"] = "Women"
    elif re.search(r"\b(men|man|mens|boys|male)\b", lower):
        out["style_gender"] = "Men"
    elif re.search(r"\b(kids|children|baby)\b", lower):
        out["style_gender"] = "Kids"
    m_size = SIZES_RE.search(lower)
    if m_size:
        out["size"] = m_size.group(1).upper()
    m_budget = BUDGET_RE.search(lower)
    if m_budget:
        out["budget_max"] = int(m_budget.group(1))

    if asking == "size" and "size" not in out and 1 <= len(cleaned) <= 15:
        out["size"] = cleaned.rstrip(".!?").upper()
    elif asking == "color" and "color" not in out and 2 <= len(cleaned) <= 25:
        out["color"] = cleaned.rstrip(".!?").title()
    elif asking == "style_gender" and "style_gender" not in out and 2 <= len(cleaned) <= 25:
        out["style_gender"] = cleaned.rstrip(".!?").title()
    elif asking == "budget_max" and "budget_max" not in out:
        m_num = re.search(r"\d{3,6}", cleaned)
        if m_num:
            out["budget_max"] = int(m_num.group(0))
        elif lower in {"any", "no limit", "skip", "none"}:
            out["budget_max"] = "Any"
    return out


def _extract_ride_slots(text: str, asking: Optional[str]) -> Dict[str, Any]:
    out: Dict[str, Any] = {}
    cleaned = (text or "").strip()
    lower = cleaned.lower()

    if re.search(r"\b(auto|rickshaw)\b", lower):
        out["vehicle_type"] = "Auto"
    elif re.search(r"\b(bike|rapido)\b", lower):
        out["vehicle_type"] = "Bike Taxi"
    elif re.search(r"\b(cab|taxi|uber|ola|car)\b", lower):
        out["vehicle_type"] = "Cab"

    m_te = re.search(r"\b([A-Za-z][A-Za-z\s]{1,28}?)\s+(?:nunchi|nundi)\s+([A-Za-z][A-Za-z\s]{1,28}?)\s+ki\b", cleaned, re.I)
    if m_te:
        out["pickup"] = m_te.group(1).strip().title()
        out["drop"] = m_te.group(2).strip().title()
    else:
        m_en = re.search(r"\bfrom\s+([A-Za-z][A-Za-z\s]{1,28}?)\s+to\s+([A-Za-z][A-Za-z\s]{1,28}?)(?:$|[.,;])", cleaned, re.I)
        if m_en:
            out["pickup"] = m_en.group(1).strip().title()
            out["drop"] = m_en.group(2).strip().title()

    if asking == "pickup" and "pickup" not in out and 2 <= len(cleaned) <= 80:
        out["pickup"] = cleaned.rstrip(".!?").strip()
    elif asking == "drop" and "drop" not in out and 2 <= len(cleaned) <= 80:
        out["drop"] = cleaned.rstrip(".!?").strip()
    elif asking == "vehicle_type" and "vehicle_type" not in out and 2 <= len(cleaned) <= 20:
        out["vehicle_type"] = cleaned.rstrip(".!?").title()
    return out


def _persist(conn, session_id: str, wf_state: Dict[str, Any], ttl: int) -> None:
    save_session_context(
        conn,
        session_id=session_id,
        active_request_id=None,
        pending_intent=IntentType.UNKNOWN,
        pending_slots={WF_KEY: wf_state},
        candidate_request_ids=[],
        summary=f"Workflow {wf_state['workflow_type']} stage={wf_state['stage']}",
        ttl_minutes=ttl,
    )


def run_extended_workflow_turn(
    wf_type: str,
    text: str,
    session_id: str,
    wf_state: Optional[Dict[str, Any]] = None,
    location: Optional[Dict[str, Any]] = None,
    settings: Optional[Settings] = None,
) -> Dict[str, Any]:
    cfg = settings or get_settings()
    cleaned = (text or "").strip()
    norm = normalize_text(cleaned)
    use_te = is_tenglish_style(cleaned)

    state: Dict[str, Any] = dict(wf_state) if wf_state else {
        "draft_id": uuid.uuid4().hex,
        "workflow_type": wf_type,
        "stage": "COLLECTING_DETAILS",
        "asking": None,
        "collected": {},
    }
    collected = dict(state.get("collected", {}))
    asking = state.get("asking")

    with get_db(cfg.database_path) as conn:
        if is_negative_reply(cleaned) or is_negative_reply(norm.normalized_text):
            clear_session_context(conn, session_id)
            return {
                "session_id": session_id,
                "workflow_type": wf_type,
                "stage": "CANCELLED",
                "execution_status": "CANCELLED",
                "integration_status": "NOT_APPLICABLE",
                "collected_details": collected,
                "assistant_message": "Okay, cancelled that request.",
                "handoff_links": [],
                "execution_result": None,
            }

        # ── UTILITY: HONEST PAYMENT / SCANNER HANDOFF ──
        if wf_type == "PAYMENT_HANDOFF":
            site_key = resolve_allowed_site(cleaned) or "swiggy"
            checkout_urls = {
                "swiggy": "https://www.swiggy.com/checkout",
                "zomato": "https://www.zomato.com/",
                "flipkart": "https://www.flipkart.com/viewcart",
                "amazon": "https://www.amazon.in/gp/cart/view.html",
            }
            target_url = checkout_urls.get(site_key) or ALLOWED_SITES.get(site_key, "https://www.swiggy.com/checkout")
            draft_cart = (wf_state or {}).get("cart_items") or []
            cart_note = ""
            if draft_cart:
                items_str = ", ".join(f"{it.get('name')} × {it.get('quantity', 1)}" for it in draft_cart)
                cart_note = f"\n\nYour local draft cart: {items_str}."
            clear_session_context(conn, session_id)
            return {
                "session_id": session_id,
                "workflow_type": "PAYMENT_HANDOFF",
                "stage": "OFFICIAL_HANDOFF",
                "execution_status": "OFFICIAL_HANDOFF",
                "integration_status": "NOT_CONNECTED",
                "auto_open": False,
                "collected_details": {"site": site_key},
                "cart_items": draft_cart,
                "handoff_links": [
                    {
                        "platform": f"{site_key.title()} Checkout",
                        "url": target_url,
                        "note": f"Complete payment safely on official {site_key.title()} or your UPI app (PhonePe / GPay / Paytm / BHIM).",
                    }
                ],
                "assistant_message": (
                    f"For security and browser isolation, BhashaBridge AI cannot open {site_key.title()}'s internal UPI scanner, "
                    f"read your live bill, or make a payment automatically. "
                    f"Click **{site_key.title()} Checkout** below to review your real total and scan/approve payment on your official UPI app.{cart_note}"
                ),
                "execution_result": {"type": "PAYMENT_HANDOFF", "site": site_key, "payment_executed": False},
            }

        # ── UTILITY: WEB SEARCH (instant safe handoff) ──
        if wf_type == "WEB_SEARCH":
            q = re.sub(r"^\s*(?:search\s+(?:for|google|web)|google\s+(?:for)?|look\s+up|find\s+info\s+about)\s+", "", cleaned, flags=re.I).strip() or cleaned
            links = build_official_handoffs("WEB_SEARCH", {"query": q})
            clear_session_context(conn, session_id)
            return {
                "session_id": session_id,
                "workflow_type": "WEB_SEARCH",
                "stage": "OFFICIAL_HANDOFF",
                "execution_status": "OFFICIAL_HANDOFF",
                "integration_status": "OFFICIAL_HANDOFF",
                "collected_details": {"query": q},
                "handoff_links": links,
                "assistant_message": f"Ready to search Google for \"{q}\". Click the official search link below.",
                "execution_result": {"type": "WEB_SEARCH", "query": q},
            }

        # ── UTILITY: OPEN ALLOW-LISTED SITE / APP ──
        if wf_type == "OPEN_SITE":
            matched_site = resolve_allowed_site(cleaned)
            if not matched_site:
                clear_session_context(conn, session_id)
                return {
                    "session_id": session_id,
                    "workflow_type": "OPEN_SITE",
                    "stage": "UNKNOWN_SITE",
                    "execution_status": "NOT_CONNECTED",
                    "integration_status": "NOT_CONNECTED",
                    "collected_details": {},
                    "handoff_links": [],
                    "assistant_message": "That site is not in the safe allow-list. Supported sites: " + ", ".join(sorted(ALLOWED_SITES.keys())),
                    "execution_result": None,
                }
            # If the user was already inside a food/shopping/grocery workflow, keep their dish/query pre-filled!
            prev_collected = (wf_state or {}).get("collected") or {}
            prev_type = (wf_state or {}).get("previous_workflow_type")
            links: List[Dict[str, str]] = []
            if prev_type in {"FOOD_ORDER", "GROCERY_ORDER", "SHOPPING_ORDER", "FASHION_ORDER", "TRAVEL_BOOKING", "MOVIE_TICKET", "RIDE_BOOKING"}:
                candidate_links = build_official_handoffs(prev_type, prev_collected)
                links = [lnk for lnk in candidate_links if matched_site in lnk["platform"].lower() or matched_site in lnk["url"].lower()]
            if not links:
                links = build_official_handoffs("OPEN_SITE", {"site": matched_site})
            clear_session_context(conn, session_id)
            search_note = ""
            if prev_collected.get("dish") and matched_site in {"swiggy", "zomato"}:
                search_note = f" for {prev_collected['dish']}"
            return {
                "session_id": session_id,
                "workflow_type": "OPEN_SITE",
                "stage": "OFFICIAL_HANDOFF",
                "execution_status": "OFFICIAL_HANDOFF",
                "integration_status": "OFFICIAL_HANDOFF",
                "auto_open": True,
                "collected_details": {"site": matched_site, **({"dish": prev_collected["dish"]} if prev_collected.get("dish") else {})},
                "handoff_links": links,
                "assistant_message": f"Opening official {matched_site.title()}{search_note}.",
                "execution_result": {"type": "OPEN_SITE", "site": matched_site, "url": links[0]["url"] if links else None},
            }

        # ── UTILITY: TIMER (real browser countdown) ──
        if wf_type == "TIMER":
            secs = _parse_timer_seconds(cleaned)
            if not secs:
                state["asking"] = "duration"
                _persist(conn, session_id, state, cfg.session_context_ttl_minutes)
                return {
                    "session_id": session_id,
                    "workflow_type": "TIMER",
                    "stage": "COLLECTING_DETAILS",
                    "asking_field": "duration",
                    "execution_status": "LOCAL_ACTION",
                    "integration_status": "LOCAL_ACTION",
                    "collected_details": collected,
                    "handoff_links": [],
                    "assistant_message": "How long should I set the timer for? (e.g., 5 minutes, 30 seconds, 1 hour)",
                    "execution_result": None,
                }
            clear_session_context(conn, session_id)
            mins, rem = divmod(secs, 60)
            label = f"{mins}m {rem}s" if mins else f"{rem}s"
            return {
                "session_id": session_id,
                "workflow_type": "TIMER",
                "stage": "EXECUTED",
                "execution_status": "LOCAL_ACTION",
                "integration_status": "LOCAL_ACTION",
                "collected_details": {"duration_seconds": secs, "label": label},
                "handoff_links": [],
                "assistant_message": f"Started a local browser countdown timer for {label}.",
                "execution_result": {"action": "TIMER", "duration_seconds": secs, "label": label, "is_local_action": True},
            }

        # ── UTILITY: NOTE (real SQLite persistence) ──
        if wf_type == "NOTE":
            if state.get("stage") != "COLLECTING_DETAILS" or asking != "content":
                content = re.sub(r"^\s*(?:save\s+(?:a\s+)?note|take\s+(?:a\s+)?note|write\s+(?:a\s+)?note|note\s+down|create\s+note|note\s+chey)\s*[:\-]?\s*", "", cleaned, flags=re.I).strip()
            else:
                content = cleaned
            if len(content) < 2:
                state["asking"] = "content"
                _persist(conn, session_id, state, cfg.session_context_ttl_minutes)
                return {
                    "session_id": session_id,
                    "workflow_type": "NOTE",
                    "stage": "COLLECTING_DETAILS",
                    "asking_field": "content",
                    "execution_status": "LOCAL_ACTION",
                    "integration_status": "LOCAL_ACTION",
                    "collected_details": collected,
                    "handoff_links": [],
                    "assistant_message": "What would you like me to save in the note?",
                    "execution_result": None,
                }
            saved = save_note(conn, title=content[:40], content=content)
            clear_session_context(conn, session_id)
            return {
                "session_id": session_id,
                "workflow_type": "NOTE",
                "stage": "EXECUTED",
                "execution_status": "LOCAL_ACTION",
                "integration_status": "LOCAL_ACTION",
                "collected_details": saved,
                "handoff_links": [],
                "assistant_message": f"Saved your note locally ({saved['id']}): \"{content}\"",
                "execution_result": {"action": "NOTE", **saved, "is_local_action": True},
            }

        # ── UTILITY: REMINDER (real SQLite persistence) ──
        if wf_type == "REMINDER":
            d = extract_date(cleaned, norm.normalized_text)
            t = extract_time(cleaned, norm.normalized_text)
            if d and d.is_valid:
                collected["remind_date"] = d.normalized_value
            if t and t.is_valid:
                collected["remind_time"] = t.normalized_value
            if "title" not in collected:
                title_clean = re.sub(r"\b(remind\s+me\s+(?:to|about)?|reminder\s*(?:for|to)?|gurthu\s+chey|gurtu\s+chey|tomorrow|today|repu|ivala|at|\d{1,2}(?::\d{2})?\s*(?:am|pm))\b", " ", cleaned, flags=re.I)
                title_clean = re.sub(r"\s+", " ", title_clean).strip(" ,.-:")
                if len(title_clean) >= 2:
                    collected["title"] = title_clean
            if "title" not in collected:
                state.update({"collected": collected, "asking": "title"})
                _persist(conn, session_id, state, cfg.session_context_ttl_minutes)
                return {
                    "session_id": session_id,
                    "workflow_type": "REMINDER",
                    "stage": "COLLECTING_DETAILS",
                    "asking_field": "title",
                    "execution_status": "LOCAL_ACTION",
                    "integration_status": "LOCAL_ACTION",
                    "collected_details": collected,
                    "handoff_links": [],
                    "assistant_message": "What should I remind you about?",
                    "execution_result": None,
                }
            saved = save_reminder(conn, collected["title"], collected.get("remind_date"), collected.get("remind_time"))
            clear_session_context(conn, session_id)
            when_str = " ".join(x for x in [saved.get("remind_date"), saved.get("remind_time")] if x) or "no time set"
            return {
                "session_id": session_id,
                "workflow_type": "REMINDER",
                "stage": "EXECUTED",
                "execution_status": "LOCAL_ACTION",
                "integration_status": "LOCAL_ACTION",
                "collected_details": saved,
                "handoff_links": [],
                "assistant_message": f"Reminder saved locally ({saved['id']}): \"{saved['title']}\" ({when_str}).",
                "execution_result": {"action": "REMINDER", **saved, "is_local_action": True},
            }

        # ── UTILITY: CALENDAR EVENT (real downloadable RFC-5545 .ics file) ──
        if wf_type == "CALENDAR_EVENT":
            d = extract_date(cleaned, norm.normalized_text)
            t = extract_time(cleaned, norm.normalized_text)
            if d and d.is_valid:
                collected["date"] = d.normalized_value
            if t and t.is_valid:
                collected["time"] = t.normalized_value
            if "title" not in collected:
                tc = re.sub(r"\b(?:create\s+)?calendar\s+event\b|\b(?:add\s+to\s+calendar|create\s+event|save\s+event|schedule\s+event|create|for|on|at|tomorrow|today|repu|ivala)\b|\b\d{4}[-/]\d{1,2}[-/]\d{1,2}\b|\b\d{1,2}(?::\d{2})?\s*(?:am|pm)\b", " ", cleaned, flags=re.I)
                tc = re.sub(r"\s+", " ", tc).strip(" ,.-:")
                if len(tc) >= 2:
                    collected["title"] = tc
            if "title" not in collected:
                state.update({"collected": collected, "asking": "title"})
                _persist(conn, session_id, state, cfg.session_context_ttl_minutes)
                return {
                    "session_id": session_id,
                    "workflow_type": "CALENDAR_EVENT",
                    "stage": "COLLECTING_DETAILS",
                    "asking_field": "title",
                    "execution_status": "LOCAL_ACTION",
                    "integration_status": "LOCAL_ACTION",
                    "collected_details": collected,
                    "handoff_links": [],
                    "assistant_message": "What is the title of the calendar event?",
                    "execution_result": None,
                }
            if "date" not in collected:
                state.update({"collected": collected, "asking": "date"})
                _persist(conn, session_id, state, cfg.session_context_ttl_minutes)
                return {
                    "session_id": session_id,
                    "workflow_type": "CALENDAR_EVENT",
                    "stage": "COLLECTING_DETAILS",
                    "asking_field": "date",
                    "execution_status": "LOCAL_ACTION",
                    "integration_status": "LOCAL_ACTION",
                    "collected_details": collected,
                    "handoff_links": [],
                    "assistant_message": "Which date should this calendar event be on?",
                    "execution_result": None,
                }
            ev_time = collected.get("time") or "09:00 AM"
            ics_url = f"/api/utilities/calendar-ics?title={quote_plus(collected['title'])}&date={quote_plus(collected['date'])}&time={quote_plus(ev_time)}"
            clear_session_context(conn, session_id)
            return {
                "session_id": session_id,
                "workflow_type": "CALENDAR_EVENT",
                "stage": "EXECUTED",
                "execution_status": "LOCAL_ACTION",
                "integration_status": "LOCAL_ACTION",
                "collected_details": {**collected, "time": ev_time},
                "handoff_links": [{"platform": "Download .ics Calendar File", "url": ics_url, "note": "Opens in Google Calendar, Outlook, Apple Calendar, or Windows Calendar."}],
                "assistant_message": f"Calendar event ready: \"{collected['title']}\" on {collected['date']} at {ev_time}. Download the .ics file to add it to your calendar app.",
                "execution_result": {"action": "CALENDAR_EVENT", "ics_download_url": ics_url, "is_local_action": True},
            }

        # ── UTILITY: MESSAGE / EMAIL / SMS / PHONE DRAFT ──
        if wf_type == "MESSAGE_DRAFT":
            lower = cleaned.lower()
            if "channel" not in collected:
                if "whatsapp" in lower:
                    collected["channel"] = "whatsapp"
                elif "sms" in lower or "text" in lower:
                    collected["channel"] = "sms"
                elif "call" in lower:
                    collected["channel"] = "phone"
                else:
                    collected["channel"] = "email"
            em = EMAIL_RE.search(cleaned)
            ph = PHONE_RE.search(cleaned)
            if em:
                collected["recipient"] = em.group(1)
            elif ph:
                collected["recipient"] = ph.group(1)
            if asking == "body" and "body" not in collected:
                collected["body"] = cleaned
            if "recipient" not in collected:
                state.update({"collected": collected, "asking": "recipient"})
                _persist(conn, session_id, state, cfg.session_context_ttl_minutes)
                return {
                    "session_id": session_id,
                    "workflow_type": "MESSAGE_DRAFT",
                    "stage": "COLLECTING_DETAILS",
                    "asking_field": "recipient",
                    "execution_status": "OFFICIAL_HANDOFF",
                    "integration_status": "OFFICIAL_HANDOFF",
                    "collected_details": collected,
                    "handoff_links": [],
                    "assistant_message": f"Who should I prepare the {collected['channel']} draft for? (Enter phone number or email address.)",
                    "execution_result": None,
                }
            if collected["channel"] != "phone" and "body" not in collected:
                state.update({"collected": collected, "asking": "body"})
                _persist(conn, session_id, state, cfg.session_context_ttl_minutes)
                return {
                    "session_id": session_id,
                    "workflow_type": "MESSAGE_DRAFT",
                    "stage": "COLLECTING_DETAILS",
                    "asking_field": "body",
                    "execution_status": "OFFICIAL_HANDOFF",
                    "integration_status": "OFFICIAL_HANDOFF",
                    "collected_details": collected,
                    "handoff_links": [],
                    "assistant_message": f"What message should I put in the {collected['channel']} draft?",
                    "execution_result": None,
                }
            links = build_official_handoffs("MESSAGE_DRAFT", collected)
            clear_session_context(conn, session_id)
            return {
                "session_id": session_id,
                "workflow_type": "MESSAGE_DRAFT",
                "stage": "OFFICIAL_HANDOFF",
                "execution_status": "OFFICIAL_HANDOFF",
                "integration_status": "OFFICIAL_HANDOFF",
                "collected_details": collected,
                "handoff_links": links,
                "assistant_message": f"Your {collected['channel']} draft to {collected['recipient']} is ready. Open the link below to review and send it from your device app.",
                "execution_result": {"action": "MESSAGE_DRAFT", **collected},
            }

        # ── FASHION / APPAREL ORDER (`FASHION_ORDER`) ──
        if wf_type == "FASHION_ORDER":
            adapter = get_integration_adapter("fashion")
            desc = adapter.get_descriptor()
            if state.get("stage") == "AWAITING_CONFIRMATION" and (is_affirmative_reply(cleaned) or is_affirmative_reply(norm.normalized_text)):
                if desc.status == IntegrationConnectionStatus.CONNECTED:
                    ext = adapter.execute(state["draft_id"], collected)
                    clear_session_context(conn, session_id)
                    return {
                        "session_id": session_id,
                        "workflow_type": "FASHION_ORDER",
                        "stage": "ORDER_PLACED" if (ext.success and ext.verified and ext.external_reference_id) else "PROVIDER_ERROR",
                        "execution_status": "CONNECTED_API",
                        "integration_status": ext.integration_status.value,
                        "collected_details": collected,
                        "handoff_links": [],
                        "assistant_message": ext.message,
                        "execution_result": ext.to_dict(),
                    }
                links = build_official_handoffs("FASHION_ORDER", collected)
                clear_session_context(conn, session_id)
                return {
                    "session_id": session_id,
                    "workflow_type": "FASHION_ORDER",
                    "stage": "OFFICIAL_HANDOFF",
                    "execution_status": "OFFICIAL_HANDOFF",
                    "integration_status": "NOT_CONNECTED",
                    "collected_details": collected,
                    "handoff_links": links,
                    "assistant_message": (
                        "No authorized fashion partner API is connected, so no order was placed automatically. "
                        "Use the pre-filled official Myntra / Ajio / Amazon / Flipkart links below to view real sizes, prices, and complete checkout."
                    ),
                    "execution_result": {"handoff_links": links, "verified_order": False},
                }

            collected.update(_extract_fashion_slots(cleaned, asking))
            ordered_q = [
                ("item_type", "Which clothing or footwear item would you like to buy? (e.g., dress, saree, shirt, kurta, shoes)"),
                ("size", "What size do you need? (e.g., S, M, L, XL, or shoe size)"),
                ("color", "Which color do you prefer? (or reply 'any')"),
                ("budget_max", "What is your maximum budget in ₹? (or reply 'any')"),
            ]
            for key, prompt in ordered_q:
                if collected.get(key) is None or str(collected.get(key)).strip() == "":
                    state.update({"collected": collected, "asking": key, "stage": "COLLECTING_DETAILS"})
                    _persist(conn, session_id, state, cfg.session_context_ttl_minutes)
                    return {
                        "session_id": session_id,
                        "workflow_type": "FASHION_ORDER",
                        "stage": "COLLECTING_DETAILS",
                        "asking_field": key,
                        "execution_status": "CONNECTED_API" if desc.status == IntegrationConnectionStatus.CONNECTED else "OFFICIAL_HANDOFF",
                        "integration_status": desc.status.value,
                        "collected_details": collected,
                        "handoff_links": [],
                        "assistant_message": prompt,
                        "execution_result": None,
                    }

            links = build_official_handoffs("FASHION_ORDER", collected)
            state.update({"collected": collected, "asking": None, "stage": "AWAITING_CONFIRMATION"})
            _persist(conn, session_id, state, cfg.session_context_ttl_minutes)
            summary = (
                "Fashion Order Summary:\n"
                f"- Item: {collected['item_type']}\n"
                f"- Size: {collected['size']}\n"
                f"- Color: {collected['color']}\n"
                f"- Budget: {collected['budget_max']}\n"
                + (
                    f"- Provider: {desc.provider_name} (CONNECTED_API). Shall I place this order?"
                    if desc.status == IntegrationConnectionStatus.CONNECTED
                    else "- Provider Status: NOT CONNECTED — confirming will open pre-filled OFFICIAL HANDOFF links (Myntra, Ajio, Amazon, Flipkart). No fake order will be placed. Proceed?"
                )
            )
            return {
                "session_id": session_id,
                "workflow_type": "FASHION_ORDER",
                "stage": "AWAITING_CONFIRMATION",
                "execution_status": "CONNECTED_API" if desc.status == IntegrationConnectionStatus.CONNECTED else "OFFICIAL_HANDOFF",
                "integration_status": desc.status.value,
                "collected_details": collected,
                "handoff_links": links,
                "assistant_message": summary,
                "execution_result": None,
            }

        # ── MOVIE / EVENT TICKET (`MOVIE_TICKET`) ──
        if wf_type == "MOVIE_TICKET":
            adapter = get_integration_adapter("movie_event")
            desc = adapter.get_descriptor()
            if state.get("stage") == "AWAITING_CONFIRMATION" and (is_affirmative_reply(cleaned) or is_affirmative_reply(norm.normalized_text)):
                links = build_official_handoffs("MOVIE_TICKET", collected)
                clear_session_context(conn, session_id)
                if desc.status == IntegrationConnectionStatus.CONNECTED:
                    ext = adapter.execute(state["draft_id"], collected)
                    return {
                        "session_id": session_id,
                        "workflow_type": "MOVIE_TICKET",
                        "stage": "ORDER_PLACED" if (ext.success and ext.verified and ext.external_reference_id) else "PROVIDER_ERROR",
                        "execution_status": "CONNECTED_API",
                        "integration_status": ext.integration_status.value,
                        "collected_details": collected,
                        "handoff_links": [],
                        "assistant_message": ext.message,
                        "execution_result": ext.to_dict(),
                    }
                return {
                    "session_id": session_id,
                    "workflow_type": "MOVIE_TICKET",
                    "stage": "OFFICIAL_HANDOFF",
                    "execution_status": "OFFICIAL_HANDOFF",
                    "integration_status": "NOT_CONNECTED",
                    "collected_details": collected,
                    "handoff_links": links,
                    "assistant_message": "No ticketing API is connected, so no ticket was reserved. Use the official BookMyShow link below to pick real seats and complete payment.",
                    "execution_result": {"handoff_links": links, "verified_order": False},
                }

            d = extract_date(cleaned, norm.normalized_text)
            t = extract_time(cleaned, norm.normalized_text)
            if d and d.is_valid:
                collected["date"] = d.normalized_value
            if t and t.is_valid:
                collected["showtime"] = t.normalized_value
            if asking == "movie_or_event" and len(cleaned) >= 2:
                collected["movie_or_event"] = cleaned.rstrip(".!?")
            elif asking == "city" and len(cleaned) >= 2:
                collected["city"] = cleaned.rstrip(".!?").title()
            elif asking == "ticket_count":
                m_cnt = re.search(r"\d{1,2}", cleaned)
                if m_cnt:
                    collected["ticket_count"] = int(m_cnt.group(0))

            for key, prompt in [
                ("movie_or_event", "Which movie or event would you like to book tickets for?"),
                ("city", "Which city or theater area?"),
                ("date", "Which date would you like to go?"),
                ("ticket_count", "How many tickets do you need?"),
            ]:
                if not collected.get(key):
                    state.update({"collected": collected, "asking": key, "stage": "COLLECTING_DETAILS"})
                    _persist(conn, session_id, state, cfg.session_context_ttl_minutes)
                    return {
                        "session_id": session_id,
                        "workflow_type": "MOVIE_TICKET",
                        "stage": "COLLECTING_DETAILS",
                        "asking_field": key,
                        "execution_status": "CONNECTED_API" if desc.status == IntegrationConnectionStatus.CONNECTED else "OFFICIAL_HANDOFF",
                        "integration_status": desc.status.value,
                        "collected_details": collected,
                        "handoff_links": [],
                        "assistant_message": prompt,
                        "execution_result": None,
                    }

            links = build_official_handoffs("MOVIE_TICKET", collected)
            state.update({"collected": collected, "asking": None, "stage": "AWAITING_CONFIRMATION"})
            _persist(conn, session_id, state, cfg.session_context_ttl_minutes)
            return {
                "session_id": session_id,
                "workflow_type": "MOVIE_TICKET",
                "stage": "AWAITING_CONFIRMATION",
                "execution_status": "CONNECTED_API" if desc.status == IntegrationConnectionStatus.CONNECTED else "OFFICIAL_HANDOFF",
                "integration_status": desc.status.value,
                "collected_details": collected,
                "handoff_links": links,
                "assistant_message": (
                    f"Movie/Event Summary:\n- Show: {collected['movie_or_event']}\n- City: {collected['city']}\n"
                    f"- Date: {collected['date']}\n- Tickets: {collected['ticket_count']}\n"
                    "Confirm to open official BookMyShow showtimes (no ticket is reserved automatically unless a ticketing API is connected)."
                ),
                "execution_result": None,
            }

        # ── RIDE BOOKING (`RIDE_BOOKING`) ──
        if wf_type == "RIDE_BOOKING":
            adapter = get_integration_adapter("ride")
            desc = adapter.get_descriptor()
            if state.get("stage") == "AWAITING_CONFIRMATION" and (is_affirmative_reply(cleaned) or is_affirmative_reply(norm.normalized_text)):
                links = build_official_handoffs("RIDE_BOOKING", collected)
                clear_session_context(conn, session_id)
                if desc.status == IntegrationConnectionStatus.CONNECTED:
                    ext = adapter.execute(state["draft_id"], collected)
                    return {
                        "session_id": session_id,
                        "workflow_type": "RIDE_BOOKING",
                        "stage": "ORDER_PLACED" if (ext.success and ext.verified and ext.external_reference_id) else "PROVIDER_ERROR",
                        "execution_status": "CONNECTED_API",
                        "integration_status": ext.integration_status.value,
                        "collected_details": collected,
                        "handoff_links": [],
                        "assistant_message": ext.message,
                        "execution_result": ext.to_dict(),
                    }
                return {
                    "session_id": session_id,
                    "workflow_type": "RIDE_BOOKING",
                    "stage": "OFFICIAL_HANDOFF",
                    "execution_status": "OFFICIAL_HANDOFF",
                    "integration_status": "NOT_CONNECTED",
                    "collected_details": collected,
                    "handoff_links": links,
                    "assistant_message": "No ride-booking API is connected, so no cab/auto was booked automatically. Open Uber, Ola, or Google Maps Route below for real fares and booking.",
                    "execution_result": {"handoff_links": links, "verified_order": False},
                }

            collected.update(_extract_ride_slots(cleaned, asking))
            if location and location.get("address") and not collected.get("pickup"):
                collected["pickup"] = str(location["address"])
            for key, prompt in [
                ("vehicle_type", "Which ride do you need — cab, auto, or bike taxi?"),
                ("pickup", "Where should the ride pick you up from?"),
                ("drop", "Where is your drop location?"),
            ]:
                if not collected.get(key):
                    state.update({"collected": collected, "asking": key, "stage": "COLLECTING_DETAILS"})
                    _persist(conn, session_id, state, cfg.session_context_ttl_minutes)
                    return {
                        "session_id": session_id,
                        "workflow_type": "RIDE_BOOKING",
                        "stage": "COLLECTING_DETAILS",
                        "asking_field": key,
                        "execution_status": "CONNECTED_API" if desc.status == IntegrationConnectionStatus.CONNECTED else "OFFICIAL_HANDOFF",
                        "integration_status": desc.status.value,
                        "collected_details": collected,
                        "handoff_links": [],
                        "assistant_message": prompt,
                        "execution_result": None,
                    }

            links = build_official_handoffs("RIDE_BOOKING", collected)
            state.update({"collected": collected, "asking": None, "stage": "AWAITING_CONFIRMATION"})
            _persist(conn, session_id, state, cfg.session_context_ttl_minutes)
            return {
                "session_id": session_id,
                "workflow_type": "RIDE_BOOKING",
                "stage": "AWAITING_CONFIRMATION",
                "execution_status": "CONNECTED_API" if desc.status == IntegrationConnectionStatus.CONNECTED else "OFFICIAL_HANDOFF",
                "integration_status": desc.status.value,
                "collected_details": collected,
                "handoff_links": links,
                "assistant_message": (
                    f"Ride Summary:\n- Vehicle: {collected['vehicle_type']}\n- Pickup: {collected['pickup']}\n"
                    f"- Drop: {collected['drop']}\n"
                    "Confirm to launch official Uber / Ola / Google Maps handoff links (no ride is booked automatically unless a ride API is connected)."
                ),
                "execution_result": None,
            }

    return {
        "session_id": session_id,
        "workflow_type": wf_type,
        "stage": "UNSUPPORTED",
        "execution_status": "NOT_CONNECTED",
        "integration_status": "NOT_CONNECTED",
        "collected_details": collected,
        "handoff_links": [],
        "assistant_message": "Unable to process this workflow turn.",
        "execution_result": None,
    }
