#!/usr/bin/env python3
"""Nudge the model toward `cymbal` when it is about to grep for code.

Vibe sends a `pre_tool` payload on stdin with `tool_name` (possibly qualified,
e.g. `file_system.bash`), `tool_input` and `cwd`. `cymbal hook nudge` reads a
command, so this normalizes the tool name to its leaf, rebuilds the shell
command from `tool_input`, and forwards `{tool_name, tool_input, cwd}`.

`cymbal hook nudge --format=json` answers `{command, suggest, why, tool}` — not
a ready-made message — so the system message is composed here.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys

TIMEOUT_S = 3

# Vibe publishes model-facing aliases that differ from the qualified tool name.
_TOOL_LEAVES = {
    "read_file": "read_file",
    "file_system.read_file": "read_file",
    "bash": "bash",
    "file_system.bash": "bash",
    "process_start": "process_start",
    "process.start": "process_start",
}

# tool_input keys that carry the thing the model actually searched for.
_COMMAND_KEYS = ("command", "cmd", "script")


def _leaf(tool_name: str) -> str:
    # strip the MCP/server prefix before the dot: file_system.bash -> bash
    return tool_name.rsplit(".", 1)[-1]


def _nudge_input(tool_name: str, tool_input: dict) -> dict:
    """The payload `cymbal hook nudge` understands for this tool call."""
    for key in _COMMAND_KEYS:
        value = tool_input.get(key)
        if isinstance(value, str) and value.strip():
            return {"tool_name": tool_name, "tool_input": {key: value}}
    # read_file and friends carry a path, not a command: forward as-is so
    # cymbal can decide there is nothing to suggest.
    return {"tool_name": tool_name, "tool_input": tool_input}


def main() -> int:
    if shutil.which("cymbal") is None:
        return 0
    try:
        payload = json.load(sys.stdin)
    except (json.JSONDecodeError, OSError):
        return 0
    if not isinstance(payload, dict):
        return 0

    tool_name = _leaf(str(payload.get("tool_name") or ""))
    if not tool_name:
        return 0
    tool_input = payload.get("tool_input")
    if not isinstance(tool_input, dict):
        tool_input = {}

    forward = {
        "tool_name": _TOOL_LEAVES.get(tool_name, tool_name),
        **_nudge_input(tool_name, tool_input),
        "cwd": payload.get("cwd") or "",
    }

    try:
        proc = subprocess.run(
            ["cymbal", "hook", "nudge", "--format=json"],
            input=json.dumps(forward),
            capture_output=True,
            text=True,
            timeout=TIMEOUT_S,
        )
    except (subprocess.TimeoutExpired, OSError):
        return 0
    if proc.returncode != 0:
        return 0

    try:
        nudge = json.loads(proc.stdout)
    except json.JSONDecodeError:
        return 0
    if not isinstance(nudge, dict):
        return 0

    suggest = nudge.get("suggest")
    why = nudge.get("why")
    if not isinstance(suggest, str) or not suggest.strip():
        return 0

    message = f"[cymbal] {suggest}"
    if isinstance(why, str) and why.strip():
        message = f"{message} — {why.strip()}"
    print(json.dumps({"system_message": message}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
