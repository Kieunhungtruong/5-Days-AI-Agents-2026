"""Builds the final text answer and writes the audit trail.

The SQL that actually ran is always included, per the brief: the user
should never have to trust a number they can't verify themselves.
"""

from __future__ import annotations

from google.adk.agents import Context
from google.adk.workflow import node
from google.genai import types

from app.nodes.response_utils import as_content
from utils.audit import log_audit_entry

_MAX_DISPLAY_ROWS = 30


def _fmt(value: float | None) -> str:
    return "-" if value is None else f"{value:,.0f}"


def _render_table(ctx: Context) -> list[str]:
    """Renders the actual (already PII-masked) rows, per the brief's "data

    table + warnings + SQL" spec — a summary alone isn't enough, since the
    user needs to see the real values (e.g. masked names/phones) to verify
    them against the SQL, not just take an aggregate on faith.
    """
    columns = ctx.state.get("result_columns", [])
    records = ctx.state.get("result_records", [])
    if not records:
        return []

    lines = [" | ".join(columns)]
    for rec in records[:_MAX_DISPLAY_ROWS]:
        lines.append(" | ".join(str(rec.get(c, "")) for c in columns))
    if len(records) > _MAX_DISPLAY_ROWS:
        lines.append(f"... ({len(records)} rows total, showing first {_MAX_DISPLAY_ROWS})")
    return lines


@node
def final_response(ctx: Context) -> types.Content:
    sql_to_show = ctx.state.get("raw_sql", "")
    stats = ctx.state.get("stats", {})
    warnings = ctx.state.get("warnings", [])

    lines: list[str] = []

    if ctx.state.get("no_data"):
        lines.append("No data matches this question.")
    else:
        lines.append("Data:")
        lines.extend(_render_table(ctx))

        per_group = stats.get("per_group")
        overall = stats.get("overall")

        if per_group:
            lines.append("")
            lines.append("Summary by group:")
            for g in per_group:
                pct = f", {g['pct_of_total']:.1f}% of total" if g["pct_of_total"] is not None else ""
                count_str = g["count"] if g["count"] is not None else "n/a"
                lines.append(
                    f"- {g['group']}: count={count_str}, sum={_fmt(g['sum'])}, "
                    f"mean={_fmt(g['mean'])}, median={_fmt(g['median'])}"
                    f"{pct}"
                )
        elif overall:
            lines.append("")
            lines.append(
                f"Summary: count={overall['count']}, sum={_fmt(overall['sum'])}, "
                f"mean={_fmt(overall['mean'])}, median={_fmt(overall['median'])}, "
                f"min={_fmt(overall['min'])}, max={_fmt(overall['max'])}"
            )

        if warnings:
            lines.append("")
            lines.append("Data quality notes:")
            lines.extend(f"- {w}" for w in warnings)

        if ctx.state.get("chart_artifact_filename"):
            lines.append("")
            lines.append(f"(chart attached: {ctx.state['chart_artifact_filename']})")

    lines.append("")
    lines.append("SQL used:")
    lines.append(f"```sql\n{sql_to_show}\n```")

    final = "\n".join(lines)
    ctx.state["final_answer"] = final
    return as_content(final)


@node
def log_audit(ctx: Context, node_input: types.Content | None = None) -> types.Content:
    """No `node_input` param on purpose: a predecessor returning `Content`

    (as all four leaves now do) leaves `Event.output` unset, and only
    `output` — not `content` — propagates as the next node's `node_input`
    in this graph model. So `node_input` would arrive as `None` here, and
    typing it as `Content` would make ADK's parameter coercion reject that
    `None` with a pydantic ValidationError. Reading the text straight out
    of session state (set by whichever leaf ran) sidesteps that entirely.
    """
    final_answer = ctx.state.get("final_answer", "")
    log_audit_entry(
        role=ctx.state.get("role", "unknown"),
        question=ctx.state.get("question", ""),
        sql=ctx.state.get("raw_sql"),
        row_count=ctx.state.get("row_count"),
        denied=bool(ctx.state.get("denied", False)),
    )
    return as_content(final_answer)
