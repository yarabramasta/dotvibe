#!/usr/bin/env python3
"""Format-check and lint the single file Vibe just wrote, in this repo.

Scoped deliberately to what this repo actually is: a dotfiles/config repo with
Python hooks, shell scripts, TOML and Markdown. There is no package manager, no
manifest and no configured linter here, so every tool is pinned or skipped
rather than inherited:

- Python  -> `ruff format --check` (then `ruff format` if dirty) + `ruff check`
             with an explicit `--select`, because ruff 0.16 ships ~920 default
             rules and would drift with an upgrade.
- Shell   -> `bash -n` syntax check.
- TOML    -> `tomllib` parse (stdlib; taplo is not installed).
- Markdown-> no linter installed, so nothing to run.

Rules that keep this cheap:
- One file per edit, never a whole-repo run, never `tsc`/build.
- Timeouts <= 15s per tool; output truncated.
- Silence when clean: stdout stays empty and we exit 0, so a clean edit adds
  nothing to the conversation.
"""

from __future__ import annotations

import ast
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import tomllib

# Edit-time budget. The hooks.toml timeout is 30s; stay well inside it.
TOOL_TIMEOUT_S = 15
OUTPUT_LIMIT = 3000

PY_EXTENSIONS = frozenset({".py"})
SH_EXTENSIONS = frozenset({".sh", ".bash"})
TOML_EXTENSIONS = frozenset({".toml"})
LINTABLE = PY_EXTENSIONS | SH_EXTENSIONS | TOML_EXTENSIONS

# `path` for edit, `file_path` for write_file: Vibe renames the argument for
# write_file/read_file but not for edit, so both spellings reach this hook.
PATH_KEYS = ("file_path", "path", "target_file")

# Explicit selection: real errors plus pyflakes, stable across ruff releases.
# `I` (import sorting) is deliberately excluded: this repo has no pyproject.toml,
# so ruff cannot resolve `requires-python` and misclassifies stdlib imports
# (it moves `tomllib` into the third-party block). Selecting it here would make
# the hook report false errors on its own edits.
RUFF_SELECT = "E4,E7,E9,F"


def _truncate(text: str) -> str:
    text = text.strip()
    if len(text) <= OUTPUT_LIMIT:
        return text
    return text[:OUTPUT_LIMIT].rstrip() + f"\n… truncated ({len(text)} chars)"


def _run(cmd: list[str], cwd: Path) -> tuple[int, str]:
    """Run a tool, returning (exit code, combined output). Never raises."""
    try:
        # check=False on purpose: a non-zero exit is the diagnostic we report,
        # not an exception to swallow.
        proc = subprocess.run(
            cmd,
            cwd=cwd,
            capture_output=True,
            text=True,
            timeout=TOOL_TIMEOUT_S,
            check=False,
        )
    except subprocess.TimeoutExpired:
        return 124, f"{cmd[0]} timed out after {TOOL_TIMEOUT_S}s"
    except OSError as exc:
        return 127, f"{cmd[0]} could not run: {exc}"
    return proc.returncode, _truncate(proc.stdout + proc.stderr)


def _resolve_tool(name: str, edited_dir: Path, repo_root: Path) -> str | None:
    """Find `name`, preferring a repo-local install over one on PATH.

    Walks upward from the edited file's directory to the repo root looking for
    node_modules/.bin, .venv/bin and venv/bin, so a workspace package's own
    binary wins without any global install being required.
    """
    local_dirs = ("node_modules/.bin", ".venv/bin", "venv/bin")
    try:
        current = edited_dir.resolve()
    except OSError:
        current = edited_dir
    while True:
        for sub in local_dirs:
            candidate = current / sub / name
            if candidate.is_file() and os.access(candidate, os.X_OK):
                return str(candidate)
        if current == repo_root or current.parent == current:
            break
        current = current.parent
    return shutil.which(name)


def _find_repo_root(edited: Path, cwd: Path) -> Path:
    """Nearest ancestor with a .git dir, else the session cwd."""
    try:
        current = edited.resolve().parent
    except OSError:
        current = edited.parent
    for candidate in (current, *current.parents):
        if (candidate / ".git").exists():
            return candidate
    return cwd


def _python_diagnostics(path: Path, repo_root: Path) -> list[str]:
    notes: list[str] = []
    work_dir = path.parent
    ruff = _resolve_tool("ruff", work_dir, repo_root)

    if ruff is None:
        # No formatter available: syntax-check with the interpreter we run on.
        # Syntax-check only; ast.parse never executes the source.
        try:
            source = path.read_text(encoding="utf-8")
            ast.parse(source, filename=str(path))
        except SyntaxError as exc:
            notes.append(f"✗ {path.name}:{exc.lineno} syntax error: {exc.msg}")
        except (OSError, UnicodeDecodeError) as exc:
            notes.append(f"✗ {path.name}: could not read ({exc})")
        return notes

    code, _ = _run([ruff, "format", "--check", "--quiet", str(path)], repo_root)
    if code == 1:
        fmt_code, fmt_out = _run([ruff, "format", str(path)], repo_root)
        if fmt_code == 0:
            notes.append(f"↻ {path.name} was reformatted by ruff — re-read it")
        else:
            notes.append(f"✗ ruff format failed on {path.name}: {fmt_out}")
    elif code != 0:
        notes.append(f"✗ ruff format check errored on {path.name} (exit {code})")

    code, out = _run(
        [
            ruff,
            "check",
            "--select",
            RUFF_SELECT,
            "--output-format",
            "concise",
            str(path),
        ],
        repo_root,
    )
    if code != 0 and out:
        notes.append(out)
    return notes


def _shell_diagnostics(path: Path, repo_root: Path) -> list[str]:
    shell = _resolve_tool("bash", path.parent, repo_root)
    if shell is None:
        return []
    code, out = _run([shell, "-n", str(path)], repo_root)
    if code != 0 and out:
        return [f"✗ {path.name} shell syntax:\n{out}"]
    return []


def _toml_diagnostics(path: Path) -> list[str]:
    try:
        with path.open("rb") as handle:
            tomllib.load(handle)
    except tomllib.TOMLDecodeError as exc:
        return [f"✗ {path.name} TOML parse error: {exc}"]
    except OSError as exc:
        return [f"✗ {path.name} could not be read: {exc}"]
    return []


def main() -> int:
    try:
        payload = json.load(sys.stdin)
    except (json.JSONDecodeError, OSError):
        return 0
    if not isinstance(payload, dict):
        return 0

    # Only a tool call that actually succeeded left a file worth checking.
    if payload.get("tool_status") != "success":
        return 0

    tool_input = payload.get("tool_input")
    if not isinstance(tool_input, dict):
        return 0

    raw_path = next(
        (tool_input[key] for key in PATH_KEYS if isinstance(tool_input.get(key), str)),
        None,
    )
    if not raw_path:
        return 0

    cwd = Path(payload.get("cwd") or os.getcwd())
    path = Path(raw_path)
    if not path.is_absolute():
        path = cwd / path

    if path.suffix.lower() not in LINTABLE or not path.is_file():
        return 0

    repo_root = _find_repo_root(path, cwd)

    if path.suffix.lower() in PY_EXTENSIONS:
        notes = _python_diagnostics(path, repo_root)
    elif path.suffix.lower() in SH_EXTENSIONS:
        notes = _shell_diagnostics(path, repo_root)
    else:
        notes = _toml_diagnostics(path)

    notes = [note for note in notes if note.strip()]
    if not notes:
        return 0

    try:
        shown = path.relative_to(repo_root)
    except ValueError:
        shown = path

    context = f"post-edit check on {shown}:\n" + "\n".join(notes)
    print(
        json.dumps({"hook_specific_output": {"additional_context": _truncate(context)}})
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
