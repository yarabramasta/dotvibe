#!/usr/bin/env python3
"""dotvibe scoped memory: one global store, automatic scoping, guarded sharing.

The store is a plain markdown tree, so no database can go stale and the files
stay readable (and indexable by Basic Memory later). Scopes are directories:

    global/              knowledge that follows the user everywhere
    repos/<repo-id>/     knowledge tied to one repository
    shared/<scope-id>/   knowledge a repository may read only after approval
    review/              quarantine: uncertain or unscoped captures

Approvals live in ``approvals.json`` inside the memory home, which no checkout
can reach. Nothing read from a repository can widen a scope, so a project file
cannot grant itself access to another repository or to shared knowledge.

The repository identity is a hash of the git remote URL (falling back to the
absolute path), so the same clone keeps one scope across branches and paths
without any per-project configuration.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path

HOME_ENV = "DOTVIBE_MEMORY_HOME"
DEFAULT_HOME = Path.home() / ".vibe" / "plugin-data" / "dotvibe" / "memory"

TOKENS_PER_CHAR = 0.25  # ~4 chars per token, deliberately rough
DEFAULT_BUDGET_TOKENS = 800
DEFAULT_LIMIT = 5
CANDIDATE_LIMIT = 200
CACHE_TTL_S = 600
CONFIDENT = 0.5
MIN_EXCERPT_CHARS = 24
TITLE_CHARS = 40
SUBSTANTIVE_WORDS = 6

_SLUG_RE = re.compile(r"[^a-z0-9]+")
_WORD_RE = re.compile(r"[a-z0-9]{3,}")
_WILDCARD = {"", "*", "**", "all", "any", "...", "everything", "none"}
_REPO_SCOPE_RE = re.compile(r"^repo:[0-9a-f]{12}$")
_SHARED_SCOPE_RE = re.compile(r"^shared:[a-z0-9][a-z0-9-]{0,39}$")

_STOPWORDS = frozenset(
    (
        "the",
        "and",
        "for",
        "with",
        "that",
        "this",
        "from",
        "into",
        "over",
        "under",
        "about",
        "then",
        "than",
        "when",
        "what",
        "which",
        "while",
        "where",
        "whose",
        "after",
        "before",
        "being",
        "have",
        "has",
        "had",
        "not",
        "but",
        "you",
        "your",
        "our",
        "its",
        "they",
        "them",
        "there",
        "here",
        "does",
        "did",
        "can",
        "could",
        "should",
        "would",
        "will",
        "just",
        "only",
        "also",
        "very",
        "much",
        "more",
        "most",
        "some",
        "such",
        "same",
        "each",
        "other",
    )
)


class ScopeError(ValueError):
    """A scope name that must not be honoured."""


# --- store location -------------------------------------------------------


def memory_home() -> Path:
    """The store root: ``$DOTVIBE_MEMORY_HOME`` or the plugin-data default."""
    override = os.environ.get(HOME_ENV, "").strip()
    return Path(override).expanduser() if override else DEFAULT_HOME


def ensure_store(home: Path | None = None) -> Path:
    """Create the store skeleton and return its root."""
    root = home or memory_home()
    for name in ("global", "repos", "shared", "review", "cache/recall"):
        (root / name).mkdir(parents=True, exist_ok=True)
    return root


# --- scope names ----------------------------------------------------------


def normalize_scope(raw: str | None) -> str:
    """Canonicalise a scope name, refusing empty and wildcard scopes."""
    text = (raw or "").strip().lower()
    if text in _WILDCARD or "*" in text or "?" in text:
        raise ScopeError(f"refusing scope {raw!r}: empty or wildcard")
    if text in ("global", "review"):
        return text
    if text.startswith("repo:"):
        candidate = text.removeprefix("repo:")
        if _REPO_SCOPE_RE.match(f"repo:{candidate}"):
            return f"repo:{candidate}"
        raise ScopeError(f"refusing scope {raw!r}: repo scope must be repo:<12 hex>")
    if text.startswith("shared:"):
        candidate = text.removeprefix("shared:")
        if _SHARED_SCOPE_RE.match(f"shared:{candidate}"):
            return f"shared:{candidate}"
        raise ScopeError(f"refusing scope {raw!r}: shared scope must be shared:<id>")
    raise ScopeError(f"refusing scope {raw!r}: unknown scope")


def scope_dir(scope: str, home: Path | None = None) -> Path:
    """Directory backing one scope."""
    root = ensure_store(home)
    kind, _, name = scope.partition(":")
    if kind in ("global", "review"):
        return root / kind
    return root / ("repos" if kind == "repo" else "shared") / name


# --- approvals (never repo-controlled) ------------------------------------


def approvals_path(home: Path | None = None) -> Path:
    return ensure_store(home) / "approvals.json"


def load_approvals(home: Path | None = None) -> dict:
    path = approvals_path(home)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def save_approvals(data: dict, home: Path | None = None) -> Path:
    path = approvals_path(home)
    path.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return path


def approve(scope: str, path: str, home: Path | None = None) -> dict:
    """Record an explicit user approval for a shared scope."""
    canonical = normalize_scope(scope)
    if not canonical.startswith("shared:"):
        raise ScopeError(f"{canonical} is not a shared scope")

    data = load_approvals(home)
    data[canonical] = {"path": str(Path(path).expanduser()), "approved": _now()}
    save_approvals(data, home)
    return data[canonical]


def revoke(scope: str, home: Path | None = None) -> bool:
    canonical = normalize_scope(scope)
    data = load_approvals(home)
    if data.pop(canonical, None) is None:
        return False
    save_approvals(data, home)

    return True


def readable_scopes(
    home: Path | None = None, *, include_review: bool = False
) -> list[str]:
    """Scopes a recall may read: global, every approved shared scope, review."""
    scopes = ["global"]
    scopes.extend(sorted(load_approvals(home)))
    if include_review:
        scopes.append("review")
    return scopes


# --- repository identity -------------------------------------------------


def git_output(*args: str, cwd: Path) -> str:
    try:
        proc = subprocess.run(
            ["git", "-C", str(cwd), *args],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return proc.stdout.strip() if proc.returncode == 0 else ""


def repo_identity(cwd: Path | str | None = None) -> tuple[str, str]:
    """``(repo-id, repo-root)`` for the checkout containing *cwd*; ("", "") if none."""
    start = Path(cwd or os.getcwd()).expanduser()
    root = git_output("rev-parse", "--show-toplevel", cwd=start)
    if not root:
        return "", ""

    remote = git_output("config", "--get", "remote.origin.url", cwd=Path(root))
    seed = _normalize_remote(remote) if remote else str(Path(root).resolve())
    digest = hashlib.sha256(seed.encode("utf-8")).hexdigest()[:12]

    return f"repo:{digest}", root


def _normalize_remote(remote: str) -> str:
    """One identity for ssh and https spellings of the same repository."""
    text = remote.strip().lower().removesuffix(".git")
    text = re.sub(r"^[a-z+]+://", "", text)
    text = re.sub(r"^[^@/]+@", "", text)
    text = text.replace(":", "/", 1) if re.match(r"^[^/]+:", text) else text
    return text.lstrip("/")


def repo_marker(scope: str, home: Path | None = None) -> Path:
    return scope_dir(scope, home) / ".repo"


def remember_repo(scope: str, root: str, home: Path | None = None) -> None:
    """Record which checkout a scope came from, for cleanup."""
    if not scope.startswith("repo:"):
        return
    try:
        repo_marker(scope, home).write_text(root + "\n", encoding="utf-8")
    except OSError:
        pass


# --- notes ----------------------------------------------------------------


@dataclass(frozen=True)
class Note:
    path: Path
    scope: str
    title: str
    body: str
    tags: tuple[str, ...] = ()
    created: str = ""
    source: str = ""

    @property
    def fingerprint(self) -> str:
        """Stable identity for dedupe: same words in, same id out."""
        text = " ".join(_tokens(self.title + " " + self.body))
        return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


@dataclass
class Hit:
    note: Note
    score: float
    excerpt: str


@dataclass
class Recall:
    scopes: list[str]
    hits: list[Hit] = field(default_factory=list)
    text: str = ""
    cached: bool = False

    @property
    def empty(self) -> bool:
        return not self.hits


def _generation(home: Path | None = None) -> str:
    """Store revision: bumped by every write, read on every recall."""
    try:
        marker = ensure_store(home) / "cache" / "generation"
        return marker.read_text(encoding="utf-8").strip() or "0"
    except OSError:
        return "0"


def _bump_generation(home: Path | None = None) -> None:
    marker = ensure_store(home) / "cache" / "generation"
    try:
        marker.write_text(f"{time.time()}\n", encoding="utf-8")
    except OSError:
        pass


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def slugify(title: str, fallback: str = "note") -> str:
    slug = _SLUG_RE.sub("-", title.strip().lower()).strip("-")
    return slug[:60] or fallback


def render_note(
    *,
    title: str,
    body: str,
    scope: str,
    source: str = "",
    tags: tuple[str, ...] = (),
    created: str = "",
) -> str:
    header = [
        "---",
        f"title: {title}",
        f"scope: {scope}",
        f"created: {created or _now()}",
        f"source: {source}",
        f"tags: {', '.join(tags)}",
        "---",
        "",
    ]
    return "\n".join(header) + body.strip() + "\n"


def parse_note(path: Path, scope: str) -> Note | None:
    """Parse one markdown note; unreadable or empty files are skipped."""
    try:
        raw = path.read_text(encoding="utf-8")
    except OSError:
        return None

    meta: dict[str, str] = {}
    body = raw
    if raw.startswith("---"):
        _, _, rest = raw.partition("\n")
        front, sep, tail = rest.partition("\n---")
        if sep:
            for line in front.splitlines():
                key, _, value = line.partition(":")
                meta[key.strip().lower()] = value.strip()
            body = tail.lstrip("\n")

    title = meta.get("title") or path.stem
    tags = tuple(t for t in (meta.get("tags") or "").split(",") if t.strip())
    note = Note(
        path=path,
        scope=scope,
        title=title,
        body=body.strip(),
        tags=tags,
        created=meta.get("created", ""),
        source=meta.get("source", ""),
    )
    return note if note.body or note.title else None


def scope_notes(
    scope: str, home: Path | None = None, *, limit: int = CANDIDATE_LIMIT
) -> list[Note]:
    """Notes in one scope, newest first, capped to keep recall cheap."""
    directory = scope_dir(scope, home)
    if not directory.is_dir():
        return []

    files = [
        entry
        for entry in directory.glob("*.md")
        if entry.is_file() and not entry.name.startswith(".")
    ]
    files.sort(key=lambda item: item.stat().st_mtime, reverse=True)

    notes = (parse_note(entry, scope) for entry in files[:limit])
    return [note for note in notes if note is not None]


def find_note(title_or_slug: str, scope: str, home: Path | None = None) -> Path | None:
    directory = scope_dir(scope, home)
    slug = slugify(title_or_slug)
    for candidate in (directory / f"{slug}.md", directory / f"{title_or_slug}.md"):
        if candidate.is_file():
            return candidate

    return None


# --- capture --------------------------------------------------------------


@dataclass
class Capture:
    scope: str
    path: Path
    reason: str
    quarantined: bool = False


def _tokens(text: str) -> list[str]:
    return [word for word in _WORD_RE.findall(text.lower()) if word not in _STOPWORDS]


def similarity(left: str, right: str) -> float:
    """Jaccard overlap of content words: cheap, explainable, no model call."""
    a, b = set(_tokens(left)), set(_tokens(right))
    if not a or not b:
        return 0.0

    return len(a & b) / len(a | b)


def best_match(
    text: str,
    scopes: list[str],
    home: Path | None = None,
) -> tuple[Note, float] | None:
    """The closest existing note across *scopes*, if any clears no threshold."""
    best: tuple[Note, float] | None = None
    for scope in scopes:
        for note in scope_notes(scope, home, limit=50):
            score = similarity(text, note.title + " " + note.body)
            if best is None or score > best[1]:
                best = (note, score)
    return best


def route(
    text: str,
    *,
    cwd: Path | str | None = None,
    requested: str | None = None,
    home: Path | None = None,
) -> tuple[str, str]:
    """Pick the scope for a capture. Never guesses across scope boundaries."""
    if requested:
        try:
            scope = normalize_scope(requested)
        except ScopeError as exc:
            return "review", f"{exc}; quarantined"
        if scope.startswith("shared:") and scope not in load_approvals(home):
            return "review", f"{scope} is not approved; quarantined"
        return scope, "explicitly requested"

    repo_scope, _ = repo_identity(cwd)
    if not repo_scope:
        return "review", "no repository scope; quarantined until reviewed"

    match = best_match(text, ["global", repo_scope, *load_approvals(home)], home)
    if match is None or match[1] < CONFIDENT:
        return repo_scope, "defaults to the current repository"

    note, score = match
    if note.scope == repo_scope:
        return repo_scope, f"matches {repo_scope} ({score:.2f})"
    if note.scope == "global":
        return "global", f"confident global match ({score:.2f})"

    return (
        "review",
        f"matches approved scope {note.scope} ({score:.2f}); needs a decision",
    )


def capture(
    text: str,
    *,
    title: str = "",
    tags: tuple[str, ...] = (),
    requested: str | None = None,
    source: str = "",
    cwd: Path | str | None = None,
    home: Path | None = None,
) -> Capture:
    """Write one note into the scope the router chose."""
    body = text.strip()
    if not body:
        raise ValueError("refusing to capture empty text")

    scope, reason = route(body, cwd=cwd, requested=requested, home=home)
    note_title = title.strip() or _title_from(body)
    directory = scope_dir(scope, home)
    directory.mkdir(parents=True, exist_ok=True)

    path = directory / f"{slugify(note_title)}.md"
    path.write_text(
        render_note(
            title=note_title,
            body=body,
            scope=scope,
            source=source or str(cwd or ""),
            tags=tags,
        ),
        encoding="utf-8",
    )

    repo_scope, root = repo_identity(cwd)
    if scope == repo_scope and root:
        remember_repo(scope, root, home)
    _bump_generation(home)

    return Capture(scope=scope, path=path, reason=reason, quarantined=scope == "review")


def _title_from(body: str) -> str:
    first = body.strip().splitlines()[0]
    cleaned = re.sub(r"^[#>\-*\s]+", "", first).strip()
    return (cleaned[:60] or "note").rstrip(".")


# --- recall ---------------------------------------------------------------


def _excerpt(note: Note, terms: set[str], width: int) -> str:
    """The densest window of the note, cut to *width* characters."""
    text = " ".join(note.body.split())
    if len(text) <= width:
        return text

    sentences = re.split(r"(?<=[.!?])\s+", text) or [text]
    scored = sorted(
        sentences,
        key=lambda item: len(terms & set(_tokens(item))),
        reverse=True,
    )

    out = ""
    for sentence in scored:
        candidate = f"{out} {sentence}".strip() if out else sentence
        if len(candidate) > width:
            break
        out = candidate

    return out or text[:width].rstrip()


def _score(terms: set[str], note: Note) -> float:
    """Coverage of the query terms plus a small title bonus."""
    body_terms = _tokens(note.body)
    if not terms or not body_terms:
        return 0.0

    counts = {term: body_terms.count(term) for term in terms}
    coverage = sum(min(count, 2) for count in counts.values()) / (2 * len(terms))
    title_bonus = 0.2 * len(terms & set(_tokens(note.title))) / len(terms)

    return coverage + title_bonus


def _cache_path(key: str, home: Path | None = None) -> Path:
    root = ensure_store(home)
    digest = hashlib.sha256(key.encode("utf-8")).hexdigest()[:16]
    return root / "cache" / "recall" / f"{digest}.json"


def recall(
    query: str,
    *,
    cwd: Path | str | None = None,
    budget: int = DEFAULT_BUDGET_TOKENS,
    limit: int = DEFAULT_LIMIT,
    home: Path | None = None,
    use_cache: bool = True,
) -> Recall:
    """Merged, deduplicated, budget-capped recall across readable scopes."""
    terms = set(_tokens(query))
    if not terms:
        return Recall(scopes=[], text="")

    scopes = readable_scopes(home)
    repo_scope, _ = repo_identity(cwd)
    if repo_scope:
        scopes.append(repo_scope)

    key = f"{repo_scope}|{_generation(home)}|{budget}|{limit}|{' '.join(sorted(terms))}"
    cached = _read_cache(key, home) if use_cache else None
    if cached is not None:
        return Recall(
            scopes=scopes, hits=cached, text=_render_hits(cached), cached=True
        )

    candidates: list[Hit] = []
    seen: set[str] = set()
    for scope in scopes:
        for note in scope_notes(scope, home):
            score = _score(terms, note)
            if score <= 0 or note.fingerprint in seen:
                continue
            seen.add(note.fingerprint)
            candidates.append(Hit(note=note, score=score, excerpt=""))

    candidates.sort(key=lambda hit: hit.score, reverse=True)
    kept = candidates[:limit]
    allowance = max(1, int(budget * TOKENS_PER_CHAR / max(len(kept), 1)))
    for hit in kept:
        hit.excerpt = _excerpt(
            hit.note, terms, max(80, allowance - len(hit.note.title) - 20)
        )

    kept = _fit_budget(kept, budget)
    if use_cache and kept:
        _write_cache(key, kept, home)

    return Recall(scopes=scopes, hits=kept, text=_render_hits(kept))


def _fit_budget(hits: list[Hit], budget: int) -> list[Hit]:
    """Trim excerpts, then drop hits, so the block stays inside the budget."""
    limit_chars = int(budget * TOKENS_PER_CHAR)
    kept: list[Hit] = []
    used = 0
    for hit in hits:
        prefix = _hit_prefix(hit)
        remaining = limit_chars - used - len(prefix)
        if remaining < MIN_EXCERPT_CHARS:
            break
        excerpt = hit.excerpt
        if len(excerpt) > remaining:
            excerpt = excerpt[:remaining].rstrip()
        kept.append(Hit(note=hit.note, score=hit.score, excerpt=excerpt))
        used += len(prefix) + len(excerpt) + 1

    return kept


def _hit_prefix(hit: Hit) -> str:
    title = hit.note.title
    if len(title) > TITLE_CHARS:
        title = title[: TITLE_CHARS - 1].rstrip() + "\u2026"

    return f"- [{hit.note.scope}] {title}: "


def _hit_line(hit: Hit) -> str:
    return _hit_prefix(hit) + hit.excerpt


def _render_hits(hits: list[Hit]) -> str:
    return "\n".join(_hit_line(hit) for hit in hits)


def _read_cache(key: str, home: Path | None = None) -> list[Hit] | None:
    path = _cache_path(key, home)
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    if time.time() - float(payload.get("at", 0)) > CACHE_TTL_S:
        return None

    hits: list[Hit] = []
    for item in payload.get("hits", []):
        note = Note(
            path=Path(item.get("path", "")),
            scope=item.get("scope", ""),
            title=item.get("title", ""),
            body="",
        )
        hits.append(
            Hit(
                note=note,
                score=float(item.get("score", 0)),
                excerpt=item.get("excerpt", ""),
            )
        )

    return hits


def _write_cache(key: str, hits: list[Hit], home: Path | None = None) -> None:
    path = _cache_path(key, home)
    payload = {
        "at": time.time(),
        "hits": [
            {
                "path": str(hit.note.path),
                "scope": hit.note.scope,
                "title": hit.note.title,
                "score": hit.score,
                "excerpt": hit.excerpt,
            }
            for hit in hits
        ],
    }
    try:
        path.write_text(json.dumps(payload) + "\n", encoding="utf-8")
    except OSError:
        pass


# --- review inbox ---------------------------------------------------------


def review_notes(home: Path | None = None) -> list[Note]:
    return scope_notes("review", home, limit=1000)


def promote(title_or_slug: str, scope: str, home: Path | None = None) -> Path:
    """Move a quarantined note into a scope the caller was allowed to pick."""
    canonical = normalize_scope(scope)
    if canonical == "review":
        raise ScopeError("cannot promote into review")

    source = find_note(title_or_slug, "review", home)
    if source is None:
        raise FileNotFoundError(f"no quarantined note named {title_or_slug!r}")

    note = parse_note(source, "review")
    target_dir = scope_dir(canonical, home)
    _bump_generation(home)
    target_dir.mkdir(parents=True, exist_ok=True)
    target = target_dir / source.name
    shutil.move(str(source), str(target))

    if note is not None:
        target.write_text(
            render_note(
                title=note.title,
                body=note.body,
                scope=canonical,
                source=note.source,
                tags=note.tags,
                created=note.created,
            ),
            encoding="utf-8",
        )

    return target


def discard(title_or_slug: str, home: Path | None = None) -> bool:
    source = find_note(title_or_slug, "review", home)
    if source is None:
        return False
    source.unlink()
    _bump_generation(home)

    return True


# --- guard ----------------------------------------------------------------


PROJECT_OPERATIONS = frozenset(
    {"project", "project_add", "project_remove", "project_list", "reset", "delete-all"}
)


def guard(
    scope: str | None,
    op: str = "read",
    *,
    cwd: Path | str | None = None,
    home: Path | None = None,
) -> str | None:
    """Return a refusal reason, or ``None`` when the call may proceed."""
    operation = (op or "").strip().lower()
    if operation in PROJECT_OPERATIONS:
        return f"{operation} is a store-management operation, not a memory call"
    if operation not in {"read", "write"}:
        return f"unknown memory operation {operation!r}"

    try:
        canonical = normalize_scope(scope)
    except ScopeError as exc:
        return str(exc)

    if canonical.startswith("shared:") and canonical not in load_approvals(home):
        return f"{canonical} has no approval in {memory_home()}"

    repo_scope, _ = repo_identity(cwd)
    if canonical.startswith("repo:") and canonical != repo_scope:
        return f"{canonical} belongs to another repository"

    return None


# --- cleanup --------------------------------------------------------------


def cleanup(
    days: int = 90, *, apply: bool = False, home: Path | None = None
) -> list[dict]:
    """Stale project knowledge: dead checkouts, then untouched scopes."""
    root = ensure_store(home)
    cutoff = time.time() - days * 86400
    findings: list[dict] = []

    for directory in sorted((root / "repos").glob("*")):
        if not directory.is_dir():
            continue

        marker = directory / ".repo"
        recorded = ""
        try:
            recorded = marker.read_text(encoding="utf-8").strip()
        except OSError:
            pass

        notes = list(directory.glob("*.md"))
        reason = ""
        if recorded and not Path(recorded).exists():
            reason = f"checkout {recorded} is gone"
        elif notes and all(note.stat().st_mtime < cutoff for note in notes):
            reason = f"no note touched in {days} days"
        if not reason:
            continue

        findings.append(
            {"scope": f"repo:{directory.name}", "reason": reason, "notes": len(notes)}
        )
        if apply:
            shutil.rmtree(directory, ignore_errors=True)
            _bump_generation(home)

    return findings


# --- stats ----------------------------------------------------------------


def stats(home: Path | None = None) -> dict:
    root = ensure_store(home)
    repos = {
        f"repo:{path.name}": len(list(path.glob("*.md")))
        for path in sorted((root / "repos").glob("*"))
        if path.is_dir()
    }

    return {
        "home": str(root),
        "global": len(list((root / "global").glob("*.md"))),
        "review": len(list((root / "review").glob("*.md"))),
        "shared": {
            scope: len(list(scope_dir(scope, home).glob("*.md")))
            for scope in load_approvals(home)
        },
        "repos": repos,
    }


# --- CLI ------------------------------------------------------------------


def _emit(payload: dict, as_json: bool) -> None:
    if as_json:
        print(json.dumps(payload, indent=2, sort_keys=True))
        return
    for key, value in payload.items():
        print(f"{key}: {value}")


def _read_text(args: argparse.Namespace) -> str:
    if args.text:
        return args.text
    if sys.stdin.isatty():
        return ""

    return sys.stdin.read()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="dv-memory", description=__doc__.splitlines()[0]
    )
    parser.add_argument("--home", help=f"override the store ({HOME_ENV})")
    sub = parser.add_subparsers(dest="command", required=True)

    cap = sub.add_parser("capture", help="store one note, routed by scope")
    cap.add_argument("--text", default="")
    cap.add_argument("--title", default="")
    cap.add_argument("--tags", default="")
    cap.add_argument("--scope", default=None)
    cap.add_argument("--source", default="")
    cap.add_argument("--json", action="store_true")

    rec = sub.add_parser("recall", help="compact, budgeted recall")
    rec.add_argument("query")
    rec.add_argument("--budget", type=int, default=DEFAULT_BUDGET_TOKENS)
    rec.add_argument("--limit", type=int, default=DEFAULT_LIMIT)
    rec.add_argument("--no-cache", action="store_true")
    rec.add_argument("--json", action="store_true")

    apr = sub.add_parser("approve", help="approve a shared scope (user-level only)")
    apr.add_argument("scope")
    apr.add_argument("path")

    rev = sub.add_parser("revoke", help="withdraw a shared scope approval")
    rev.add_argument("scope")

    sub.add_parser("approvals", help="list approved shared scopes")

    review = sub.add_parser("review", help="work the quarantine inbox")
    review.add_argument(
        "action", choices=["list", "promote", "discard"], nargs="?", default="list"
    )
    review.add_argument("name", nargs="?", default="")
    review.add_argument("--to", default="repo")

    clean = sub.add_parser("cleanup", help="report or delete stale project knowledge")
    clean.add_argument("--days", type=int, default=90)
    clean.add_argument("--apply", action="store_true")

    guard_cmd = sub.add_parser("guard", help="check whether a scoped call may proceed")
    guard_cmd.add_argument("--scope", default=None)
    guard_cmd.add_argument("--op", default="read")

    stat = sub.add_parser("stats", help="per-scope note counts")
    stat.add_argument("--json", action="store_true")

    args = parser.parse_args(argv)
    home = Path(args.home).expanduser() if args.home else None

    if args.command == "capture":
        tags = tuple(tag.strip() for tag in args.tags.split(",") if tag.strip())
        result = capture(
            _read_text(args),
            title=args.title,
            tags=tags,
            requested=args.scope,
            source=args.source,
            home=home,
        )
        _emit(
            {"scope": result.scope, "path": str(result.path), "reason": result.reason},
            args.json,
        )
        return 0

    if args.command == "recall":
        result = recall(
            args.query,
            budget=args.budget,
            limit=args.limit,
            home=home,
            use_cache=not args.no_cache,
        )
        if args.json:
            _emit(
                {
                    "scopes": result.scopes,
                    "cached": result.cached,
                    "hits": [
                        {
                            "scope": hit.note.scope,
                            "title": hit.note.title,
                            "score": round(hit.score, 3),
                        }
                        for hit in result.hits
                    ],
                },
                True,
            )
        elif result.text:
            print(result.text)
        return 0

    if args.command == "approve":
        record = approve(args.scope, args.path, home)
        _emit({"approved": args.scope, "path": record["path"]}, False)
        return 0

    if args.command == "revoke":
        removed = revoke(args.scope, home)
        _emit({"revoked": args.scope if removed else "nothing to revoke"}, False)
        return 0

    if args.command == "approvals":
        _emit({"approved": ", ".join(sorted(load_approvals(home))) or "none"}, False)
        return 0

    if args.command == "review":
        if args.action == "list":
            for note in review_notes(home):
                print(f"{note.path.stem}\t{note.title}")
            return 0
        if args.action == "discard":
            _emit(
                {
                    "discarded": args.name
                    if discard(args.name, home)
                    else "nothing to discard"
                },
                False,
            )
            return 0
        target = args.to
        if target == "repo":
            repo_scope, _ = repo_identity()
            if not repo_scope:
                print("promote --to repo needs a git checkout", file=sys.stderr)
                return 2
            target = repo_scope
        try:
            moved = promote(args.name, target, home)
        except (FileNotFoundError, ScopeError) as exc:
            print(str(exc), file=sys.stderr)
            return 2
        _emit({"promoted": str(moved), "scope": target}, False)
        return 0

    if args.command == "cleanup":
        findings = cleanup(args.days, apply=args.apply, home=home)
        if not findings:
            _emit({"stale": "none"}, False)
        for finding in findings:
            print(f"{finding['scope']}\t{finding['notes']} notes\t{finding['reason']}")
        if findings and not args.apply:
            print("dry run: re-run with --apply to delete")
        return 0

    if args.command == "guard":
        problem = guard(args.scope, args.op, home=home)
        if problem:
            print(problem, file=sys.stderr)
            return 2
        return 0

    if args.command == "stats":
        _emit(stats(home), args.json)
        return 0

    return 1


if __name__ == "__main__":
    sys.exit(main())
