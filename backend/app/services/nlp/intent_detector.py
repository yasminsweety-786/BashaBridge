"""Intent detection module for BhashaBridge AI.

IMPORTANT HONESTY NOTE:
This initial version uses a transparent, maintainable rule-based weighted
feature scorer — NOT a trained deep-learning classifier. It is kept behind
a clean `detect_intent()` interface so a trained Telugu-English classifier
(e.g., fine-tuned IndicBERT / XLM-R or TF-IDF + LogisticRegression) can be
swapped in once a labeled dataset is collected and evaluated.

CORE DESIGN RULE:
Never classify bare "book" / "booking" / "schedule" statements as
BOOK_APPOINTMENT unless there is genuine appointment/service/medical context.
Distinguish train/bus/flight/movie/hotel/cab bookings, order address updates,
greetings, help requests, and unclear statements cleanly.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Dict, List, Tuple

from app.schemas import IntentType

CLASSIFIER_TYPE = "rule_based_weighted_baseline"

# Explicit cues that genuinely indicate an appointment (NOT a train/bus/hotel/movie booking).
APPOINTMENT_DOMAIN_CUES = (
    "keyword:appointment",
    "keyword:slot",
    "keyword:consultation",
    "domain:medical",
    "domain:service",
    "verb:reschedule",
    "verb:visit",
)

# Weighted cue patterns per supported intent: (regex, weight, label)
INTENT_PATTERNS: Dict[IntentType, List[Tuple[str, float, str]]] = {
    IntentType.BOOK_APPOINTMENT: [
        (r"\bappointment\b", 0.56, "keyword:appointment"),
        (r"\bslot\b", 0.44, "keyword:slot"),
        (r"\bconsultation\b", 0.40, "keyword:consultation"),
        (r"\bdoctor\b|\bdr\b|\bdentist\b|\bclinic\b|\bhospital\b", 0.36, "domain:medical"),
        (r"\bsalon\b|\bhaircut\b|\bcheckup\b|\btherapy\b|\bphysio(?:therapy)?\b|\bspa\b|\bvaccination\b", 0.34, "domain:service"),
        (r"\breschedule\b", 0.48, "verb:reschedule"),
        (r"\bmeet(?:ing)?\b|\bvisit\b", 0.24, "verb:visit"),
        # Generic booking verbs are supporting signals ONLY — never enough by themselves!
        (r"\bbooking\b", 0.16, "keyword:booking"),
        (r"\bbook\b", 0.14, "verb:book"),
        (r"\bschedule\b", 0.16, "verb:schedule"),
        (r"\bchange\b", 0.10, "verb:change"),
        (r"\b(tomorrow|today|day_after_tomorrow|monday|tuesday|wednesday|thursday|friday|saturday|sunday)\b", 0.10, "cue:date"),
        (r"\b\d{1,2}(:\d{2})?\s*(am|pm|ki|gantalu)\b", 0.10, "cue:time"),
    ],
    IntentType.CHECK_ORDER_STATUS: [
        (r"\border\s+status\b", 0.62, "phrase:order_status"),
        (r"\bstatus\s+of\s+(?:my\s+)?order\b", 0.62, "phrase:status_of_order"),
        (r"\btrack\s+(?:my\s+)?order\b", 0.58, "phrase:track_order"),
        (r"\border\s+(?:id|number)\b", 0.42, "phrase:order_id"),
        (r"\bwhere\s+is\s+(?:my\s+)?order\b", 0.58, "phrase:where_is_order"),
        (r"\border\b", 0.34, "keyword:order"),
        (r"\bstatus\b", 0.30, "keyword:status"),
        (r"\btrack(?:ing)?\b", 0.30, "verb:track"),
        (r"\bdelivery\s+status\b|\bshipment\b|\bparcel\b|\bpackage\b", 0.36, "keyword:delivery_tracking"),
        (r"\barrived\b|\bdispatched\b|\bshipped\b", 0.18, "cue:shipping_state"),
        (r"\b(where|when|what)\b", 0.08, "cue:question"),
        (r"\bord[\-\s]?\d{3,}\b", 0.28, "cue:order_code"),
    ],
    IntentType.REGISTER_COMPLAINT: [
        (r"\bcomplaint\b", 0.60, "keyword:complaint"),
        (r"\bregister\b", 0.28, "verb:register"),
        (r"\bfile\s+(?:a\s+)?complaint\b", 0.64, "phrase:file_complaint"),
        (r"\braise\s+(?:a\s+)?(?:complaint|issue|ticket)\b", 0.62, "phrase:raise_complaint"),
        (r"\bgrievance\b|\brefund\b", 0.28, "keyword:escalation"),
        (r"\bissue\b", 0.26, "keyword:issue"),
        (r"\bdamaged\b|\bbroken\b|\bdefective\b|\bfaulty\b", 0.32, "cue:damaged"),
        (r"\bwrong\s+(?:item|order|product|delivery)\b", 0.38, "phrase:wrong_item"),
        (r"\bmissing\s+(?:item|part|order|product)\b", 0.34, "phrase:missing_item"),
        (r"\bnot_received\b|\bnot\s+received\b|\bdidn'?t\s+receive\b", 0.32, "cue:not_received"),
        (r"\blate\s+delivery\b|\bdelayed\b", 0.30, "cue:late"),
        (r"\bbad\s+service\b|\bpoor\s+quality\b|\brude\b|\bworst\b", 0.30, "cue:service_complaint"),
        (r"\bfraud\b|\bcharged\s+twice\b|\bovercharged\b", 0.36, "cue:billing_complaint"),
    ],
}

# Specific unsupported booking/task categories (checked dynamically, never hardcoded to exact sentences).
UNSUPPORTED_TASK_MESSAGES: List[Tuple[str, str, str]] = [
    (
        r"\b(train_ticket|train|rail|railway|irctc|tatkal|sleeper|berth)\b",
        "train_ticket",
        "Train ticket booking is not currently supported. I cannot make a real train reservation.",
    ),
    (
        r"\b(bus_ticket|bus|apsrtc|tsrtc|redbus|volvo)\b",
        "bus_ticket",
        "Bus ticket booking is not currently supported. I cannot make a real bus reservation.",
    ),
    (
        r"\b(cab|taxi|uber|ola|rapido|auto|ride)\b",
        "ride_booking",
        "Cab or ride booking is not currently supported. I cannot book a real ride.",
    ),
    (
        r"\b(flight_ticket|flight|plane|airline|airways|indigo)\b",
        "flight_ticket",
        "Flight ticket booking is not currently supported. I cannot make a real flight reservation.",
    ),
    (
        r"\b(movie_ticket|event_ticket|movie|cinema|film|concert|theater|theatre)\b",
        "movie_event_ticket",
        "Movie or event ticket booking is not currently supported. I cannot make a real ticket reservation.",
    ),
    (
        r"\b(hotel_booking|hotel|room|resort|oyo|lodge|stay)\b",
        "hotel_booking",
        "Hotel or room booking is not currently supported. I cannot make a real hotel reservation.",
    ),
    (
        r"\b(table|restaurant|dining|food|swiggy|zomato|pizza|biryani)\b",
        "food_table_booking",
        "Restaurant table booking and food ordering are not currently supported.",
    ),
    (
        r"\b(ticket)\b",
        "generic_ticket",
        "Which ticket would you like to book — train, bus, flight, or movie?",
    ),
    (
        r"\b(delivery\s+address|address\s+change|shipping\s+address|change\s+address|update\s+address|address)\b",
        "address_update",
        "Delivery address updates are not currently supported. I can check your order status or register a complaint instead.",
    ),
    (
        r"\b(cancel\s+order|return\s+order|exchange\s+order)\b",
        "order_cancel_return",
        "Order cancellations and returns are not currently supported. I can check your order status or register a complaint instead.",
    ),
    (
        r"\b(weather|forecast|temperature|rain)\b",
        "weather",
        "Weather queries are not currently supported. I can help with a local demo appointment, demo order status, or complaint.",
    ),
    (
        r"\b(recharge|electricity\s+bill|gas|cylinder|payment\s+transfer|upi|send\s+money)\b",
        "payments_utilities",
        "Bill payments, recharges, and utility bookings are not currently supported.",
    ),
    (
        r"\b(joke|story|song|music|recipe|cricket\s+score|capital\s+of|who\s+is|prime\s+minister|calculator)\b",
        "general_qa",
        "General Q&A and entertainment requests are not supported. I can help book a local demo appointment, check a demo order status, or register a complaint.",
    ),
]

# General conversational messages (greetings, help, thanks, capability queries)
CONVERSATIONAL_PATTERNS: List[Tuple[str, str]] = [
    (
        r"^\s*(?:hi|hello|hey|namaskaram|namaste|hii+|helo+|hola)(?:\s+(?:there|anna|andi|sir|madam|bro|bhashabridge|ai))?\s*[.!]*\s*$",
        "Hello! How can I help you today? I can help book a local demo appointment, check a demo order status, or register a complaint.",
    ),
    (
        r"\b(help|support|what\s+can\s+you\s+do|how\s+can\s+you\s+help|ela\s+use|sahayam)\b",
        "Sure, what would you like help with? Right now I can book an appointment (local demo), check a demo order status, or register a complaint.",
    ),
    (
        r"^\s*(?:thanks|thank\s+you|thnx|ty|dhanyavadalu|dhanyavaadalu|super|great|awesome|cool|bye|goodbye|see\s+you)(?:\s+\w+)?\s*[.!]*\s*$",
        "You're welcome! Let me know if you need help with an appointment, order status, or complaint.",
    ),
    (
        r"^\s*(?:who\s+are\s+you|what\s+is\s+your\s+name|nuvvu\s+evaru)\s*[?!.]*\s*$",
        "I'm BhashaBridge AI, a Telugu-English assistant for local demo appointments, demo order status lookups, and complaint registration.",
    ),
]


def detect_unsupported_category(normalized_text: str) -> Tuple[str | None, str | None]:
    """Return (category_key, clear_user_message) if text belongs to an unsupported domain."""
    text = (normalized_text or "").lower()
    for pat, category, msg in UNSUPPORTED_TASK_MESSAGES:
        if re.search(pat, text, flags=re.IGNORECASE):
            return category, msg
    return None, None


def detect_unsupported_reason(normalized_text: str) -> str | None:
    _, msg = detect_unsupported_category(normalized_text)
    return msg


def detect_conversational_reply(normalized_text: str) -> str | None:
    text = (normalized_text or "").strip().lower()
    for pat, reply in CONVERSATIONAL_PATTERNS:
        if re.search(pat, text, flags=re.IGNORECASE):
            return reply
    return None


@dataclass
class IntentPrediction:
    intent: IntentType
    score: float
    raw_scores: Dict[str, float]
    matched_features: Dict[str, List[str]] = field(default_factory=dict)
    is_ambiguous: bool = False
    ambiguity_note: str | None = None
    unsupported_category: str | None = None
    classifier_type: str = CLASSIFIER_TYPE


def detect_intent(normalized_text: str) -> IntentPrediction:
    """Score normalized Telugu-English text across the 3 supported intents + UNKNOWN."""
    text = (normalized_text or "").strip().lower()
    if not text:
        return IntentPrediction(
            intent=IntentType.UNKNOWN,
            score=0.0,
            raw_scores={i.value: 0.0 for i in IntentType},
            ambiguity_note="I didn't receive any message. What would you like help with?",
        )

    raw_scores: Dict[str, float] = {}
    matched: Dict[str, List[str]] = {}

    for intent, rules in INTENT_PATTERNS.items():
        score = 0.0
        hits: List[str] = []
        for pattern, weight, label in rules:
            if re.search(pattern, text, flags=re.IGNORECASE):
                score += weight
                hits.append(label)
        raw_scores[intent.value] = round(min(score, 0.98), 4)
        matched[intent.value] = hits

    # Explicit unsupported category check (train, bus, flight, movie, hotel, cab, address, etc.)
    unsup_cat, unsup_msg = detect_unsupported_category(text)
    has_explicit_appointment = any(h in matched[IntentType.BOOK_APPOINTMENT.value] for h in APPOINTMENT_DOMAIN_CUES)
    has_explicit_complaint = any(
        h in matched[IntentType.REGISTER_COMPLAINT.value]
        for h in ("keyword:complaint", "phrase:file_complaint", "phrase:raise_complaint", "cue:damaged", "phrase:wrong_item", "cue:late", "cue:not_received")
    )
    has_explicit_order_status = any(
        h in matched[IntentType.CHECK_ORDER_STATUS.value]
        for h in ("phrase:order_status", "phrase:status_of_order", "phrase:track_order", "phrase:where_is_order", "keyword:status", "verb:track")
    )

    # Check if this is a NEW food, grocery, or shopping order — NEVER confuse it with
    # checking status of an EXISTING order (which asks for an Order ID)!
    new_commerce_cue = bool(
        re.search(
            r"\b(biryani|biriyani|pulao|dosa|idli|pizza|burger|food|grocery|groceries|kirana|"
            r"sarukulu|kooragayalu|vegetables?|fruits?|milk|eggs?|bread|rice|oil|dal|"
            r"mobile|phone|smartphone|laptop|headphones?|earbuds?|watch|shoes?|shirt|kurta|saree|"
            r"konali|konaali|konukovali|konu|buy|purchase)\b",
            text,
            flags=re.IGNORECASE,
        )
    )
    if new_commerce_cue and not has_explicit_order_status and not has_explicit_complaint and not has_explicit_appointment:
        raw_scores[IntentType.CHECK_ORDER_STATUS.value] = 0.0
        raw_scores[IntentType.UNKNOWN.value] = 0.85
        return IntentPrediction(
            intent=IntentType.UNKNOWN,
            score=0.35,
            raw_scores=raw_scores,
            matched_features=matched,
            is_ambiguous=False,
            ambiguity_note=(
                "This is a new food, grocery, or shopping order request (not an existing Order ID lookup). "
                "Use the Ordering Workflow (/api/workflow/turn or the Ordering tab) to search real options "
                "when an authorized provider is connected."
            ),
            unsupported_category="commerce_order",
        )

    # IMPORTANT: Never convert unsupported booking domains into BOOK_APPOINTMENT!
    unsupported_blocks_booking = unsup_cat in {
        "train_ticket", "bus_ticket", "flight_ticket", "movie_event_ticket",
        "hotel_booking", "ride_booking", "food_table_booking", "generic_ticket",
        "payments_utilities",
    } and not has_explicit_appointment

    unsupported_blocks_all = unsup_cat is not None and not (
        has_explicit_appointment or has_explicit_complaint or has_explicit_order_status
    )

    if unsupported_blocks_booking or unsupported_blocks_all:
        raw_scores[IntentType.UNKNOWN.value] = 0.95
        raw_scores[IntentType.BOOK_APPOINTMENT.value] = 0.0
        return IntentPrediction(
            intent=IntentType.UNKNOWN,
            score=0.20,
            raw_scores=raw_scores,
            matched_features=matched,
            is_ambiguous=False,
            ambiguity_note=unsup_msg,
            unsupported_category=unsup_cat,
        )

    # Cross-intent disambiguation:
    # "complaint about damaged order ORD-1001" should favor REGISTER_COMPLAINT
    # rather than CHECK_ORDER_STATUS.
    if has_explicit_complaint and not has_explicit_order_status:
        raw_scores[IntentType.CHECK_ORDER_STATUS.value] = round(
            raw_scores[IntentType.CHECK_ORDER_STATUS.value] * 0.4, 4
        )

    # CRITICAL FIX: Generic "book" / "booking" / "schedule" / date / time WITHOUT an explicit
    # appointment/doctor/service cue must NOT be forced into BOOK_APPOINTMENT!
    if not has_explicit_appointment and matched[IntentType.BOOK_APPOINTMENT.value]:
        raw_scores[IntentType.BOOK_APPOINTMENT.value] = round(
            min(raw_scores[IntentType.BOOK_APPOINTMENT.value] * 0.35, 0.25), 4
        )

    # Check greetings / help / casual conversation BEFORE returning a generic unknown prompt
    conv_reply = detect_conversational_reply(text)
    if conv_reply and not (has_explicit_appointment or has_explicit_complaint or has_explicit_order_status):
        raw_scores[IntentType.UNKNOWN.value] = 0.90
        return IntentPrediction(
            intent=IntentType.UNKNOWN,
            score=0.35,
            raw_scores=raw_scores,
            matched_features=matched,
            is_ambiguous=False,
            ambiguity_note=conv_reply,
            unsupported_category="conversation",
        )

    ranked = sorted(
        (
            (IntentType.BOOK_APPOINTMENT, raw_scores[IntentType.BOOK_APPOINTMENT.value]),
            (IntentType.CHECK_ORDER_STATUS, raw_scores[IntentType.CHECK_ORDER_STATUS.value]),
            (IntentType.REGISTER_COMPLAINT, raw_scores[IntentType.REGISTER_COMPLAINT.value]),
        ),
        key=lambda item: item[1],
        reverse=True,
    )

    top_intent, top_score = ranked[0]
    second_intent, second_score = ranked[1]

    min_intent_score = 0.30
    if top_score < min_intent_score:
        raw_scores[IntentType.UNKNOWN.value] = round(max(0.1, 1.0 - top_score), 4)
        # Distinguish vague "book something" from totally unrelated statements!
        has_generic_book = any(h in matched[IntentType.BOOK_APPOINTMENT.value] for h in ("verb:book", "keyword:booking", "verb:schedule"))
        if has_generic_book:
            reason = (
                "What would you like to book — a local demo appointment (e.g., doctor or clinic visit), "
                "or a ticket (train, bus, flight)?"
            )
            cat = "ambiguous_booking"
        elif unsup_msg:
            reason = unsup_msg
            cat = unsup_cat
        else:
            snippet = text[:80].strip()
            reason = (
                f"I didn't recognize an actionable request in \"{snippet}\". "
                "Which part would you like help with — booking a local demo appointment, "
                "checking a demo order status (e.g., ORD-1001), or registering a complaint?"
            )
            cat = "unclear"

        return IntentPrediction(
            intent=IntentType.UNKNOWN,
            score=min(round(max(0.15, 0.40 - top_score * 0.4), 4), 0.40),
            raw_scores=raw_scores,
            matched_features=matched,
            is_ambiguous=False,
            ambiguity_note=reason,
            unsupported_category=cat,
        )

    # Check ambiguity when top two intents are both plausible and very close
    is_ambiguous = second_score >= 0.32 and (top_score - second_score) <= 0.14
    ambiguity_note = None
    if is_ambiguous:
        ambiguity_note = (
            f"Your message sounds like both {top_intent.value.replace('_', ' ').lower()} and "
            f"{second_intent.value.replace('_', ' ').lower()}. Which one should I handle first?"
        )

    raw_scores[IntentType.UNKNOWN.value] = 0.0
    return IntentPrediction(
        intent=top_intent,
        score=round(min(top_score, 0.98), 4),
        raw_scores=raw_scores,
        matched_features=matched,
        is_ambiguous=is_ambiguous,
        ambiguity_note=ambiguity_note,
    )
