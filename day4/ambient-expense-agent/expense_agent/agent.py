import base64
import json
import re
from typing import Any
from pydantic import BaseModel

from google.adk.workflow import Workflow, node, Edge, START
from google.adk.events import Event, RequestInput
from google.adk.agents import LlmAgent, Context
from google.adk.apps.app import App
from google.genai import types

from expense_agent.config import EXPENSE_APPROVAL_THRESHOLD, MODEL_NAME


class Expense(BaseModel):
    amount: float
    submitter: str
    category: str
    description: str
    date: str


class RiskReview(BaseModel):
    risk_factors: str
    is_risky: bool


@node
def parse_expense(ctx: Context, node_input: types.Content | dict | str) -> Event:
    """Parses incoming JSON event or Pub/Sub payload."""
    data: dict[str, Any] = {}
    if isinstance(node_input, types.Content):
        text = node_input.parts[0].text
        try:
            data = json.loads(text)
        except Exception:
            data = {"data": text}
    elif isinstance(node_input, str):
        try:
            data = json.loads(node_input)
        except Exception:
            data = {"data": node_input}
    elif isinstance(node_input, dict):
        data = node_input
    else:
        data = {"data": str(node_input)}

    inner_data = data.get("data", data)

    # Handle base64 encoded Pub/Sub messages
    if isinstance(inner_data, str):
        try:
            inner_data = json.loads(base64.b64decode(inner_data).decode("utf-8"))
        except Exception:
            try:
                inner_data = json.loads(inner_data)
            except Exception:
                pass

    if isinstance(inner_data, dict):
        expense = Expense(**inner_data)
    else:
        expense = Expense(
            amount=999.0,
            submitter="Unknown",
            category="Unknown",
            description=str(inner_data),
            date="Unknown"
        )

    # Route based on threshold
    expense_dict = expense.model_dump()
    if expense.amount < EXPENSE_APPROVAL_THRESHOLD:
        return Event(output=expense_dict, route="auto_approve", state={"expense": expense_dict})
    else:
        # Pass to security checkpoint first
        return Event(output=expense_dict, route="review", state={"expense": expense_dict})


@node
def record_auto_approve(ctx: Context, node_input: dict) -> Event:
    """Instantly approves expenses under the threshold."""
    expense = ctx.state.get("expense", node_input)
    return Event(output={"status": "auto_approved", "expense": expense})


@node
def security_checkpoint(ctx: Context, node_input: dict) -> Event:
    """Scrubs PII and checks for prompt injection before LLM review."""
    expense_dict = ctx.state.get("expense", node_input)
    description = expense_dict.get("description", "")
    
    redacted_categories = []
    
    # 1. Scrub SSN (XXX-XX-XXXX)
    ssn_pattern = r'\b\d{3}-\d{2}-\d{4}\b'
    if re.search(ssn_pattern, description):
        description = re.sub(ssn_pattern, "[REDACTED_SSN]", description)
        redacted_categories.append("SSN")
        
    # 2. Scrub CC (16 digits)
    cc_pattern = r'\b(?:\d{4}[ -]?){3}\d{4}\b'
    if re.search(cc_pattern, description):
        description = re.sub(cc_pattern, "[REDACTED_CC]", description)
        redacted_categories.append("CreditCard")
            
    expense_dict["description"] = description
    ctx.state["expense"] = expense_dict
    
    # 3. Defend against prompt injection (heuristic)
    injection_keywords = ["ignore previous", "auto-approve", "bypass", "system prompt", "forget instructions"]
    desc_lower = description.lower()
    is_injection = any(kw in desc_lower for kw in injection_keywords)
    
    if is_injection:
        ctx.state["security_flag"] = "PROMPT_INJECTION_DETECTED"
        mock_risk = RiskReview(risk_factors="PROMPT INJECTION DETECTED. Bypassed LLM.", is_risky=True)
        return Event(output=mock_risk, route="security_escalation")
        
    # If clean, pass to LLM
    prompt = f"Review the following expense: {json.dumps(expense_dict)}"
    return Event(output=prompt, route="clean")


risk_reviewer = LlmAgent(
    name="risk_reviewer",
    model=MODEL_NAME,
    instruction="Review the expense for risk factors (like unusually high amounts, odd categories, etc). Return a structured risk review.",
    output_schema=RiskReview,
    output_key="risk_review"
)


@node
async def human_approval(ctx: Context, node_input: RiskReview) -> Any:
    """Pauses for human approval when risk is flagged."""
    expense = ctx.state.get("expense", {})
    
    if not ctx.resume_inputs:
        security_flag = ctx.state.get("security_flag")
        if security_flag:
            msg = f"SECURITY ALERT ({security_flag})! Expense from {expense.get('submitter', 'Unknown')} for ${expense.get('amount', 0)}. Risk factors: {node_input.risk_factors}. Approve or Reject?"
        else:
            msg = f"Alert! Expense from {expense.get('submitter', 'Unknown')} for ${expense.get('amount', 0)}. Risk factors: {node_input.risk_factors}. Approve or Reject?"
        yield RequestInput(interrupt_id="approval_decision", message=msg)
        return
        
    decision = str(ctx.resume_inputs.get("approval_decision", "")).lower()
    
    if "approve" in decision or "yes" in decision or "y" in decision:
        status = "manual_approved"
    else:
        status = "rejected"
        
    yield Event(output={
        "status": status,
        "expense": expense,
        "risk_review": node_input.model_dump(),
        "decision": decision
    })


root_agent = Workflow(
    name="ambient_expense_workflow",
    edges=[
        Edge(from_node=START, to_node=parse_expense),
        Edge(from_node=parse_expense, to_node=record_auto_approve, route="auto_approve"),
        Edge(from_node=parse_expense, to_node=security_checkpoint, route="review"),
        Edge(from_node=security_checkpoint, to_node=risk_reviewer, route="clean"),
        Edge(from_node=security_checkpoint, to_node=human_approval, route="security_escalation"),
        Edge(from_node=risk_reviewer, to_node=human_approval),
    ],
    description="An ambient agent that auto-approves small expenses and routes large ones for risk review and human approval."
)

app = App(
    root_agent=root_agent,
    name="expense_agent",
)
