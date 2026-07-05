"""Validate, size-check, and execute the SQL that generate_sql_agent wrote.

This is where every guardrail from the brief actually gets enforced:
read-only execution, table whitelist, region auto-restriction, no silent
truncation, and no silent column-dropping.
"""

from __future__ import annotations

import sqlite3

import pandas as pd
from google.adk.agents import Context
from google.adk.workflow import node
from google.genai import types

from app.nodes.constants import (
    MAX_AGGREGATE_RETRIES,
    MAX_RESULT_COLUMNS,
    MAX_SQL_RETRIES,
    ROW_LIMIT,
)
from app.nodes.response_utils import as_content
from utils.db import get_readonly_connection
from utils.pii import mask_dataframe
from utils.sql_guard import SqlGuardError, apply_guard

_DAY_LEVEL_COLUMN_HINTS = ("order_date", "post_date", "review_date")
_ALREADY_AGGREGATED_HINTS = ("strftime", "%y-%m", "%y-%q", "month", "quarter", "week")


@node
def validate_sql(ctx: Context) -> None:
    """Applies sql_guard + a dry-run EXPLAIN-style execution (0 rows).

    On failure, loops back to generate_sql_agent (route='retry') with the
    error as feedback, up to MAX_SQL_RETRIES times. Still failing after
    that -> route='failed' (honest_error), never executed for real.
    """
    generated = ctx.state.get("generated_sql") or {}
    sql = (generated.get("sql") or "").strip()
    role_regions = ctx.state.get("role_regions")
    retry_count = ctx.state.get("sql_retry_count", 0)

    try:
        guarded_sql, params = apply_guard(sql, role_regions)
        conn = get_readonly_connection()
        try:
            conn.execute(f"SELECT * FROM ({guarded_sql}) AS _dry_run LIMIT 0", params)
        finally:
            conn.close()
    except (SqlGuardError, sqlite3.Error) as exc:
        if retry_count >= MAX_SQL_RETRIES:
            ctx.state["sql_error"] = str(exc)
            ctx.state["raw_sql"] = sql
            ctx.route = "failed"
            return
        ctx.state["sql_retry_count"] = retry_count + 1
        ctx.state["sql_feedback"] = (
            f"Your previous SQL failed: {exc}\nPrevious SQL:\n{sql}\n"
            "Fix it and return a corrected SELECT statement."
        )
        ctx.route = "retry"
        return

    ctx.state["final_sql"] = guarded_sql
    ctx.state["final_sql_params"] = params
    ctx.state["raw_sql"] = sql
    ctx.route = "ok"


@node
def check_result_size(ctx: Context) -> None:
    """Checks column count and row count *before* fetching real data.

    Too many columns -> ask the user which ones they want (never picked
    for them). Too many rows on a day-level time series -> loop back to
    generate_sql_agent asking for coarser aggregation, rather than
    truncating and silently dropping most of the range. Only truncates,
    with an explicit stated reason, when aggregation doesn't apply.
    """
    sql = ctx.state["final_sql"]
    params = ctx.state.get("final_sql_params", [])
    raw_sql_lower = ctx.state.get("raw_sql", "").lower()

    conn = get_readonly_connection()
    try:
        cur = conn.execute(f"SELECT * FROM ({sql}) AS _cols LIMIT 0", params)
        columns = [d[0] for d in cur.description]

        if len(columns) > MAX_RESULT_COLUMNS:
            ctx.state["candidate_columns"] = columns
            ctx.route = "ask_columns"
            return

        row_count = conn.execute(
            f"SELECT COUNT(*) FROM ({sql}) AS _count", params
        ).fetchone()[0]
    finally:
        conn.close()

    ctx.state["row_count"] = row_count
    ctx.state["truncated"] = False

    if row_count > ROW_LIMIT:
        looks_day_level = "group by" in raw_sql_lower and any(
            hint in raw_sql_lower for hint in _DAY_LEVEL_COLUMN_HINTS
        )
        already_aggregated = any(
            hint in raw_sql_lower for hint in _ALREADY_AGGREGATED_HINTS
        )
        aggregate_retries = ctx.state.get("aggregate_retry_count", 0)

        if (
            looks_day_level
            and not already_aggregated
            and aggregate_retries < MAX_AGGREGATE_RETRIES
        ):
            ctx.state["aggregate_retry_count"] = aggregate_retries + 1
            ctx.state["sql_feedback"] = (
                f"Your previous SQL returned {row_count} rows because it "
                "grouped by raw day-level dates. Rewrite it to aggregate by "
                "month (or quarter, for very long ranges) instead, e.g. "
                "using strftime('%Y-%m', ...). Previous SQL:\n"
                f"{ctx.state.get('raw_sql', '')}"
            )
            ctx.route = "retry_aggregate"
            return

        ctx.state["truncated"] = True
        ctx.state["truncated_reason"] = (
            f"the result has {row_count} rows; showing only the first "
            f"{ROW_LIMIT} because aggregating further wasn't applicable to "
            "this question (not a day-level time series) — consider "
            "narrowing the question, e.g. by year or by store."
        )
        ctx.state["final_sql"] = f"SELECT * FROM ({sql}) AS _limited LIMIT {ROW_LIMIT}"

    ctx.route = "ok"


@node
def ask_column_choice(ctx: Context) -> types.Content:
    columns = ctx.state.get("candidate_columns", [])
    question = ctx.state.get("question", "")
    example = ", ".join(columns[:2]) if len(columns) >= 2 else (columns[0] if columns else "")
    message = (
        "That question could return quite a few columns:\n"
        + "\n".join(f"- {c}" for c in columns)
        + "\n\nWhich ones would you like to see? Ask again naming them, e.g. "
        f'"{question} — just show {example}".'
    )
    ctx.state["final_answer"] = message
    return as_content(message)


@node
def honest_error(ctx: Context) -> types.Content:
    err = ctx.state.get("sql_error", "unknown error")
    message = (
        f"I couldn't safely turn that into a query I'm allowed to run (after "
        f"{MAX_SQL_RETRIES + 1} attempts). Guardrail said: {err}\n"
        "I only run read-only SELECT queries against the allowed tables — I "
        "can't modify or delete data. Try rephrasing this as a question "
        "about the data you want to see."
    )
    ctx.state["final_answer"] = message
    return as_content(message)


@node
def run_sql_query(ctx: Context) -> None:
    sql = ctx.state["final_sql"]
    params = ctx.state.get("final_sql_params", [])
    pii_allowed = ctx.state.get("pii_allowed", False)

    conn = get_readonly_connection()
    try:
        df = pd.read_sql_query(sql, conn, params=params)
    finally:
        conn.close()

    df = mask_dataframe(df, pii_allowed=pii_allowed, sql=sql)
    df = df.astype(object).where(pd.notnull(df), None)

    ctx.state["result_columns"] = list(df.columns)
    ctx.state["result_records"] = df.to_dict("records")
    # check_result_size already set the authoritative row_count via
    # COUNT(*) — when truncated, that's the pre-truncation total, which we
    # want to keep (not len(df), the post-LIMIT count) for reporting.
