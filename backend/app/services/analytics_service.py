"""Real SQLite-derived dashboard and analytics calculations.

All statistics are calculated directly from stored database records —
no fabricated accuracy percentages or placeholder numbers.
"""

from __future__ import annotations

from typing import Dict, List, Optional

from app.config import Settings, get_settings
from app.database import get_db
from app.schemas import (
    AnalyticsResponse,
    DashboardStatsResponse,
    IntentType,
    SampleOrderRecord,
)
from app.services.request_service import _row_to_response


def get_dashboard_stats(settings: Optional[Settings] = None) -> DashboardStatsResponse:
    cfg = settings or get_settings()
    with get_db(cfg.database_path) as conn:
        total = int(conn.execute("SELECT COUNT(*) FROM requests").fetchone()[0])

        status_rows = conn.execute(
            "SELECT status, COUNT(*) AS cnt FROM requests GROUP BY status"
        ).fetchall()
        status_dist: Dict[str, int] = {r["status"]: int(r["cnt"]) for r in status_rows}

        intent_rows = conn.execute(
            "SELECT detected_intent, COUNT(*) AS cnt FROM requests GROUP BY detected_intent"
        ).fetchall()
        intent_dist: Dict[str, int] = {intent.value: 0 for intent in IntentType}
        for r in intent_rows:
            intent_dist[r["detected_intent"]] = int(r["cnt"])

        recent_rows = conn.execute(
            "SELECT * FROM requests ORDER BY created_at DESC, segment_index ASC LIMIT 8"
        ).fetchall()
        recent = [_row_to_response(conn, r) for r in recent_rows]

    return DashboardStatsResponse(
        total_requests=total,
        executed_requests=status_dist.get("EXECUTED", 0),
        needs_clarification=status_dist.get("NEEDS_CLARIFICATION", 0),
        awaiting_confirmation=status_dist.get("AWAITING_CONFIRMATION", 0),
        failed_requests=status_dist.get("FAILED", 0),
        unknown_requests=status_dist.get("UNKNOWN", 0),
        cancelled_requests=status_dist.get("CANCELLED", 0),
        intent_distribution=intent_dist,
        status_distribution=status_dist,
        recent_activity=recent,
    )


def get_analytics(settings: Optional[Settings] = None) -> AnalyticsResponse:
    cfg = settings or get_settings()
    with get_db(cfg.database_path) as conn:
        total = int(conn.execute("SELECT COUNT(*) FROM requests").fetchone()[0])

        by_intent: Dict[str, int] = {i.value: 0 for i in IntentType}
        for r in conn.execute(
            "SELECT detected_intent, COUNT(*) AS cnt FROM requests GROUP BY detected_intent"
        ).fetchall():
            by_intent[r["detected_intent"]] = int(r["cnt"])

        by_status: Dict[str, int] = {}
        for r in conn.execute(
            "SELECT status, COUNT(*) AS cnt FROM requests GROUP BY status"
        ).fetchall():
            by_status[r["status"]] = int(r["cnt"])

        by_input_type: Dict[str, int] = {"text": 0, "audio": 0}
        for r in conn.execute(
            "SELECT input_type, COUNT(*) AS cnt FROM requests GROUP BY input_type"
        ).fetchall():
            by_input_type[r["input_type"]] = int(r["cnt"])

        clarification_count = int(
            conn.execute("SELECT COUNT(*) FROM requests WHERE requires_clarification = 1").fetchone()[0]
        )
        clarification_rate = round(clarification_count / total, 4) if total > 0 else None

        timing_row = conn.execute(
            """
            SELECT AVG(processing_time_ms) AS avg_ms,
                   MIN(processing_time_ms) AS min_ms,
                   MAX(processing_time_ms) AS max_ms
            FROM requests
            WHERE processing_time_ms IS NOT NULL
            """
        ).fetchone()

        avg_conf_by_intent: Dict[str, float] = {}
        for r in conn.execute(
            "SELECT detected_intent, AVG(confidence) AS avg_c FROM requests GROUP BY detected_intent"
        ).fetchall():
            avg_conf_by_intent[r["detected_intent"]] = round(float(r["avg_c"]), 4)

        appointments_count = int(conn.execute("SELECT COUNT(*) FROM appointments").fetchone()[0])
        complaints_count = int(conn.execute("SELECT COUNT(*) FROM complaints").fetchone()[0])
        demo_orders_count = int(conn.execute("SELECT COUNT(*) FROM sample_orders").fetchone()[0])

    outcomes = {
        "executed": by_status.get("EXECUTED", 0),
        "failed": by_status.get("FAILED", 0),
        "cancelled": by_status.get("CANCELLED", 0),
        "pending_action": (
            by_status.get("AWAITING_CONFIRMATION", 0)
            + by_status.get("NEEDS_CLARIFICATION", 0)
            + by_status.get("UNKNOWN", 0)
        ),
    }

    return AnalyticsResponse(
        total_requests=total,
        by_intent=by_intent,
        by_status=by_status,
        by_input_type=by_input_type,
        action_outcomes=outcomes,
        clarification_count=clarification_count,
        clarification_rate=clarification_rate,
        avg_processing_time_ms=round(float(timing_row["avg_ms"]), 2) if timing_row and timing_row["avg_ms"] is not None else None,
        min_processing_time_ms=round(float(timing_row["min_ms"]), 2) if timing_row and timing_row["min_ms"] is not None else None,
        max_processing_time_ms=round(float(timing_row["max_ms"]), 2) if timing_row and timing_row["max_ms"] is not None else None,
        avg_confidence_by_intent=avg_conf_by_intent,
        confidence_disclaimer=(
            "Average confidence values reflect uncalibrated heuristic scores from the "
            "rule-based baseline and speech signals — not evaluated model accuracy."
        ),
        appointments_count=appointments_count,
        complaints_count=complaints_count,
        demo_orders_count=demo_orders_count,
    )


def list_demo_orders(settings: Optional[Settings] = None) -> List[SampleOrderRecord]:
    cfg = settings or get_settings()
    with get_db(cfg.database_path) as conn:
        rows = conn.execute(
            "SELECT * FROM sample_orders ORDER BY order_id ASC"
        ).fetchall()
        return [
            SampleOrderRecord(
                order_id=r["order_id"],
                customer_label=r["customer_label"],
                item_name=r["item_name"],
                status=r["status"],
                estimated_delivery=r["estimated_delivery"],
                last_update=r["last_update"],
                location=r["location"],
                is_demo_data=bool(r["is_demo_data"]),
                updated_at=r["updated_at"],
            )
            for r in rows
        ]


def list_appointments(settings: Optional[Settings] = None) -> List[dict]:
    cfg = settings or get_settings()
    with get_db(cfg.database_path) as conn:
        rows = conn.execute("SELECT * FROM appointments ORDER BY created_at DESC LIMIT 100").fetchall()
        return [dict(r) for r in rows]


def list_complaints(settings: Optional[Settings] = None) -> List[dict]:
    cfg = settings or get_settings()
    with get_db(cfg.database_path) as conn:
        rows = conn.execute("SELECT * FROM complaints ORDER BY created_at DESC LIMIT 100").fetchall()
        return [dict(r) for r in rows]
