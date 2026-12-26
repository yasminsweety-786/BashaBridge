"""Stateful, real-API-backed Food Ordering, Grocery Ordering, and Online Shopping workflows.

STRICT INTEGRITY RULES:
1. NEVER ask for an existing Order ID when the user is creating a new food, grocery, or shopping order.
2. NEVER invent restaurants, stores, products, distances, ratings, prices, delivery charges, or taxes.
3. All search results, availability, quotes, and order confirmations MUST come from the
   configured authorized external HTTP adapter (`food`, `grocery`, `shopping`).
4. When a provider is NOT connected, honestly report `NOT_CONNECTED` and NEVER show `ORDER PLACED`.
5. Mandatory sequence:
   Understand -> Collect Preferences/Location -> Search Real Options -> Display Results ->
   User Selection / Cart Edit -> Collect Delivery & Payment -> Real Quote/Summary ->
   Explicit Confirmation -> Execute -> Verify Provider Order ID (`ORDER_PLACED`).
"""

from __future__ import annotations

import re
import uuid
from typing import Any, Dict, List, Optional, Tuple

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
from app.services.nlp.normalizer import is_tenglish_style, normalize_text

COMMERCE_WF_KEY = "_workflow_state"

FOOD_KEYWORDS = re.compile(
    r"\b(biryani|biriyani|veb\s+bir(?:iy|y)ani|pulao|dosa|idli|idly|vada|puri|chapati|roti|paratha|naan|"
    r"pizza|burger|pasta|noodles|fried\s+rice|manchurian|curry|meals|thali|tiffin|"
    r"shawarma|kebab|sandwich|cake|ice\s*cream|coffee|tea|juice|food|dinner|lunch|"
    r"breakfast|snack|snacks|restaurant|swiggy|zomato|tinali|thinali|aakali|akali)\b",
    flags=re.IGNORECASE,
)

GROCERY_KEYWORDS = re.compile(
    r"\b(grocery|groceries|kirana|sarukulu|kooragayalu|kuragayalu|vegetables?|veggies?|"
    r"fruits?|milk|paalu|eggs?|guddlu|bread|butter|cheese|curd|yogurt|paneer|"
    r"rice|biyyam|wheat|atta|flour|dal|pappu|lentils?|oil|sugar|salt|tea\s+powder|"
    r"onion|onions|tomato|tomatoes|potato|potatoes|garlic|ginger|chilli|chillies|"
    r"masala|spices?|soap|shampoo|detergent|toothpaste|biscuits?|supermarket|bigbasket|blinkit|zepto)\b",
    flags=re.IGNORECASE,
)

SHOPPING_KEYWORDS = re.compile(
    r"\b(mobile|phone|smartphone|iphone|samsung|oneplus|redmi|xiaomi|realme|vivo|oppo|pixel|"
    r"laptop|macbook|tablet|ipad|headphones?|earbuds?|airpods|speaker|smartwatch|watch|"
    r"tv|television|fridge|refrigerator|washing\s+machine|mixer|grinder|iron\s+box|"
    r"shoes?|sneakers?|shirt|t[\-\s]?shirt|jeans|kurta|saree|dress|bag|backpack|"
    r"charger|power\s*bank|keyboard|mouse|monitor|camera|printer|electronics?|"
    r"konali|konaali|konukovali|konu|buy|purchase|shop|shopping|amazon|flipkart)\b",
    flags=re.IGNORECASE,
)

EXISTING_ORDER_STATUS_CUES = re.compile(
    r"\b(status|track|tracking|where\s+is|enti|ekkada|eppudu|order\s+id|ord[\-\s]?\d{3,}|delivered|shipped)\b",
    flags=re.IGNORECASE,
)

PAYMENT_METHODS = [
    (r"\b(upi|gpay|google\s*pay|phonepe|paytm|bhim)\b", "UPI"),
    (r"\b(cod|cash\s+on\s+delivery|cash)\b", "Cash on Delivery"),
    (r"\b(credit\s*card|debit\s*card|card|visa|mastercard)\b", "Card"),
    (r"\b(net\s*banking|wallet)\b", "Net Banking / Wallet"),
]

PHONE_RE = re.compile(r"\b(?:\+91[\-\s]?)?([6-9]\d{9})\b")
QTY_RE = re.compile(r"\b(\d{1,2})\s*(?:x|qty|quantity|pieces?|pcs|plates?|packs?|kg|grams?|g|l|litres?|liters?|items?)?\b", flags=re.IGNORECASE)
STORAGE_RE = re.compile(r"\b(64|128|256|512)\s*gb\b|\b(1|2)\s*tb\b", flags=re.IGNORECASE)
BUDGET_RE = re.compile(r"(?:under|below|around|budget|max|upto|up\s+to)\s*(?:rs\.?|inr|₹)?\s*(\d{3,7})", flags=re.IGNORECASE)
BRANDS = [
    "apple", "iphone", "samsung", "oneplus", "xiaomi", "redmi", "realme", "vivo", "oppo",
    "google", "pixel", "motorola", "moto", "nothing", "iqoo", "poco", "hp", "dell", "lenovo",
    "asus", "acer", "sony", "jbl", "boat", "bose", "nike", "adidas", "puma",
]

WORKFLOW_TO_SERVICE_KEY = {
    "FOOD_ORDER": "food",
    "GROCERY_ORDER": "grocery",
    "SHOPPING_ORDER": "shopping",
}


def detect_commerce_domain(raw_text: str, normalized_text: str = "") -> Optional[str]:
    """Identify new Food, Grocery, or Shopping ordering requests (never hijacked by order-status!)."""
    combined = f"{raw_text or ''} {normalized_text or ''}".strip()
    if not combined:
        return None

    # If the user is clearly checking status of an EXISTING order (e.g., "ORD-1001 status enti"),
    # do NOT treat it as a brand-new order.
    if EXISTING_ORDER_STATUS_CUES.search(combined) and not re.search(r"\b(konali|konaali|konu|buy|purchase|add\s+to\s+cart)\b", combined, re.IGNORECASE):
        if re.search(r"\b(order\s+status|track\s+(?:my\s+)?order|where\s+is\s+(?:my\s+)?order|ord[\-\s]?\d{3,})\b", combined, re.IGNORECASE):
            return None

    has_buy_or_order = bool(
        re.search(r"\b(order|need|want|kavali|kaavali|konali|konaali|konukovali|konu|buy|purchase|get\s+me|deliver|tinali|thinali|aakali|akali|add)\b", combined, re.IGNORECASE)
    )
    if FOOD_KEYWORDS.search(combined):
        return "FOOD_ORDER"
    if GROCERY_KEYWORDS.search(combined):
        return "GROCERY_ORDER"
    if SHOPPING_KEYWORDS.search(combined) and (has_buy_or_order or re.search(r"\b(mobile|phone|smartphone|laptop|earbuds|headphones|shoes|watch|tv)\b", combined, re.IGNORECASE)):
        return "SHOPPING_ORDER"
    return None


def _extract_payment_method(text: str) -> Optional[str]:
    lower = (text or "").lower()
    for pat, label in PAYMENT_METHODS:
        if re.search(pat, lower):
            return label
    return None


def _extract_phone(text: str) -> Optional[str]:
    m = PHONE_RE.search(text or "")
    return f"+91-{m.group(1)}" if m else None


_WORD_QTY = {
    "one": 1, "a": 1, "an": 1, "single": 1, "okati": 1, "oka": 1,
    "two": 2, "rendu": 2,
    "three": 3, "moodu": 3,
    "four": 4, "naalugu": 4,
    "five": 5, "aidu": 5,
}


def _extract_biryani_or_food_type(text: str) -> Optional[str]:
    lower = (text or "").lower()
    # Normalize common Whisper typo "veb biryani/biriyani" -> "veg biryani"
    lower = re.sub(r"\bveb\b", "veg", lower)
    if "biryani" in lower or "biriyani" in lower:
        m = re.search(r"\b(chicken|mutton|veg|vegetable|egg|paneer|fish|prawn|hyderabadi|dum|boneless|fry\s*piece|special)(?:\s+(?:dum|fry\s*piece))?\s+bir(?:iy|y)ani\b", lower)
        if m:
            return re.sub(r"\bbiriyani\b", "biryani", m.group(0)).title()
        # Only bare "biryani" -> need type!
        return None
    m_dish = re.search(r"\b(kodi\s+pulav|kodi\s+palav|kodi\s+pulao|masala\s+dosa|plain\s+dosa|dosa|idli|idly|pizza|burger|fried\s+rice|noodles|pulao|palav|pulav|meals|thali|shawarma|sandwich|curry|paneer\s+\w+|chicken\s+\w+)\b", lower)
    if m_dish:
        return m_dish.group(0).title()
    return None


def _extract_add_food_item(text: str) -> Optional[Tuple[str, int]]:
    """Detect natural 'add one veg biryani' / 'add 2 chicken biryani' voice commands."""
    lower = re.sub(r"\bveb\b", "veg", (text or "").lower())
    has_add_verb = bool(re.search(r"\b(add|put|include|plus|vesey|veyyi|pettu|pettandi)\b", lower))
    if not has_add_verb:
        return None
    dish = _extract_biryani_or_food_type(lower)
    if not dish:
        if "biryani" in lower or "biriyani" in lower:
            dish = "Biryani"
        else:
            return None
    qty = 1
    m_num = re.search(r"\b(\d{1,2})\s*(?:item|items|plate|plates|box|boxes|x)?\b", lower)
    if m_num:
        qty = max(1, min(20, int(m_num.group(1))))
    else:
        for w, val in _WORD_QTY.items():
            if re.search(rf"\b{w}\s+(?:item|items|plate|plates|box|boxes|of\s+)?(?:a\s+)?(?:veg|chicken|mutton|egg|paneer|fish|prawn|hyderabadi|dum|masala|plain|bir(?:iy|y)ani|dosa|idli|pizza|burger|pulao)", lower):
                qty = val
                break
    return dish, qty


def _extract_grocery_items(text: str) -> List[Dict[str, Any]]:
    """Parse single or multiple grocery items from natural Tenglish/English sentences."""
    cleaned = re.sub(
        r"\b(i\s+want\s+to|order|buy|add|get\s+me|need|please|naaku|naku|kavali|cheyyali|cheyandi|groceries|grocery|kirana|sarukulu|items?|and|mariyu|also|kuda|to\s+cart)\b",
        ",",
        text or "",
        flags=re.IGNORECASE,
    )
    raw_parts = [p.strip(" ,;.-") for p in re.split(r"[,;\n]+", cleaned) if p.strip(" ,;.-")]
    items: List[Dict[str, Any]] = []
    for part in raw_parts:
        if len(part) < 2:
            continue
        m_qty = re.search(r"(\d+(?:\.\d+)?)\s*(kg|g|grams?|l|litres?|liters?|packs?|packets?|dozen|doz|pcs?|pieces?)?\b", part, re.IGNORECASE)
        qty: Any = 1
        unit = "unit"
        name = part
        if m_qty:
            num = float(m_qty.group(1))
            qty = int(num) if num.is_integer() else num
            unit = (m_qty.group(2) or "unit").lower()
            name = (part[: m_qty.start()] + part[m_qty.end() :]).strip(" ,;-")
        if name and len(name) >= 2:
            items.append({"name": name.title(), "quantity": qty, "unit": unit})
    return items


def _extract_shopping_prefs(text: str) -> Dict[str, Any]:
    lower = (text or "").lower()
    prefs: Dict[str, Any] = {}
    m_prod = re.search(r"\b(mobile|phone|smartphone|laptop|tablet|headphones?|earbuds?|smartwatch|watch|tv|fridge|washing\s+machine|shoes?|shirt|kurta|saree|keyboard|mouse|monitor|camera|speaker)\b", lower)
    if m_prod:
        prefs["product_query"] = m_prod.group(1).title()
    for b in BRANDS:
        if re.search(rf"\b{re.escape(b)}\b", lower):
            prefs["brand"] = b.title()
            break
    m_st = STORAGE_RE.search(lower)
    if m_st:
        prefs["storage"] = m_st.group(0).upper().replace(" ", "")
    m_bg = BUDGET_RE.search(lower)
    if m_bg:
        prefs["budget_max"] = int(m_bg.group(1))
    return prefs


def _has_location(state: Dict[str, Any], incoming_location: Optional[Dict[str, Any]]) -> bool:
    if incoming_location and (
        incoming_location.get("address")
        or (incoming_location.get("latitude") is not None and incoming_location.get("longitude") is not None)
    ):
        return True
    loc = state.get("location") or {}
    return bool(loc.get("address") or (loc.get("latitude") is not None and loc.get("longitude") is not None))


def _format_location_label(loc: Dict[str, Any]) -> str:
    if loc.get("address"):
        return str(loc["address"])
    if loc.get("latitude") is not None and loc.get("longitude") is not None:
        return f"({float(loc['latitude']):.4f}, {float(loc['longitude']):.4f})"
    return "unspecified location"


def _apply_cart_command(cart: List[Dict[str, Any]], text: str) -> Tuple[List[Dict[str, Any]], Optional[str]]:
    """Support natural cart commands: remove item, change quantity, clear cart."""
    lower = (text or "").lower().strip()
    if re.search(r"\b(clear\s+cart|empty\s+cart|remove\s+all)\b", lower):
        return [], "Cleared your shopping cart."

    m_rem = re.search(r"\b(?:remove|delete|drop)\s+([a-z0-9\s]{2,30})\b", lower)
    if m_rem:
        target = m_rem.group(1).strip()
        remaining = [it for it in cart if target not in str(it.get("name", "")).lower()]
        if len(remaining) < len(cart):
            return remaining, f"Removed '{target}' from your cart."
        return cart, f"Could not find '{target}' in your cart."

    m_qty = re.search(r"\b(?:change|set|update)\s+([a-z0-9\s]{2,25}?)\s+(?:qty|quantity)?\s*(?:to|=)\s*(\d{1,2})\b", lower)
    if m_qty:
        target = m_qty.group(1).strip()
        new_q = int(m_qty.group(2))
        for it in cart:
            if target in str(it.get("name", "")).lower():
                if new_q <= 0:
                    cart = [x for x in cart if x is not it]
                    return cart, f"Removed '{it.get('name')}' from your cart."
                it["quantity"] = new_q
                return cart, f"Updated '{it.get('name')}' quantity to {new_q}."
    return cart, None


def _select_option_from_text(options: List[Dict[str, Any]], text: str) -> Optional[Dict[str, Any]]:
    if not options:
        return None
    lower = (text or "").lower().strip()
    # Select by number ("1", "option 2", "first", "second")
    m_num = re.search(r"\b(?:option|select|choose|pick|#)?\s*([1-9])\b", lower)
    if m_num:
        idx = int(m_num.group(1)) - 1
        if 0 <= idx < len(options):
            return options[idx]
    ordinals = {"first": 0, "second": 1, "third": 2, "fourth": 3, "fifth": 4}
    for word, idx in ordinals.items():
        if re.search(rf"\b{word}\b", lower) and idx < len(options):
            return options[idx]
    # Select by matching name
    for opt in options:
        name = str(opt.get("name") or opt.get("restaurant_name") or opt.get("title") or "").lower()
        if name and (name in lower or any(tok in lower for tok in name.split() if len(tok) >= 4)):
            return opt
    return None


def _build_order_summary(
    wf_type: str,
    state: Dict[str, Any],
    quote_dict: Optional[Dict[str, Any]],
) -> str:
    label = {
        "FOOD_ORDER": "Food Order",
        "GROCERY_ORDER": "Grocery Order",
        "SHOPPING_ORDER": "Shopping Order",
    }[wf_type]
    lines = [f"{label} Summary:"]
    selected = state.get("selected_option")
    if selected:
        name = selected.get("name") or selected.get("restaurant_name") or selected.get("title")
        lines.append(f"- Selected: {name}")
    cart = state.get("cart_items") or []
    if cart:
        lines.append("- Cart Items:")
        for it in cart:
            price_str = f" — ₹{it['price']}" if it.get("price") is not None else ""
            lines.append(f"  • {it.get('name')} x{it.get('quantity', 1)}{price_str}")
    if state.get("portion"):
        lines.append(f"- Portion: {state['portion']}")
    if state.get("addons"):
        lines.append(f"- Add-ons: {state['addons']}")
    if state.get("delivery_address"):
        lines.append(f"- Delivery Address: {state['delivery_address']}")
    if state.get("contact_phone"):
        lines.append(f"- Contact: {state['contact_phone']}")
    if state.get("payment_method"):
        lines.append(f"- Payment Method: {state['payment_method']}")

    if quote_dict and quote_dict.get("status") == "CONNECTED":
        if quote_dict.get("subtotal") is not None:
            lines.append(f"- Subtotal: ₹{quote_dict['subtotal']:.2f}")
        if quote_dict.get("delivery_fee") is not None:
            lines.append(f"- Delivery Fee: ₹{quote_dict['delivery_fee']:.2f}")
        if quote_dict.get("taxes") is not None:
            lines.append(f"- Taxes: ₹{quote_dict['taxes']:.2f}")
        if quote_dict.get("total_amount") is not None:
            lines.append(f"- Total Amount: ₹{quote_dict['total_amount']:.2f}")
        lines.append("Shall I confirm and place this actual order now?")
    else:
        lines.append("- Pricing / Total: Unavailable (provider NOT CONNECTED — prices are never fabricated).")
        lines.append("Order cannot be placed until an authorized external provider API is connected.")
    return "\n".join(lines)


def _persist_wf(conn, session_id: str, wf_state: Dict[str, Any], ttl_minutes: int) -> None:
    save_session_context(
        conn,
        session_id=session_id,
        active_request_id=None,
        pending_intent=IntentType.UNKNOWN,
        pending_slots={COMMERCE_WF_KEY: wf_state},
        candidate_request_ids=[],
        summary=f"Workflow {wf_state['workflow_type']} stage={wf_state['stage']}",
        ttl_minutes=ttl_minutes,
    )


def run_commerce_turn(
    wf_type: str,
    text: str,
    session_id: str,
    wf_state: Optional[Dict[str, Any]] = None,
    location: Optional[Dict[str, Any]] = None,
    settings: Optional[Settings] = None,
) -> Dict[str, Any]:
    """Execute one conversational turn for FOOD_ORDER, GROCERY_ORDER, or SHOPPING_ORDER."""
    cfg = settings or get_settings()
    cleaned = (text or "").strip()
    norm = normalize_text(cleaned)
    use_te = is_tenglish_style(cleaned)
    service_key = WORKFLOW_TO_SERVICE_KEY[wf_type]
    adapter = get_integration_adapter(service_key)
    desc = adapter.get_descriptor()

    state: Dict[str, Any] = dict(wf_state) if wf_state else {
        "draft_id": uuid.uuid4().hex,
        "workflow_type": wf_type,
        "stage": "COLLECTING_PREFERENCES",
        "asking": None,
        "collected": {},
        "location": None,
        "search_results": [],
        "selected_option": None,
        "cart_items": [],
        "quote": None,
        "integration_status": desc.status.value,
    }
    state["integration_status"] = desc.status.value

    if location and (
        location.get("address")
        or (location.get("latitude") is not None and location.get("longitude") is not None)
    ):
        state["location"] = location
        if location.get("address") and not state.get("delivery_address"):
            state["delivery_address"] = str(location["address"]).strip()

    with get_db(cfg.database_path) as conn:
        # Cancel / abort at any stage
        if is_negative_reply(cleaned) or is_negative_reply(norm.normalized_text):
            clear_session_context(conn, session_id)
            return {
                "session_id": session_id,
                "workflow_type": wf_type,
                "stage": "CANCELLED",
                "collected_details": state.get("collected", {}),
                "cart_items": [],
                "search_results": [],
                "integration_status": desc.status.value,
                "assistant_message": "Okay, I've cancelled this order and cleared your active cart.",
                "execution_result": None,
            }

        # Natural cart edits (remove / change quantity / clear)
        if state.get("cart_items"):
            new_cart, cart_note = _apply_cart_command(list(state["cart_items"]), cleaned)
            if cart_note:
                state["cart_items"] = new_cart
                _persist_wf(conn, session_id, state, cfg.session_context_ttl_minutes)
                return {
                    "session_id": session_id,
                    "workflow_type": wf_type,
                    "stage": state["stage"],
                    "collected_details": state.get("collected", {}),
                    "cart_items": new_cart,
                    "search_results": state.get("search_results", []),
                    "integration_status": desc.status.value,
                    "assistant_message": cart_note,
                    "execution_result": None,
                }

        # Voice/text "add one veg biryani" -> update local draft cart immediately (never fabricates prices or Swiggy cart!)
        if wf_type == "FOOD_ORDER" and desc.status != IntegrationConnectionStatus.CONNECTED:
            added = _extract_add_food_item(cleaned)
            if added:
                item_name, add_qty = added
                cart = list(state.get("cart_items") or [])
                existing = next((it for it in cart if str(it.get("name", "")).lower() == item_name.lower()), None)
                if existing:
                    existing["quantity"] = int(existing.get("quantity", 1)) + add_qty
                else:
                    cart.append({"name": item_name, "quantity": add_qty, "price": None, "merchant": "Local draft (Swiggy not connected)"})
                state["cart_items"] = cart
                state.setdefault("collected", {})["dish"] = item_name
                state["stage"] = "CART_ACTIVE"
                _persist_wf(conn, session_id, state, cfg.session_context_ttl_minutes)
                summary_items = ", ".join(f"{it['name']} × {it['quantity']}" for it in cart)
                return {
                    "session_id": session_id,
                    "workflow_type": "FOOD_ORDER",
                    "stage": "CART_ACTIVE",
                    "execution_status": "LOCAL_ACTION",
                    "collected_details": state.get("collected", {}),
                    "cart_items": cart,
                    "search_results": [],
                    "integration_status": desc.status.value,
                    "assistant_message": (
                        f"Added {item_name} × {add_qty} to your local draft cart. "
                        f"Draft cart: {summary_items}.\n\n"
                        "Note: Live Swiggy cart sync is not connected, so no external cart or price was changed. "
                        "Say another item to add, say \"open Swiggy\" to search with your dish pre-filled, or say \"make payment\" for checkout steps."
                    ),
                    "execution_result": {"draft_cart": cart, "external_cart_synced": False},
                }

        # Confirmation step -> execute ONLY through real connected provider!
        if state.get("stage") == "AWAITING_CONFIRMATION" and (
            is_affirmative_reply(cleaned) or is_affirmative_reply(norm.normalized_text)
        ):
            payload = {
                "workflow_type": wf_type,
                "selected_option": state.get("selected_option"),
                "cart_items": state.get("cart_items", []),
                "preferences": state.get("collected", {}),
                "location": state.get("location"),
                "delivery_address": state.get("delivery_address"),
                "contact_phone": state.get("contact_phone"),
                "payment_method": state.get("payment_method"),
                "quote": state.get("quote"),
            }
            ext_res = adapter.execute(state["draft_id"], payload)
            clear_session_context(conn, session_id)
            if ext_res.success and ext_res.verified and ext_res.external_reference_id:
                stage_out = "ORDER_PLACED"
                msg = (
                    f"ORDER PLACED! Confirmed by {ext_res.provider_name} "
                    f"(Order ID: {ext_res.external_reference_id}). {ext_res.message}"
                )
            elif ext_res.integration_status == IntegrationConnectionStatus.NOT_CONNECTED:
                stage_out = "NOT_CONNECTED"
                msg = ext_res.message
            else:
                stage_out = "PROVIDER_ERROR"
                msg = ext_res.message

            return {
                "session_id": session_id,
                "workflow_type": wf_type,
                "stage": stage_out,
                "collected_details": state.get("collected", {}),
                "cart_items": state.get("cart_items", []),
                "search_results": state.get("search_results", []),
                "quote": state.get("quote"),
                "integration_status": ext_res.integration_status.value,
                "assistant_message": msg,
                "execution_result": ext_res.to_dict(),
            }

        # Stage-specific slot extraction & progression
        collected = dict(state.get("collected", {}))
        asking = state.get("asking")

        # ── 1. FOOD ORDER ──
        if wf_type == "FOOD_ORDER":
            if "dish" not in collected:
                dish = _extract_biryani_or_food_type(cleaned)
                if dish:
                    collected["dish"] = dish
                elif asking == "dish" and 2 <= len(cleaned) <= 45:
                    collected["dish"] = cleaned.rstrip(".!?").title()
                else:
                    state["collected"] = collected
                    state["asking"] = "dish"
                    _persist_wf(conn, session_id, state, cfg.session_context_ttl_minutes)
                    msg = (
                        "Ye type biryani kavali? (e.g., Chicken biryani, Mutton biryani, Veg biryani)"
                        if "biryani" in cleaned.lower() or "biriyani" in cleaned.lower()
                        else ("Ye dish / food item order cheyyali?" if use_te else "Which dish or type of food would you like to order?")
                    )
                    return {
                        "session_id": session_id,
                        "workflow_type": wf_type,
                        "stage": "COLLECTING_PREFERENCES",
                        "asking_field": "dish",
                        "collected_details": collected,
                        "cart_items": state.get("cart_items", []),
                        "search_results": [],
                        "integration_status": desc.status.value,
                        "assistant_message": msg,
                        "execution_result": None,
                    }

            if not _has_location(state, location):
                # Accept manually typed location reply
                if asking == "location" and 3 <= len(cleaned) <= 120:
                    state["location"] = {"address": cleaned}
                    state["delivery_address"] = cleaned
                else:
                    state["collected"] = collected
                    state["asking"] = "location"
                    _persist_wf(conn, session_id, state, cfg.session_context_ttl_minutes)
                    return {
                        "session_id": session_id,
                        "workflow_type": wf_type,
                        "stage": "NEEDS_LOCATION",
                        "asking_field": "location",
                        "collected_details": collected,
                        "cart_items": state.get("cart_items", []),
                        "search_results": [],
                        "integration_status": desc.status.value,
                        "assistant_message": (
                            f"Got it — {collected['dish']}. Please share your delivery location "
                            "(click Use My Location or type your area/address) so I can check real nearby restaurants."
                        ),
                        "execution_result": None,
                    }

            # Search REAL connected food provider if we haven't searched yet!
            if not state.get("selected_option") and not state.get("search_results"):
                sr = adapter.search({"query": collected["dish"], "location": state["location"]})
                state["collected"] = collected
                if sr.status != IntegrationConnectionStatus.CONNECTED:
                    state["stage"] = "NOT_CONNECTED"
                    state["asking"] = None
                    _persist_wf(conn, session_id, state, cfg.session_context_ttl_minutes)
                    return {
                        "session_id": session_id,
                        "workflow_type": wf_type,
                        "stage": "NOT_CONNECTED",
                        "collected_details": collected,
                        "location": state["location"],
                        "cart_items": state.get("cart_items", []),
                        "search_results": [],
                        "integration_status": sr.status.value,
                        "assistant_message": (
                            f"I noted {collected['dish']} for {_format_location_label(state['location'])}. "
                            f"{sr.message}"
                        ),
                        "execution_result": None,
                    }
                if not sr.results:
                    return {
                        "session_id": session_id,
                        "workflow_type": wf_type,
                        "stage": "NO_RESULTS",
                        "collected_details": collected,
                        "location": state["location"],
                        "search_results": [],
                        "integration_status": sr.status.value,
                        "assistant_message": f"No restaurants delivering {collected['dish']} were returned by {sr.provider_name} for that location.",
                        "execution_result": None,
                    }
                state["search_results"] = sr.results
                state["stage"] = "SELECTING_OPTION"
                state["asking"] = "selected_option"
                _persist_wf(conn, session_id, state, cfg.session_context_ttl_minutes)
                return {
                    "session_id": session_id,
                    "workflow_type": wf_type,
                    "stage": "SELECTING_OPTION",
                    "asking_field": "selected_option",
                    "collected_details": collected,
                    "location": state["location"],
                    "search_results": sr.results,
                    "cart_items": state.get("cart_items", []),
                    "integration_status": sr.status.value,
                    "assistant_message": (
                        f"Here are the available restaurants from {sr.provider_name} offering {collected['dish']}. "
                        "Select one by clicking or replying with its name or number."
                    ),
                    "execution_result": None,
                }

            # User selects a restaurant from real provider results
            if state.get("search_results") and not state.get("selected_option"):
                picked = _select_option_from_text(state["search_results"], cleaned)
                if not picked:
                    return {
                        "session_id": session_id,
                        "workflow_type": wf_type,
                        "stage": "SELECTING_OPTION",
                        "asking_field": "selected_option",
                        "collected_details": collected,
                        "search_results": state["search_results"],
                        "integration_status": desc.status.value,
                        "assistant_message": "Please select one of the listed restaurants by number (e.g., '1') or restaurant name.",
                        "execution_result": None,
                    }
                state["selected_option"] = picked
                item_price = picked.get("price")
                state["cart_items"] = [{
                    "name": f"{collected['dish']} ({picked.get('restaurant_name') or picked.get('name')})",
                    "quantity": 1,
                    "price": item_price,
                    "variant": None,
                }]
                state["asking"] = "portion"
                state["stage"] = "COLLECTING_DETAILS"
                _persist_wf(conn, session_id, state, cfg.session_context_ttl_minutes)
                return {
                    "session_id": session_id,
                    "workflow_type": wf_type,
                    "stage": "COLLECTING_DETAILS",
                    "asking_field": "portion",
                    "collected_details": collected,
                    "selected_option": picked,
                    "cart_items": state["cart_items"],
                    "search_results": state["search_results"],
                    "integration_status": desc.status.value,
                    "assistant_message": (
                        f"Selected {picked.get('restaurant_name') or picked.get('name')}. "
                        "Which portion size would you like?"
                    ),
                    "execution_result": None,
                }

            # Collect portion -> quantity -> addons -> delivery_address -> contact_phone -> payment_method
            if asking == "portion" and not state.get("portion"):
                state["portion"] = cleaned.rstrip(".!?").title()
                if state["cart_items"]:
                    state["cart_items"][0]["variant"] = state["portion"]
                state["asking"] = "quantity"
            elif asking == "quantity" and not state.get("quantity"):
                m = QTY_RE.search(cleaned)
                qty = int(m.group(1)) if m else 1
                state["quantity"] = max(1, min(qty, 20))
                if state["cart_items"]:
                    state["cart_items"][0]["quantity"] = state["quantity"]
                state["asking"] = "addons"
            elif asking == "addons" and "addons" not in state:
                state["addons"] = "None" if cleaned.lower() in {"no", "none", "nothing", "skip", "vaddu"} else cleaned
                state["asking"] = "delivery_address" if not state.get("delivery_address") else "contact_phone"
            elif asking == "delivery_address" and not state.get("delivery_address"):
                state["delivery_address"] = cleaned
                state["asking"] = "contact_phone"
            elif asking == "contact_phone":
                ph = _extract_phone(cleaned)
                if ph:
                    state["contact_phone"] = ph
                    state["asking"] = "payment_method"
                else:
                    return {
                        "session_id": session_id,
                        "workflow_type": wf_type,
                        "stage": "COLLECTING_DETAILS",
                        "asking_field": "contact_phone",
                        "collected_details": collected,
                        "cart_items": state["cart_items"],
                        "integration_status": desc.status.value,
                        "assistant_message": "Please share a valid 10-digit mobile number for delivery contact.",
                        "execution_result": None,
                    }
            elif asking == "payment_method":
                pm = _extract_payment_method(cleaned)
                if pm:
                    state["payment_method"] = pm
                    state["asking"] = None
                else:
                    return {
                        "session_id": session_id,
                        "workflow_type": wf_type,
                        "stage": "COLLECTING_DETAILS",
                        "asking_field": "payment_method",
                        "collected_details": collected,
                        "cart_items": state["cart_items"],
                        "integration_status": desc.status.value,
                        "assistant_message": "Which payment method do you prefer — UPI, Card, or Cash on Delivery?",
                        "execution_result": None,
                    }

            if state.get("asking"):
                q_map = {
                    "quantity": "How many would you like to order?",
                    "addons": "Any add-ons or customizations (e.g., extra raita, less spicy)? Reply 'none' to skip.",
                    "delivery_address": "What is your complete delivery address?",
                    "contact_phone": "Please share your 10-digit delivery contact phone number.",
                    "payment_method": "Which payment method would you prefer — UPI, Card, or Cash on Delivery?",
                }
                _persist_wf(conn, session_id, state, cfg.session_context_ttl_minutes)
                return {
                    "session_id": session_id,
                    "workflow_type": wf_type,
                    "stage": "COLLECTING_DETAILS",
                    "asking_field": state["asking"],
                    "collected_details": collected,
                    "selected_option": state.get("selected_option"),
                    "cart_items": state.get("cart_items", []),
                    "integration_status": desc.status.value,
                    "assistant_message": q_map.get(state["asking"], "Please provide the next detail."),
                    "execution_result": None,
                }

        # ── 2. GROCERY ORDER ──
        elif wf_type == "GROCERY_ORDER":
            items = _extract_grocery_items(cleaned) if not state.get("cart_items") or asking == "items" else []
            if not collected.get("requested_items") and not state.get("cart_items"):
                if items:
                    collected["requested_items"] = items
                elif asking == "items" and len(cleaned) >= 2:
                    collected["requested_items"] = [{"name": cleaned.title(), "quantity": 1, "unit": "unit"}]
                else:
                    state["collected"] = collected
                    state["asking"] = "items"
                    _persist_wf(conn, session_id, state, cfg.session_context_ttl_minutes)
                    return {
                        "session_id": session_id,
                        "workflow_type": wf_type,
                        "stage": "COLLECTING_PREFERENCES",
                        "asking_field": "items",
                        "collected_details": collected,
                        "cart_items": [],
                        "search_results": [],
                        "integration_status": desc.status.value,
                        "assistant_message": (
                            "Ye grocery items kavali? (Oka leda multiple items cheppandi — e.g., 2 kg rice, 1 litre milk, 1 dozen eggs)"
                            if use_te
                            else "Which grocery items would you like? You can list one or multiple items (e.g., 2 kg rice, 1 litre milk, eggs)."
                        ),
                        "execution_result": None,
                    }

            if not _has_location(state, location):
                if asking == "location" and 3 <= len(cleaned) <= 120:
                    state["location"] = {"address": cleaned}
                    state["delivery_address"] = cleaned
                else:
                    state["collected"] = collected
                    state["asking"] = "location"
                    _persist_wf(conn, session_id, state, cfg.session_context_ttl_minutes)
                    names = ", ".join(it["name"] for it in collected.get("requested_items", []))
                    return {
                        "session_id": session_id,
                        "workflow_type": wf_type,
                        "stage": "NEEDS_LOCATION",
                        "asking_field": "location",
                        "collected_details": collected,
                        "cart_items": state.get("cart_items", []),
                        "integration_status": desc.status.value,
                        "assistant_message": f"Got it ({names}). Please share your delivery location so I can check nearby grocery stores and real product prices.",
                        "execution_result": None,
                    }

            if not state.get("search_results") and not state.get("cart_items"):
                sr = adapter.search({"items": collected.get("requested_items", []), "location": state["location"]})
                state["collected"] = collected
                if sr.status != IntegrationConnectionStatus.CONNECTED:
                    state["stage"] = "NOT_CONNECTED"
                    state["asking"] = None
                    _persist_wf(conn, session_id, state, cfg.session_context_ttl_minutes)
                    return {
                        "session_id": session_id,
                        "workflow_type": wf_type,
                        "stage": "NOT_CONNECTED",
                        "collected_details": collected,
                        "location": state["location"],
                        "cart_items": [],
                        "search_results": [],
                        "integration_status": sr.status.value,
                        "assistant_message": sr.message,
                        "execution_result": None,
                    }
                state["search_results"] = sr.results
                state["stage"] = "SELECTING_OPTION"
                state["asking"] = "select_products"
                _persist_wf(conn, session_id, state, cfg.session_context_ttl_minutes)
                return {
                    "session_id": session_id,
                    "workflow_type": wf_type,
                    "stage": "SELECTING_OPTION",
                    "asking_field": "select_products",
                    "collected_details": collected,
                    "search_results": sr.results,
                    "cart_items": [],
                    "integration_status": sr.status.value,
                    "assistant_message": f"Found {len(sr.results)} available grocery product(s) from {sr.provider_name}. Select items to add to your cart.",
                    "execution_result": None,
                }

            if asking == "select_products":
                picked = _select_option_from_text(state.get("search_results", []), cleaned)
                if picked:
                    state["cart_items"].append({
                        "id": picked.get("id"),
                        "name": picked.get("name"),
                        "brand": picked.get("brand"),
                        "quantity": 1,
                        "price": picked.get("price"),
                    })
                    state["asking"] = "payment_method" if state.get("delivery_address") else "delivery_address"
                else:
                    return {
                        "session_id": session_id,
                        "workflow_type": wf_type,
                        "stage": "SELECTING_OPTION",
                        "asking_field": "select_products",
                        "collected_details": collected,
                        "search_results": state.get("search_results", []),
                        "cart_items": state["cart_items"],
                        "integration_status": desc.status.value,
                        "assistant_message": "Please select a product by name or number from the search results.",
                        "execution_result": None,
                    }
            elif asking == "delivery_address":
                state["delivery_address"] = cleaned
                state["asking"] = "payment_method"
            elif asking == "payment_method":
                pm = _extract_payment_method(cleaned)
                if pm:
                    state["payment_method"] = pm
                    state["asking"] = None
                else:
                    return {
                        "session_id": session_id,
                        "workflow_type": wf_type,
                        "stage": "COLLECTING_DETAILS",
                        "asking_field": "payment_method",
                        "collected_details": collected,
                        "cart_items": state["cart_items"],
                        "integration_status": desc.status.value,
                        "assistant_message": "Which payment method would you prefer — UPI, Card, or Cash on Delivery?",
                        "execution_result": None,
                    }

            if state.get("asking"):
                q_map = {
                    "delivery_address": "What is your complete delivery address?",
                    "payment_method": "Which payment method would you prefer — UPI, Card, or Cash on Delivery?",
                }
                _persist_wf(conn, session_id, state, cfg.session_context_ttl_minutes)
                return {
                    "session_id": session_id,
                    "workflow_type": wf_type,
                    "stage": "COLLECTING_DETAILS",
                    "asking_field": state["asking"],
                    "collected_details": collected,
                    "cart_items": state["cart_items"],
                    "search_results": state.get("search_results", []),
                    "integration_status": desc.status.value,
                    "assistant_message": q_map.get(state["asking"], "Please provide the next detail."),
                    "execution_result": None,
                }

        # ── 3. ONLINE SHOPPING ──
        elif wf_type == "SHOPPING_ORDER":
            prefs = _extract_shopping_prefs(cleaned)
            collected.update(prefs)
            if "product_query" not in collected:
                state["collected"] = collected
                state["asking"] = "product_query"
                _persist_wf(conn, session_id, state, cfg.session_context_ttl_minutes)
                return {
                    "session_id": session_id,
                    "workflow_type": wf_type,
                    "stage": "COLLECTING_PREFERENCES",
                    "asking_field": "product_query",
                    "collected_details": collected,
                    "search_results": [],
                    "integration_status": desc.status.value,
                    "assistant_message": "Which product are you looking to buy?",
                    "execution_result": None,
                }

            if "brand" not in collected and asking != "specs":
                state["collected"] = collected
                state["asking"] = "specs"
                _persist_wf(conn, session_id, state, cfg.session_context_ttl_minutes)
                return {
                    "session_id": session_id,
                    "workflow_type": wf_type,
                    "stage": "COLLECTING_PREFERENCES",
                    "asking_field": "specs",
                    "collected_details": collected,
                    "search_results": [],
                    "integration_status": desc.status.value,
                    "assistant_message": (
                        f"Which brand or specifications are you looking for in a {collected['product_query']} "
                        "(e.g., Samsung, 128GB, under ₹20000)?"
                    ),
                    "execution_result": None,
                }

            if not state.get("search_results") and not state.get("selected_option"):
                sr = adapter.search(collected)
                state["collected"] = collected
                if sr.status != IntegrationConnectionStatus.CONNECTED:
                    state["stage"] = "NOT_CONNECTED"
                    state["asking"] = None
                    _persist_wf(conn, session_id, state, cfg.session_context_ttl_minutes)
                    return {
                        "session_id": session_id,
                        "workflow_type": wf_type,
                        "stage": "NOT_CONNECTED",
                        "collected_details": collected,
                        "cart_items": [],
                        "search_results": [],
                        "integration_status": sr.status.value,
                        "assistant_message": sr.message,
                        "execution_result": None,
                    }
                state["search_results"] = sr.results
                state["stage"] = "SELECTING_OPTION"
                state["asking"] = "selected_option"
                _persist_wf(conn, session_id, state, cfg.session_context_ttl_minutes)
                return {
                    "session_id": session_id,
                    "workflow_type": wf_type,
                    "stage": "SELECTING_OPTION",
                    "asking_field": "selected_option",
                    "collected_details": collected,
                    "search_results": sr.results,
                    "cart_items": [],
                    "integration_status": sr.status.value,
                    "assistant_message": f"Found {len(sr.results)} matching product(s) from {sr.provider_name}. Compare and select one to continue.",
                    "execution_result": None,
                }

            if asking == "selected_option" and not state.get("selected_option"):
                picked = _select_option_from_text(state["search_results"], cleaned)
                if not picked:
                    return {
                        "session_id": session_id,
                        "workflow_type": wf_type,
                        "stage": "SELECTING_OPTION",
                        "asking_field": "selected_option",
                        "collected_details": collected,
                        "search_results": state["search_results"],
                        "integration_status": desc.status.value,
                        "assistant_message": "Please select one product by number or name.",
                        "execution_result": None,
                    }
                state["selected_option"] = picked
                state["cart_items"] = [{
                    "id": picked.get("id"),
                    "name": picked.get("name") or picked.get("title"),
                    "merchant": picked.get("merchant"),
                    "quantity": 1,
                    "price": picked.get("price"),
                }]
                state["asking"] = "delivery_address"
            elif asking == "delivery_address":
                state["delivery_address"] = cleaned
                state["asking"] = "payment_method"
            elif asking == "payment_method":
                pm = _extract_payment_method(cleaned)
                if pm:
                    state["payment_method"] = pm
                    state["asking"] = None
                else:
                    return {
                        "session_id": session_id,
                        "workflow_type": wf_type,
                        "stage": "COLLECTING_DETAILS",
                        "asking_field": "payment_method",
                        "collected_details": collected,
                        "cart_items": state["cart_items"],
                        "integration_status": desc.status.value,
                        "assistant_message": "Which payment method would you prefer — UPI, Card, or Cash on Delivery?",
                        "execution_result": None,
                    }

            if state.get("asking"):
                q_map = {
                    "delivery_address": "What is your complete delivery address?",
                    "payment_method": "Which payment method would you prefer — UPI, Card, or Cash on Delivery?",
                }
                _persist_wf(conn, session_id, state, cfg.session_context_ttl_minutes)
                return {
                    "session_id": session_id,
                    "workflow_type": wf_type,
                    "stage": "COLLECTING_DETAILS",
                    "asking_field": state["asking"],
                    "collected_details": collected,
                    "selected_option": state.get("selected_option"),
                    "cart_items": state.get("cart_items", []),
                    "search_results": state.get("search_results", []),
                    "integration_status": desc.status.value,
                    "assistant_message": q_map.get(state["asking"], "Please provide the next detail."),
                    "execution_result": None,
                }

        # All details collected -> request REAL quote from connected provider & show confirmation summary!
        quote_res = adapter.quote({
            "workflow_type": wf_type,
            "selected_option": state.get("selected_option"),
            "cart_items": state.get("cart_items", []),
            "location": state.get("location"),
            "delivery_address": state.get("delivery_address"),
            "payment_method": state.get("payment_method"),
        })
        quote_dict = quote_res.to_dict()
        state["quote"] = quote_dict
        state["collected"] = collected
        state["stage"] = "AWAITING_CONFIRMATION"
        _persist_wf(conn, session_id, state, cfg.session_context_ttl_minutes)

        summary = _build_order_summary(wf_type, state, quote_dict)
        return {
            "session_id": session_id,
            "workflow_type": wf_type,
            "stage": "AWAITING_CONFIRMATION",
            "collected_details": collected,
            "selected_option": state.get("selected_option"),
            "cart_items": state.get("cart_items", []),
            "search_results": state.get("search_results", []),
            "quote": quote_dict,
            "integration_status": desc.status.value,
            "assistant_message": summary,
            "execution_result": None,
        }


def mutate_workflow_cart(
    session_id: str,
    action: str,
    item: Optional[Dict[str, Any]] = None,
    item_index: Optional[int] = None,
    quantity: Optional[int] = None,
    settings: Optional[Settings] = None,
) -> Dict[str, Any]:
    """Direct cart CRUD API (add / update_qty / remove / clear) for the UI shopping cart."""
    cfg = settings or get_settings()
    with get_db(cfg.database_path) as conn:
        ctx = load_session_context(conn, session_id)
        if not ctx or not isinstance(ctx.pending_slots.get(COMMERCE_WF_KEY), dict):
            return {"session_id": session_id, "cart_items": [], "message": "No active ordering cart."}
        state = dict(ctx.pending_slots[COMMERCE_WF_KEY])
        cart = list(state.get("cart_items") or [])
        if action == "add" and item:
            cart.append({**item, "quantity": int(item.get("quantity", 1))})
        elif action == "update_qty" and item_index is not None and 0 <= item_index < len(cart) and quantity is not None:
            if quantity <= 0:
                cart.pop(item_index)
            else:
                cart[item_index]["quantity"] = int(quantity)
        elif action == "remove" and item_index is not None and 0 <= item_index < len(cart):
            cart.pop(item_index)
        elif action == "clear":
            cart = []
        state["cart_items"] = cart
        _persist_wf(conn, session_id, state, cfg.session_context_ttl_minutes)
        return {"session_id": session_id, "cart_items": cart, "workflow_type": state.get("workflow_type")}
