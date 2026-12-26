"""Telugu-English code-mixed text normalization.

Supports common Roman-script Telugu expressions, informal spelling variants,
and key Telugu-script terms while preserving the original user text.
"""

from __future__ import annotations

import difflib
import re
from dataclasses import dataclass, field
from typing import List, Tuple

# Ordered multi-word phrase replacements (applied before token replacements).
PHRASE_REPLACEMENTS: List[Tuple[str, str]] = [
    (r"\bee\s+roju\b", "today"),
    (r"\bi\s+roju\b", "today"),
    (r"\be\s+roju\b", "today"),
    (r"\bday\s+after\s+tomorrow\b", "day_after_tomorrow"),
    (r"\bnext\s+day\b", "tomorrow"),
    (r"\border\s+no\.?\b", "order number"),
    (r"\border\s+id\b", "order id"),
    (r"\bcomplain\s+ches", "complaint register"),
    (r"\bcomplaint\s+pet", "complaint register"),
    (r"\bcomplaint\s+ivv", "complaint register"),
    (r"\bcomplaint\s+ray", "complaint register"),
    (r"\bfiryadu\s+chey", "complaint register"),
    (r"\bphiryadu\s+chey", "complaint register"),
    (r"\bbook\s+chey\w*", "book"),
    (r"\bbook\s+ches\w*", "book"),
    (r"\bfix\s+chey\w*", "book"),
    (r"\bschedule\s+chey\w*", "book"),
    (r"\bcheck\s+chey\w*", "check"),
    (r"\btelusuko\w*", "check"),
    (r"\bregister\s+chey\w*", "register"),
    (r"\bfile\s+chey\w*", "register"),
    (r"\bsubmit\s+chey\w*", "register"),
    (r"\braise\s+chey\w*", "register"),
    (r"\bpettandi\b", "please_do"),
    (r"\bpettali\b", "need"),
    (r"\bpettu\b", "please_do"),
    (r"\bpitu\b", "please_do"),
    (r"\b(order|book|check|register|cancel|update|change)\s+chai\b", r"\1 please_do"),
    (r"\bgantalki\b", "gantalu"),
    (r"\bgantalaki\b", "gantalu"),
    (r"\bgantalaku\b", "gantalu"),
    (r"\bgantala\b", "gantalu"),
    (r"\bmarchali\b", "change"),
    (r"\bmarchandi\b", "change"),
    (r"\bmarchu\b", "change"),
    (r"\bmarchi\b", "change"),
    (r"\bupdate\s+chey\w*", "change"),
    (r"\bmodify\s+chey\w*", "change"),
    (r"\bchange\s+chey\w*", "change"),
    (r"\bshift\s+chey\w*", "change"),
    (r"\becheng\w*", "change"),
    (r"\baddress\s+(?:update|change)\b", "update delivery address"),
    (r"\btrain\s+tickets?\b", "train_ticket"),
    (r"\bbus\s+tickets?\b", "bus_ticket"),
    (r"\bflight\s+tickets?\b", "flight_ticket"),
    (r"\bplane\s+tickets?\b", "flight_ticket"),
    (r"\bair\s+tickets?\b", "flight_ticket"),
    (r"\bmovie\s+tickets?\b", "movie_ticket"),
    (r"\bcinema\s+tickets?\b", "movie_ticket"),
    (r"\bconcert\s+tickets?\b", "event_ticket"),
    (r"\bevent\s+tickets?\b", "event_ticket"),
    (r"\bhotel\s+rooms?\b", "hotel_booking"),
    (r"\bgood\s+morning\b", "hello"),
    (r"\bgood\s+afternoon\b", "hello"),
    (r"\bgood\s+evening\b", "hello"),
    (r"\btickets?\b", "ticket"),
    # Telugu script equivalents (helpful when Whisper outputs native Telugu script)
    ("అపాయింట్‌మెంట్", "appointment"),
    ("అపాయింట్మెంట్", "appointment"),
    ("అపాయింట్", "appointment"),
    ("బుక్ చేయాలి", "book"),
    ("బుక్ చేయండి", "book"),
    ("బుక్", "book"),
    ("ఆర్డర్ స్థితి", "order status"),
    ("ఆర్డర్", "order"),
    ("స్థితి", "status"),
    ("స్టేటస్", "status"),
    ("చెక్ చేయండి", "check"),
    ("చెక్ చేయాలి", "check"),
    ("చెక్", "check"),
    ("ఫిర్యాదు", "complaint"),
    ("కంప్లైంట్", "complaint"),
    ("సమస్య", "issue"),
    ("రిజిస్టర్", "register"),
    ("ఎల్లుండి", "day_after_tomorrow"),
    ("రేపు", "tomorrow"),
    ("ఈరోజు", "today"),
    ("ఇవాళ", "today"),
    ("ఉదయం", "morning"),
    ("మధ్యాహ్నం", "afternoon"),
    ("సాయంత్రం", "evening"),
    ("రాత్రి", "night"),
    ("ఎక్కడ", "where"),
    ("ఎప్పుడు", "when"),
    ("ఏంటి", "what"),
    ("మార్చండి", "change"),
    ("మార్చాలి", "change"),
    ("మరియు", "and"),
    ("కూడా", "also"),
]

# Single-token normalization map (Roman Telugu + common typos/informal English).
TOKEN_MAP: dict[str, str] = {
    # Time / Date
    "repu": "tomorrow",
    "reppu": "tomorrow",
    "repati": "tomorrow",
    "repuki": "tomorrow",
    "ivala": "today",
    "ivvala": "today",
    "ivaala": "today",
    "eroju": "today",
    "eeroju": "today",
    "iroju": "today",
    "ellundi": "day_after_tomorrow",
    "elundi": "day_after_tomorrow",
    "yellundi": "day_after_tomorrow",
    "podunna": "morning",
    "podduna": "morning",
    "poddunne": "morning",
    "udayam": "morning",
    "mrng": "morning",
    "mrning": "morning",
    "madhyanam": "afternoon",
    "madhyahnam": "afternoon",
    "madhyannam": "afternoon",
    "aftn": "afternoon",
    "sayantram": "evening",
    "saayantram": "evening",
    "sayam": "evening",
    "evng": "evening",
    "ratri": "night",
    "raatri": "night",
    "tmrw": "tomorrow",
    "tmr": "tomorrow",
    "tommorow": "tomorrow",
    "tomorow": "tomorrow",
    "2moro": "tomorrow",
    "tdy": "today",
    # Spelling variants for core domain words
    "apointment": "appointment",
    "appoitment": "appointment",
    "apointmnt": "appointment",
    "appointmnt": "appointment",
    "apoinment": "appointment",
    "appoinment": "appointment",
    "apmt": "appointment",
    "appt": "appointment",
    "ordr": "order",
    "odrer": "order",
    "orderu": "order",
    "statsu": "status",
    "statu": "status",
    "staus": "status",
    "complain": "complaint",
    "compalint": "complaint",
    "komplaint": "complaint",
    "cmplnt": "complaint",
    "complnt": "complaint",
    "phiryadu": "complaint",
    "firyadu": "complaint",
    "samasya": "issue",
    "problem": "issue",
    "issue": "issue",
    "pblm": "issue",
    "prblm": "issue",
    # Question / tracking terms
    "enti": "what",
    "yenti": "what",
    "emit": "what",
    "emiti": "what",
    "ekkada": "where",
    "yekkada": "where",
    "eppudu": "when",
    "yeppudu": "when",
    "ela": "how",
    "yela": "how",
    "ayinda": "done",
    "ainda": "done",
    "ochinda": "arrived",
    "vachinda": "arrived",
    "vacchinda": "arrived",
    "raaledu": "not_received",
    "raledu": "not_received",
    "raka": "not_received",
    "late": "late",
    "alasyam": "late",
    "damage": "damaged",
    "pagilindi": "damaged",
    "pagilipoyindi": "damaged",
    "padayindi": "damaged",
    "thappu": "wrong",
    "tappu": "wrong",
    # Connector words
    "mariyu": "and",
    "kuda": "also",
    "kooda": "also",
    "alage": "and",
    "tarvata": "then",
    "taruvata": "then",
    # Common Telugu politeness/helper words
    "naaku": "i",
    "naku": "i",
    "nenu": "i",
    "maa": "my",
    "naa": "my",
    "na": "my",
    "gurinchi": "about",
    "gurunchi": "about",
    "cheyyali": "need",
    "cheyali": "need",
    "cheyyandi": "please_do",
    "cheyandi": "please_do",
    "cheyyi": "please_do",
    "cheyi": "please_do",
    "chey": "please_do",
    "chesei": "please_do",
    "chesey": "please_do",
    "cheppandi": "tell",
    "cheppu": "tell",
    "kavali": "need",
    "kaavali": "need",
    "kavale": "need",
    "ivvandi": "give",
    "chudandi": "check",
    "choodandi": "check",
    "chudu": "check",
    "choodu": "check",
    "undi": "is",
    "undhi": "is",
    "kaadu": "not",
    "kadu": "not",
    "marchu": "change",
    "marchandi": "change",
    "marchali": "change",
    "marchi": "change",
    "badulu": "instead",
    "instead": "instead",
    "avunu": "yes",
    "avnu": "yes",
    "sare": "yes",
    "haa": "yes",
    "voddu": "no",
    "vaddu": "no",
    "oddu": "no",
    "vaddhu": "no",
    "velali": "go",
    "vellali": "go",
    "vellaali": "go",
    "velthunna": "going",
    "nunchi": "from",
    "nundi": "from",
    "daggara": "near",
    "maku": "us",
    "maaku": "us",
    "konchem": "",
    "koncham": "",
    "dayachesi": "",
    "plz": "",
    "pls": "",
    "please": "",
    "andi": "",
    "anna": "",
    "garu": "",
}

TELUGU_SCRIPT_RE = re.compile(r"[\u0C00-\u0C7F]+")
MULTI_SPACE_RE = re.compile(r"\s+")
PUNCT_CLEAN_RE = re.compile(r"[“”‘’]")
DATE_DASH_KEEP_RE = re.compile(r"[^\w\u0C00-\u0C7F\u200C\u200D\s:\-/.,#@&+]")


@dataclass
class NormalizationResult:
    original_text: str
    cleaned_text: str
    normalized_text: str
    detected_script: str  # roman | telugu | mixed
    applied_replacements: List[str] = field(default_factory=list)


TELUGU_STYLE_MARKERS = re.compile(
    r"\b(naaku|naku|naa|nenu|kavali|kaavali|kavale|cheyyali|cheyali|cheyyandi|cheyandi|"
    r"cheyyi|cheyi|chey|enti|yenti|repu|ivala|ivvala|eroju|ellundi|oka|konchem|koncham|"
    r"avunu|sare|voddu|vaddu|marchu|marchi|marchandi|gurinchi|mariyu|kuda|alage|velali|vellali|"
    r"namaskaram|dhanyavadalu|andi|anna)\b",
    flags=re.IGNORECASE,
)


def is_tenglish_style(text: str) -> bool:
    """Detect whether the user wrote in Roman-script Telugu-English (Tenglish)."""
    return bool(TELUGU_STYLE_MARKERS.search(text or "") or TELUGU_SCRIPT_RE.search(text or ""))


def detect_script(text: str) -> str:
    has_telugu = bool(TELUGU_SCRIPT_RE.search(text))
    has_latin = bool(re.search(r"[A-Za-z]", text))
    if has_telugu and has_latin:
        return "mixed"
    if has_telugu:
        return "telugu"
    return "roman"


FUZZY_DOMAIN_VOCAB: tuple[str, ...] = (
    "appointment",
    "reschedule",
    "consultation",
    "complaint",
    "register",
    "order",
    "status",
    "delivery",
    "address",
    "tomorrow",
    "today",
    "morning",
    "afternoon",
    "evening",
    "monday",
    "tuesday",
    "wednesday",
    "thursday",
    "friday",
    "saturday",
    "sunday",
    "ticket",
    "train",
    "flight",
    "hotel",
    "movie",
    "booking",
    "update",
    "change",
    "cancel",
    "damaged",
    "delayed",
    "checkup",
    "doctor",
    "dentist",
    "clinic",
    "salon",
    "parcel",
    "shipment",
    "tracking",
    "refund",
    "missing",
    "wrong",
)


def _fuzzy_correct_token(tok: str) -> str:
    """Conservatively fix spelling typos on domain keywords (alpha only, len >= 4)."""
    if len(tok) < 4 or not tok.isascii() or not tok.isalpha():
        return tok
    if tok in FUZZY_DOMAIN_VOCAB:
        return tok
    # Do not rewrite very common non-domain English/Telugu words
    skip = {
        "that", "this", "with", "from", "have", "will", "what", "when", "where",
        "need", "want", "please", "help", "like", "just", "very", "also", "then",
        "here", "there", "about", "after", "before", "your", "mine", "some", "more",
        "good", "fine", "sure", "okay", "yeah", "nope", "stop", "back", "next",
        "last", "week", "time", "date", "item", "name", "make", "give", "tell",
        "look", "check", "book", "file", "show", "send", "late", "wait", "still",
        "done", "work", "real", "fake", "open", "home", "city", "food", "stay",
        "room", "ride", "taxi", "auto", "call", "meet", "visit", "hair", "shop",
        "naaku", "naku", "nenu", "kavali", "repu", "ivala", "enti", "anna", "andi",
        "kuda", "gurinchi", "avunu", "sare", "voddu", "vaddu", "chey", "cheyi",
        "cheyyi", "cheyali", "cheyyali", "cheyandi", "cheyyandi", "velali", "vellali",
        "nunchi", "nundi", "chala", "konchem", "marchu", "marchi", "marchali", "badulu",
        "ayindi", "aindi", "ochindi", "vachindi", "raledu", "raaledu", "pagilindi",
        "thappu", "tappu", "samasya", "maku", "maaku", "epudu", "eppudu", "ekkada",
        "something", "anything", "everything", "nothing", "someone", "today",
        "really", "actually", "maybe", "going", "coming", "hello", "namaskaram",
    }
    if tok in skip:
        return tok
    cutoff = 0.84 if len(tok) <= 5 else 0.78
    matches = difflib.get_close_matches(tok, FUZZY_DOMAIN_VOCAB, n=1, cutoff=cutoff)
    return matches[0] if matches else tok


def normalize_text(text: str) -> NormalizationResult:
    """Normalize a Telugu-English code-mixed utterance for NLP matching.

    Preserves numbers, order IDs, times, dates, and entity capitalization
    in `cleaned_text` while producing a canonical lowercase `normalized_text`
    for intent detection and slot cues.
    """
    original = text or ""
    cleaned = PUNCT_CLEAN_RE.sub("'", original).strip()
    cleaned = MULTI_SPACE_RE.sub(" ", cleaned)
    script = detect_script(cleaned)

    working = cleaned.lower()
    working = DATE_DASH_KEEP_RE.sub(" ", working)
    replacements: List[str] = []

    for pattern, repl in PHRASE_REPLACEMENTS:
        if any("\u0c00" <= ch <= "\u0c7f" for ch in pattern):
            if pattern in working:
                working = working.replace(pattern, f" {repl} ")
                replacements.append(f"{pattern}->{repl}")
        else:
            new_working, count = re.subn(pattern, repl, working, flags=re.IGNORECASE)
            if count > 0:
                replacements.append(f"{pattern}->{repl}")
                working = new_working

    tokens = MULTI_SPACE_RE.sub(" ", working).strip().split()
    out_tokens: List[str] = []
    for tok in tokens:
        # Preserve punctuation attached only lightly
        stripped = tok.strip(".,;:")
        if not stripped:
            continue
        if stripped in TOKEN_MAP:
            mapped = TOKEN_MAP[stripped]
            if mapped != stripped:
                replacements.append(f"{stripped}->{mapped or '<dropped>'}")
            if mapped:
                out_tokens.append(mapped)
        elif stripped.endswith("ki") and len(stripped) > 3 and stripped[:-2].isdigit():
            # e.g., "10ki" -> "10 ki"
            out_tokens.extend([stripped[:-2], "ki"])
            replacements.append(f"{stripped}->{stripped[:-2]} ki")
        else:
            fixed = _fuzzy_correct_token(stripped)
            if fixed != stripped:
                replacements.append(f"{stripped}~>{fixed}")
            out_tokens.append(fixed)

    normalized = MULTI_SPACE_RE.sub(" ", " ".join(out_tokens)).strip()
    return NormalizationResult(
        original_text=original,
        cleaned_text=cleaned,
        normalized_text=normalized,
        detected_script=script,
        applied_replacements=replacements,
    )
