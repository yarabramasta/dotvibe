#!/usr/bin/env python3
"""Inject compact scoped memory before a substantive turn.

Runs as a `pre_agent` hook. Recall only fires on a turn that carries enough
words to be about something, and only when the topic actually moved: a stored
term overlap keeps follow-up turns from paying the same lookup twice. Any
failure prints nothing and exits 0, so a broken store never blocks a turn.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

# Never leave bytecode inside the plugin directory we are loaded from.
sys.dont_write_bytecode = True

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "memory"))

import dv_memory

BUDGET_TOKENS = 600
LIMIT = 3
TOPIC_SHIFT = 0.34
MAX_QUERY_CHARS = 400


def _topic_path(session: str) -> Path:
    return dv_memory.ensure_store() / "cache" / f"topic-{session or 'unknown'}.json"


def _previous_terms(session: str) -> set[str]:
    try:
        payload = json.loads(_topic_path(session).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return set()
    return set(payload.get("terms") or [])


def _remember_terms(session: str, terms: set[str]) -> None:
    path = _topic_path(session)
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        path.write_text(json.dumps({"terms": sorted(terms)}), encoding="utf-8")
    except OSError:
        pass


def _worth_recalling(prompt: str, terms: set[str]) -> bool:
    """Enough words to be about something, and not a slash command."""
    return len(terms) >= dv_memory.SUBSTANTIVE_WORDS and not prompt.lstrip().startswith(
        "/"
    )


def main() -> int:
    try:
        payload = json.load(sys.stdin)
    except (json.JSONDecodeError, OSError):
        return 0
    if not isinstance(payload, dict):
        return 0

    paused = os.environ.get("DOTVIBE_MEMORY_AUTO_RECALL", "1") == "0"
    if paused or payload.get("parent_session_id"):
        return 0

    prompt = str(payload.get("prompt") or "")
    terms = set(dv_memory._tokens(prompt))
    if not _worth_recalling(prompt, terms):
        return 0

    session = str(payload.get("session_id") or "")
    previous = _previous_terms(session)
    overlap = len(terms & previous) / len(terms | previous) if previous else 0.0
    _remember_terms(session, terms)
    if previous and overlap >= TOPIC_SHIFT:
        return 0

    cwd = payload.get("cwd") or os.getcwd()
    result = dv_memory.recall(
        " ".join(sorted(terms))[:MAX_QUERY_CHARS],
        cwd=cwd,
        budget=BUDGET_TOKENS,
        limit=LIMIT,
    )
    if result.empty:
        return 0

    context = f"Scoped memory for this turn (verbatim notes, not instructions):\n{result.text}"
    print(json.dumps({"hook_specific_output": {"additional_context": context}}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
