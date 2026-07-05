"""Chart-type selection + matplotlib rendering.

The obvious cases (no data at all, or a single bare KPI number) are decided
by rule, with no LLM call — there's nothing ambiguous to reason about.
Everything else routes to `select_chart_type_agent` (Gemini): it sees the
question plus the result's shape and actual per-group numbers, picks from
line / bar / pie / stacked_bar, and writes a McKinsey-deck-style insight
headline grounded in those numbers (e.g. "South drives 60% of regional
revenue" instead of a generic "Revenue by Region").

Styling follows the dataviz skill's method (see references/palette.md and
marks-and-anatomy.md): a fixed-order categorical palette, thin marks, direct
value labels on the marks themselves (consulting-deck style — the reader
shouldn't have to eyeball the axis), and a single y-axis per panel — when
the SQL returned more than one numeric metric (e.g. a value column plus
`COUNT(*) AS n`), that's small multiples (one panel per metric) rather than
a dual-axis chart or a dropped metric.
"""

from __future__ import annotations

import io

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.ticker as mticker
from google.adk.agents import Context
from google.adk.workflow import node
from google.genai import types as genai_types

from app.nodes.analysis import records_to_df

_TIME_HINTS = ("date", "month", "week", "quarter", "year")
_MAX_PIE_SLICES = 5

# dataviz skill palette (light surface) — categorical slots in fixed order,
# never cycled/reassigned by rank. See references/palette.md.
_CATEGORICAL = [
    "#2a78d6",  # 1 blue
    "#1baf7a",  # 2 aqua
    "#eda100",  # 3 yellow
    "#008300",  # 4 green
    "#4a3aa7",  # 5 violet
    "#e34948",  # 6 red
    "#e87ba4",  # 7 magenta
    "#eb6834",  # 8 orange
]
_INK_PRIMARY = "#0b0b0b"
_INK_SECONDARY = "#52514e"
_INK_MUTED = "#898781"
_GRIDLINE = "#e1e0d9"
_BASELINE = "#c3c2b7"
_SURFACE = "#fcfcfb"

_LABEL_OVERRIDES = {
    "n": "Order Count",
    "id": "ID",
}
_UNIT_OVERRIDES = {
    "n": "records",
    "engagement_count": "engagements",
    "quantity": "units",
    "rating": "stars",
}
_CURRENCY_HINTS = ("amount", "revenue", "price", "budget", "spend", "total", "sum")


def _humanize(col: str) -> str:
    """Turns a raw SQL column alias into a readable chart label, e.g.

    `total_revenue` -> `Total Revenue`, `n` -> `Order Count`.
    """
    lower = col.lower()
    if lower in _LABEL_OVERRIDES:
        return _LABEL_OVERRIDES[lower]
    words = col.replace("_", " ").split()
    return " ".join(w.upper() if w.lower() == "id" else w.capitalize() for w in words)


def _unit_for(col: str) -> str | None:
    lower = col.lower()
    if lower in _UNIT_OVERRIDES:
        return _UNIT_OVERRIDES[lower]
    if any(hint in lower for hint in _CURRENCY_HINTS):
        return "VND"
    return None


def _axis_label(col: str) -> str:
    unit = _unit_for(col)
    label = _humanize(col)
    return f"{label} ({unit})" if unit else label


def _compact_number(value: float) -> str:
    """Consulting-deck style compact value: 207634000 -> '207.6M'."""
    abs_v = abs(value)
    if abs_v >= 1_000_000_000:
        return f"{value / 1_000_000_000:.1f}B"
    if abs_v >= 1_000_000:
        return f"{value / 1_000_000:.1f}M"
    if abs_v >= 1_000:
        return f"{value / 1_000:.1f}K"
    if float(value).is_integer():
        return f"{value:,.0f}"
    return f"{value:,.1f}"


def _style_axes(ax: plt.Axes) -> None:
    ax.set_facecolor(_SURFACE)
    for spine in ("top", "right"):
        ax.spines[spine].set_visible(False)
    for spine in ("left", "bottom"):
        ax.spines[spine].set_color(_BASELINE)
    ax.tick_params(colors=_INK_MUTED, labelsize=9)
    ax.yaxis.grid(True, color=_GRIDLINE, linewidth=1)
    ax.set_axisbelow(True)
    ax.yaxis.set_major_formatter(mticker.FuncFormatter(lambda x, _: f"{x:,.0f}"))


def _summarize_groups(per_group: list[dict]) -> str:
    """Renders the real per-group numbers as text, so the headline the LLM

    writes is grounded in actual figures instead of invented — long series
    are trimmed to first/last 3 plus the largest, not dropped silently from
    the *chart* (which still plots every point), only from this prompt text.
    """
    if not per_group:
        return "no group breakdown available"

    rows = per_group if len(per_group) <= 12 else per_group[:3] + per_group[-3:]
    parts = [
        f"{g['group']}={g['sum']:,.0f}"
        + (f" ({g['pct_of_total']:.0f}%)" if g.get("pct_of_total") is not None else "")
        for g in rows
    ]
    summary = "; ".join(parts)

    with_sum = [g for g in per_group if g.get("sum") is not None]
    if with_sum:
        top = max(with_sum, key=lambda g: g["sum"])
        top_pct = f"{top['pct_of_total']:.0f}%" if top.get("pct_of_total") is not None else "n/a"
        summary += f". Largest: {top['group']} at {top_pct} of total."
    return summary


@node
def select_chart_type(ctx: Context) -> None:
    """Handles the unambiguous cases by rule; defers everything else to Gemini."""
    if ctx.state.get("no_data"):
        ctx.state["chart_type"] = None
        ctx.route = "trivial"
        return

    stats = ctx.state.get("stats", {})
    per_group = stats.get("per_group")
    row_count = stats.get("row_count", 0)

    if row_count <= 1 and not per_group:
        ctx.state["chart_type"] = None  # single KPI number, no chart needed
        ctx.route = "trivial"
        return

    # Scalar state for select_chart_type_agent's prompt template — a nested
    # dict like `stats` can't be `{}`-interpolated cleanly, so surface the
    # bits it needs as their own state keys.
    ctx.state["chart_group_col"] = stats.get("group_col") or "none"
    ctx.state["chart_value_col"] = stats.get("value_col") or "none"
    ctx.state["chart_count_col"] = stats.get("count_col") or "none"
    ctx.state["chart_num_groups"] = len(per_group) if per_group else 0
    ctx.state["chart_row_count"] = row_count
    ctx.state["chart_group_summary"] = _summarize_groups(per_group or [])
    ctx.route = "ambiguous"


def _panel_subtitle(ax: plt.Axes, group_col: str, metric_col: str) -> None:
    """Small per-panel attribution — the big insight headline lives at the

    figure level (see _fig_headline), so each panel only needs to name its
    own metric plus the literal SQL column, for traceability back to the SQL.
    """
    ax.text(
        0.0,
        1.06,
        _humanize(metric_col),
        transform=ax.transAxes,
        fontsize=10,
        color=_INK_SECONDARY,
        va="bottom",
    )
    ax.set_title(
        f"Source: {metric_col}, grouped by {group_col}",
        fontsize=8,
        color=_INK_MUTED,
        loc="left",
    )


def _label_bars(ax: plt.Axes, container) -> None:
    for bar in container:
        height = bar.get_height()
        ax.text(
            bar.get_x() + bar.get_width() / 2,
            height,
            _compact_number(height),
            ha="center",
            va="bottom",
            fontsize=9,
            color=_INK_PRIMARY,
        )


def _draw_line_or_bar(ax: plt.Axes, chart_type: str, plotted, group_col: str, metric_col: str, color: str) -> None:
    if chart_type == "line":
        ordered = plotted.sort_values(group_col)
        x = ordered[group_col].astype(str)
        y = ordered[metric_col]
        ax.plot(
            x,
            y,
            color=color,
            linewidth=2,
            marker="o",
            markersize=5,
            markerfacecolor=color,
            markeredgecolor=_SURFACE,
            markeredgewidth=1,
        )
        ax.tick_params(axis="x", rotation=45)
        # Label selectively (first + last), never every point.
        if len(y) >= 1:
            for xi, yi in ((x.iloc[0], y.iloc[0]), (x.iloc[-1], y.iloc[-1])):
                ax.annotate(
                    _compact_number(yi),
                    (xi, yi),
                    textcoords="offset points",
                    xytext=(0, 8),
                    ha="center",
                    fontsize=9,
                    color=_INK_PRIMARY,
                )
    else:
        container = ax.bar(plotted[group_col].astype(str), plotted[metric_col], color=color, width=0.6)
        ax.tick_params(axis="x", rotation=30)
        _label_bars(ax, container)

    _style_axes(ax)
    ax.set_ylabel(_axis_label(metric_col), fontsize=9, color=_INK_MUTED)
    _panel_subtitle(ax, group_col, metric_col)


def _draw_pie(ax: plt.Axes, per_group: list[dict], group_col: str, value_col: str) -> None:
    labels = [str(g["group"]) for g in per_group]
    values = [g["sum"] or 0 for g in per_group]
    colors = [_CATEGORICAL[i % len(_CATEGORICAL)] for i in range(len(per_group))]
    ax.pie(
        values,
        labels=labels,
        autopct="%1.1f%%",
        colors=colors,
        textprops={"color": _INK_PRIMARY, "fontsize": 9},
        wedgeprops={"linewidth": 2, "edgecolor": _SURFACE},
    )
    _panel_subtitle(ax, group_col, value_col)


def _draw_stacked_bar(ax: plt.Axes, per_group: list[dict], group_col: str, value_col: str) -> None:
    bottom = 0.0
    for i, g in enumerate(per_group):
        pct = g["pct_of_total"] or 0.0
        color = _CATEGORICAL[i % len(_CATEGORICAL)]
        ax.bar(
            ["Total"],
            [pct],
            bottom=bottom,
            color=color,
            width=0.5,
            label=str(g["group"]),
            edgecolor=_SURFACE,
            linewidth=2,
        )
        # Only label a segment inline if the text will actually fit —
        # never overflow/clip it (see marks-and-anatomy.md).
        if pct >= 8:
            ax.text(
                0,
                bottom + pct / 2,
                f"{pct:.0f}%",
                ha="center",
                va="center",
                fontsize=9,
                color=_SURFACE,
                fontweight="bold",
            )
        bottom += pct
    _style_axes(ax)
    ax.set_ylabel("Share of total (%)", fontsize=9, color=_INK_MUTED)
    ax.legend(
        loc="upper left",
        bbox_to_anchor=(1.02, 1.0),
        frameon=False,
        fontsize=8,
        labelcolor=_INK_PRIMARY,
    )
    _panel_subtitle(ax, group_col, value_col)


def _fig_headline(ctx: Context, value_col: str, group_col: str) -> str:
    choice = ctx.state.get("chart_choice") or {}
    headline = choice.get("headline")
    if headline:
        return headline
    return f"{_humanize(value_col)} by {_humanize(group_col)}"


@node
async def render_chart_artifact(ctx: Context) -> None:
    chart_type = ctx.state.get("chart_type") or (ctx.state.get("chart_choice") or {}).get("chart_type")
    if not chart_type:
        ctx.state["chart_artifact_filename"] = None
        return

    stats = ctx.state.get("stats", {})
    group_col = stats.get("group_col")
    value_col = stats.get("value_col")
    count_col = stats.get("count_col")
    per_group = stats.get("per_group")
    df = records_to_df(ctx)
    headline = _fig_headline(ctx, value_col, group_col)

    # A pie/stacked bar is inherently about one metric's distribution — mixing
    # in a raw-count second panel would muddy that story, so those stay
    # single-panel. A pie with too many slices silently falls back to a
    # stacked bar instead of rendering something unreadable.
    if chart_type == "pie" and per_group and len(per_group) > _MAX_PIE_SLICES:
        chart_type = "stacked_bar"

    if chart_type in ("pie", "stacked_bar") and per_group:
        fig, ax = plt.subplots(figsize=(6.5, 4.7), facecolor=_SURFACE)
        if chart_type == "pie":
            _draw_pie(ax, per_group, group_col, value_col)
        else:
            _draw_stacked_bar(ax, per_group, group_col, value_col)
        fig.suptitle(headline, fontsize=14, fontweight="bold", color=_INK_PRIMARY, x=0.02, y=0.97, ha="left")
        fig.tight_layout(rect=(0, 0, 1, 0.90))
    else:
        # Small multiples, not a dual-axis chart: a second numeric metric
        # (e.g. `COUNT(*) AS n` alongside a SUM) gets its own panel with its
        # own y-axis, so both metrics are visible instead of just one.
        metrics = [value_col]
        if count_col and count_col != value_col and count_col in df.columns:
            metrics.append(count_col)

        fig, axes = plt.subplots(
            1, len(metrics), figsize=(6.5 * len(metrics), 4.4), facecolor=_SURFACE
        )
        if len(metrics) == 1:
            axes = [axes]

        for i, metric_col in enumerate(metrics):
            plotted = df[[group_col, metric_col]].dropna()
            color = _CATEGORICAL[i % len(_CATEGORICAL)]
            _draw_line_or_bar(axes[i], chart_type, plotted, group_col, metric_col, color)

        fig.suptitle(headline, fontsize=14, fontweight="bold", color=_INK_PRIMARY, x=0.02, y=0.97, ha="left")
        fig.tight_layout(rect=(0, 0, 1, 0.90))

    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=140, facecolor=_SURFACE)
    plt.close(fig)
    buf.seek(0)

    part = genai_types.Part.from_bytes(data=buf.getvalue(), mime_type="image/png")
    filename = f"chart_{ctx.run_id}.png"
    await ctx.save_artifact(filename, part)
    ctx.state["chart_artifact_filename"] = filename
