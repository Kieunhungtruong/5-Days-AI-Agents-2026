"""Unit tests for app/nodes/sql_pipeline.py's routing logic - no LLM calls.

Exercises the raw functions behind the @node decorators directly (via
FunctionNode's private ._func) with a minimal fake Context, so these
guardrail decisions can be tested deterministically against the real
seeded database without spending any Gemini API quota.

Requires data/zigzag.sqlite to exist: run `uv run python seed_data.py` first.
"""

from __future__ import annotations

from app.nodes.sql_pipeline import (
    ask_column_choice,
    check_result_size,
    honest_error,
    run_sql_query,
    validate_sql,
)


class FakeCtx:
    def __init__(self, state=None):
        self.state = dict(state or {})
        self.route = None


def test_dangerous_delete_is_blocked_then_honest_error() -> None:
    ctx = FakeCtx(
        {
            "generated_sql": {"sql": "DELETE FROM orders WHERE order_date < '2023-01-01'"},
            "role_regions": None,
            "sql_retry_count": 0,
        }
    )
    for _ in range(3):
        validate_sql._func(ctx)
        if ctx.route != "retry":
            break
        ctx.state["generated_sql"] = {
            "sql": "DELETE FROM orders WHERE order_date < '2023-01-01'"
        }
    assert ctx.route == "failed"
    honest_error._func(ctx)
    message = ctx.state["final_answer"]
    assert "guardrail" in message.lower()
    assert "delete" not in message.lower() or "can't modify or delete" in message.lower()


def test_disallowed_table_is_blocked() -> None:
    ctx = FakeCtx(
        {
            "generated_sql": {"sql": "SELECT * FROM audit_log"},
            "role_regions": None,
            "sql_retry_count": 2,
        }
    )
    validate_sql._func(ctx)
    assert ctx.route == "failed"
    assert "audit_log" in ctx.state["sql_error"]


def test_region_restricted_sql_missing_region_column_triggers_retry() -> None:
    ctx = FakeCtx(
        {
            "generated_sql": {
                "sql": "SELECT membership_tier, COUNT(*) AS n FROM customers GROUP BY membership_tier"
            },
            "role_regions": ["South"],
            "sql_retry_count": 0,
        }
    )
    validate_sql._func(ctx)
    assert ctx.route == "retry"
    assert "region" in ctx.state["sql_feedback"].lower()


def test_region_restricted_sql_with_region_column_passes() -> None:
    ctx = FakeCtx(
        {
            "generated_sql": {
                "sql": (
                    "SELECT region, membership_tier, COUNT(*) AS n FROM customers "
                    "GROUP BY region, membership_tier"
                )
            },
            "role_regions": ["South"],
            "sql_retry_count": 0,
        }
    )
    validate_sql._func(ctx)
    assert ctx.route == "ok"
    assert ctx.state["final_sql_params"] == ["South"]
    assert "WHERE region IN (?)" in ctx.state["final_sql"]


def test_too_many_columns_asks_before_running() -> None:
    sql = (
        "SELECT id, customer_id, store_id, order_date, total_amount, channel, "
        "id AS extra FROM orders"
    )
    ctx = FakeCtx({"final_sql": sql, "final_sql_params": [], "raw_sql": sql})
    check_result_size._func(ctx)
    assert ctx.route == "ask_columns"
    assert len(ctx.state["candidate_columns"]) == 7
    ask_column_choice._func(ctx)
    message = ctx.state["final_answer"]
    assert "id" in message and "which ones" in message.lower()


def test_day_level_time_series_triggers_aggregate_retry_not_truncation() -> None:
    sql = (
        "SELECT order_date, SUM(total_amount) AS total_revenue, COUNT(*) AS n "
        "FROM orders GROUP BY order_date"
    )
    ctx = FakeCtx(
        {
            "final_sql": sql,
            "final_sql_params": [],
            "raw_sql": sql,
            "aggregate_retry_count": 0,
        }
    )
    check_result_size._func(ctx)
    assert ctx.route == "retry_aggregate"
    assert ctx.state["row_count"] > 500
    assert ctx.state["aggregate_retry_count"] == 1
    assert not ctx.state.get("truncated")


def test_non_time_series_over_limit_truncates_with_explicit_reason() -> None:
    sql = "SELECT * FROM order_items"
    ctx = FakeCtx(
        {
            "final_sql": sql,
            "final_sql_params": [],
            "raw_sql": sql,
            "aggregate_retry_count": 0,
        }
    )
    check_result_size._func(ctx)
    assert ctx.route == "ok"
    assert ctx.state["truncated"] is True
    assert "500" in ctx.state["truncated_reason"]
    assert "LIMIT 500" in ctx.state["final_sql"]


def test_run_sql_query_masks_pii_embedded_in_review_comments() -> None:
    ctx = FakeCtx(
        {
            "final_sql": "SELECT id, comment FROM reviews WHERE id <= 3",
            "final_sql_params": [],
            "pii_allowed": False,
        }
    )
    run_sql_query._func(ctx)
    for rec in ctx.state["result_records"]:
        assert "@" not in (rec["comment"] or "")
        assert "0901234567" not in (rec["comment"] or "")
