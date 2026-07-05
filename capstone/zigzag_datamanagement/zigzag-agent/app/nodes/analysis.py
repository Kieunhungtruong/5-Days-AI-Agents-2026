"""All numbers come from pandas here - the LLM never computes or invents one.

compute_stats picks a "group" column (first non-numeric column), a "count"
column (if the SQL provided one, e.g. `COUNT(*) AS n`), and a "value"
column (the first remaining numeric column) from whatever
generate_sql_agent's SELECT returned, then computes per-group or overall
descriptive stats. check_data_quality turns those stats (+ the raw rows)
into explicit warnings: small samples, missing data, outliers, and
zero-row results.
"""

from __future__ import annotations

import re

import pandas as pd
from google.adk.agents import Context
from google.adk.workflow import node

from app.nodes.constants import MISSING_DATA_THRESHOLD, SMALL_SAMPLE_THRESHOLD

_COUNT_COL_RE = re.compile(r"^(n|count|cnt|num_\w+|\w+_count)$", re.IGNORECASE)
_ID_COL_RE = re.compile(r"(^id$|_id$)", re.IGNORECASE)


def _pick_value_col(
    df: pd.DataFrame, numeric_cols: list[str], count_col: str | None
) -> str | None:
    """Picks the numeric column that's actually the metric of interest.

    Excludes id-like columns (store_id, customer_id, ...) - a raw key is
    never the thing being measured. Prefers float-typed columns (SUM/AVG
    of a REAL column, e.g. money) over integer-typed ones (ids, raw
    quantities), since aggregates in this schema are floats and ids/counts
    are ints. Falls back to the COUNT column itself when it's the only
    numeric value at all (e.g. "how many orders per channel").
    """
    candidates = [
        c for c in numeric_cols if c != count_col and not _ID_COL_RE.search(c)
    ]
    if not candidates:
        candidates = [c for c in numeric_cols if c != count_col]
    float_candidates = [c for c in candidates if pd.api.types.is_float_dtype(df[c])]
    ranked = float_candidates or candidates
    if ranked:
        return ranked[0]
    return count_col


def records_to_df(ctx: Context) -> pd.DataFrame:
    columns = ctx.state.get("result_columns", [])
    records = ctx.state.get("result_records", [])
    if not records:
        return pd.DataFrame(columns=columns)
    return pd.DataFrame.from_records(records, columns=columns)


@node
def compute_stats(ctx: Context) -> None:
    df = records_to_df(ctx)
    stats: dict = {"row_count": len(df)}

    if df.empty:
        ctx.state["stats"] = stats
        return

    numeric_cols = [c for c in df.columns if pd.api.types.is_numeric_dtype(df[c])]
    non_numeric_cols = [c for c in df.columns if c not in numeric_cols]

    # A column like `COUNT(*) AS n` tells us the true number of underlying
    # rows behind each already-aggregated group - without it, once the SQL
    # has done a GROUP BY, every group is exactly one result row and
    # counting rows-per-group would always say "1", which is meaningless.
    count_col = next((c for c in numeric_cols if _COUNT_COL_RE.match(c)), None)

    group_col = non_numeric_cols[0] if non_numeric_cols else None
    value_col = _pick_value_col(df, numeric_cols, count_col)
    stats["group_col"] = group_col
    stats["value_col"] = value_col
    stats["count_col"] = count_col

    if group_col and value_col and len(df) > 1:
        # Trustworthy per-group sample size requires either an explicit
        # COUNT column from the SQL, or genuinely repeated raw rows per
        # group (no GROUP BY happened, so counting rows is valid).
        raw_rows_repeat = len(df) > df[group_col].nunique()
        has_trustworthy_count = bool(count_col) or raw_rows_repeat

        total = df[value_col].sum()
        per_group = []
        for name, gdf in df.groupby(group_col):
            value_series = gdf[value_col]
            g_sum = value_series.sum()
            if count_col:
                sample_size = int(gdf[count_col].sum())
            elif raw_rows_repeat:
                sample_size = int(value_series.count())
            else:
                sample_size = None
            per_group.append(
                {
                    "group": name,
                    "count": sample_size,
                    "sum": float(g_sum) if pd.notna(g_sum) else None,
                    "mean": float(value_series.mean()) if value_series.count() else None,
                    "median": float(value_series.median()) if value_series.count() else None,
                    "min": float(value_series.min()) if value_series.count() else None,
                    "max": float(value_series.max()) if value_series.count() else None,
                    "pct_of_total": float(g_sum / total * 100) if total else None,
                }
            )
        stats["per_group"] = per_group
        stats["has_trustworthy_count"] = has_trustworthy_count
    elif value_col:
        series = df[value_col].dropna()
        if len(series):
            stats["overall"] = {
                "count": int(series.count()),
                "sum": float(series.sum()),
                "mean": float(series.mean()),
                "median": float(series.median()),
                "min": float(series.min()),
                "max": float(series.max()),
            }

    ctx.state["stats"] = stats


@node
def check_data_quality(ctx: Context) -> None:
    df = records_to_df(ctx)
    warnings: list[str] = []

    if df.empty:
        ctx.state["no_data"] = True
        ctx.state["warnings"] = ["No data matches this question."]
        return

    ctx.state["no_data"] = False
    stats = ctx.state.get("stats", {})

    if stats.get("has_trustworthy_count"):
        for group in stats.get("per_group", []):
            if group["count"] is not None and group["count"] < SMALL_SAMPLE_THRESHOLD:
                warnings.append(
                    f"Group '{group['group']}' only has {group['count']} "
                    "record(s) - not enough data for a confident conclusion."
                )

    value_col = stats.get("value_col")
    if value_col and value_col in df.columns:
        null_pct = df[value_col].isna().mean()
        if null_pct > MISSING_DATA_THRESHOLD:
            warnings.append(
                f"{null_pct:.0%} of rows are missing '{value_col}' - the "
                "result may be incomplete."
            )

        series = df[value_col].dropna()
        if len(series) >= 4:
            q1, q3 = series.quantile(0.25), series.quantile(0.75)
            iqr = q3 - q1
            lower, upper = q1 - 1.5 * iqr, q3 + 1.5 * iqr
            outliers = series[(series < lower) | (series > upper)]
            if len(outliers) > 0:
                mean_v, median_v = series.mean(), series.median()
                warnings.append(
                    f"{len(outliers)} outlier value(s) detected in "
                    f"'{value_col}' - mean is {mean_v:,.0f} but median is "
                    f"{median_v:,.0f}; the mean is being pulled by outliers, "
                    "see the median for reference."
                )

    if ctx.state.get("truncated"):
        warnings.append(f"Result truncated: {ctx.state.get('truncated_reason', '')}")

    ctx.state["warnings"] = warnings
