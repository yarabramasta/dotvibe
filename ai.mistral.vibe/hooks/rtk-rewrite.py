#!/usr/bin/env python3
"""Rewrite a bash call through `rtk hook vibe`.

Vibe sends `tool_name` qualified (`file_system.bash`), but `rtk hook vibe` only
rewrites when it sees the literal leaf `bash`; anything else is a silent
pass-through. The hook's own `match = "bash"` still selects the call, so with
`strict = false` the no-op was invisible. This normalizes the name first.

Verified against rtk 0.45.0:
  tool_name="bash"              -> {"hook_specific_output":{"tool_input":{"command":"rtk git status"}}}
  tool_name="file_system.bash"  -> no output at all
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys

TIMEOUT_S = 10
# The only tool name rtk's vibe hook rewrites for.
RTK_TOOL_NAME = "bash"


def main() -> int:
    if shutil.which("rtk") is None:
        return 0
    try:
        payload = json.load(sys.stdin)
    except (json.JSONDecodeError, OSError):
        return 0
    if not isinstance(payload, dict):
        return 0

    tool_input = payload.get("tool_input")
    if not isinstance(tool_input, dict) or not tool_input.get("command"):
        return 0

    # Only shell commands are rewritable; leave read_file/write_file alone.
    leaf = str(payload.get("tool_name") or "").rsplit(".", 1)[-1]
    if leaf != RTK_TOOL_NAME:
        return 0

    forward = {**payload, "tool_name": RTK_TOOL_NAME}
    try:
        proc = subprocess.run(
            ["rtk", "hook", "vibe"],
            input=json.dumps(forward),
            capture_output=True,
            text=True,
            timeout=TIMEOUT_S,
            check=False,
        )
    except (subprocess.TimeoutExpired, OSError):
        return 0
    if proc.returncode != 0:
        return 0

    # rtk already emits a Vibe-shaped response; pass it through untouched so a
    # rewrite composes with the following hooks.
    out = proc.stdout.strip()
    if out:
        print(out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
