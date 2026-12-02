#!/usr/bin/env python3
"""Inject Cymbal's navigation reminder as session-start context.

Vibe runs this as a `session_start` hook with the session payload on stdin and
reads back `hook_specific_output.additional_context`, which it appends to the
user's next message. Any failure prints nothing and exits 0: a session-start
hook cannot block the session, and a fresh machine has no `cymbal`.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys

TIMEOUT_S = 5

# `--update=if-stale` appends an upgrade notice to the reminder, instructing the
# model to run `brew upgrade` mid-session. That is noise in the context, not
# project context, so everything from this marker on is dropped.
_UPDATE_MARKER = "cymbal update:"


def _strip_update_notice(text: str) -> str:
    """The reminder without the trailing upgrade notice, if present."""
    cut = text.find(_UPDATE_MARKER)
    return (text if cut == -1 else text[:cut]).rstrip()


def main() -> int:
    if shutil.which("cymbal") is None:
        return 0
    try:
        # Drain stdin so the parent's write never blocks on a full pipe.
        sys.stdin.read()
        proc = subprocess.run(
            ["cymbal", "hook", "remind", "--format=text", "--update=if-stale"],
            capture_output=True,
            text=True,
            timeout=TIMEOUT_S,
        )
    except (subprocess.TimeoutExpired, OSError):
        return 0
    if proc.returncode != 0:
        return 0
    context = _strip_update_notice(proc.stdout)
    if not context:
        return 0
    print(json.dumps({"hook_specific_output": {"additional_context": context}}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
