"""Regression test for the leaf-node -> log_audit wiring, run through the

real ADK Workflow engine (not the FakeCtx harness used elsewhere) — this
class of bug only shows up through the real output -> node_input
propagation between graph nodes, which FakeCtx bypasses entirely.

Once, `log_audit` declared `node_input: types.Content`. Every predecessor
(final_response, handle_denied, honest_error, ask_column_choice) returns
`types.Content`, which ADK's FunctionNode wraps as `Event(content=data)`
*without* setting `Event.output` — and only `output`, not `content`,
propagates as the next node's `node_input`. So `node_input` arrived as
`None`, and typing it as `Content` made ADK's parameter coercion raise a
pydantic ValidationError ("Input should be a valid dictionary ... input_
value=None"). The chat UI never got a response as a result. Fixed by
having `log_audit` take no `node_input` at all and read the answer from
session state instead. No LLM calls — both nodes here are plain functions.
"""

from __future__ import annotations

from google.adk.runners import InMemoryRunner
from google.adk.workflow import Workflow
from google.genai import types

from app.nodes.intake import handle_denied
from app.nodes.respond import final_response, log_audit

_DUMMY_MESSAGE = types.Content(role="user", parts=[types.Part.from_text(text="dummy")])


def test_final_response_to_log_audit_produces_chat_content() -> None:
    wf = Workflow(name="test_final", edges=[("START", final_response, log_audit)])
    runner = InMemoryRunner(agent=wf, app_name="t1")
    session = runner.session_service.create_session_sync(
        user_id="u",
        app_name="t1",
        state={
            "raw_sql": "SELECT 1",
            "stats": {},
            "warnings": [],
            "no_data": True,
            "role": "hq_analyst",
            "question": "test q",
            "denied": False,
        },
    )

    events = list(runner.run(new_message=_DUMMY_MESSAGE, user_id="u", session_id=session.id))
    assert events, "expected at least one event"
    for event in events:
        assert event.error_message is None, f"unexpected error: {event.error_message}"

    final_texts = [
        "".join(p.text for p in e.content.parts if p.text)
        for e in events
        if e.content and e.content.parts
    ]
    assert final_texts, "no event carried chat-visible content"
    assert "No data matches this question." in final_texts[-1]


def test_handle_denied_to_log_audit_produces_chat_content() -> None:
    wf = Workflow(name="test_denied", edges=[("START", handle_denied, log_audit)])
    runner = InMemoryRunner(agent=wf, app_name="t2")
    session = runner.session_service.create_session_sync(
        user_id="u",
        app_name="t2",
        state={"classification_reason": "off topic", "role": "hq_analyst", "question": "weather?"},
    )

    events = list(runner.run(new_message=_DUMMY_MESSAGE, user_id="u", session_id=session.id))
    for event in events:
        assert event.error_message is None, f"unexpected error: {event.error_message}"

    final_texts = [
        "".join(p.text for p in e.content.parts if p.text)
        for e in events
        if e.content and e.content.parts
    ]
    assert final_texts, "no event carried chat-visible content"
    assert "off topic" in final_texts[-1]
