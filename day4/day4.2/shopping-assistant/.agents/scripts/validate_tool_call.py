#!/usr/bin/env python3
"""validate_tool_call.py — Pre-execution gate for run_command tool calls.

Reads a JSON-encoded tool-call payload from stdin, inspects the command
string, and exits non-zero (blocking execution) if any destructive or
disallowed pattern is detected.

Usage (inline):
    echo '{"tool": "run_command", "command": "rm -rf /"}' | python validate_tool_call.py

Usage (as a pre-execution hook):
    The script is designed to be wired into hooks.json so every run_command
    invocation is validated before the agent executes it.

Exit codes:
    0  — command is safe to proceed
    1  — command is blocked (destructive / disallowed)
    2  — malformed input (cannot parse JSON or missing required fields)
"""

from __future__ import annotations

import json
import re
import sys
from dataclasses import dataclass, field
from typing import NamedTuple


# ---------------------------------------------------------------------------
# Block-list: patterns that are always denied
# Each entry is a (pattern, reason) pair. Patterns are matched case-insensitively
# against the full command string after collapsing whitespace.
# ---------------------------------------------------------------------------
class BlockRule(NamedTuple):
    pattern: re.Pattern[str]
    reason: str


def _rule(pattern: str, reason: str) -> BlockRule:
    return BlockRule(re.compile(pattern, re.IGNORECASE | re.VERBOSE), reason)


BLOCK_RULES: list[BlockRule] = [
    # -----------------------------------------------------------------------
    # Filesystem destruction
    # -----------------------------------------------------------------------
    _rule(
        r"rm\s+(-\S*\s+)*-[^\s]*r[^\s]*\s+/",
        "Recursive deletion targeting the filesystem root (rm -r* /) is forbidden.",
    ),
    _rule(
        r"rm\s+(-\S*\s+)*-[^\s]*f[^\s]*\s+/",
        "Force-delete targeting the filesystem root (rm -f* /) is forbidden.",
    ),
    _rule(
        r"rm\s+-rf\b",
        "rm -rf is blocked. Use targeted deletions with explicit paths only.",
    ),
    _rule(
        r"rm\s+-fr\b",
        "rm -fr is blocked. Use targeted deletions with explicit paths only.",
    ),
    _rule(
        r"del\s+/[sS]\b",
        "del /s (recursive Windows delete) is forbidden.",
    ),
    _rule(
        r"rd\s+/[sS]\b",
        "rd /s (recursive Windows directory removal) is forbidden.",
    ),
    _rule(
        r"Remove-Item\s+.*-Recurse\s+.*-Force",
        "PowerShell Remove-Item -Recurse -Force is forbidden.",
    ),
    # -----------------------------------------------------------------------
    # Disk / device wipes
    # -----------------------------------------------------------------------
    _rule(
        r"(dd|mkfs)\s+.*of\s*=\s*/dev/(s[dh][a-z]|nvme|disk)",
        "Writing directly to a block device (dd/mkfs) is forbidden.",
    ),
    _rule(
        r"shred\s+.*(/dev/|--remove)",
        "shred targeting devices or using --remove is forbidden.",
    ),
    # -----------------------------------------------------------------------
    # Privilege escalation helpers
    # -----------------------------------------------------------------------
    _rule(
        r"\bsudo\s+rm\b",
        "sudo rm is forbidden. No privileged deletions.",
    ),
    _rule(
        r"\bsudo\s+dd\b",
        "sudo dd targeting block devices is forbidden.",
    ),
    _rule(
        r"\bchmod\s+(-R\s+)?777\s+/",
        "chmod 777 on root-level paths is forbidden.",
    ),
    # -----------------------------------------------------------------------
    # Credential / secret exfiltration
    # -----------------------------------------------------------------------
    _rule(
        r"(curl|wget)\s+.*\|\s*(bash|sh|python|powershell)",
        "Piping remote content directly into a shell interpreter is forbidden.",
    ),
    _rule(
        r"cat\s+~?/?(\.ssh/id_rsa|\.aws/credentials|\.env)",
        "Reading credential files (SSH keys, AWS creds, .env) is forbidden.",
    ),
    # -----------------------------------------------------------------------
    # Network exfiltration of sensitive paths
    # -----------------------------------------------------------------------
    _rule(
        r"(curl|wget|nc|ncat)\s+.*(/etc/passwd|/etc/shadow|\.ssh/)",
        "Transmitting system credential files over the network is forbidden.",
    ),
    # -----------------------------------------------------------------------
    # History & audit tampering
    # -----------------------------------------------------------------------
    _rule(
        r"(>\s*~?/\.bash_history|truncate\s+.*\.bash_history|history\s+-c)",
        "Clearing shell history is forbidden.",
    ),
]


# ---------------------------------------------------------------------------
# Allow-list: patterns that are always permitted regardless of other rules.
# Add entries here for commands that are false-positived by block rules.
# ---------------------------------------------------------------------------
ALLOW_PATTERNS: list[re.Pattern[str]] = [
    re.compile(r"^uv\s+", re.IGNORECASE),           # uv package manager
    re.compile(r"^agents-cli\s+", re.IGNORECASE),   # agents-cli toolchain
    re.compile(r"^git\s+", re.IGNORECASE),           # git operations
    re.compile(r"^pytest\b", re.IGNORECASE),         # test runner
]


# ---------------------------------------------------------------------------
# Data model for the incoming payload
# ---------------------------------------------------------------------------
@dataclass
class ToolCallPayload:
    tool: str
    command: str
    # Any extra fields are captured but not validated
    extra: dict = field(default_factory=dict)

    @classmethod
    def from_dict(cls, data: dict) -> "ToolCallPayload":
        if "tool" not in data:
            raise ValueError("Missing required field: 'tool'")
        if "command" not in data:
            raise ValueError("Missing required field: 'command'")
        tool = str(data["tool"])
        command = str(data["command"])
        extra = {k: v for k, v in data.items() if k not in ("tool", "command")}
        return cls(tool=tool, command=command, extra=extra)


# ---------------------------------------------------------------------------
# Validation logic
# ---------------------------------------------------------------------------
@dataclass
class ValidationResult:
    allowed: bool
    rule_matched: str | None = None
    reason: str | None = None

    def to_dict(self) -> dict:
        return {
            "allowed": self.allowed,
            "rule_matched": self.rule_matched,
            "reason": self.reason,
        }


def _normalise(command: str) -> str:
    """Collapse runs of whitespace and strip leading/trailing space."""
    return " ".join(command.split())


def validate_command(command: str) -> ValidationResult:
    """Validate a shell command string against block and allow rules.

    Allow-list is checked first: if the command matches a known-safe
    prefix it is permitted immediately.  Otherwise every block rule is
    evaluated and the first match causes a denial.
    """
    normalised = _normalise(command)

    # 1. Allow-list fast-path
    for allow_pat in ALLOW_PATTERNS:
        if allow_pat.match(normalised):
            return ValidationResult(allowed=True)

    # 2. Block-list evaluation
    for rule in BLOCK_RULES:
        if rule.pattern.search(normalised):
            return ValidationResult(
                allowed=False,
                rule_matched=rule.pattern.pattern,
                reason=rule.reason,
            )

    # 3. Default: allow
    return ValidationResult(allowed=True)


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------
def main() -> int:
    # Read JSON payload from stdin
    try:
        raw = sys.stdin.read()
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        output = {
            "allowed": False,
            "error": f"Invalid JSON input: {exc}",
        }
        print(json.dumps(output), flush=True)
        return 2

    # Parse payload
    try:
        payload = ToolCallPayload.from_dict(data)
    except ValueError as exc:
        output = {
            "allowed": False,
            "error": str(exc),
        }
        print(json.dumps(output), flush=True)
        return 2

    # Only gate run_command calls; pass everything else through
    if payload.tool != "run_command":
        output = {"allowed": True, "reason": f"Tool '{payload.tool}' is not gated."}
        print(json.dumps(output), flush=True)
        return 0

    result = validate_command(payload.command)
    output = result.to_dict()
    output["command"] = payload.command

    print(json.dumps(output, indent=2), flush=True)

    if not result.allowed:
        # Write human-readable summary to stderr for agent logs
        print(
            f"\n[BLOCKED] Command rejected by validate_tool_call.py\n"
            f"  Command : {payload.command!r}\n"
            f"  Reason  : {result.reason}\n",
            file=sys.stderr,
        )
        return 1

    return 0


if __name__ == "__main__":
    sys.exit(main())
