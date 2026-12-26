"""SQLite database connection, migrations, and demo order seeding."""

from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator

from app.config import BACKEND_DIR, get_settings

MIGRATIONS_DIR = BACKEND_DIR / "migrations"

# Clearly labeled demonstration order records stored in SQLite.
DEMO_ORDERS = [
    {
        "order_id": "ORD-1001",
        "customer_label": "Demo Customer A",
        "item_name": "Wireless Earbuds (Demo Item)",
        "status": "SHIPPED",
        "estimated_delivery": "2026-12-26",
        "last_update": "Departed Hyderabad Sorting Hub",
        "location": "Hyderabad, TS",
    },
    {
        "order_id": "ORD-1002",
        "customer_label": "Demo Customer B",
        "item_name": "Cotton Kurta Set (Demo Item)",
        "status": "OUT_FOR_DELIVERY",
        "estimated_delivery": "2026-12-24",
        "last_update": "Assigned to local delivery agent",
        "location": "Vijayawada, AP",
    },
    {
        "order_id": "ORD-1003",
        "customer_label": "Demo Customer C",
        "item_name": "Mechanical Keyboard (Demo Item)",
        "status": "DELIVERED",
        "estimated_delivery": "2026-12-20",
        "last_update": "Delivered at front reception",
        "location": "Visakhapatnam, AP",
    },
    {
        "order_id": "ORD-1004",
        "customer_label": "Demo Customer D",
        "item_name": "Mixer Grinder (Demo Item)",
        "status": "PROCESSING",
        "estimated_delivery": "2026-12-29",
        "last_update": "Order confirmed, awaiting warehouse dispatch",
        "location": "Warangal, TS",
    },
    {
        "order_id": "ORD-1005",
        "customer_label": "Demo Customer E",
        "item_name": "Smart Watch Strap (Demo Item)",
        "status": "DELAYED",
        "estimated_delivery": "2026-12-30",
        "last_update": "Transit delay due to weather conditions",
        "location": "Tirupati, AP",
    },
    {
        "order_id": "12345",
        "customer_label": "Demo Customer F",
        "item_name": "Bluetooth Speaker (Demo Item)",
        "status": "SHIPPED",
        "estimated_delivery": "2026-12-27",
        "last_update": "In transit from Bengaluru Hub",
        "location": "Kurnool, AP",
    },
]


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def create_connection(db_path: Path | None = None) -> sqlite3.Connection:
    target = db_path or get_settings().database_path
    target.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(target), timeout=15.0, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    conn.execute("PRAGMA journal_mode = WAL;")
    conn.execute("PRAGMA busy_timeout = 5000;")
    return conn


@contextmanager
def get_db(db_path: Path | None = None) -> Iterator[sqlite3.Connection]:
    conn = create_connection(db_path)
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db(db_path: Path | None = None, seed_demo_orders: bool = True) -> list[str]:
    """Run pending SQL migrations and seed clearly labeled demo orders."""
    applied: list[str] = []
    target = db_path or get_settings().database_path
    with get_db(target) as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS schema_migrations (
                version TEXT PRIMARY KEY,
                applied_at TEXT NOT NULL
            )
            """
        )
        existing_versions = {
            row["version"] for row in conn.execute("SELECT version FROM schema_migrations").fetchall()
        }

        if MIGRATIONS_DIR.exists():
            for migration_file in sorted(MIGRATIONS_DIR.glob("*.sql")):
                version = migration_file.stem
                if version in existing_versions:
                    continue
                sql = migration_file.read_text(encoding="utf-8")
                conn.executescript(sql)
                conn.execute("PRAGMA foreign_keys = ON;")
                conn.execute(
                    "INSERT INTO schema_migrations (version, applied_at) VALUES (?, ?)",
                    (version, utc_now_iso()),
                )
                applied.append(version)

        if seed_demo_orders:
            now = utc_now_iso()
            for order in DEMO_ORDERS:
                conn.execute(
                    """
                    INSERT OR IGNORE INTO sample_orders (
                        order_id, customer_label, item_name, status,
                        estimated_delivery, last_update, location, is_demo_data, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, 1, ?)
                    """,
                    (
                        order["order_id"],
                        order["customer_label"],
                        order["item_name"],
                        order["status"],
                        order["estimated_delivery"],
                        order["last_update"],
                        order["location"],
                        now,
                    ),
                )
    return applied
