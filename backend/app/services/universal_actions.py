"""Official deep-link/web handoffs and real local utility actions (reminders, notes, .ics calendar, timers).

STRICT INTEGRITY & SECURITY RULES:
- NEVER execute arbitrary user input as a shell command.
- Only allow-list safe official https/http/tel/mailto/sms schemes.
- Clearly label every handoff as `OFFICIAL_HANDOFF` (user completes checkout on official app/site).
- Clearly label local utilities as `LOCAL_ACTION` (stored locally in SQLite / RFC-5545 .ics / browser timer).
- NEVER fabricate prices, availability, or external booking confirmation IDs.
"""

from __future__ import annotations

import re
import sqlite3
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional
from urllib.parse import quote, quote_plus

from app.database import utc_now_iso

ALLOWED_SITES: Dict[str, str] = {
    "youtube": "https://www.youtube.com/",
    "gmail": "https://mail.google.com/",
    "google": "https://www.google.com/",
    "maps": "https://www.google.com/maps",
    "google maps": "https://www.google.com/maps",
    "calendar": "https://calendar.google.com/",
    "google calendar": "https://calendar.google.com/",
    "whatsapp": "https://web.whatsapp.com/",
    "swiggy": "https://www.swiggy.com/",
    "zomato": "https://www.zomato.com/",
    "blinkit": "https://blinkit.com/",
    "bigbasket": "https://www.bigbasket.com/",
    "zepto": "https://www.zeptonow.com/",
    "amazon": "https://www.amazon.in/",
    "flipkart": "https://www.flipkart.com/",
    "myntra": "https://www.myntra.com/",
    "ajio": "https://www.ajio.com/",
    "irctc": "https://www.irctc.co.in/nget/train-search",
    "redbus": "https://www.redbus.in/",
    "makemytrip": "https://www.makemytrip.com/",
    "bookmyshow": "https://in.bookmyshow.com/",
    "uber": "https://m.uber.com/",
    "ola": "https://book.olacabs.com/",
    "rapido": "https://www.rapido.bike/",
}

# Common Whisper phonetic variations / spacing variants for Indian apps
SITE_ALIASES: Dict[str, str] = {
    "swigi": "swiggy",
    "swigy": "swiggy",
    "swigee": "swiggy",
    "swiggie": "swiggy",
    "sweegy": "swiggy",
    "jomato": "zomato",
    "zomatto": "zomato",
    "zometo": "zomato",
    "flip card": "flipkart",
    "flip cart": "flipkart",
    "flipcart": "flipkart",
    "flip card app": "flipkart",
    "blink it": "blinkit",
    "big basket": "bigbasket",
    "zepto now": "zepto",
    "book my show": "bookmyshow",
    "red bus": "redbus",
    "make my trip": "makemytrip",
    "whats app": "whatsapp",
    "you tube": "youtube",
    "g mail": "gmail",
}


def resolve_allowed_site(text: str) -> Optional[str]:
    """Match an allow-listed official site/app name or common phonetic alias inside text."""
    lower = (text or "").lower()
    # Check longer multi-word keys and aliases first
    for alias in sorted(SITE_ALIASES, key=len, reverse=True):
        if re.search(rf"\b{re.escape(alias)}\b", lower):
            return SITE_ALIASES[alias]
    for key in sorted(ALLOWED_SITES, key=len, reverse=True):
        if re.search(rf"\b{re.escape(key)}\b", lower):
            return key
    return None


def build_official_handoffs(workflow_type: str, details: Dict[str, Any]) -> List[Dict[str, str]]:
    """Build real, properly URL-encoded official web/app handoff links."""
    links: List[Dict[str, str]] = []

    if workflow_type == "FOOD_ORDER":
        dish = str(details.get("dish") or "food").strip()
        loc = str(details.get("location_label") or details.get("delivery_address") or "").strip()
        q = quote_plus(f"{dish} {loc}".strip())
        links.append({
            "platform": "Swiggy",
            "url": f"https://www.swiggy.com/search?query={q}",
            "note": "Official Swiggy search — complete restaurant selection, pricing, and checkout on Swiggy.",
        })
        links.append({
            "platform": "Zomato",
            "url": f"https://www.zomato.com/search?q={q}",
            "note": "Official Zomato search — complete checkout on Zomato.",
        })

    elif workflow_type == "GROCERY_ORDER":
        items = details.get("requested_items") or details.get("cart_items") or []
        names = " ".join(str(it.get("name", "")) for it in items if isinstance(it, dict)).strip() or "groceries"
        q = quote_plus(names)
        links.append({
            "platform": "Blinkit",
            "url": f"https://blinkit.com/s/?q={q}",
            "note": "Official Blinkit search — verify live stock and prices on Blinkit.",
        })
        links.append({
            "platform": "BigBasket",
            "url": f"https://www.bigbasket.com/ps/?q={q}",
            "note": "Official BigBasket search — verify delivery slot and prices on BigBasket.",
        })
        links.append({
            "platform": "Zepto",
            "url": f"https://www.zeptonow.com/search?query={q}",
            "note": "Official Zepto search — complete checkout on Zepto.",
        })

    elif workflow_type == "FASHION_ORDER":
        parts = [
            str(details.get("style_gender") or "").strip(),
            str(details.get("color") or "").strip(),
            str(details.get("item_type") or "dress").strip(),
            str(details.get("size") or "").strip(),
        ]
        q_raw = " ".join(p for p in parts if p and p.lower() != "any").strip()
        if details.get("budget_max"):
            q_raw += f" under {details['budget_max']}"
        q = quote_plus(q_raw)
        slug = quote(q_raw.lower().replace(" ", "-"))
        links.append({
            "platform": "Myntra",
            "url": f"https://www.myntra.com/{slug}",
            "note": "Official Myntra search — compare real sizes, colors, and prices on Myntra.",
        })
        links.append({
            "platform": "Ajio",
            "url": f"https://www.ajio.com/search/?text={q}",
            "note": "Official Ajio search — compare real styles and complete checkout on Ajio.",
        })
        links.append({
            "platform": "Amazon Fashion",
            "url": f"https://www.amazon.in/s?k={q}",
            "note": "Official Amazon.in search — verify merchant availability and price.",
        })
        links.append({
            "platform": "Flipkart Fashion",
            "url": f"https://www.flipkart.com/search?q={q}",
            "note": "Official Flipkart search — compare sellers and sizes on Flipkart.",
        })

    elif workflow_type == "SHOPPING_ORDER":
        parts = [
            str(details.get("brand") or "").strip(),
            str(details.get("product_query") or "electronics").strip(),
            str(details.get("storage") or "").strip(),
        ]
        q_raw = " ".join(p for p in parts if p).strip()
        if details.get("budget_max"):
            q_raw += f" under {details['budget_max']}"
        q = quote_plus(q_raw)
        links.append({
            "platform": "Amazon.in",
            "url": f"https://www.amazon.in/s?k={q}",
            "note": "Official Amazon.in search — check genuine prices, specs, warranty, and checkout.",
        })
        links.append({
            "platform": "Flipkart",
            "url": f"https://www.flipkart.com/search?q={q}",
            "note": "Official Flipkart search — compare prices and merchants on Flipkart.",
        })

    elif workflow_type == "TRAVEL_BOOKING":
        mode = str(details.get("travel_mode") or "train").lower()
        src = str(details.get("source") or "").strip()
        dst = str(details.get("destination") or "").strip()
        dt = str(details.get("travel_date") or "").strip()
        q = quote_plus(f"{mode} from {src} to {dst} {dt}".strip())
        if mode == "train":
            links.append({
                "platform": "IRCTC Official",
                "url": "https://www.irctc.co.in/nget/train-search",
                "note": f"Official IRCTC portal — search trains from {src or 'source'} to {dst or 'destination'} for {dt or 'your date'} and complete booking.",
            })
            links.append({
                "platform": "ConfirmTkt",
                "url": f"https://www.google.com/search?q={quote_plus(f'confirmtkt {src} to {dst} {dt}')}",
                "note": "Look up real train availability on authorized partner sites.",
            })
        elif mode == "bus":
            links.append({
                "platform": "redBus",
                "url": "https://www.redbus.in/",
                "note": f"Official redBus portal — search buses from {src or 'source'} to {dst or 'destination'} on {dt or 'your date'}.",
            })
            links.append({
                "platform": "AbhiBus",
                "url": "https://www.abhibus.com/",
                "note": "Official AbhiBus portal — compare RTC & private operators.",
            })
        else:
            links.append({
                "platform": "Google Flights",
                "url": f"https://www.google.com/travel/flights?q={q}",
                "note": f"Official Google Flights search for {src or 'origin'} → {dst or 'destination'} on {dt or 'your date'}.",
            })
            links.append({
                "platform": "MakeMyTrip Flights",
                "url": "https://www.makemytrip.com/flights/",
                "note": "Official MakeMyTrip flight booking portal.",
            })

    elif workflow_type == "MOVIE_TICKET":
        movie = str(details.get("movie_or_event") or "").strip()
        city = str(details.get("city") or "").strip()
        q = quote_plus(f"{movie} {city} tickets bookmyshow".strip())
        links.append({
            "platform": "BookMyShow",
            "url": f"https://in.bookmyshow.com/explore/home/{quote(city.lower().replace(' ', '-'))}" if city else "https://in.bookmyshow.com/",
            "note": f"Official BookMyShow — check real showtimes and seats for '{movie or 'your movie'}' in {city or 'your city'}.",
        })
        links.append({
            "platform": "Search Showtimes",
            "url": f"https://www.google.com/search?q={q}",
            "note": "Find official showtimes across authorized ticketing apps.",
        })

    elif workflow_type == "RIDE_BOOKING":
        pickup = str(details.get("pickup") or "").strip()
        drop = str(details.get("drop") or "").strip()
        links.append({
            "platform": "Uber (Mobile Web)",
            "url": "https://m.uber.com/ul/",
            "note": f"Official Uber app/web — enter pickup '{pickup}' and drop '{drop}' for real fares.",
        })
        links.append({
            "platform": "Ola",
            "url": "https://book.olacabs.com/",
            "note": "Official Ola booking site — check real nearby cabs/autos.",
        })
        links.append({
            "platform": "Google Maps Route",
            "url": f"https://www.google.com/maps/dir/?api=1&origin={quote_plus(pickup)}&destination={quote_plus(drop)}",
            "note": "Open real route, distance, and live ETA in Google Maps.",
        })

    elif workflow_type == "WEB_SEARCH":
        query = str(details.get("query") or "").strip()
        links.append({
            "platform": "Google Search",
            "url": f"https://www.google.com/search?q={quote_plus(query)}",
            "note": f"Search Google for \"{query}\".",
        })

    elif workflow_type == "OPEN_SITE":
        site_key = str(details.get("site") or "").strip().lower()
        target_url = ALLOWED_SITES.get(site_key)
        if target_url:
            links.append({
                "platform": site_key.title(),
                "url": target_url,
                "note": f"Open official {site_key.title()} site safely in a new tab.",
            })

    elif workflow_type == "MESSAGE_DRAFT":
        channel = str(details.get("channel") or "email").lower()
        recipient = str(details.get("recipient") or "").strip()
        body = str(details.get("body") or "").strip()
        if channel == "phone":
            digits = re.sub(r"[^\d+]", "", recipient)
            if digits:
                links.append({
                    "platform": "Phone Dialer",
                    "url": f"tel:{digits}",
                    "note": f"Opens your device dialer for {digits} (no call is placed automatically).",
                })
        elif channel == "sms":
            digits = re.sub(r"[^\d+]", "", recipient)
            links.append({
                "platform": "SMS Draft",
                "url": f"sms:{digits}?body={quote(body)}",
                "note": "Opens your device messaging app with the pre-filled SMS draft.",
            })
        elif channel == "whatsapp":
            digits = re.sub(r"\D", "", recipient)
            if len(digits) == 10:
                digits = f"91{digits}"
            url = f"https://wa.me/{digits}?text={quote(body)}" if digits else f"https://wa.me/?text={quote(body)}"
            links.append({
                "platform": "WhatsApp Draft",
                "url": url,
                "note": "Opens official WhatsApp with your pre-filled message draft.",
            })
        else:
            subject = str(details.get("subject") or "Message from BhashaBridge AI").strip()
            links.append({
                "platform": "Email Draft",
                "url": f"mailto:{quote(recipient)}?subject={quote(subject)}&body={quote(body)}",
                "note": "Opens your default email client with this pre-filled draft.",
            })

    return links


def save_reminder(conn: sqlite3.Connection, title: str, remind_date: Optional[str], remind_time: Optional[str], notes: Optional[str] = None) -> Dict[str, Any]:
    rid = f"REM-{uuid.uuid4().hex[:8].upper()}"
    now = utc_now_iso()
    conn.execute(
        """
        INSERT INTO reminders (id, title, remind_date, remind_time, notes, status, created_at)
        VALUES (?, ?, ?, ?, ?, 'ACTIVE', ?)
        """,
        (rid, title.strip(), remind_date, remind_time, notes, now),
    )
    return {
        "id": rid,
        "title": title.strip(),
        "remind_date": remind_date,
        "remind_time": remind_time,
        "status": "ACTIVE",
        "created_at": now,
    }


def save_note(conn: sqlite3.Connection, title: str, content: str) -> Dict[str, Any]:
    nid = f"NOTE-{uuid.uuid4().hex[:8].upper()}"
    now = utc_now_iso()
    conn.execute(
        """
        INSERT INTO notes (id, title, content, created_at)
        VALUES (?, ?, ?, ?)
        """,
        (nid, title.strip()[:120], content.strip(), now),
    )
    return {"id": nid, "title": title.strip()[:120], "content": content.strip(), "created_at": now}


def list_reminders(conn: sqlite3.Connection) -> List[Dict[str, Any]]:
    rows = conn.execute("SELECT * FROM reminders ORDER BY created_at DESC LIMIT 50").fetchall()
    return [dict(r) for r in rows]


def delete_reminder(conn: sqlite3.Connection, reminder_id: str) -> bool:
    cur = conn.execute("DELETE FROM reminders WHERE id = ?", (reminder_id,))
    return cur.rowcount > 0


def list_notes(conn: sqlite3.Connection) -> List[Dict[str, Any]]:
    rows = conn.execute("SELECT * FROM notes ORDER BY created_at DESC LIMIT 50").fetchall()
    return [dict(r) for r in rows]


def delete_note(conn: sqlite3.Connection, note_id: str) -> bool:
    cur = conn.execute("DELETE FROM notes WHERE id = ?", (note_id,))
    return cur.rowcount > 0


def build_ics_content(title: str, event_date: str, event_time: str = "09:00 AM", duration_minutes: int = 60, description: str = "") -> str:
    """Generate a valid RFC-5545 .ics calendar event file for real local import."""
    try:
        dt_start = datetime.strptime(f"{event_date} {event_time}", "%Y-%m-%d %I:%M %p")
    except ValueError:
        try:
            dt_start = datetime.strptime(event_date, "%Y-%m-%d").replace(hour=9, minute=0)
        except ValueError:
            dt_start = datetime.now() + timedelta(days=1)

    dt_end = dt_start + timedelta(minutes=duration_minutes)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    uid = f"{uuid.uuid4().hex}@bhashabridge.local"
    safe_title = title.replace("\n", " ").replace(",", "\\,")
    safe_desc = description.replace("\n", "\\n").replace(",", "\\,")

    return (
        "BEGIN:VCALENDAR\r\n"
        "VERSION:2.0\r\n"
        "PRODID:-//BhashaBridge AI//Local Calendar Action//EN\r\n"
        "BEGIN:VEVENT\r\n"
        f"UID:{uid}\r\n"
        f"DTSTAMP:{stamp}\r\n"
        f"DTSTART:{dt_start.strftime('%Y%m%dT%H%M%S')}\r\n"
        f"DTEND:{dt_end.strftime('%Y%m%dT%H%M%S')}\r\n"
        f"SUMMARY:{safe_title}\r\n"
        f"DESCRIPTION:{safe_desc}\r\n"
        "END:VEVENT\r\n"
        "END:VCALENDAR\r\n"
    )
