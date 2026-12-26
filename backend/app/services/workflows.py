"""Dynamic task-specific requirement-collection workflows for BhashaBridge AI.

Each supported task owns its own ordered slot schema, entity extractors,
validators, natural single-question clarification prompts, and summary format.
Never mixes appointment fields with travel fields, and never assumes missing
hospital, doctor, location, date, time, or contact information.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Tuple

from app.services.integrations.base import IntegrationConnectionStatus
from app.services.integrations.registry import get_integration_adapter
from app.services.nlp.entity_extractor import (
    extract_date,
    extract_order_id,
    extract_service_or_person,
    extract_time,
)

# Known Andhra Pradesh / Telangana & major Indian cities (non-exhaustive; free-form "X lo" / "in X" also works!)
KNOWN_CITIES = {
    "kakinada", "hyderabad", "hyd", "vizag", "visakhapatnam", "vijayawada",
    "tirupati", "warangal", "rajahmundry", "guntur", "kurnool", "nellore",
    "samalakota", "samalkot", "amalapuram", "bhimavaram", "eluru", "ongole",
    "kadapa", "anantapur", "nizamabad", "karimnagar", "khammam", "secunderabad",
    "bengaluru", "bangalore", "chennai", "mumbai", "delhi", "pune", "kolkata",
}

CITY_CANONICAL = {
    "hyd": "Hyderabad",
    "vizag": "Visakhapatnam",
    "samalkot": "Samalakota",
    "bangalore": "Bengaluru",
}

KNOWN_DEPARTMENTS = (
    "cardiology", "orthopedic", "orthopedics", "ortho", "pediatrics", "pediatric",
    "dermatology", "ent", "neurology", "gynecology", "ophthalmology", "eye",
    "dental", "dentistry", "general medicine", "general checkup", "physician",
    "physiotherapy", "gastroenterology", "urology", "psychiatry", "radiology",
    "diagnostic", "blood test", "lab test", "haircut", "hair styling", "spa",
)

APPOINTMENT_TYPE_PATTERNS: List[Tuple[str, str]] = [
    (r"\b(hospital|medical|clinical|clinic|doctor|dr\.?)\b", "Hospital / Clinic"),
    (r"\b(dental|dentist|tooth|teeth)\b", "Dental"),
    (r"\b(eye|ophthalmology|vision|optometrist)\b", "Eye Care"),
    (r"\b(salon|haircut|spa|parlor|parlour|grooming)\b", "Salon / Grooming"),
    (r"\b(diagnostic|lab\s*test|blood\s*test|scan|x[\-\s]?ray)\b", "Diagnostic / Lab"),
    (r"\b(physio(?:therapy)?|therapy|counseling|counselling)\b", "Therapy / Physio"),
]

PHONE_RE = re.compile(r"\b(?:\+91[\-\s]?)?([6-9]\d{9})\b")
EMAIL_RE = re.compile(r"\b([A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,})\b")


@dataclass
class WorkflowSlotSpec:
    key: str
    label: str
    question_en: str
    question_te: str
    required: bool = True


@dataclass
class WorkflowDefinition:
    workflow_type: str  # HOSPITAL_APPOINTMENT | SERVICE_APPOINTMENT | TRAVEL_BOOKING | CHECK_ORDER_STATUS | REGISTER_COMPLAINT
    integration_key: str  # appointment | travel | order_status | complaint
    display_name: str
    slots: List[WorkflowSlotSpec] = field(default_factory=list)


WORKFLOWS: Dict[str, WorkflowDefinition] = {
    "BOOK_APPOINTMENT": WorkflowDefinition(
        workflow_type="BOOK_APPOINTMENT",
        integration_key="appointment",
        display_name="Appointment Booking",
        slots=[
            WorkflowSlotSpec(
                "appointment_type",
                "Appointment Type",
                "Which type of appointment do you need? (e.g., hospital, dental, salon, diagnostic)",
                "Ye type appointment kavali? (e.g., hospital, dental, salon, diagnostic)",
            ),
            WorkflowSlotSpec(
                "location",
                "Location / City",
                "Which hospital, clinic, or location would you prefer?",
                "Ye hospital/clinic leda location lo kavali?",
            ),
            WorkflowSlotSpec(
                "provider_or_clinic",
                "Hospital / Clinic / Provider",
                "Which specific hospital, clinic, or provider would you like?",
                "Ye specific hospital leda clinic kavali?",
            ),
            WorkflowSlotSpec(
                "doctor_or_department",
                "Doctor / Department",
                "Which doctor or department do you need?",
                "Ye doctor leda department kavali?",
            ),
            WorkflowSlotSpec(
                "date",
                "Date",
                "Which date would you prefer?",
                "E date ki appointment kavali?",
            ),
            WorkflowSlotSpec(
                "time",
                "Time",
                "What time would you prefer? (Please include AM or PM.)",
                "Ye time ki kavali? (AM/PM tho cheppandi.)",
            ),
            WorkflowSlotSpec(
                "contact_info",
                "Contact (Phone or Email)",
                "Please share a phone number or email for the booking contact.",
                "Booking kosam mee phone number leda email cheppandi.",
            ),
        ],
    ),
    "TRAVEL_BOOKING": WorkflowDefinition(
        workflow_type="TRAVEL_BOOKING",
        integration_key="travel",
        display_name="Travel Reservation",
        slots=[
            WorkflowSlotSpec(
                "travel_mode",
                "Travel Mode",
                "Which mode of travel do you need — train, bus, or flight?",
                "Train, bus, leda flight — ye travel kavali?",
            ),
            WorkflowSlotSpec(
                "source",
                "From (Source)",
                "Which city or station are you travelling from?",
                "Ye city / station nunchi velthunnaru?",
            ),
            WorkflowSlotSpec(
                "destination",
                "To (Destination)",
                "Where are you travelling to?",
                "Ekkadiki velali (destination city/station)?",
            ),
            WorkflowSlotSpec(
                "travel_date",
                "Travel Date",
                "Which date would you like to travel?",
                "E date ki travel cheyyali?",
            ),
            WorkflowSlotSpec(
                "passenger_name",
                "Passenger Name",
                "What is the primary passenger's name?",
                "Passenger peru enti?",
            ),
            WorkflowSlotSpec(
                "passenger_count",
                "Number of Passengers",
                "How many passengers are travelling?",
                "Entha mandhi passengers?",
            ),
        ],
    ),
    "CHECK_ORDER_STATUS": WorkflowDefinition(
        workflow_type="CHECK_ORDER_STATUS",
        integration_key="order_status",
        display_name="Order Status Lookup",
        slots=[
            WorkflowSlotSpec(
                "order_id",
                "Order ID",
                "What is your Order ID? (For local demo lookup, try ORD-1001.)",
                "Mee Order ID enti? (Local demo lookup kosam ORD-1001 try cheyyandi.)",
            ),
        ],
    ),
    "REGISTER_COMPLAINT": WorkflowDefinition(
        workflow_type="REGISTER_COMPLAINT",
        integration_key="complaint",
        display_name="Complaint Registration",
        slots=[
            WorkflowSlotSpec(
                "category",
                "Complaint Category",
                "What type of issue is this — delivery delay, damaged item, wrong item, billing, or service quality?",
                "Idhi ye type problem — delivery delay, damaged item, wrong item, billing, leda service quality?",
            ),
            WorkflowSlotSpec(
                "complaint_description",
                "Description",
                "Please briefly describe the complaint or problem.",
                "Problem enti konchem clear ga cheppandi.",
            ),
            WorkflowSlotSpec(
                "order_id",
                "Order ID",
                "Which Order ID is this complaint related to? (Reply 'none' if not order-related.)",
                "Idi ye Order ID ki sambandinchi? (Order lekapothe 'none' ani cheppandi.)",
                required=False,
            ),
        ],
    ),
}


def _clean_place(raw: str) -> str:
    cleaned = re.sub(r"\b(lo|ki|nunchi|nundi|from|to|in|at|station|city|town)\b", "", raw, flags=re.IGNORECASE)
    cleaned = re.sub(r"^[,\s.\-]+|[,\s.\-]+$", "", cleaned).strip()
    if not cleaned:
        return ""
    return CITY_CANONICAL.get(cleaned.lower(), cleaned.title())


def extract_appointment_type(text: str) -> Optional[str]:
    lower = (text or "").lower()
    for pat, label in APPOINTMENT_TYPE_PATTERNS:
        if re.search(pat, lower):
            return label
    return None


def extract_location(text: str) -> Optional[str]:
    lower = (text or "").lower()
    # Tenglish: "Kakinada lo", "Hyderabad lo"
    m = re.search(r"\b([A-Za-z]{3,24})\s+lo\b", lower)
    if m and m.group(1) not in {"hospital", "clinic", "room", "time", "morning", "evening", "date", "app", "website", "this", "that"}:
        return _clean_place(m.group(1))
    # English: "in Kakinada", "at Hyderabad"
    m = re.search(r"\b(?:in|near)\s+([A-Za-z]{3,24})\b", lower)
    if m and m.group(1) not in {"the", "morning", "evening", "afternoon", "night", "advance", "time", "detail", "person", "general"}:
        return _clean_place(m.group(1))
    # Known city mentions
    for tok in re.findall(r"[A-Za-z]{3,24}", lower):
        if tok in KNOWN_CITIES:
            return _clean_place(tok)
    return None


def extract_provider_or_clinic(text: str) -> Optional[str]:
    cleaned = (text or "").strip()
    # Match "<Name> Hospital / Clinic / Nursing Home / Medical Center / Salon / Labs"
    m = re.search(
        r"\b([A-Z][A-Za-z]{2,20}(?:\s+[A-Z][A-Za-z]{2,20})?\s+(?:Hospital|Clinic|Medical\s+Cent(?:er|re)|Nursing\s+Home|Diagnostics|Labs|Salon|Care))\b",
        cleaned,
        flags=re.IGNORECASE,
    )
    if m:
        val = m.group(1).strip()
        if val.lower() not in {"hospital", "a hospital", "the hospital", "my hospital", "hospital appointment"}:
            return val.title()
    return None


def extract_doctor_or_department(text: str) -> Optional[str]:
    svc = extract_service_or_person(text)
    if svc and svc.is_valid:
        return svc.normalized_value or svc.entity_value
    lower = (text or "").lower()
    for dept in KNOWN_DEPARTMENTS:
        if re.search(rf"\b{re.escape(dept)}\b", lower):
            return dept.title()
    return None


def extract_contact_info(text: str) -> Optional[str]:
    m_email = EMAIL_RE.search(text or "")
    if m_email:
        return m_email.group(1)
    m_phone = PHONE_RE.search(text or "")
    if m_phone:
        return f"+91-{m_phone.group(1)}"
    return None


def extract_travel_mode(text: str) -> Optional[str]:
    lower = (text or "").lower()
    if re.search(r"\b(train|train_ticket|rail|railway|irctc|tatkal)\b", lower):
        return "train"
    if re.search(r"\b(bus|bus_ticket|apsrtc|tsrtc|redbus|volvo)\b", lower):
        return "bus"
    if re.search(r"\b(flight|flight_ticket|plane|air|airline|airways|indigo)\b", lower):
        return "flight"
    return None


def extract_route(text: str) -> Tuple[Optional[str], Optional[str]]:
    cleaned = (text or "").strip()
    # Tenglish: "samalakota nunchi vizag ki" / "hyd nundi delhi ki"
    m = re.search(
        r"\b([A-Za-z][A-Za-z\s]{1,22}?)\s+(?:nunchi|nundi)\s+([A-Za-z][A-Za-z\s]{1,22}?)\s+ki\b",
        cleaned,
        flags=re.IGNORECASE,
    )
    if m:
        return _clean_place(m.group(1)), _clean_place(m.group(2))
    # English: "from Hyderabad to Vizag"
    m = re.search(
        r"\bfrom\s+([A-Za-z][A-Za-z\s]{1,22}?)\s+to\s+([A-Za-z][A-Za-z\s]{1,22}?)(?=\s+(?:on|tomorrow|today|next|by|train|bus|flight|for|at|$)|[.,;]|$)",
        cleaned,
        flags=re.IGNORECASE,
    )
    if m:
        return _clean_place(m.group(1)), _clean_place(m.group(2))
    return None, None


def extract_passenger_count(text: str) -> Optional[int]:
    lower = (text or "").lower()
    m = re.search(r"\b(\d{1,2})\s*(?:passenger|passengers|ticket|tickets|person|people|members|seats?|mandhi|mandi)\b", lower)
    if m:
        n = int(m.group(1))
        if 1 <= n <= 20:
            return n
    m_bare = re.fullmatch(r"\s*(\d{1,2})\s*[.!]*\s*", lower)
    if m_bare:
        n = int(m_bare.group(1))
        if 1 <= n <= 20:
            return n
    return None


def extract_workflow_slots(
    workflow_type: str,
    raw_text: str,
    normalized_text: str,
    currently_asking: Optional[str] = None,
) -> Dict[str, Any]:
    """Extract only slots belonging to the specified workflow type."""
    out: Dict[str, Any] = {}
    cleaned = (raw_text or "").strip()

    if workflow_type == "BOOK_APPOINTMENT":
        at = extract_appointment_type(cleaned)
        if at:
            out["appointment_type"] = at
        loc = extract_location(cleaned)
        if loc:
            out["location"] = loc
        prov = extract_provider_or_clinic(cleaned)
        if prov:
            out["provider_or_clinic"] = prov
        doc = extract_doctor_or_department(cleaned)
        if doc:
            out["doctor_or_department"] = doc
        d = extract_date(cleaned, normalized_text)
        if d and d.is_valid:
            out["date"] = d.normalized_value
        t = extract_time(cleaned, normalized_text)
        if t and t.is_valid:
            out["time"] = t.normalized_value
        c = extract_contact_info(cleaned)
        if c:
            out["contact_info"] = c

        # Smart bare-answer capture ONLY for the exact question the assistant just asked!
        if currently_asking == "appointment_type" and "appointment_type" not in out and 2 <= len(cleaned) <= 40:
            out["appointment_type"] = cleaned.rstrip(".!?").title()
        elif currently_asking == "location" and "location" not in out and 2 <= len(cleaned) <= 40:
            out["location"] = _clean_place(cleaned) or cleaned.rstrip(".!?").title()
        elif currently_asking == "provider_or_clinic" and "provider_or_clinic" not in out and 2 <= len(cleaned) <= 60:
            out["provider_or_clinic"] = cleaned.rstrip(".!?").strip()
        elif currently_asking == "doctor_or_department" and "doctor_or_department" not in out and 2 <= len(cleaned) <= 50:
            out["doctor_or_department"] = cleaned.rstrip(".!?").strip()

    elif workflow_type == "TRAVEL_BOOKING":
        mode = extract_travel_mode(cleaned)
        if mode:
            out["travel_mode"] = mode
        src, dst = extract_route(cleaned)
        if src:
            out["source"] = src
        if dst:
            out["destination"] = dst
        d = extract_date(cleaned, normalized_text)
        if d and d.is_valid:
            out["travel_date"] = d.normalized_value
        cnt = extract_passenger_count(cleaned)
        if cnt is not None:
            out["passenger_count"] = cnt

        if currently_asking == "source" and "source" not in out and 2 <= len(cleaned) <= 40:
            out["source"] = _clean_place(cleaned) or cleaned.rstrip(".!?").title()
        elif currently_asking == "destination" and "destination" not in out and 2 <= len(cleaned) <= 40:
            out["destination"] = _clean_place(cleaned) or cleaned.rstrip(".!?").title()
        elif currently_asking == "passenger_name" and "passenger_name" not in out and 2 <= len(cleaned) <= 50 and not any(ch.isdigit() for ch in cleaned):
            out["passenger_name"] = cleaned.rstrip(".!?").title()

    elif workflow_type == "CHECK_ORDER_STATUS":
        oid = extract_order_id(cleaned)
        if oid and oid.is_valid:
            out["order_id"] = oid.normalized_value

    elif workflow_type == "REGISTER_COMPLAINT":
        oid = extract_order_id(cleaned)
        if oid and oid.is_valid:
            out["order_id"] = oid.normalized_value
        lower = cleaned.lower()
        if any(w in lower for w in ("delay", "delayed", "late", "alasyam", "not received", "raledu")):
            out["category"] = "delivery_delay"
        elif any(w in lower for w in ("damaged", "damage", "broken", "defective", "pagilindi")):
            out["category"] = "damaged_item"
        elif any(w in lower for w in ("wrong", "missing", "thappu", "tappu")):
            out["category"] = "wrong_or_missing_item"
        elif any(w in lower for w in ("billing", "refund", "overcharged", "charged twice", "payment")):
            out["category"] = "billing"
        elif any(w in lower for w in ("rude", "bad service", "poor quality", "service")):
            out["category"] = "service_quality"
        if currently_asking == "category" and "category" not in out and 3 <= len(cleaned) <= 40:
            out["category"] = cleaned.rstrip(".!?").lower().replace(" ", "_")
        if currently_asking == "complaint_description" and len(cleaned) >= 4:
            out["complaint_description"] = cleaned

    return out


def get_next_missing_slot(workflow_type: str, collected: Dict[str, Any]) -> Optional[WorkflowSlotSpec]:
    wf = WORKFLOWS.get(workflow_type)
    if not wf:
        return None
    for spec in wf.slots:
        if not spec.required:
            continue
        val = collected.get(spec.key)
        if val is None or str(val).strip() == "":
            return spec
    return None


def get_missing_slot_keys(workflow_type: str, collected: Dict[str, Any]) -> List[str]:
    wf = WORKFLOWS.get(workflow_type)
    if not wf:
        return []
    return [
        spec.key
        for spec in wf.slots
        if spec.required and (collected.get(spec.key) is None or str(collected.get(spec.key)).strip() == "")
    ]


def build_workflow_summary(workflow_type: str, collected: Dict[str, Any]) -> str:
    wf = WORKFLOWS.get(workflow_type)
    if not wf:
        return "Summary unavailable."

    lines = [f"{wf.display_name} Summary:"]
    for spec in wf.slots:
        val = collected.get(spec.key)
        if val is not None and str(val).strip() != "":
            lines.append(f"- {spec.label}: {val}")

    adapter = get_integration_adapter(wf.integration_key)
    desc = adapter.get_descriptor()
    if desc.status == IntegrationConnectionStatus.CONNECTED:
        lines.append(f"- Provider: {desc.provider_name} (CONNECTED)")
        lines.append("Shall I confirm and submit this request to the connected provider?")
    else:
        lines.append(f"- Provider Status: NOT CONNECTED ({desc.detail})")
        lines.append(
            "Note: No external booking/service API is connected, so confirming will save this as a "
            "local draft only and will NOT create a real external reservation. Shall I save the draft?"
        )
    return "\n".join(lines)
