"""SQLite connection helpers and schema introspection for the Zigzag DB."""

from __future__ import annotations

import sqlite3
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = PROJECT_ROOT / "data"
DB_PATH = DATA_DIR / "zigzag.sqlite"
AUDIT_DB_PATH = DATA_DIR / "audit_log.sqlite"

# The only tables the agent is ever allowed to read. Kept in sync with
# seed_data.py. audit_log.sqlite is a separate database file entirely,
# so it is never reachable through the guarded query connection below.
ALLOWED_TABLES = {
    "customers",
    "stores",
    "products",
    "orders",
    "order_items",
    "campaigns",
    "social_mentions",
    "reviews",
}

# Tables that carry a `region` column directly, used to auto-restrict
# region-limited roles. See utils/sql_guard.py.
TABLES_WITH_REGION = {"customers", "stores"}


def get_write_connection() -> sqlite3.Connection:
    """Read-write connection, used only by seed_data.py."""
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    return sqlite3.connect(DB_PATH)


def get_readonly_connection() -> sqlite3.Connection:
    """Read-only connection for all agent-issued queries.

    Uses SQLite's URI mode=ro so even a bug elsewhere in the stack can't
    turn an accidental write into a real mutation.
    """
    if not DB_PATH.exists():
        raise FileNotFoundError(
            f"{DB_PATH} not found. Run `uv run python seed_data.py` first."
        )
    uri = f"file:{DB_PATH.as_posix()}?mode=ro"
    return sqlite3.connect(uri, uri=True)


def get_audit_connection() -> sqlite3.Connection:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    return sqlite3.connect(AUDIT_DB_PATH)


def get_schema_description() -> str:
    """Introspects the live DB schema for the SQL-generation prompt."""
    conn = get_readonly_connection()
    try:
        lines = []
        cur = conn.cursor()
        for table in sorted(ALLOWED_TABLES):
            cur.execute(f"PRAGMA table_info({table})")
            cols = cur.fetchall()
            col_desc = ", ".join(f"{c[1]} {c[2]}" for c in cols)
            lines.append(f"{table}({col_desc})")
        return "\n".join(lines)
    finally:
        conn.close()


if __name__ == "__main__":
    if not DB_PATH.exists():
        print(f"{DB_PATH} does not exist yet — run seed_data.py first.")
    else:
        print(get_schema_description())
