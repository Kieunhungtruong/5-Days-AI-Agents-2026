"""Generate populated eval traces by running the local expense agent workflow.

Unlike `agents-cli eval generate` (which needs a GCP/Vertex project and has
no way to answer the workflow's human-approval interrupt), this script drives
the agent directly through google.adk.runners.Runner, auto-approves any
human-in-the-loop pause it hits, and writes output compatible with
`agents-cli eval grade` (a vertexai EvaluationDataset of EvalCase objects).
"""

from __future__ import annotations

import argparse
import asyncio
import json
from pathlib import Path

from dotenv import load_dotenv
from google.adk.runners import Runner
from google.adk.sessions import InMemorySessionService
from google.genai import types as genai_types

load_dotenv()

from expense_agent.agent import app as adk_app  # noqa: E402

_DEFAULT_DATASET = Path("tests/eval/datasets/basic-dataset.json")
_DEFAULT_OUTPUT_DIR = Path("artifacts/traces")
_AUTO_APPROVE_RESPONSE = {"result": "approve"}
_MAX_RESUME_TURNS = 5


def _collect_pending(events: list) -> list[tuple[str, str]]:
    """Returns (interrupt_id, function_name) pairs for paused HITL calls."""
    pending = []
    for event in events:
        lr_ids = getattr(event, "long_running_tool_ids", None)
        content = getattr(event, "content", None)
        if not lr_ids or not content or not content.parts:
            continue
        for part in content.parts:
            fc = part.function_call
            if fc and fc.id in lr_ids:
                pending.append((fc.id, fc.name))
    return pending


async def _run_case(case: dict) -> tuple[list, dict]:
    """Runs one eval case end-to-end, auto-approving any human review.

    Returns (all_events, final_session_state).
    """
    session_service = InMemorySessionService()
    runner = Runner(app=adk_app, session_service=session_service)
    session = await session_service.create_session(
        app_name=adk_app.name, user_id="eval-runner"
    )

    prompt_text = case["prompt"]["parts"][0]["text"]
    next_message = genai_types.Content(
        role="user", parts=[genai_types.Part(text=prompt_text)]
    )
    resume_invocation_id = None
    all_events: list = []

    for _ in range(_MAX_RESUME_TURNS):
        turn_events = []
        invocation_id = None
        async for event in runner.run_async(
            user_id="eval-runner",
            session_id=session.id,
            new_message=next_message,
            invocation_id=resume_invocation_id,
        ):
            turn_events.append(event)
            if getattr(event, "invocation_id", None):
                invocation_id = event.invocation_id
        all_events.extend(turn_events)

        pending = _collect_pending(turn_events)
        if not pending:
            break

        next_message = genai_types.Content(
            role="user",
            parts=[
                genai_types.Part(
                    function_response=genai_types.FunctionResponse(
                        id=fc_id, name=fc_name, response=_AUTO_APPROVE_RESPONSE
                    )
                )
                for fc_id, fc_name in pending
            ],
        )
        resume_invocation_id = invocation_id

    final_session = await session_service.get_session(
        app_name=adk_app.name, user_id="eval-runner", session_id=session.id
    )
    return all_events, final_session.state


def _final_output(events: list) -> dict | None:
    for event in reversed(events):
        if event.output is not None:
            return event.output
    return None


def _to_jsonable(value):
    """Recursively converts pydantic models to plain dicts for json.dumps."""
    if hasattr(value, "model_dump"):
        return _to_jsonable(value.model_dump())
    if isinstance(value, dict):
        return {k: _to_jsonable(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_to_jsonable(v) for v in value]
    return value


def _build_trace_case(case: dict, events: list, final_state: dict) -> dict:
    final_output = _to_jsonable(_final_output(events))
    expense = final_state.get("expense", {})
    security_flag = final_state.get("security_flag")

    if isinstance(final_output, dict) and "status" in final_output:
        route_taken = "auto_approve"
    elif security_flag:
        route_taken = "security_escalation"
    else:
        route_taken = "review"

    summary_text = json.dumps(
        {
            "route_taken": route_taken,
            "final_output": final_output,
            "redacted_description": expense.get("description"),
            "security_flag": security_flag,
        }
    )

    return {
        "eval_case_id": case.get("eval_case_id"),
        "prompt": case.get("prompt"),
        "responses": [
            {"response": {"role": "model", "parts": [{"text": summary_text}]}}
        ],
        "custom_trace_metadata": {
            "expected_route": case.get("expected_route"),
            "expected_security": case.get("expected_security"),
            "route_taken": route_taken,
            "llm_bypassed": bool(security_flag),
            "security_flag": security_flag,
            "redacted_description": expense.get("description"),
            "final_output": final_output,
        },
    }


async def _main(dataset_path: Path, output_path: Path) -> None:
    data = json.loads(dataset_path.read_text(encoding="utf-8"))
    cases = data.get("eval_cases") or []
    print(f"[generate-traces] loaded {len(cases)} eval case(s) from {dataset_path}")

    trace_cases = []
    for i, case in enumerate(cases):
        print(
            f"[generate-traces] running case {i + 1}/{len(cases)}: "
            f"{case.get('eval_case_id')}"
        )
        events, final_state = await _run_case(case)
        trace_cases.append(_build_trace_case(case, events, final_state))

    from vertexai._genai.types.common import EvalCase, EvaluationDataset

    dataset = EvaluationDataset(
        eval_cases=[EvalCase.model_validate(c) for c in trace_cases]
    )
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(
        dataset.model_dump_json(indent=2, exclude_none=True), encoding="utf-8"
    )
    print(f"[generate-traces] wrote {output_path}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", type=Path, default=_DEFAULT_DATASET)
    parser.add_argument("--output", type=Path, default=None)
    args = parser.parse_args()

    output_path = args.output
    if output_path is None:
        import datetime

        _DEFAULT_OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
        ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
        output_path = _DEFAULT_OUTPUT_DIR / f"traces_{ts}.json"

    asyncio.run(_main(args.dataset, output_path))


if __name__ == "__main__":
    main()
