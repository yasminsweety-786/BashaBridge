"""Controlled multi-intent splitting for clearly distinguishable requests.

Limitations (explicitly documented):
- Splits only on explicit conjunction markers ('and', 'mariyu', 'also', 'plus', ';', etc.).
- Keeps entities strictly within each clause so values do not leak across intents.
- Does NOT claim unrestricted multi-intent parsing; if a sentence mixes multiple
  requests ambiguously, the system asks the user to split or clarify them.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import List, Optional

from app.schemas import IntentType
from app.services.nlp.intent_detector import detect_intent
from app.services.nlp.normalizer import normalize_text

# Split on explicit conjunction separators (Roman Telugu + Telugu script + English)
SPLIT_PATTERN = re.compile(
    r"(?:\s*;\s*|\s*,\s*(?:and|also|then|mariyu|alage|tarvata|taruvata)\s+|\s+(?:and\s+also|and|plus|mariyu|alage|then|tarvata|taruvata|మరియు)\s+)",
    flags=re.IGNORECASE,
)


@dataclass
class ClauseSplitResult:
    clauses: List[str]
    is_multi_intent: bool
    note: Optional[str] = None


def split_multi_intent(text: str) -> ClauseSplitResult:
    """Split input text into separate intent clauses when unambiguously separable."""
    cleaned = (text or "").strip()
    if not cleaned:
        return ClauseSplitResult(clauses=[], is_multi_intent=False)

    parts = [p.strip(" ,;.") for p in SPLIT_PATTERN.split(cleaned) if p.strip(" ,;.")]
    if len(parts) <= 1:
        return ClauseSplitResult(clauses=[cleaned], is_multi_intent=False)

    # Evaluate each candidate clause independently.
    # Include clearly distinct unsupported clauses (e.g., "appointment book cheyyali and train ticket book cheyyali")
    # so the unsupported part doesn't poison the supported appointment!
    supported_intents: List[IntentType] = []
    distinct_clauses: List[str] = []
    has_supported = False
    for part in parts:
        norm = normalize_text(part)
        pred = detect_intent(norm.normalized_text)
        if pred.intent != IntentType.UNKNOWN and pred.score >= 0.30:
            has_supported = True
            supported_intents.append(pred.intent)
            distinct_clauses.append(part)
        elif pred.unsupported_category and pred.unsupported_category not in {"unclear", "conversation"}:
            distinct_clauses.append(part)
            supported_intents.append(IntentType.UNKNOWN)

    if has_supported and len(distinct_clauses) >= 2:
        note = (
            f"Detected {len(distinct_clauses)} separate requests using explicit conjunction splitting "
            f"({', '.join(i.value for i in supported_intents)}). Each request is handled independently."
        )
        return ClauseSplitResult(clauses=distinct_clauses, is_multi_intent=True, note=note)

    # Otherwise keep intact so phrases like "damaged item and late delivery" stay one complaint
    return ClauseSplitResult(clauses=[cleaned], is_multi_intent=False)
