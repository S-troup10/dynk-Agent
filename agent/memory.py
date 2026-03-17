"""
DYNK Agent - SQLite Memory Manager
Handles all local persistent storage: purchases, preferences, payment methods, learned patterns.
"""

import sqlite3
import json
import os
from datetime import datetime
from typing import Any, Optional

DB_PATH = os.path.join(os.path.dirname(os.path.dirname(__file__)), "db", "dynk.db")


def get_connection() -> sqlite3.Connection:
    os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
    conn = sqlite3.connect(DB_PATH, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    """Create all tables if they don't exist."""
    conn = get_connection()
    cursor = conn.cursor()

    cursor.executescript("""
        CREATE TABLE IF NOT EXISTS purchases (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            timestamp TEXT NOT NULL,
            query TEXT NOT NULL,
            item TEXT NOT NULL,
            retailer TEXT NOT NULL,
            price REAL NOT NULL,
            status TEXT NOT NULL DEFAULT 'pending',
            metadata TEXT
        );

        CREATE TABLE IF NOT EXISTS preferences (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS payment_methods (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            label TEXT NOT NULL,
            type TEXT NOT NULL DEFAULT 'card',
            last4 TEXT NOT NULL,
            encrypted_data TEXT NOT NULL,
            is_default INTEGER NOT NULL DEFAULT 0
        );

        CREATE TABLE IF NOT EXISTS learned_patterns (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            pattern_type TEXT NOT NULL,
            pattern_data TEXT NOT NULL,
            confidence REAL NOT NULL DEFAULT 0.5,
            last_seen TEXT NOT NULL
        );
    """)

    conn.commit()
    conn.close()


# ── Purchase History ──────────────────────────────────────────────────────────

def save_purchase(query: str, item: str, retailer: str, price: float,
                  status: str = "pending", metadata: Optional[dict] = None) -> int:
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute(
        """INSERT INTO purchases (timestamp, query, item, retailer, price, status, metadata)
           VALUES (?, ?, ?, ?, ?, ?, ?)""",
        (
            datetime.utcnow().isoformat(),
            query, item, retailer, price, status,
            json.dumps(metadata) if metadata else None,
        ),
    )
    conn.commit()
    row_id = cursor.lastrowid
    conn.close()
    return row_id


def update_purchase_status(purchase_id: int, status: str):
    conn = get_connection()
    conn.execute(
        "UPDATE purchases SET status = ? WHERE id = ?",
        (status, purchase_id),
    )
    conn.commit()
    conn.close()


def delete_purchase(purchase_id: int):
    conn = get_connection()
    conn.execute("DELETE FROM purchases WHERE id = ?", (purchase_id,))
    conn.commit()
    conn.close()


def delete_all_purchases():
    conn = get_connection()
    conn.execute("DELETE FROM purchases")
    conn.commit()
    conn.close()


def get_purchase_stats() -> dict:
    conn = get_connection()
    row = conn.execute(
        "SELECT COUNT(*) as total, SUM(price) as spent, AVG(price) as avg_price FROM purchases WHERE status != 'cancelled'"
    ).fetchone()
    top_retailer = conn.execute(
        "SELECT retailer, COUNT(*) as c FROM purchases GROUP BY retailer ORDER BY c DESC LIMIT 1"
    ).fetchone()
    conn.close()
    return {
        "total_orders": row["total"] or 0,
        "total_spent": round(row["spent"] or 0, 2),
        "avg_order": round(row["avg_price"] or 0, 2),
        "top_retailer": top_retailer["retailer"] if top_retailer else None,
    }


def get_purchase_history(limit: int = 50) -> list[dict]:
    conn = get_connection()
    rows = conn.execute(
        "SELECT * FROM purchases ORDER BY timestamp DESC LIMIT ?", (limit,)
    ).fetchall()
    conn.close()
    result = []
    for row in rows:
        d = dict(row)
        if d.get("metadata"):
            try:
                d["metadata"] = json.loads(d["metadata"])
            except Exception:
                pass
        result.append(d)
    return result


# ── Preferences ───────────────────────────────────────────────────────────────

def set_preference(key: str, value: Any):
    conn = get_connection()
    conn.execute(
        """INSERT INTO preferences (key, value, updated_at)
           VALUES (?, ?, ?)
           ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at""",
        (key, json.dumps(value), datetime.utcnow().isoformat()),
    )
    conn.commit()
    conn.close()


def get_preference(key: str, default: Any = None) -> Any:
    conn = get_connection()
    row = conn.execute("SELECT value FROM preferences WHERE key = ?", (key,)).fetchone()
    conn.close()
    if row:
        try:
            return json.loads(row["value"])
        except Exception:
            return row["value"]
    return default


def get_all_preferences() -> dict:
    conn = get_connection()
    rows = conn.execute("SELECT key, value FROM preferences").fetchall()
    conn.close()
    result = {}
    for row in rows:
        try:
            result[row["key"]] = json.loads(row["value"])
        except Exception:
            result[row["key"]] = row["value"]
    return result


# ── Payment Methods ───────────────────────────────────────────────────────────

def save_payment_method(label: str, card_type: str, last4: str,
                         encrypted_data: str, is_default: bool = False) -> int:
    conn = get_connection()
    if is_default:
        conn.execute("UPDATE payment_methods SET is_default = 0")
    cursor = conn.cursor()
    cursor.execute(
        """INSERT INTO payment_methods (label, type, last4, encrypted_data, is_default)
           VALUES (?, ?, ?, ?, ?)""",
        (label, card_type, last4, encrypted_data, int(is_default)),
    )
    conn.commit()
    row_id = cursor.lastrowid
    conn.close()
    return row_id


def get_payment_methods() -> list[dict]:
    conn = get_connection()
    rows = conn.execute("SELECT id, label, type, last4, is_default FROM payment_methods").fetchall()
    conn.close()
    return [dict(row) for row in rows]


def get_payment_method_encrypted(payment_id: int) -> Optional[str]:
    conn = get_connection()
    row = conn.execute(
        "SELECT encrypted_data FROM payment_methods WHERE id = ?", (payment_id,)
    ).fetchone()
    conn.close()
    return row["encrypted_data"] if row else None


def delete_payment_method(payment_id: int):
    conn = get_connection()
    conn.execute("DELETE FROM payment_methods WHERE id = ?", (payment_id,))
    conn.commit()
    conn.close()


def set_default_payment(payment_id: int):
    conn = get_connection()
    conn.execute("UPDATE payment_methods SET is_default = 0")
    conn.execute("UPDATE payment_methods SET is_default = 1 WHERE id = ?", (payment_id,))
    conn.commit()
    conn.close()


# ── Learned Patterns ─────────────────────────────────────────────────────────

def save_pattern(pattern_type: str, pattern_data: dict, confidence: float = 0.5):
    conn = get_connection()
    existing = conn.execute(
        "SELECT id FROM learned_patterns WHERE pattern_type = ? AND pattern_data = ?",
        (pattern_type, json.dumps(pattern_data)),
    ).fetchone()

    if existing:
        conn.execute(
            """UPDATE learned_patterns SET confidence = ?, last_seen = ?
               WHERE id = ?""",
            (min(confidence + 0.1, 1.0), datetime.utcnow().isoformat(), existing["id"]),
        )
    else:
        conn.execute(
            """INSERT INTO learned_patterns (pattern_type, pattern_data, confidence, last_seen)
               VALUES (?, ?, ?, ?)""",
            (pattern_type, json.dumps(pattern_data), confidence, datetime.utcnow().isoformat()),
        )
    conn.commit()
    conn.close()


def get_patterns(pattern_type: Optional[str] = None) -> list[dict]:
    conn = get_connection()
    if pattern_type:
        rows = conn.execute(
            "SELECT * FROM learned_patterns WHERE pattern_type = ? ORDER BY confidence DESC",
            (pattern_type,),
        ).fetchall()
    else:
        rows = conn.execute(
            "SELECT * FROM learned_patterns ORDER BY confidence DESC"
        ).fetchall()
    conn.close()
    result = []
    for row in rows:
        d = dict(row)
        try:
            d["pattern_data"] = json.loads(d["pattern_data"])
        except Exception:
            pass
        result.append(d)
    return result
