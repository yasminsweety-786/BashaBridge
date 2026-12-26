"""End-to-end tests for Food Ordering, Grocery Ordering, and Online Shopping workflows.

Tests BOTH:
1. Unconnected providers honestly report `NOT_CONNECTED`, never ask for an existing Order ID,
   and never fabricate restaurants, products, prices, or `ORDER_PLACED`.
2. Connected external HTTP provider stubs verify real search, selection, cart editing,
   itemized quote (subtotal/delivery/taxes/total), explicit confirmation, and verified `ORDER_PLACED`.
"""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer


def _start_commerce_stub():
    calls = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format, *args):
            return

        def do_POST(self):
            length = int(self.headers.get("Content-Length", "0"))
            payload = json.loads(self.rfile.read(length).decode("utf-8") or "{}")
            calls.append((self.path, payload))

            if self.path == "/food/search":
                body = {
                    "results": [
                        {
                            "id": "rest-1",
                            "restaurant_name": "Paradise Biryani (Stub API)",
                            "distance_km": 2.4,
                            "price": 280,
                            "rating": 4.5,
                            "eta_minutes": 32,
                            "variants": ["Single", "Full", "Family Pack"],
                        },
                        {
                            "id": "rest-2",
                            "restaurant_name": "Bawarchi Kitchen (Stub API)",
                            "distance_km": 3.1,
                            "price": 260,
                            "rating": 4.3,
                            "eta_minutes": 38,
                            "variants": ["Single", "Full"],
                        },
                    ],
                }
            elif self.path == "/food/quote":
                body = {"subtotal": 560.0, "delivery_fee": 35.0, "taxes": 29.75, "total_amount": 624.75, "currency": "INR"}
            elif self.path == "/food/orders":
                body = {"success": True, "order_id": "FOOD-778899", "confirmation_id": "FOOD-778899", "message": "Preparing your Chicken Biryani."}
            elif self.path == "/grocery/search":
                body = {
                    "results": [
                        {"id": "g-1", "name": "Sona Masoori Rice 5kg", "brand": "India Gate", "price": 320, "availability": "In Stock"},
                        {"id": "g-2", "name": "Toned Milk 1L", "brand": "Amul", "price": 62, "availability": "In Stock"},
                    ]
                }
            elif self.path == "/grocery/quote":
                body = {"subtotal": 640.0, "delivery_fee": 20.0, "taxes": 12.0, "total_amount": 672.0, "currency": "INR"}
            elif self.path == "/grocery/orders":
                body = {"success": True, "confirmation_id": "GROC-445566", "message": "Grocery delivery scheduled."}
            elif self.path == "/shopping/search":
                body = {
                    "results": [
                        {"id": "p-1", "name": "Galaxy A55 5G 128GB", "brand": "Samsung", "merchant": "StubMall", "price": 36999, "availability": "In Stock", "image_url": "https://example.com/a55.jpg"},
                        {"id": "p-2", "name": "Galaxy M35 5G 128GB", "brand": "Samsung", "merchant": "StubElectro", "price": 19999, "availability": "In Stock", "image_url": "https://example.com/m35.jpg"},
                    ]
                }
            elif self.path == "/shopping/quote":
                body = {"subtotal": 19999.0, "delivery_fee": 0.0, "taxes": 0.0, "total_amount": 19999.0, "currency": "INR"}
            elif self.path == "/shopping/orders":
                body = {"success": True, "confirmation_id": "SHOP-112233", "message": "Phone purchase confirmed."}
            else:
                self.send_response(404)
                self.end_headers()
                return

            raw = json.dumps(body).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

    server = HTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, server.server_address[1], calls


def test_new_orders_never_ask_for_existing_order_id_in_process_text(client):
    for txt in [
        "Naaku biryani order cheyyali.",
        "I want to order groceries.",
        "Naaku oka mobile konali.",
    ]:
        r = client.post("/api/requests/process-text", json={"text": txt, "session_id": f"check-{hash(txt)}"})
        assert r.status_code == 200
        req = r.json()["requests"][0]
        assert req["intent"] != "CHECK_ORDER_STATUS", f"Wrongly routed '{txt}' to CHECK_ORDER_STATUS!"
        assert "order_id" not in req["missing_entities"]


def test_unconnected_food_grocery_shopping_report_not_connected(client, monkeypatch):
    for env in ("EXTERNAL_FOOD_API_URL", "EXTERNAL_GROCERY_API_URL", "EXTERNAL_SHOPPING_API_URL"):
        monkeypatch.delenv(env, raising=False)

    # Food
    f1 = client.post("/api/workflow/turn", json={"text": "Naaku biryani order cheyyali.", "session_id": "nc-food"}).json()
    assert f1["workflow_type"] == "FOOD_ORDER"
    assert f1["asking_field"] == "dish"
    f2 = client.post("/api/workflow/turn", json={"text": "Chicken biryani.", "session_id": "nc-food", "location": {"address": "Kakinada"}}).json()
    assert f2["stage"] == "NOT_CONNECTED"
    assert f2["search_results"] == []

    # Grocery
    g1 = client.post("/api/workflow/turn", json={"text": "I want to order groceries.", "session_id": "nc-groc"}).json()
    assert g1["workflow_type"] == "GROCERY_ORDER"
    assert g1["asking_field"] == "items"
    g2 = client.post("/api/workflow/turn", json={"text": "2 kg rice and 1 litre milk", "session_id": "nc-groc", "location": {"address": "Hyderabad"}}).json()
    assert g2["stage"] == "NOT_CONNECTED"
    assert g2["search_results"] == []

    # Shopping
    s1 = client.post("/api/workflow/turn", json={"text": "Naaku oka mobile konali.", "session_id": "nc-shop"}).json()
    assert s1["workflow_type"] == "SHOPPING_ORDER"
    assert s1["asking_field"] == "specs"
    s2 = client.post("/api/workflow/turn", json={"text": "Samsung 128GB under 20000", "session_id": "nc-shop"}).json()
    assert s2["stage"] == "NOT_CONNECTED"
    assert s2["search_results"] == []


def test_connected_food_grocery_and_shopping_full_end_to_end(client, monkeypatch):
    server, port, calls = _start_commerce_stub()
    try:
        base = f"http://127.0.0.1:{port}"
        monkeypatch.setenv("EXTERNAL_FOOD_API_URL", base)
        monkeypatch.setenv("EXTERNAL_GROCERY_API_URL", base)
        monkeypatch.setenv("EXTERNAL_SHOPPING_API_URL", base)

        # 1. FOOD ORDER
        sf = "live-food"
        r = client.post("/api/workflow/turn", json={"text": "Naaku biryani order cheyyali.", "session_id": sf}).json()
        assert r["asking_field"] == "dish"
        r = client.post("/api/workflow/turn", json={"text": "Chicken biryani", "session_id": sf, "location": {"address": "Kakinada Main Rd"}}).json()
        assert r["stage"] == "SELECTING_OPTION" and len(r["search_results"]) == 2
        r = client.post("/api/workflow/turn", json={"text": "1", "session_id": sf}).json()
        assert r["asking_field"] == "portion"
        r = client.post("/api/workflow/turn", json={"text": "Full", "session_id": sf}).json()
        assert r["asking_field"] == "quantity"
        r = client.post("/api/workflow/turn", json={"text": "2", "session_id": sf}).json()
        assert r["asking_field"] == "addons"
        r = client.post("/api/workflow/turn", json={"text": "Extra raita", "session_id": sf}).json()
        assert r["asking_field"] == "contact_phone"
        r = client.post("/api/workflow/turn", json={"text": "9876543210", "session_id": sf}).json()
        assert r["asking_field"] == "payment_method"
        r = client.post("/api/workflow/turn", json={"text": "UPI", "session_id": sf}).json()
        assert r["stage"] == "AWAITING_CONFIRMATION"
        assert r["quote"]["total_amount"] == 624.75
        r = client.post("/api/workflow/turn", json={"text": "Yes", "session_id": sf}).json()
        assert r["stage"] == "ORDER_PLACED"
        assert r["execution_result"]["external_reference_id"] == "FOOD-778899"

        # 2. GROCERY ORDER + CART MUTATION
        sg = "live-groc"
        r = client.post("/api/workflow/turn", json={"text": "I want to order groceries.", "session_id": sg}).json()
        assert r["asking_field"] == "items"
        r = client.post("/api/workflow/turn", json={"text": "rice and milk", "session_id": sg, "location": {"latitude": 16.9891, "longitude": 82.2475}}).json()
        assert r["stage"] == "SELECTING_OPTION" and len(r["search_results"]) == 2
        r = client.post("/api/workflow/turn", json={"text": "1", "session_id": sg}).json()
        assert len(r["cart_items"]) == 1
        # Update cart quantity via API
        cu = client.post("/api/workflow/cart", json={"session_id": sg, "action": "update_qty", "item_index": 0, "quantity": 2}).json()
        assert cu["cart_items"][0]["quantity"] == 2
        r = client.post("/api/workflow/turn", json={"text": "Flat 202, Kakinada", "session_id": sg}).json()
        r = client.post("/api/workflow/turn", json={"text": "Cash on Delivery", "session_id": sg}).json()
        assert r["stage"] == "AWAITING_CONFIRMATION" and r["quote"]["total_amount"] == 672.0
        r = client.post("/api/workflow/turn", json={"text": "Yes", "session_id": sg}).json()
        assert r["stage"] == "ORDER_PLACED"
        assert r["execution_result"]["external_reference_id"] == "GROC-445566"

        # 3. ONLINE SHOPPING
        ss = "live-shop"
        r = client.post("/api/workflow/turn", json={"text": "Naaku oka mobile konali.", "session_id": ss}).json()
        assert r["asking_field"] == "specs"
        r = client.post("/api/workflow/turn", json={"text": "Samsung 128GB under 20000", "session_id": ss}).json()
        assert r["stage"] == "SELECTING_OPTION" and len(r["search_results"]) == 2
        r = client.post("/api/workflow/turn", json={"text": "2", "session_id": ss}).json()
        assert r["asking_field"] == "delivery_address"
        r = client.post("/api/workflow/turn", json={"text": "Door 12, Vizag", "session_id": ss}).json()
        r = client.post("/api/workflow/turn", json={"text": "Card", "session_id": ss}).json()
        assert r["stage"] == "AWAITING_CONFIRMATION" and r["quote"]["total_amount"] == 19999.0
        r = client.post("/api/workflow/turn", json={"text": "Yes", "session_id": ss}).json()
        assert r["stage"] == "ORDER_PLACED"
        assert r["execution_result"]["external_reference_id"] == "SHOP-112233"

        paths = {c[0] for c in calls}
        assert {"/food/search", "/food/quote", "/food/orders", "/grocery/search", "/grocery/quote", "/grocery/orders", "/shopping/search", "/shopping/quote", "/shopping/orders"}.issubset(paths)
    finally:
        server.shutdown()
        server.server_close()
