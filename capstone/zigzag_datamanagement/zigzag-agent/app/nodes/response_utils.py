"""Shared helper for turning a plain-text answer into a chat-visible event.

A FunctionNode that returns a bare `str` produces `Event(output=...)` with
`content=None` (see google.adk.workflow._function_node._to_event) — that's
invisible to a chat UI, which renders from `event.content`. Every leaf node
in the workflow (handle_denied, honest_error, ask_column_choice,
final_response, log_audit) needs its answer to actually show up as a chat
message, so they all wrap their text with `as_content()` instead of
returning it bare.
"""

from __future__ import annotations

from google.genai import types


def as_content(text: str) -> types.Content:
    return types.Content(role="model", parts=[types.Part.from_text(text=text)])
