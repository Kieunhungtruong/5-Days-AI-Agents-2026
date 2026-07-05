"""Structured output schemas for the workflow's LlmAgent nodes."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class Classification(BaseModel):
    classification: Literal["permitted", "denied"] = Field(
        description=(
            "'permitted' if the question is about Zigzag's business data "
            "(sales, customers, stores, products, campaigns, social buzz, "
            "reviews); 'denied' if it is unrelated to that data."
        )
    )
    reason: str = Field(description="One short sentence explaining the verdict.")


class GeneratedSql(BaseModel):
    sql: str = Field(
        description="Exactly one read-only SQLite SELECT statement, no trailing semicolon."
    )


class ChartChoice(BaseModel):
    chart_type: Literal["line", "bar", "pie", "stacked_bar"] = Field(
        description=(
            "'line' for a trend over time; 'bar' for comparing a magnitude "
            "across discrete groups; 'pie' for each group's percentage share "
            "of a total when there are few groups; 'stacked_bar' for "
            "percentage share when there are many groups (a pie would be "
            "unreadable with more than ~5 slices)."
        )
    )
    reason: str = Field(description="One short sentence explaining the choice.")
    headline: str = Field(
        description=(
            "A short (under 12 words), insight-style chart title stating the "
            "takeaway, McKinsey-deck style — e.g. 'South drives 60% of "
            "regional revenue', not a generic 'Revenue by Region'. Must be "
            "a factual read of the actual numbers, never invented."
        )
    )
