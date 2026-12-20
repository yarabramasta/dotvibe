#!/usr/bin/env python3
"""Refuse memory calls that would cross a scope boundary.

Runs as a `pre_tool` hook matched to memory tooling. Only two things are ever
denied: a store-management operation (adding, moving or resetting projects,
which is how a checkout would try to reach another scope) and a scope argument
that is empty, a wildcard, another repository's scope, or an unapproved shared
scope. Everything else passes, so normal use is never blocked by this hook.
"""

from __future__ import annotations

import json
import shlex
import sys
from pathlib import Path

# Never leave bytecode inside the plugin directory we are loaded from.
sys.dont_write_bytecode = True

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "memory"))

import dv_memory

MEMORY_TOOLS = frozenset(
    {
        "search_notes",
        "read_note",
        "write_note",
        "build_context",
        "recent_activity",
        "continue_conversation",
        "list_notes",
    }
)
PROJECT_COMMANDS = frozenset(
    {"add", "remove", "move", "reset", "default", "sync-setup"}
)
PROJECT_RUNNERS = frozenset({"basic-memory", "bm"})


def _is_memory_tool(name: str) -> bool:
    lowered = name.lower()
    if lowered in MEMORY_TOOLS:
        return True

    return any(
        marker in lowered
        for marker in ("basic-memory", "basic_memory", "dv-memory", "dv_memory")
    )


def _project_command(command: str) -> str:
    """The store-management verb a shell command runs, if any."""
    try:
        words = shlex.split(command)
    except ValueError:
        words = command.split()
    if not words:
        return ""

    runner = next(
        (
            index
            for index, word in enumerate(words)
            if Path(word).name in PROJECT_RUNNERS
        ),
        None,
    )
    if runner is None:
        return ""
    tail = [Path(word).name for word in words[runner + 1 : runner + 3]]
    if tail[:1] == ["reset"]:
        return "reset"
    if tail[:1] == ["project"] and len(tail) > 1 and tail[1] in PROJECT_COMMANDS:
        return f"project {tail[1]}"

    return ""


def _refusal(tool_name: str, tool_input: dict, cwd: str) -> str:
    lowered = tool_name.lower()
    command = tool_input.get("command")
    if isinstance(command, str):
        verb = _project_command(command)
        if verb:
            return f"{verb} is a store-management operation; scopes are never created from a checkout"

    if not _is_memory_tool(lowered):
        return ""

    for key in ("scope", "project", "permanent"):
        value = tool_input.get(key)
        if value is None:
            continue
        if not isinstance(value, str):
            return f"{key} must be a plain string"
        if key == "scope":
            problem = dv_memory.guard(
                value, "write" if "write" in lowered else "read", cwd=cwd
            )
            if problem:
                return problem
        elif not value.strip():
            return f"{key} must name a scope, not empty"

    return ""


def main() -> int:
    try:
        payload = json.load(sys.stdin)
    except (json.JSONDecodeError, OSError):
        return 0
    if not isinstance(payload, dict):
        return 0

    tool_name = str(payload.get("tool_name") or "")
    tool_input = payload.get("tool_input")
    if not isinstance(tool_input, dict):
        return 0

    cwd = str(payload.get("cwd") or ".")
    try:
        reason = _refusal(tool_name, tool_input, cwd)
    except dv_memory.ScopeError as exc:
        reason = str(exc)
    if not reason:
        return 0

    print(json.dumps({"decision": "deny", "reason": reason}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
