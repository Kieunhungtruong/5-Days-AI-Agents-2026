"""The LlmAgent nodes in the workflow: topic classification, SQL generation,
and chart-type choice.

All run in `mode="single_turn"` (explicit, even though that's already the
default for non-root workflow nodes) since they sit downstream of other
graph nodes rather than directly after START.
"""

from __future__ import annotations

from google.adk.agents import LlmAgent
from google.adk.models import Gemini
from google.genai import types

from app.nodes.schemas import ChartChoice, Classification, GeneratedSql

_MODEL_NAME = "gemini-flash-latest"
_RETRY_OPTIONS = types.HttpRetryOptions(attempts=3)


categorize_agent = LlmAgent(
    name="categorize_agent",
    mode="single_turn",
    model=Gemini(model=_MODEL_NAME, retry_options=_RETRY_OPTIONS),
    instruction=(
        "You are the request router for Zigzag, a fictional F&B chain's "
        "internal data agent. The analyst asked (in Vietnamese or English):\n"
        "{question}\n\n"
        "Classify this as 'permitted' if it is about Zigzag's business data: "
        "sales/orders, customers, stores, products, campaigns, social media "
        "buzz/mentions, or customer reviews — including comparisons, trends, "
        "and follow-up questions narrowing down an earlier data question.\n"
        "Classify it as 'denied' if it is unrelated to that data (e.g. "
        "general chit-chat, the weather, unrelated trivia, or questions about "
        "a different company).\n\n"
        "Important: requests that ask to modify or delete data (e.g. "
        "\"delete old orders\") are still 'permitted' as a topic — a separate, "
        "hard-coded safeguard downstream prevents any destructive action "
        "regardless of what you decide here. Your only job is topical "
        "relevance, not enforcing that safeguard."
    ),
    output_schema=Classification,
    output_key="classification",
)


generate_sql_agent = LlmAgent(
    name="generate_sql_agent",
    mode="single_turn",
    model=Gemini(model=_MODEL_NAME, retry_options=_RETRY_OPTIONS),
    instruction=(
        "You write exactly one read-only SQLite SELECT statement to answer "
        "the analyst's question about Zigzag's data. You must NEVER write "
        "DELETE/UPDATE/INSERT/DROP/ALTER or anything other than a single "
        "SELECT, even if asked to modify or delete data — if asked that, "
        "write a SELECT that shows the relevant rows instead.\n\n"
        "Database schema (SQLite):\n{schema_description}\n\n"
        "Region access for this analyst: {region_instruction}\n\n"
        "Question: {question}\n\n"
        "Feedback on your previous attempt, if any (address it): "
        "{sql_feedback}\n\n"
        "Return ONLY the SQL in the `sql` field, no markdown fences, no "
        "trailing semicolon. When the question is a time series (by day, "
        "week, or month), prefer grouping at the coarsest granularity that "
        "still answers the question — month or quarter over raw daily rows "
        "— unless the analyst explicitly asked for day-level detail.\n\n"
        "Whenever you GROUP BY to compare groups (regions, tiers, stores, "
        "categories, etc.), also SELECT a `COUNT(*) AS n` column alongside "
        "your aggregate — this tells downstream analysis how many "
        "underlying rows back each group's number, so it can flag "
        "groups with too little data to be a confident conclusion."
    ),
    output_schema=GeneratedSql,
    output_key="generated_sql",
)


select_chart_type_agent = LlmAgent(
    name="select_chart_type_agent",
    mode="single_turn",
    model=Gemini(model=_MODEL_NAME, retry_options=_RETRY_OPTIONS),
    instruction=(
        "Pick the best chart type for this analyst question and result "
        "shape, and write a McKinsey-deck-style insight headline for it. "
        "Only called for genuinely ambiguous cases — a single KPI number or "
        "an empty result never reach you.\n\n"
        "Question: {question}\n"
        "Result shape: grouped by `{chart_group_col}`, primary metric "
        "`{chart_value_col}`, secondary metric `{chart_count_col}` "
        "(\"none\" if there isn't one), {chart_num_groups} groups/points, "
        "{chart_row_count} rows total.\n"
        "Actual per-group numbers: {chart_group_summary}\n\n"
        "Rules of thumb for chart_type: 'line' for a trend over time (the "
        "group column is a date/month/week/quarter). 'bar' for comparing a "
        "magnitude across discrete groups (regions, tiers, stores, "
        "categories) when the question is about the raw numbers. 'pie' when "
        "the question is specifically about each group's percentage SHARE "
        "of a total and there are 5 or fewer groups. 'stacked_bar' for "
        "percentage share when there are more than 5 groups (too many "
        "slices to read as a pie).\n\n"
        "For `headline`: read the actual per-group numbers above and state "
        "the takeaway in one short sentence, e.g. 'South drives 60% of "
        "regional revenue' or 'Revenue grew steadily from 2023 to 2026' — "
        "never invent a number that isn't in the data shown."
    ),
    output_schema=ChartChoice,
    output_key="chart_choice",
)
