"""Tests for Universal Voice-to-Action workflows: Fashion, Movie, Ride, Reminders, Notes, Calendar .ics, Timer, Search, Open Site, Drafts."""

from __future__ import annotations


def test_fashion_dress_workflow_and_official_handoffs(client, monkeypatch):
    monkeypatch.delenv("EXTERNAL_FASHION_API_URL", raising=False)
    sid = "univ-fashion"

    r1 = client.post("/api/workflow/turn", json={"text": "Naaku oka red dress konali.", "session_id": sid}).json()
    assert r1["workflow_type"] == "FASHION_ORDER"
    assert r1["collected_details"]["color"] == "Red"
    assert r1["asking_field"] == "size"

    r2 = client.post("/api/workflow/turn", json={"text": "M", "session_id": sid}).json()
    assert r2["asking_field"] == "budget_max"

    r3 = client.post("/api/workflow/turn", json={"text": "2000", "session_id": sid}).json()
    assert r3["stage"] == "AWAITING_CONFIRMATION"
    assert len(r3["handoff_links"]) == 4

    r4 = client.post("/api/workflow/turn", json={"text": "Yes", "session_id": sid}).json()
    assert r4["execution_status"] == "OFFICIAL_HANDOFF"
    platforms = {l["platform"] for l in r4["handoff_links"]}
    assert {"Myntra", "Ajio", "Amazon Fashion", "Flipkart Fashion"}.issubset(platforms)


def test_movie_and_ride_workflows_return_official_handoffs(client, monkeypatch):
    monkeypatch.delenv("EXTERNAL_MOVIE_API_URL", raising=False)
    monkeypatch.delenv("EXTERNAL_RIDE_API_URL", raising=False)

    sm = "univ-movie"
    assert client.post("/api/workflow/turn", json={"text": "I want to book movie tickets.", "session_id": sm}).json()["asking_field"] == "movie_or_event"
    assert client.post("/api/workflow/turn", json={"text": "Pushpa 2", "session_id": sm}).json()["asking_field"] == "city"
    assert client.post("/api/workflow/turn", json={"text": "Kakinada", "session_id": sm}).json()["asking_field"] == "date"
    assert client.post("/api/workflow/turn", json={"text": "2027-01-10", "session_id": sm}).json()["asking_field"] == "ticket_count"
    r_sum = client.post("/api/workflow/turn", json={"text": "2", "session_id": sm}).json()
    assert r_sum["stage"] == "AWAITING_CONFIRMATION"
    r_go = client.post("/api/workflow/turn", json={"text": "Yes", "session_id": sm}).json()
    assert r_go["execution_status"] == "OFFICIAL_HANDOFF"
    assert any("bookmyshow" in l["url"] for l in r_go["handoff_links"])

    sr = "univ-ride"
    r_ride = client.post(
        "/api/workflow/turn",
        json={"text": "Book a cab from Kakinada station to Apollo Hospital.", "session_id": sr},
    ).json()
    assert r_ride["workflow_type"] == "RIDE_BOOKING"
    assert r_ride["stage"] == "AWAITING_CONFIRMATION"
    r_ride_go = client.post("/api/workflow/turn", json={"text": "Yes", "session_id": sr}).json()
    assert r_ride_go["execution_status"] == "OFFICIAL_HANDOFF"
    assert any("google.com/maps/dir" in l["url"] for l in r_ride_go["handoff_links"])


def test_local_utilities_reminders_notes_timer_calendar_ics(client):
    # Reminder
    rem = client.post(
        "/api/workflow/turn",
        json={"text": "Remind me to pay electricity bill tomorrow at 10 AM.", "session_id": "u-rem"},
    ).json()
    assert rem["execution_status"] == "LOCAL_ACTION"
    assert rem["stage"] == "EXECUTED"
    rem_list = client.get("/api/utilities/reminders").json()["items"]
    assert len(rem_list) == 1
    assert client.delete(f"/api/utilities/reminders/{rem_list[0]['id']}").status_code == 200

    # Note
    nt = client.post(
        "/api/workflow/turn",
        json={"text": "Take a note: Buy milk and vegetables in evening.", "session_id": "u-note"},
    ).json()
    assert nt["execution_status"] == "LOCAL_ACTION"
    notes_list = client.get("/api/utilities/notes").json()["items"]
    assert len(notes_list) == 1
    assert client.delete(f"/api/utilities/notes/{notes_list[0]['id']}").status_code == 200

    # Timer
    tm = client.post("/api/workflow/turn", json={"text": "Set a timer for 2 minutes.", "session_id": "u-tm"}).json()
    assert tm["execution_status"] == "LOCAL_ACTION"
    assert tm["execution_result"]["duration_seconds"] == 120

    # Calendar .ics download
    cal = client.post(
        "/api/workflow/turn",
        json={"text": "Create calendar event Team Sync on 2027-01-12 at 11:00 AM", "session_id": "u-cal"},
    ).json()
    assert cal["execution_status"] == "LOCAL_ACTION"
    ics_url = cal["execution_result"]["ics_download_url"]
    ics_resp = client.get(ics_url)
    assert ics_resp.status_code == 200
    assert "BEGIN:VCALENDAR" in ics_resp.text
    assert "SUMMARY:Team Sync" in ics_resp.text


def test_web_search_open_site_and_message_drafts(client):
    ws = client.post("/api/workflow/turn", json={"text": "Search Google for Telugu movies 2026", "session_id": "u-ws"}).json()
    assert ws["execution_status"] == "OFFICIAL_HANDOFF"
    assert "google.com/search" in ws["handoff_links"][0]["url"]

    os_ok = client.post("/api/workflow/turn", json={"text": "Open YouTube", "session_id": "u-open"}).json()
    assert os_ok["execution_status"] == "OFFICIAL_HANDOFF"
    assert os_ok["handoff_links"][0]["url"] == "https://www.youtube.com/"

    wa = client.post("/api/workflow/turn", json={"text": "Send a whatsapp message to 9876543210", "session_id": "u-wa"}).json()
    assert wa["asking_field"] == "body"
    wa2 = client.post("/api/workflow/turn", json={"text": "Nenu 10 mins lo vastunna", "session_id": "u-wa"}).json()
    assert wa2["execution_status"] == "OFFICIAL_HANDOFF"
    assert wa2["handoff_links"][0]["url"].startswith("https://wa.me/919876543210")


def test_food_order_attaches_official_swiggy_zomato_handoffs_when_not_connected(client, monkeypatch):
    monkeypatch.delenv("EXTERNAL_FOOD_API_URL", raising=False)
    sid = "u-food-handoff"
    client.post("/api/workflow/turn", json={"text": "Naaku biryani order cheyyali.", "session_id": sid})
    r = client.post(
        "/api/workflow/turn",
        json={"text": "Chicken biryani", "session_id": sid, "location": {"address": "Kakinada"}},
    ).json()
    assert r["execution_status"] == "OFFICIAL_HANDOFF"
    assert {l["platform"] for l in r["handoff_links"]} == {"Swiggy", "Zomato"}


def test_voice_open_swiggy_and_tenglish_app_commands(client, monkeypatch):
    monkeypatch.delenv("EXTERNAL_FOOD_API_URL", raising=False)

    # Fresh direct commands in English, Tenglish, and Whisper phonetic alias
    for phrase, expected_url in [
        ("Open Swiggy app", "https://www.swiggy.com/"),
        ("Swiggy open chey", "https://www.swiggy.com/"),
        ("Open flip card", "https://www.flipkart.com/"),
        ("Zomato teeyu", "https://www.zomato.com/"),
    ]:
        r = client.post("/api/workflow/turn", json={"text": phrase, "session_id": f"u-app-{hash(phrase)}"}).json()
        assert r["workflow_type"] == "OPEN_SITE"
        assert r["execution_status"] == "OFFICIAL_HANDOFF"
        assert r["auto_open"] is True
        assert r["handoff_links"][0]["url"] == expected_url

    # Mid-food-order: saying "open swiggy app" or just "swiggy" preserves the dish in the pre-filled Swiggy URL!
    sid = "u-food-open-swiggy"
    client.post("/api/workflow/turn", json={"text": "Naaku chicken biryani order cheyyali.", "session_id": sid})
    r_sw = client.post("/api/workflow/turn", json={"text": "open swiggy app", "session_id": sid}).json()
    assert r_sw["workflow_type"] == "OPEN_SITE"
    assert r_sw["auto_open"] is True
    assert r_sw["handoff_links"][0]["url"].startswith("https://www.swiggy.com/search?query=")
    assert "biryani" in r_sw["handoff_links"][0]["url"].lower()

    sid2 = "u-food-bare-swiggy"
    client.post("/api/workflow/turn", json={"text": "I want to order chicken biryani", "session_id": sid2})
    r_bare = client.post("/api/workflow/turn", json={"text": "swiggy", "session_id": sid2}).json()
    assert r_bare["workflow_type"] == "OPEN_SITE"
    assert r_bare["auto_open"] is True
    assert "biryani" in r_bare["handoff_links"][0]["url"].lower()

    # Mid-food-order with dish mentioned in same turn as Swiggy preserves dish in Swiggy search URL
    sid3 = "u-food-dish-with-swiggy"
    client.post("/api/workflow/turn", json={"text": "I want to order food.", "session_id": sid3})
    r_dish_sw = client.post("/api/workflow/turn", json={"text": "Biryani, strong swiggy.", "session_id": sid3}).json()
    assert r_dish_sw["workflow_type"] == "OPEN_SITE"
    assert r_dish_sw["auto_open"] is True
    assert "query=biryani" in r_dish_sw["handoff_links"][0]["url"].lower()


def test_add_veg_biryani_draft_cart_and_honest_payment_handoff(client, monkeypatch):
    monkeypatch.delenv("EXTERNAL_FOOD_API_URL", raising=False)
    sid = "u-draft-cart-pay"

    # Supports Whisper typo "veb biriyani" and word quantity "one"
    r1 = client.post("/api/workflow/turn", json={"text": "add one item of veb biriyani", "session_id": sid}).json()
    assert r1["workflow_type"] == "FOOD_ORDER"
    assert r1["stage"] == "CART_ACTIVE"
    assert r1["execution_status"] == "LOCAL_ACTION"
    assert r1["cart_items"][0]["name"] == "Veg Biryani"
    assert r1["cart_items"][0]["quantity"] == 1
    assert "local draft cart" in r1["assistant_message"].lower()

    # Payment scanner command honestly refuses to fake payment/scanner inside Swiggy & shows draft cart
    r2 = client.post("/api/workflow/turn", json={"text": "make payment in swiggy open scanner", "session_id": sid}).json()
    assert r2["workflow_type"] == "PAYMENT_HANDOFF"
    assert r2["execution_status"] == "OFFICIAL_HANDOFF"
    assert r2["auto_open"] is False
    assert r2["execution_result"]["payment_executed"] is False
    assert "swiggy.com/checkout" in r2["handoff_links"][0]["url"]
    assert "veg biryani" in r2["assistant_message"].lower()
    assert "cannot open swiggy" in r2["assistant_message"].lower()
