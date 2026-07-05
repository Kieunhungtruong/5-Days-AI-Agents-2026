"""Guardrail that validates and locks down agent-generated SQL.

Defense in depth, applied in this order:
1. Single statement, and it must be a SELECT (sqlparse-based tokenization,
   so keywords hiding inside string literals don't trip false positives).
2. No forbidden keywords anywhere in the statement (belt-and-suspenders on
   top of the SELECT-only check).
3. Every referenced table must be on the whitelist (utils.db.ALLOWED_TABLES).
4. If the caller's role restricts them to specific regions, the query is
   wrapped so it can never return rows outside those regions — the model
   is never trusted to add its own WHERE region = ... clause correctly.
5. Execution happens over a read-only SQLite connection (utils.db) as a
   final backstop, independent of everything above.
"""

from __future__ import annotations

import re

import sqlparse
from sqlparse.tokens import DML, Keyword

from utils.db import ALLOWED_TABLES

FORBIDDEN_KEYWORDS = {
    "DROP",
    "DELETE",
    "UPDATE",
    "INSERT",
    "ALTER",
    "ATTACH",
    "DETACH",
    "PRAGMA",
    "REPLACE",
    "CREATE",
    "TRUNCATE",
    "VACUUM",
    "GRANT",
    "REVOKE",
    "REINDEX",
}

_TABLE_REF_RE = re.compile(
    r"\b(?:FROM|JOIN)\s+[\"'`]?([a-zA-Z_][a-zA-Z0-9_]*)[\"'`]?",
    re.IGNORECASE,
)


class SqlGuardError(Exception):
    """Raised when a generated SQL statement fails the guardrail."""


def validate_select_only(sql: str) -> None:
    """Raises SqlGuardError unless `sql` is exactly one read-only SELECT."""
    statements = [s for s in sqlparse.split(sql) if s.strip()]
    if len(statements) != 1:
        raise SqlGuardError(
            "Only a single SELECT statement is allowed; got "
            f"{len(statements)} statements."
        )

    stripped = statements[0].strip()
    if "--" in stripped or "/*" in stripped:
        raise SqlGuardError("SQL comments are not allowed.")

    parsed = sqlparse.parse(stripped.rstrip(";"))[0]
    first_token = parsed.token_first(skip_cm=True)
    if (
        first_token is None
        or first_token.ttype is not DML
        or first_token.value.upper() != "SELECT"
    ):
        raise SqlGuardError("Only SELECT statements are allowed.")

    for token in parsed.flatten():
        if token.ttype in (Keyword, Keyword.DDL, DML):
            word = token.value.upper()
            if word in FORBIDDEN_KEYWORDS:
                raise SqlGuardError(f"Forbidden keyword detected: {word}")


def extract_tables(sql: str) -> set[str]:
    """Best-effort extraction of table names following FROM/JOIN.

    Simple regex, not a full parser: sufficient for this playground's
    fixed 8-table schema. Subquery aliases (`FROM (select ...) AS x`)
    don't match here since '(' isn't an identifier, which is fine — the
    inner SELECT's own FROM/JOIN clauses are matched independently.
    """
    return {m.group(1).lower() for m in _TABLE_REF_RE.finditer(sql)}


def enforce_table_whitelist(sql: str) -> None:
    tables = extract_tables(sql)
    if not tables:
        raise SqlGuardError(
            "Could not find any table reference (FROM/JOIN) in the query."
        )
    disallowed = tables - ALLOWED_TABLES
    if disallowed:
        raise SqlGuardError(
            f"Query references disallowed table(s): {sorted(disallowed)}. "
            f"Allowed tables: {sorted(ALLOWED_TABLES)}."
        )


def apply_region_filter(sql: str, regions: list[str]) -> tuple[str, list[str]]:
    """Wraps `sql` so only the given regions can ever be returned.

    The wrapped query requires a `region` column in the outer select list
    of the original SQL. If the model didn't project one, this raises at
    execution time (caught by validate_sql's EXPLAIN dry-run), which is
    intentional: it forces a retry where the model is told to expose
    `region` (via a join to stores/customers) rather than silently
    trusting it to filter correctly on its own.
    """
    inner = sql.strip().rstrip(";")
    placeholders = ", ".join(["?"] * len(regions))
    guarded = f"SELECT * FROM ({inner}) AS _rbac_guard WHERE region IN ({placeholders})"
    return guarded, list(regions)


def apply_guard(sql: str, allowed_regions: list[str] | None) -> tuple[str, list[str]]:
    """Runs the full guard pipeline. Returns (final_sql, params)."""
    validate_select_only(sql)
    enforce_table_whitelist(sql)

    inner = sql.strip().rstrip(";")
    if allowed_regions is None:
        return inner, []
    return apply_region_filter(inner, allowed_regions)


if __name__ == "__main__":
    validate_select_only("SELECT * FROM orders")
    try:
        validate_select_only("DELETE FROM orders")
        raise AssertionError("should have raised")
    except SqlGuardError:
        pass
    try:
        validate_select_only("SELECT 1; DROP TABLE orders;")
        raise AssertionError("should have raised")
    except SqlGuardError:
        pass

    assert extract_tables(
        "SELECT o.id FROM orders o JOIN stores s ON o.store_id = s.id"
    ) == {"orders", "stores"}

    try:
        enforce_table_whitelist("SELECT * FROM audit_log")
        raise AssertionError("should have raised")
    except SqlGuardError:
        pass

    guarded, params = apply_guard(
        "SELECT region, SUM(total_amount) FROM orders JOIN stores ON "
        "orders.store_id = stores.id GROUP BY region",
        ["South"],
    )
    assert params == ["South"]
    assert "WHERE region IN (?)" in guarded
    print("OK: utils/sql_guard.py smoke test passed.")
