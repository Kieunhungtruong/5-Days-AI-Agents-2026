"""Entry nodes: capture the question + role, then route permitted vs denied."""

from __future__ import annotations

from google.adk.agents import Context
from google.adk.workflow import node
from google.genai import types

from app.nodes.response_utils import as_content
from config.roles import get_current_role, get_role_config
from utils.db import get_schema_description


def _region_instruction(regions: list[str] | None) -> str:
    if regions is None:
        return "ALL regions — no restriction."
    return (
        f"RESTRICTED to {', '.join(regions)} only. Your SELECT must expose a "
        "`region` column (join stores or customers as needed) — a "
        "`WHERE region IN (...)` filter is appended automatically downstream "
        "and will error out if no `region` column is present."
    )


@node
def save_query(ctx: Context, node_input: str) -> None:
    """Captures the question and resolves the caller's role for this run."""
    role = get_current_role()
    role_cfg = get_role_config(role)

    ctx.state["question"] = node_input
    ctx.state["role"] = role
    ctx.state["role_regions"] = role_cfg["regions"]
    ctx.state["pii_allowed"] = role_cfg["pii"]
    ctx.state["schema_description"] = get_schema_description()
    ctx.state["region_instruction"] = _region_instruction(role_cfg["regions"])
    ctx.state["sql_feedback"] = "None yet — this is the first attempt."
    ctx.state["sql_retry_count"] = 0
    ctx.state["aggregate_retry_count"] = 0
    ctx.state["denied"] = False


@node
def route_inquiry(ctx: Context) -> None:
    """Reads categorize_agent's structured verdict and picks a branch."""
    classification = ctx.state.get("classification") or {}
    verdict = classification.get("classification", "denied")
    if verdict not in ("permitted", "denied"):
        verdict = "denied"
    ctx.state["classification_reason"] = classification.get("reason", "")
    ctx.route = verdict


@node
def handle_denied(ctx: Context) -> types.Content:
    reason = ctx.state.get("classification_reason", "")
    message = (
        "I can only help with questions about Zigzag's sales, customers, "
        "stores, products, campaigns, social buzz, or reviews data."
    )
    if reason:
        message += f" ({reason})"
    ctx.state["denied"] = True
    ctx.state["final_answer"] = message
    return as_content(message)
