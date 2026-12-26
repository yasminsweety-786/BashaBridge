"""Action execution with REAL external integration adapters + honest fallback reporting.

CRITICAL HONESTY RULE:
SQLite persistence is ONLY for local conversation history, drafts, and audit logs.
It must NEVER be presented as a completed real-world booking, reservation, or
external ticket unless an authorized external provider API actually confirmed it.
"""

from __future__ import annotations

import sqlite3
import uuid
from datetime import datetime, timezone
from typing import Any, Dict

from app.database import utc_now_iso
from app.schemas import IntentType
from app.services.integrations.base import IntegrationConnectionStatus
from app.services.integrations.registry import get_integration_adapter
from app.services.nlp.intent_detector import detect_unsupported_category
from app.services.nlp.normalizer import normalize_text


class ActionExecutionError(Exception):
    def __init__(self, error_code: str, message: str):
        super().__init__(message)
        self.error_code = error_code
        self.message = message


def execute_intent_action(
    conn: sqlite3.Connection,
    request_id: str,
    intent: IntentType,
    entities: Dict[str, Any],
) -> Dict[str, Any]:
    """Execute the validated action via the connected external adapter when available.

    When no external API is configured, records local state honestly as
    `NOT_CONNECTED` and NEVER fabricates real-world confirmation IDs.
    """
    now = utc_now_iso()

    if intent == IntentType.BOOK_APPOINTMENT:
        date_val = str(entities.get("date", "")).strip()
        time_val = str(entities.get("time", "")).strip()
        service = entities.get("service_or_person") or entities.get("doctor_or_department")
        if not date_val or not time_val:
            raise ActionExecutionError("MISSING_ENTITIES", "Date and time are required for an appointment request.")

        # Defense-in-depth: never save unsupported travel/hotel/movie/ride requests in `appointments`!
        req_row = conn.execute(
            "SELECT original_input, normalized_text FROM requests WHERE id = ?",
            (request_id,),
        ).fetchone()
        if req_row:
            orig_norm = req_row["normalized_text"] or normalize_text(req_row["original_input"]).normalized_text
            unsup_cat, unsup_msg = detect_unsupported_category(orig_norm)
            if unsup_cat in {
                "train_ticket", "bus_ticket", "flight_ticket", "movie_event_ticket",
                "hotel_booking", "ride_booking", "food_table_booking", "generic_ticket",
            }:
                raise ActionExecutionError(
                    "UNSUPPORTED_BOOKING_TYPE",
                    unsup_msg or "This booking type is not supported and cannot be saved as an appointment.",
                )

        # Idempotency guard via request_id uniqueness
        existing = conn.execute(
            "SELECT * FROM appointments WHERE request_id = ?",
            (request_id,),
        ).fetchone()
        if existing:
            return {
                "action": "BOOK_APPOINTMENT",
                "appointment_id": existing["id"],
                "date": existing["appointment_date"],
                "time": existing["appointment_time"],
                "service_or_person": existing["service_or_person"],
                "status": existing["status"],
                "duplicate_prevented": True,
                "is_simulated": True,
                "is_external_action": False,
                "message": "Record already saved locally for this request (duplicate prevented).",
                "storage": "local_sqlite",
            }

        # Check REAL external appointment provider adapter first!
        adapter = get_integration_adapter("appointment")
        ext_res = adapter.execute(
            request_id,
            {
                "appointment_type": entities.get("appointment_type"),
                "provider_or_clinic": entities.get("provider_or_clinic"),
                "location": entities.get("location"),
                "doctor_or_department": service,
                "date": date_val,
                "time": time_val,
                "contact_info": entities.get("contact_info"),
            },
        )

        if ext_res.integration_status == IntegrationConnectionStatus.CONNECTED:
            if not ext_res.success:
                raise ActionExecutionError(
                    "EXTERNAL_PROVIDER_ERROR",
                    ext_res.message + (f" ({ext_res.raw_error})" if ext_res.raw_error else ""),
                )
            appointment_id = ext_res.external_reference_id or f"APT-{uuid.uuid4().hex[:8].upper()}"
            conn.execute(
                """
                INSERT INTO appointments (
                    id, request_id, appointment_date, appointment_time,
                    service_or_person, notes, status, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, 'BOOKED', ?)
                """,
                (
                    f"LOCAL-{uuid.uuid4().hex[:8].upper()}",
                    request_id,
                    date_val,
                    time_val,
                    service,
                    f"Verified external booking via {ext_res.provider_name} (Ref: {appointment_id})",
                    now,
                ),
            )
            return {
                "action": "BOOK_APPOINTMENT",
                "appointment_id": appointment_id,
                "external_reference_id": ext_res.external_reference_id,
                "provider_name": ext_res.provider_name,
                "integration_status": "CONNECTED",
                "verified": ext_res.verified,
                "is_external_action": True,
                "is_simulated": False,
                "date": date_val,
                "time": time_val,
                "service_or_person": service,
                "status": "BOOKED",
                "duplicate_prevented": False,
                "message": ext_res.message,
                "storage": "external_and_local_audit",
            }

        # Provider NOT CONNECTED -> save HONEST local draft record ONLY; never claim a real external booking!
        draft_id = f"APT-{uuid.uuid4().hex[:8].upper()}"
        conn.execute(
            """
            INSERT INTO appointments (
                id, request_id, appointment_date, appointment_time,
                service_or_person, notes, status, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, 'BOOKED', ?)
            """,
            (
                draft_id,
                request_id,
                date_val,
                time_val,
                service,
                "LOCAL DRAFT ONLY — external appointment provider NOT CONNECTED",
                now,
            ),
        )
        return {
            "action": "BOOK_APPOINTMENT",
            "appointment_id": draft_id,
            "external_reference_id": None,
            "integration_status": "NOT_CONNECTED",
            "verified": False,
            "is_external_action": False,
            "is_simulated": True,
            "date": date_val,
            "time": time_val,
            "service_or_person": service,
            "status": "DRAFT_NOT_CONNECTED",
            "duplicate_prevented": False,
            "disclaimer": (
                "External appointment provider is NOT CONNECTED. This record is saved locally in "
                "SQLite as a draft only — NO real hospital/clinic booking or external confirmation ID was created."
            ),
            "message": (
                f"Local draft saved ({draft_id}) for {date_val} at {time_val}. "
                "External appointment provider is NOT CONNECTED — no real-world booking was made."
            ),
            "storage": "local_sqlite",
        }

    if intent == IntentType.CHECK_ORDER_STATUS:
        order_id = str(entities.get("order_id", "")).strip().upper()
        if not order_id:
            raise ActionExecutionError("MISSING_ENTITIES", "Order ID is required to check order status.")

        adapter = get_integration_adapter("order_status")
        if adapter.get_descriptor().status == IntegrationConnectionStatus.CONNECTED:
            ext_res = adapter.execute(request_id, {"order_id": order_id})
            if not ext_res.success:
                return {
                    "action": "CHECK_ORDER_STATUS",
                    "order_id": order_id,
                    "order_found": False,
                    "integration_status": ext_res.integration_status.value,
                    "verified": False,
                    "is_external_action": True,
                    "is_demo_data": False,
                    "message": ext_res.message,
                    "storage": "external",
                }
            return {
                "action": "CHECK_ORDER_STATUS",
                "order_id": order_id,
                "order_found": True,
                "integration_status": "CONNECTED",
                "verified": ext_res.verified,
                "is_external_action": True,
                "is_demo_data": False,
                "external_reference_id": ext_res.external_reference_id,
                "provider_name": ext_res.provider_name,
                **ext_res.details,
                "message": ext_res.message,
                "storage": "external",
            }

        # Fallback: clearly labeled local demonstration records
        row = conn.execute(
            "SELECT * FROM sample_orders WHERE UPPER(order_id) = ?",
            (order_id,),
        ).fetchone()
        if not row and order_id.startswith("ORD-"):
            row = conn.execute(
                "SELECT * FROM sample_orders WHERE UPPER(order_id) = ?",
                (order_id.replace("ORD-", ""),),
            ).fetchone()
        elif not row and order_id.isdigit():
            row = conn.execute(
                "SELECT * FROM sample_orders WHERE UPPER(order_id) = ?",
                (f"ORD-{order_id}",),
            ).fetchone()

        if not row:
            sample_ids = [
                r["order_id"]
                for r in conn.execute("SELECT order_id FROM sample_orders ORDER BY order_id LIMIT 10").fetchall()
            ]
            return {
                "action": "CHECK_ORDER_STATUS",
                "order_id": order_id,
                "order_found": False,
                "integration_status": "NOT_CONNECTED",
                "is_external_action": False,
                "is_demo_data": True,
                "available_demo_order_ids": sample_ids,
                "message": (
                    f"Order '{order_id}' was not found in the local demonstration records. "
                    f"Try one of the demo order IDs: {', '.join(sample_ids)}."
                ),
                "disclaimer": (
                    "External order API is NOT CONNECTED. Searching local SQLite demonstration records only."
                ),
                "storage": "local_sqlite",
            }

        return {
            "action": "CHECK_ORDER_STATUS",
            "order_id": row["order_id"],
            "order_found": True,
            "integration_status": "NOT_CONNECTED",
            "is_external_action": False,
            "is_demo_data": True,
            "item_name": row["item_name"],
            "customer_label": row["customer_label"],
            "order_status": row["status"],
            "estimated_delivery": row["estimated_delivery"],
            "last_update": row["last_update"],
            "location": row["location"],
            "message": f"[DEMO DATA] Order {row['order_id']} ({row['item_name']}) is currently {row['status']}.",
            "disclaimer": (
                "External order API is NOT CONNECTED. This status comes from local SQLite demonstration records only."
            ),
            "storage": "local_sqlite",
        }

    if intent == IntentType.REGISTER_COMPLAINT:
        description = str(entities.get("complaint_description", "")).strip()
        if not description:
            raise ActionExecutionError(
                "MISSING_ENTITIES",
                "Complaint description is required to register a complaint.",
            )
        order_id = str(entities.get("order_id", "")).strip().upper() or None
        category = str(entities.get("category", "general")).strip() or "general"

        existing = conn.execute(
            "SELECT * FROM complaints WHERE request_id = ?",
            (request_id,),
        ).fetchone()
        if existing:
            return {
                "action": "REGISTER_COMPLAINT",
                "complaint_id": existing["id"],
                "ticket_number": existing["ticket_number"],
                "order_id": existing["order_id"],
                "complaint_description": existing["complaint_description"],
                "category": existing["category"],
                "status": existing["status"],
                "duplicate_prevented": True,
                "message": f"Complaint {existing['ticket_number']} was already recorded (duplicate prevented).",
                "storage": "local_sqlite",
            }

        adapter = get_integration_adapter("complaint")
        ext_res = adapter.execute(
            request_id,
            {
                "category": category,
                "description": description,
                "order_id": order_id,
            },
        )

        fk_order_id = None
        if order_id:
            found = conn.execute(
                "SELECT order_id FROM sample_orders WHERE UPPER(order_id) = ?",
                (order_id,),
            ).fetchone()
            fk_order_id = found["order_id"] if found else None

        complaint_id = f"CLM-{uuid.uuid4().hex[:8].upper()}"
        date_stamp = datetime.now(timezone.utc).strftime("%Y%m%d")
        local_ticket = f"CMP-{date_stamp}-{uuid.uuid4().hex[:6].upper()}"

        if ext_res.integration_status == IntegrationConnectionStatus.CONNECTED and ext_res.success:
            ticket_num = ext_res.external_reference_id or local_ticket
            conn.execute(
                """
                INSERT INTO complaints (
                    id, request_id, ticket_number, complaint_description,
                    order_id, category, status, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, 'OPEN', ?)
                """,
                (complaint_id, request_id, ticket_num, description, fk_order_id, category, now),
            )
            return {
                "action": "REGISTER_COMPLAINT",
                "complaint_id": complaint_id,
                "ticket_number": ticket_num,
                "external_reference_id": ext_res.external_reference_id,
                "provider_name": ext_res.provider_name,
                "integration_status": "CONNECTED",
                "verified": ext_res.verified,
                "is_external_action": True,
                "is_simulated": False,
                "order_id": fk_order_id,
                "complaint_description": description,
                "category": category,
                "status": "OPEN",
                "duplicate_prevented": False,
                "message": ext_res.message,
                "storage": "external_and_local_audit",
            }

        conn.execute(
            """
            INSERT INTO complaints (
                id, request_id, ticket_number, complaint_description,
                order_id, category, status, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, 'OPEN', ?)
            """,
            (complaint_id, request_id, local_ticket, description, fk_order_id, category, now),
        )
        return {
            "action": "REGISTER_COMPLAINT",
            "complaint_id": complaint_id,
            "ticket_number": local_ticket,
            "external_reference_id": None,
            "integration_status": ext_res.integration_status.value,
            "verified": False,
            "is_external_action": False,
            "is_simulated": True,
            "order_id": fk_order_id,
            "referenced_order_id": order_id,
            "order_matched_demo_record": bool(fk_order_id) if order_id else None,
            "complaint_description": description,
            "category": category,
            "status": "SAVED_LOCALLY_ONLY",
            "duplicate_prevented": False,
            "disclaimer": (
                "External complaint/ticketing API is NOT CONNECTED. Stored locally in SQLite only — "
                "no external support ticket was opened."
            ),
            "message": (
                f"Complaint saved locally in SQLite ({local_ticket}). "
                "External complaint API is NOT CONNECTED — no external ticket was submitted."
            ),
            "storage": "local_sqlite",
        }

    raise ActionExecutionError(
        "UNSUPPORTED_INTENT",
        f"Intent '{intent.value}' cannot be executed.",
    )
