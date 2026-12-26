"""Tests for dynamic multi-turn task workflows and REAL external HTTP integration adapters."""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

from app.services.integrations.registry import get_integration_status_report


def test_integrations_honestly_report_not_connected_by_default(client, monkeypatch):
    for var in (
        "EXTERNAL_APPOINTMENT_API_URL",
        "EXTERNAL_TRAVEL_API_URL",
        "EXTERNAL_ORDER_API_URL",
        "EXTERNAL_COMPLAINT_API_URL",
        "EXTERNAL_FOOD_API_URL",
        "EXTERNAL_GROCERY_API_URL",
        "EXTERNAL_SHOPPING_API_URL",
        "EXTERNAL_FASHION_API_URL",
        "EXTERNAL_RIDE_API_URL",
        "EXTERNAL_MOVIE_API_URL",
    ):
        monkeypatch.delenv(var, raising=False)

    r = client.get("/api/integrations/status")
    assert r.status_code == 200
    items = r.json()["integrations"]
    assert len(items) == 10
    assert all(item["status"] == "NOT_CONNECTED" for item in items)

    avail = client.post("/api/integrations/travel/availability", json={"source": "Kakinada", "destination": "Vizag"})
    assert avail.status_code == 200
    assert avail.json()["status"] == "NOT_CONNECTED"
    assert avail.json()["available"] is False
    assert avail.json()["options"] == []


def test_hospital_appointment_workflow_collects_all_slots_honestly(client, monkeypatch):
    monkeypatch.delenv("EXTERNAL_APPOINTMENT_API_URL", raising=False)
    sid = "wf-hosp-1"

    turns = [
        ("Naaku appointment book cheyyali.", "appointment_type"),
        ("Hospital appointment.", "location"),
        ("Kakinada lo.", "provider_or_clinic"),
        ("Apollo Hospital", "doctor_or_department"),
        ("Cardiology", "date"),
        ("2027-01-12", "time"),
        ("10:30 AM", "contact_info"),
    ]
    for user_text, expected_missing_field in turns:
        resp = client.post("/api/workflow/turn", json={"text": user_text, "session_id": sid})
        assert resp.status_code == 200
        body = resp.json()
        assert body["workflow_type"] == "BOOK_APPOINTMENT"
        assert body["stage"] == "COLLECTING_DETAILS"
        assert body["asking_field"] == expected_missing_field

    # Final required slot triggers summary + NOT_CONNECTED notice (never fakes real availability!)
    r_last = client.post("/api/workflow/turn", json={"text": "9876543210", "session_id": sid})
    assert r_last.status_code == 200
    b_last = r_last.json()
    assert b_last["stage"] == "AWAITING_CONFIRMATION"
    assert b_last["integration_status"] == "NOT_CONNECTED"
    assert "not connected" in b_last["assistant_message"].lower()
    assert "apollo hospital" in b_last["assistant_message"].lower()
    assert "kakinada" in b_last["assistant_message"].lower()
    assert "cardiology" in b_last["assistant_message"].lower()

    # Confirming when provider is NOT_CONNECTED must NOT return fake booking confirmation ID!
    r_conf = client.post("/api/workflow/turn", json={"text": "Yes", "session_id": sid})
    assert r_conf.status_code == 200
    bc = r_conf.json()
    assert bc["integration_status"] == "NOT_CONNECTED"
    assert bc["execution_result"]["verified"] is False
    assert bc["execution_result"]["external_reference_id"] is None
    assert bc["execution_result"]["is_external_action"] is False


def test_travel_workflow_separate_from_appointments_and_extracts_tenglish_route(client, monkeypatch):
    monkeypatch.delenv("EXTERNAL_TRAVEL_API_URL", raising=False)
    sid = "wf-travel-1"

    r1 = client.post(
        "/api/workflow/turn",
        json={"text": "Samalakota nunchi vizag ki train ticket kavali", "session_id": sid},
    )
    assert r1.status_code == 200
    b1 = r1.json()
    assert b1["workflow_type"] == "TRAVEL_BOOKING"
    assert b1["collected_details"]["travel_mode"] == "train"
    assert b1["collected_details"]["source"] == "Samalakota"
    assert b1["collected_details"]["destination"] == "Visakhapatnam"
    assert b1["asking_field"] == "travel_date"

    r2 = client.post("/api/workflow/turn", json={"text": "2027-01-15", "session_id": sid})
    assert r2.json()["asking_field"] == "passenger_name"

    r3 = client.post("/api/workflow/turn", json={"text": "Ravi Kumar", "session_id": sid})
    assert r3.json()["asking_field"] == "passenger_count"

    r4 = client.post("/api/workflow/turn", json={"text": "2 passengers", "session_id": sid})
    b4 = r4.json()
    assert b4["stage"] == "AWAITING_CONFIRMATION"
    assert b4["integration_status"] == "NOT_CONNECTED"

    # Never saved to appointments table!
    assert client.get("/api/records/appointments").json()["items"] == []


def test_real_connected_external_http_provider_executes_and_verifies(client, monkeypatch):
    """Spins up a real local HTTP provider stub to verify actual HTTP integration, availability, and reference ID."""
    received_calls = []

    class StubProviderHandler(BaseHTTPRequestHandler):
        def log_message(self, format, *args):
            return

        def do_POST(self):
            length = int(self.headers.get("Content-Length", "0"))
            raw = self.rfile.read(length).decode("utf-8")
            payload = json.loads(raw) if raw else {}
            received_calls.append((self.path, self.headers.get("Authorization"), payload))

            if self.path == "/appointments/availability":
                body = {
                    "available": True,
                    "options": [{"slot": "10:30 AM", "doctor": "Dr. Rao"}],
                    "message": "1 slot available from StubClinic API.",
                }
            elif self.path == "/appointments/book":
                body = {
                    "success": True,
                    "confirmation_id": "EXT-CONF-998877",
                    "message": "External booking confirmed by StubClinic API (Ref: EXT-CONF-998877).",
                }
            else:
                self.send_response(404)
                self.end_headers()
                return

            encoded = json.dumps(body).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(encoded)))
            self.end_headers()
            self.wfile.write(encoded)

    server = HTTPServer(("127.0.0.1", 0), StubProviderHandler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    try:
        monkeypatch.setenv("EXTERNAL_APPOINTMENT_API_URL", f"http://127.0.0.1:{port}")
        monkeypatch.setenv("EXTERNAL_APPOINTMENT_API_KEY", "test-token-123")
        monkeypatch.setenv("EXTERNAL_APPOINTMENT_PROVIDER_NAME", "StubClinic API")

        # Status report immediately flips to CONNECTED
        statuses = {i["service_key"]: i["status"] for i in get_integration_status_report()}
        assert statuses["appointment"] == "CONNECTED"
        assert statuses["travel"] == "NOT_CONNECTED"

        # Full workflow hits /appointments/availability AND /appointments/book
        sid = "wf-ext-live"
        for msg in [
            "Naaku hospital appointment book cheyyali",
            "Kakinada lo",
            "Apollo Hospital",
            "Dr. Rao",
            "2027-01-12",
            "10:30 AM",
            "ravi@example.com",
        ]:
            r = client.post("/api/workflow/turn", json={"text": msg, "session_id": sid})
            assert r.status_code == 200

        conf = client.post("/api/workflow/turn", json={"text": "Yes", "session_id": sid})
        assert conf.status_code == 200
        bc = conf.json()
        assert bc["stage"] == "EXECUTED"
        assert bc["integration_status"] == "CONNECTED"
        assert bc["execution_result"]["verified"] is True
        assert bc["execution_result"]["is_external_action"] is True
        assert bc["execution_result"]["external_reference_id"] == "EXT-CONF-998877"

        # Verify actual Authorization Bearer header and both endpoints were called
        paths = [c[0] for c in received_calls]
        assert "/appointments/availability" in paths
        assert "/appointments/book" in paths
        assert all(c[1] == "Bearer test-token-123" for c in received_calls)
    finally:
        server.shutdown()
        server.server_close()
