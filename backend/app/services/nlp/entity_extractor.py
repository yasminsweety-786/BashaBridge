"""Entity extraction and validation for Telugu-English code-mixed requests.

Design rule: NEVER invent missing dates, times, order IDs, names, or descriptions.
If a value is missing or ambiguous (e.g., hour without AM/PM), explicitly flag it.
"""

from __future__ import annotations

import calendar
import re
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any, Dict, List, Optional, Tuple

from app.schemas import IntentType

MONTH_MAP = {
    "jan": 1, "january": 1,
    "feb": 2, "february": 2,
    "mar": 3, "march": 3,
    "apr": 4, "april": 4,
    "may": 5,
    "jun": 6, "june": 6,
    "jul": 7, "july": 7,
    "aug": 8, "august": 8,
    "sep": 9, "sept": 9, "september": 9,
    "oct": 10, "october": 10,
    "nov": 11, "november": 11,
    "dec": 12, "december": 12,
}

WEEKDAY_MAP = {
    "monday": 0, "mon": 0,
    "tuesday": 1, "tue": 1, "tues": 1,
    "wednesday": 2, "wed": 2,
    "thursday": 3, "thu": 3, "thur": 3, "thurs": 3,
    "friday": 4, "fri": 4,
    "saturday": 5, "sat": 5,
    "sunday": 6, "sun": 6,
}

MANDATORY_ENTITIES: Dict[IntentType, List[str]] = {
    IntentType.BOOK_APPOINTMENT: ["date", "time"],
    IntentType.CHECK_ORDER_STATUS: ["order_id"],
    IntentType.REGISTER_COMPLAINT: ["complaint_description"],
    IntentType.UNKNOWN: [],
}

ORDER_STOPWORDS = {
    "STATUS", "CHECK", "TRACK", "ORDER", "ORDERS", "ENTI", "WHAT", "WHERE",
    "PLEASE", "MY", "THE", "IS", "ID", "NUMBER", "NO", "NUM", "NUMBR",
    "CHEYYALI", "CHEYYANDI", "CHEYALI", "CHEYANDI", "NAKU", "NAAKU",
    "TODAY", "TOMORROW", "DELIVERY", "SHIPMENT", "PARCEL", "ABOUT", "COMPLAINT",
    "REGISTER", "ISSUE", "LATE", "DELAYED", "DAMAGED", "WRONG", "NOT", "RECEIVED",
    "NEED", "TELL", "DONE", "ARRIVED", "HOW", "WHEN", "AND", "ALSO",
}

COMPLAINT_CATEGORIES: List[Tuple[str, List[str]]] = [
    ("damaged_item", ["damaged", "damage", "broken", "defective", "faulty", "pagilindi", "pagilipoyindi", "cracked"]),
    ("wrong_or_missing_item", ["wrong item", "wrong product", "wrong order", "missing item", "missing part", "thappu", "tappu"]),
    ("delivery_delay", ["late", "delay", "delayed", "not received", "not_received", "raledu", "raaledu", "alasyam", "slow delivery"]),
    ("billing", ["refund", "charged twice", "overcharged", "payment", "billing", "money deducted", "fraud"]),
    ("service_quality", ["rude", "bad service", "poor quality", "worst service", "unprofessional"]),
]


@dataclass
class EntityExtractionItem:
    entity_type: str
    entity_value: str
    normalized_value: Optional[str] = None
    source: str = "auto"
    is_valid: bool = True
    validation_note: Optional[str] = None


@dataclass
class EntityExtractionResult:
    entities: Dict[str, Any] = field(default_factory=dict)
    details: List[EntityExtractionItem] = field(default_factory=list)
    missing_entities: List[str] = field(default_factory=list)
    validation_errors: List[str] = field(default_factory=list)


def _today() -> date:
    return date.today()


def extract_date(text: str, normalized_text: str, ref_date: Optional[date] = None) -> Optional[EntityExtractionItem]:
    today = ref_date or _today()
    lower = (text or "").lower()
    norm = (normalized_text or "").lower()

    # 1. Explicit ISO date YYYY-MM-DD
    m = re.search(r"\b(\d{4})[-/](\d{1,2})[-/](\d{1,2})\b", lower)
    if m:
        year, month, day = int(m.group(1)), int(m.group(2)), int(m.group(3))
        try:
            d = date(year, month, day)
            return EntityExtractionItem(
                entity_type="date",
                entity_value=m.group(0),
                normalized_value=d.isoformat(),
                is_valid=True,
            )
        except ValueError:
            return EntityExtractionItem(
                entity_type="date",
                entity_value=m.group(0),
                normalized_value=None,
                is_valid=False,
                validation_note=f"'{m.group(0)}' is not a valid calendar date.",
            )

    # 2. DD/MM/YYYY or DD-MM-YYYY (common in India)
    m = re.search(r"\b(\d{1,2})[-/](\d{1,2})[-/](\d{4})\b", lower)
    if m:
        day, month, year = int(m.group(1)), int(m.group(2)), int(m.group(3))
        try:
            d = date(year, month, day)
            return EntityExtractionItem(
                entity_type="date",
                entity_value=m.group(0),
                normalized_value=d.isoformat(),
                is_valid=True,
            )
        except ValueError:
            return EntityExtractionItem(
                entity_type="date",
                entity_value=m.group(0),
                normalized_value=None,
                is_valid=False,
                validation_note=f"'{m.group(0)}' is not a valid DD/MM/YYYY date.",
            )

    # 3. "10 January 2027" or "10th Jan"
    month_pat = "|".join(MONTH_MAP.keys())
    m = re.search(rf"\b(\d{{1,2}})(?:st|nd|rd|th)?\s+({month_pat})(?:\s+(\d{{4}}))?\b", lower)
    if m:
        day = int(m.group(1))
        month = MONTH_MAP[m.group(2)]
        year = int(m.group(3)) if m.group(3) else today.year
        try:
            d = date(year, month, day)
            if not m.group(3) and d < today:
                d = date(year + 1, month, day)
            return EntityExtractionItem(
                entity_type="date",
                entity_value=m.group(0),
                normalized_value=d.isoformat(),
                is_valid=True,
            )
        except ValueError:
            return EntityExtractionItem(
                entity_type="date",
                entity_value=m.group(0),
                normalized_value=None,
                is_valid=False,
                validation_note=f"'{m.group(0)}' is not a valid calendar date.",
            )

    # 4. "January 10, 2027" or "Jan 10"
    m = re.search(rf"\b({month_pat})\s+(\d{{1,2}})(?:st|nd|rd|th)?(?:,?\s+(\d{{4}}))?\b", lower)
    if m:
        month = MONTH_MAP[m.group(1)]
        day = int(m.group(2))
        year = int(m.group(3)) if m.group(3) else today.year
        try:
            d = date(year, month, day)
            if not m.group(3) and d < today:
                d = date(year + 1, month, day)
            return EntityExtractionItem(
                entity_type="date",
                entity_value=m.group(0),
                normalized_value=d.isoformat(),
                is_valid=True,
            )
        except ValueError:
            return EntityExtractionItem(
                entity_type="date",
                entity_value=m.group(0),
                normalized_value=None,
                is_valid=False,
                validation_note=f"'{m.group(0)}' is not a valid calendar date.",
            )

    # 5. Relative dates (check day_after_tomorrow before tomorrow)
    if "day_after_tomorrow" in norm or "day after tomorrow" in lower or "ellundi" in lower or "ఎల్లుండి" in lower:
        d = today + timedelta(days=2)
        return EntityExtractionItem("date", "day after tomorrow", d.isoformat(), is_valid=True)

    if re.search(r"\btomorrow\b", norm) or re.search(r"\b(repu|reppu|repati|tmrw|tmr)\b", lower) or "రేపు" in lower:
        d = today + timedelta(days=1)
        return EntityExtractionItem("date", "tomorrow", d.isoformat(), is_valid=True)

    if re.search(r"\btoday\b", norm) or re.search(r"\b(ivala|ivvala|eroju|eeroju|ee roju|tdy)\b", lower) or "ఈరోజు" in lower:
        return EntityExtractionItem("date", "today", today.isoformat(), is_valid=True)

    # 6. Weekday names (e.g., "next monday", "friday")
    wd_pat = "|".join(WEEKDAY_MAP.keys())
    m = re.search(rf"\b(next\s+)?({wd_pat})\b", lower)
    if m:
        is_next = bool(m.group(1))
        target_wd = WEEKDAY_MAP[m.group(2)]
        delta = (target_wd - today.weekday()) % 7
        if delta == 0:
            delta = 7
        elif is_next and delta < 7:
            delta += 7 if (today.weekday() < target_wd and delta <= 2) else 0
        d = today + timedelta(days=delta)
        return EntityExtractionItem("date", m.group(0), d.isoformat(), is_valid=True)

    return None


def _format_12h(hour24: int, minute: int) -> str:
    suffix = "AM" if hour24 < 12 else "PM"
    hour12 = hour24 % 12
    if hour12 == 0:
        hour12 = 12
    return f"{hour12:02d}:{minute:02d} {suffix}"


def extract_time(text: str, normalized_text: str) -> Optional[EntityExtractionItem]:
    lower = (text or "").lower()
    norm = (normalized_text or "").lower()

    has_morning = bool(re.search(r"\b(morning|podunna|podduna|udayam)\b", norm) or "ఉదయం" in lower)
    has_afternoon = bool(re.search(r"\b(afternoon|madhyanam|madhyahnam)\b", norm) or "మధ్యాహ్నం" in lower)
    has_evening = bool(re.search(r"\b(evening|sayantram|saayantram)\b", norm) or "సాయంత్రం" in lower)
    has_night = bool(re.search(r"\b(night|ratri|raatri)\b", norm) or "రాత్రి" in lower)

    # 1. Explicit 12-hour format with AM/PM: "10 AM", "10:30 pm", "10.30am"
    m = re.search(r"\b(\d{1,2})(?:[:.](\d{2}))?\s*(a\.?m\.?|p\.?m\.?)\b", lower)
    if m:
        hour = int(m.group(1))
        minute = int(m.group(2)) if m.group(2) else 0
        ampm = m.group(3).replace(".", "").upper()
        if 1 <= hour <= 12 and 0 <= minute <= 59:
            hour24 = (hour % 12) + (12 if ampm == "PM" else 0)
            return EntityExtractionItem(
                entity_type="time",
                entity_value=m.group(0).strip(),
                normalized_value=_format_12h(hour24, minute),
                is_valid=True,
            )
        return EntityExtractionItem(
            entity_type="time",
            entity_value=m.group(0).strip(),
            normalized_value=None,
            is_valid=False,
            validation_note=f"'{m.group(0)}' is not a valid 12-hour time.",
        )

    # 2. Explicit 24-hour HH:MM format: "14:30", "09:15"
    m = re.search(r"\b([01]?\d|2[0-3]):([0-5]\d)\b", lower)
    if m:
        hour = int(m.group(1))
        minute = int(m.group(2))
        if hour >= 13 or hour == 0:
            return EntityExtractionItem(
                entity_type="time",
                entity_value=m.group(0),
                normalized_value=_format_12h(hour, minute),
                is_valid=True,
            )
        # Hours 1..12 in HH:MM without AM/PM — infer ONLY when explicit period word exists
        if has_morning:
            return EntityExtractionItem("time", m.group(0), _format_12h(hour % 12, minute), is_valid=True)
        if has_afternoon or has_evening or has_night:
            h24 = hour if hour == 12 else hour + 12
            return EntityExtractionItem("time", m.group(0), _format_12h(h24, minute), is_valid=True)
        return EntityExtractionItem(
            entity_type="time",
            entity_value=m.group(0),
            normalized_value=None,
            is_valid=False,
            validation_note="Please specify AM or PM for this time.",
        )

    # 3. Telugu / English bare hour cues: "10 ki", "10 gantalki", "at 4", "5 o clock"
    m = re.search(r"\b(?:at\s+)?(\d{1,2})\s*(?:o'?\s*clock|gantalki|gantalaki|gantalaku|gantalu|hrs|hr|ki)\b", norm)
    if not m:
        m = re.search(r"\bat\s+(\d{1,2})\b", norm)
    if m:
        hour = int(m.group(1))
        if 1 <= hour <= 12:
            if has_morning:
                h24 = 0 if hour == 12 else hour
                return EntityExtractionItem("time", m.group(0).strip(), _format_12h(h24, 0), is_valid=True)
            if has_afternoon or has_evening or has_night:
                h24 = hour if hour == 12 else hour + 12
                return EntityExtractionItem("time", m.group(0).strip(), _format_12h(h24, 0), is_valid=True)
            # Do NOT guess AM/PM!
            return EntityExtractionItem(
                entity_type="time",
                entity_value=m.group(0).strip(),
                normalized_value=None,
                is_valid=False,
                validation_note=f"Found hour '{hour}', but AM/PM is missing. Please specify AM or PM.",
            )
        if 13 <= hour <= 23:
            return EntityExtractionItem("time", m.group(0).strip(), _format_12h(hour, 0), is_valid=True)

    return None


def extract_service_or_person(text: str) -> Optional[EntityExtractionItem]:
    cleaned = (text or "").strip()

    # Doctor name pattern: "Dr. Rao", "Dr Srinivas", "doctor Priya"
    _non_name = r"(?:appointment|apointment|book|slot|checkup|visit|consultation|tomorrow|today|repu|ivala|ki|tho|with|for|at|on|and|need|please|morning|afternoon|evening|night)"
    m = re.search(
        rf"\b(?:dr\.?|doctor)\s+(?!{_non_name}\b)([A-Za-z]{{2,20}})(?:\s+(?!{_non_name}\b)([A-Z][a-z]{{1,20}}))?\b",
        cleaned,
        flags=re.IGNORECASE,
    )
    if m:
        parts = [m.group(1)] + ([m.group(2)] if m.group(2) else [])
        candidate = " ".join(parts).strip()
        if candidate.lower() not in {"appointment", "ki", "tho", "with", "for", "tomorrow", "today", "book", "need", "checkup", "visit", "slot"}:
            name = f"Dr. {candidate.title()}"
            return EntityExtractionItem("service_or_person", name, name, is_valid=True)

    # Explicit "with <name>" pattern
    m = re.search(r"\b(?:with|to\s+meet)\s+([A-Za-z][A-Za-z.\s]{1,30}?)(?=\s+(?:on|at|tomorrow|today|repu|ivala|for|and|ki|book|$)|[.,;]|$)", cleaned, flags=re.IGNORECASE)
    if m:
        val = m.group(1).strip()
        if val.lower() not in {"me", "us", "you", "my", "the", "a"} and len(val) >= 2:
            return EntityExtractionItem("service_or_person", val, val.title(), is_valid=True)

    # Known appointment services
    service_patterns = [
        r"\b(dental\s+checkup|dentist|eye\s+checkup|blood\s+test|general\s+checkup|checkup|health\s+checkup|physio(?:therapy)?|haircut|salon|spa|consultation|service\s+visit|car\s+service|ac\s+service|vaccination|demo|interview)\b",
    ]
    for pat in service_patterns:
        m = re.search(pat, cleaned, flags=re.IGNORECASE)
        if m:
            val = m.group(1).strip()
            return EntityExtractionItem("service_or_person", val, val.title(), is_valid=True)

    return None


def extract_order_id(text: str) -> Optional[EntityExtractionItem]:
    cleaned = (text or "").strip()

    # 1. Explicit ORD-XXXX / ORDXXXX format (highest confidence)
    m = re.search(r"\b(ORD[\-_]?\d{3,10})\b", cleaned, flags=re.IGNORECASE)
    if m:
        raw = m.group(1).upper()
        norm_id = raw if "-" in raw else re.sub(r"^ORD_?(\d+)$", r"ORD-\1", raw)
        return EntityExtractionItem("order_id", m.group(1), norm_id, is_valid=True)

    # 2. Explicit "order id / order number / order # / order <token>"
    m = re.search(
        r"\b(?:order\s*(?:id|number|no\.?|num|#)?\s*[:#\-]?\s*)([A-Za-z0-9][A-Za-z0-9\-]{2,15})\b",
        cleaned,
        flags=re.IGNORECASE,
    )
    if m:
        candidate = m.group(1).strip("-:")
        if candidate.upper() not in ORDER_STOPWORDS and any(ch.isdigit() for ch in candidate):
            return EntityExtractionItem("order_id", candidate, candidate.upper(), is_valid=True)

    # 3. Hash-prefixed ID like "#12345" or "#AB901"
    m = re.search(r"#([A-Za-z0-9\-]{3,15})\b", cleaned)
    if m:
        candidate = m.group(1)
        if candidate.upper() not in ORDER_STOPWORDS:
            return EntityExtractionItem("order_id", m.group(0), candidate.upper(), is_valid=True)

    # 4. Standalone numeric ID (>= 4 digits, not a year like 2026/2027) when text mentions order or status
    if re.search(r"\b(order|status|parcel|delivery|complaint|ordr)\b", cleaned, flags=re.IGNORECASE):
        for m in re.finditer(r"\b(\d{4,10})\b", cleaned):
            num = m.group(1)
            if num in {"2024", "2025", "2026", "2027", "2028", "2029", "2030"}:
                continue
            return EntityExtractionItem("order_id", num, num, is_valid=True)

    return None


def _infer_complaint_category(description: str) -> str:
    lower = description.lower()
    for category, keywords in COMPLAINT_CATEGORIES:
        if any(kw in lower for kw in keywords):
            return category
    return "general"


def extract_complaint_description(text: str, order_id_raw: Optional[str] = None) -> Optional[EntityExtractionItem]:
    cleaned = (text or "").strip()
    if not cleaned:
        return None

    # Remove generic request boilerplate while preserving the actual complaint substance
    desc = cleaned
    strip_patterns = [
        r"\b(naaku|naku|nenu|my|naa|please|plz|pls|konchem|koncham|dayachesi|andi|anna)\b",
        r"\b(register|file|raise|submit|lodge|pettandi|pettali|cheyyali|cheyali|cheyyandi|cheyandi|cheppandi)\b",
        r"\b(complaint|komplaint|compalint|complain|cmplnt|complnt|phiryadu|firyadu|ఫిర్యాదు|కంప్లైంట్|రిజిస్టర్)\b",
        r"\b(want\s+to|need\s+to|would\s+like\s+to|i\s+have\s+a|a|an|about|regarding|gurinchi|gurunchi|for|on|of)\b",
        r"\b(order\s*(?:id|number|no\.?)?)\b",
    ]
    for pat in strip_patterns:
        desc = re.sub(pat, " ", desc, flags=re.IGNORECASE)

    if order_id_raw:
        desc = desc.replace(order_id_raw, " ")

    desc = re.sub(r"^[,\s:\-.;]+|[,\s:\-.;]+$", "", desc)
    desc = re.sub(r"\s+", " ", desc).strip()

    # Reject empty or non-descriptive leftovers like "kavali", "oka", "oka issue"
    meaningless = {"", "oka", "one", "issue", "problem", "samasya", "kavali", "kaavali", "need", "ok", "yes", "hi", "hello"}
    if desc.lower() in meaningless or len(desc) < 4:
        return None

    return EntityExtractionItem(
        entity_type="complaint_description",
        entity_value=desc,
        normalized_value=desc,
        is_valid=True,
    )


def validate_date_value(raw_value: str) -> Tuple[bool, Optional[str], Optional[str]]:
    if not raw_value or not str(raw_value).strip():
        return False, None, "Date is required."
    s = str(raw_value).strip()
    parsed = extract_date(s, s.lower())
    if parsed:
        return parsed.is_valid, parsed.normalized_value, parsed.validation_note
    return False, None, f"Could not parse '{s}' as a valid date (use YYYY-MM-DD, DD/MM/YYYY, or 'tomorrow')."


def validate_time_value(raw_value: str) -> Tuple[bool, Optional[str], Optional[str]]:
    if not raw_value or not str(raw_value).strip():
        return False, None, "Time is required."
    s = str(raw_value).strip()
    parsed = extract_time(s, s.lower())
    if parsed:
        return parsed.is_valid, parsed.normalized_value, parsed.validation_note
    return False, None, f"Could not parse '{s}' as a valid time (use e.g. '10:00 AM' or '14:30')."


def validate_order_id_value(raw_value: str) -> Tuple[bool, Optional[str], Optional[str]]:
    if not raw_value or not str(raw_value).strip():
        return False, None, "Order ID is required."
    s = str(raw_value).strip().upper()
    if s in ORDER_STOPWORDS or len(s) < 3 or not re.match(r"^[A-Z0-9#\-_]{3,20}$", s):
        return False, None, f"'{raw_value}' does not look like a valid Order ID."
    norm = re.sub(r"^ORD_?(\d+)$", r"ORD-\1", s.lstrip("#"))
    return True, norm, None


def extract_entities(
    intent: IntentType,
    original_text: str,
    normalized_text: str,
    ref_date: Optional[date] = None,
) -> EntityExtractionResult:
    """Extract and validate entities for a specific intent."""
    result = EntityExtractionResult()

    if intent == IntentType.BOOK_APPOINTMENT:
        d = extract_date(original_text, normalized_text, ref_date=ref_date)
        if d:
            result.details.append(d)
            if d.is_valid:
                result.entities["date"] = d.normalized_value
            else:
                result.entities["date"] = d.entity_value
                if d.validation_note:
                    result.validation_errors.append(d.validation_note)

        t = extract_time(original_text, normalized_text)
        if t:
            result.details.append(t)
            if t.is_valid:
                result.entities["time"] = t.normalized_value
            else:
                result.entities["time"] = t.entity_value
                if t.validation_note:
                    result.validation_errors.append(t.validation_note)

        svc = extract_service_or_person(original_text)
        if svc:
            result.details.append(svc)
            result.entities["service_or_person"] = svc.normalized_value or svc.entity_value

    elif intent == IntentType.CHECK_ORDER_STATUS:
        oid = extract_order_id(original_text)
        if oid:
            result.details.append(oid)
            result.entities["order_id"] = oid.normalized_value if oid.is_valid else oid.entity_value
            if not oid.is_valid and oid.validation_note:
                result.validation_errors.append(oid.validation_note)

    elif intent == IntentType.REGISTER_COMPLAINT:
        oid = extract_order_id(original_text)
        if oid:
            result.details.append(oid)
            result.entities["order_id"] = oid.normalized_value if oid.is_valid else oid.entity_value
        desc = extract_complaint_description(original_text, oid.entity_value if oid else None)
        if desc:
            result.details.append(desc)
            result.entities["complaint_description"] = desc.normalized_value
            cat = _infer_complaint_category(desc.normalized_value or desc.entity_value)
            result.entities["category"] = cat
            result.details.append(
                EntityExtractionItem("category", cat, cat, source="auto", is_valid=True)
            )

    result.missing_entities = compute_missing_entities(intent, result.details, result.entities)
    return result


def compute_missing_entities(
    intent: IntentType,
    details: List[EntityExtractionItem],
    entities: Dict[str, Any],
) -> List[str]:
    """Return mandatory entity names that are missing or invalid."""
    required = MANDATORY_ENTITIES.get(intent, [])
    detail_map = {d.entity_type: d for d in details}
    missing: List[str] = []
    for req in required:
        val = entities.get(req)
        detail = detail_map.get(req)
        if val is None or str(val).strip() == "":
            missing.append(req)
        elif detail is not None and not detail.is_valid:
            missing.append(req)
    return missing


def _friendly_date(iso_date: str) -> str:
    try:
        d = date.fromisoformat(iso_date)
        return d.strftime("%A, %Y-%m-%d")
    except Exception:
        return iso_date


def build_confirmation_prompt(intent: IntentType, entities: Dict[str, Any], tenglish: bool = False) -> str:
    """Build a natural, exact confirmation prompt clearly labeling local demo actions."""
    if intent == IntentType.BOOK_APPOINTMENT:
        d = _friendly_date(str(entities.get("date", "")))
        t = str(entities.get("time", ""))
        svc = entities.get("service_or_person")
        svc_part = f" with {svc}" if svc else ""
        if tenglish:
            return (
                f"Mee appointment{svc_part} {d} at {t} ki (local demo booking in SQLite). "
                "Confirm cheyyala?"
            )
        return (
            f"Your appointment{svc_part} is for {d} at {t} (local demo booking in SQLite). "
            "Shall I confirm it?"
        )
    if intent == IntentType.CHECK_ORDER_STATUS:
        oid = str(entities.get("order_id", ""))
        return f"I'll check the status for order {oid} (from local demonstration records). Shall I proceed?"
    if intent == IntentType.REGISTER_COMPLAINT:
        desc = str(entities.get("complaint_description", ""))
        oid = entities.get("order_id")
        order_part = f" for order {oid}" if oid else ""
        return f"I'll register a complaint{order_part}: \"{desc}\" (saved locally in SQLite). Shall I submit it?"
    return "Shall I confirm this action?"


def build_clarification_prompt(
    intent: IntentType,
    missing_entities: List[str],
    validation_errors: List[str],
    ambiguity_note: Optional[str] = None,
    entities: Optional[Dict[str, Any]] = None,
    previous_prompt: Optional[str] = None,
    is_low_confidence: bool = False,
    confidence_reason: Optional[str] = None,
    tenglish: bool = False,
) -> Optional[str]:
    """Ask ONE specific, conversational clarification question at a time.

    Never asks for information already provided, and distinguishes missing
    details from speech-recognition or confidence uncertainty.
    """
    if ambiguity_note:
        return ambiguity_note

    if intent == IntentType.UNKNOWN:
        return (
            "I'm not sure what you'd like me to do. Right now I can help book a local demo "
            "appointment, check a demo order status, or register a complaint. Which one do you need?"
        )

    known = entities or {}

    # Priority 1: validation error on a provided value (e.g., missing AM/PM or invalid date)
    if validation_errors:
        first_err = validation_errors[0]
        if "AM/PM" in first_err:
            raw_time = known.get("time", "that time")
            return f"Got it — you mentioned {raw_time}. Did you mean AM or PM?"
        if "not a valid calendar date" in first_err or "Could not parse" in first_err:
            return f"{first_err} Could you provide a valid date (for example, Friday or 2027-01-10)?"
        return f"{first_err} Could you clarify that detail?"

    # Priority 2: ask for EXACTLY ONE missing mandatory slot, acknowledging what we already have!
    if missing_entities:
        target = missing_entities[0]
        repeated = bool(previous_prompt and target.replace("_", " ") in previous_prompt.lower())

        if intent == IntentType.BOOK_APPOINTMENT:
            if target == "date":
                if known.get("time"):
                    return (
                        f"Okay, {known['time']} note chesanu. E date ki appointment kavali?"
                        if tenglish
                        else f"Sure, I noted {known['time']}. Which date would you prefer for the appointment?"
                    )
                if repeated:
                    return (
                        "Appointment date inka kavali — example: \"tomorrow\", \"Friday\", or \"2027-01-10\"."
                        if tenglish
                        else "I still need the appointment date — for example, \"tomorrow\", \"Friday\", or \"2027-01-10\"."
                    )
                return "E date ki appointment kavali?" if tenglish else "Sure. Which date would you prefer?"
            if target == "time":
                d_label = _friendly_date(str(known["date"])) if known.get("date") else None
                if repeated:
                    return (
                        "Time AM/PM tho cheppandi — example: \"10 AM\" or \"4:30 PM\"."
                        if tenglish
                        else "I still need the time with AM or PM — for example, \"10 AM\" or \"4:30 PM\"."
                    )
                if d_label:
                    return (
                        f"Got it, {d_label}. Ye time ki kavali?"
                        if tenglish
                        else f"Got it, {d_label}. What time would you prefer?"
                    )
                return "Ye time ki kavali? (AM/PM tho cheppandi)" if tenglish else "What time would you prefer? (Please include AM or PM.)"

        if intent == IntentType.CHECK_ORDER_STATUS:
            if target == "order_id":
                if repeated:
                    return "Order status check cheyyadaniki mee Order ID kavali (demo ID example: ORD-1001)." if tenglish else "I still need your Order ID to look up the status (for example, demo ID ORD-1001)."
                return "Mee Order ID enti? (Demo ID example: ORD-1001)" if tenglish else "Sure. What is your Order ID? (For example, demo ID ORD-1001.)"

        if intent == IntentType.REGISTER_COMPLAINT:
            if target == "complaint_description":
                if repeated:
                    return "Problem gurinchi oka chinna sentence cheppandi (example: \"delivery late ayindi\" or \"item damaged\")." if tenglish else "Please share a short sentence describing the problem (for example, \"delivery is delayed\" or \"item arrived damaged\")."
                if known.get("order_id"):
                    return f"Got it, order {known['order_id']}. Problem enti konchem cheppandi?" if tenglish else f"Got it, order {known['order_id']}. What issue would you like to report?"
                return "Mee complaint enti konchem cheppandi?" if tenglish else "I can help register a complaint. What issue did you face?"

        return f"Please provide the {target.replace('_', ' ')}."

    # Priority 3: no missing slots, so explain low confidence / STT uncertainty clearly!
    if is_low_confidence or confidence_reason:
        return confidence_reason or (
            "I extracted the details above, but I'm not fully certain I understood your intent. "
            "Please confirm if this looks right, edit any detail, or rephrase your request."
        )

    return None


def validate_entity_overrides(
    intent: IntentType,
    existing_entities: Dict[str, Any],
    overrides: Dict[str, Any],
) -> Tuple[Dict[str, Any], List[EntityExtractionItem], List[str], List[str]]:
    """Merge and validate user-provided entity edits before confirmation/execution."""
    merged = dict(existing_entities)
    details: List[EntityExtractionItem] = []
    errors: List[str] = []

    allowed_keys = {
        IntentType.BOOK_APPOINTMENT: {"date", "time", "service_or_person"},
        IntentType.CHECK_ORDER_STATUS: {"order_id"},
        IntentType.REGISTER_COMPLAINT: {"complaint_description", "order_id", "category"},
        IntentType.UNKNOWN: set(),
    }[intent]

    for key, raw_val in overrides.items():
        if key not in allowed_keys:
            continue
        if raw_val is None or str(raw_val).strip() == "":
            merged.pop(key, None)
            continue
        val_str = str(raw_val).strip()
        if key == "date":
            ok, norm_v, note = validate_date_value(val_str)
            merged[key] = norm_v if ok else val_str
            details.append(EntityExtractionItem(key, val_str, norm_v, source="user_edit", is_valid=ok, validation_note=note))
            if not ok and note:
                errors.append(note)
        elif key == "time":
            ok, norm_v, note = validate_time_value(val_str)
            merged[key] = norm_v if ok else val_str
            details.append(EntityExtractionItem(key, val_str, norm_v, source="user_edit", is_valid=ok, validation_note=note))
            if not ok and note:
                errors.append(note)
        elif key == "order_id":
            ok, norm_v, note = validate_order_id_value(val_str)
            merged[key] = norm_v if ok else val_str
            details.append(EntityExtractionItem(key, val_str, norm_v, source="user_edit", is_valid=ok, validation_note=note))
            if not ok and note:
                errors.append(note)
        elif key == "complaint_description":
            ok = len(val_str) >= 4
            note = None if ok else "Complaint description must be at least 4 characters."
            merged[key] = val_str
            details.append(EntityExtractionItem(key, val_str, val_str, source="user_edit", is_valid=ok, validation_note=note))
            if not ok and note:
                errors.append(note)
        else:
            merged[key] = val_str
            details.append(EntityExtractionItem(key, val_str, val_str, source="user_edit", is_valid=True))

    # Re-validate existing untouched mandatory fields as well
    for k, v in merged.items():
        if any(d.entity_type == k for d in details):
            continue
        if k == "date":
            ok, norm_v, note = validate_date_value(str(v))
            details.append(EntityExtractionItem(k, str(v), norm_v, source="auto", is_valid=ok, validation_note=note))
            if not ok and note:
                errors.append(note)
        elif k == "time":
            ok, norm_v, note = validate_time_value(str(v))
            details.append(EntityExtractionItem(k, str(v), norm_v, source="auto", is_valid=ok, validation_note=note))
            if not ok and note:
                errors.append(note)
        elif k == "order_id":
            ok, norm_v, note = validate_order_id_value(str(v))
            details.append(EntityExtractionItem(k, str(v), norm_v, source="auto", is_valid=ok, validation_note=note))
            if not ok and note:
                errors.append(note)
        else:
            details.append(EntityExtractionItem(k, str(v), str(v), source="auto", is_valid=True))

    missing = compute_missing_entities(intent, details, merged)
    return merged, details, missing, errors
