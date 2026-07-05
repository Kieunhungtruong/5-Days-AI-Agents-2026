"""Append-only audit trail: every question this agent ever answers is logged."""

from __future__ import annotations

from datetime import UTC, datetime

from utils.db import get_audit_connection

_SCHEMA = """
CREATE TABLE IF NOT EXISTS audit_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts TEXT NOT NULL,
    role TEXT NOT NULL,
    question TEXT NOT NULL,
    sql TEXT,
    row_count INTEGER,
    denied INTEGER NOT NULL
)
"""


def log_audit_entry(
    *,
    role: str,
    question: str,
    sql: str | None,
    row_count: int | None,
    denied: bool,
) -> None:
    conn = get_audit_connection()
    try:
        conn.execute(_SCHEMA)
        conn.execute(
            "INSERT INTO audit_log (ts, role, question, sql, row_count, denied) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (
                datetime.now(UTC).isoformat(),
                role,
                question,
                sql,
                row_count,
                int(denied),
            ),
        )
        conn.commit()
    finally:
        conn.close()


if __name__ == "__main__":
    log_audit_entry(
        role="hq_analyst",
        question="smoke test question",
        sql="SELECT 1",
        row_count=1,
        denied=False,
    )
    conn = get_audit_connection()
    try:
        conn.execute(_SCHEMA)
        row = conn.execute(
            "SELECT role, question, denied FROM audit_log ORDER BY id DESC LIMIT 1"
        ).fetchone()
    finally:
        conn.close()
    assert row == ("hq_analyst", "smoke test question", 0)
    print("OK: utils/audit.py smoke test passed.")
