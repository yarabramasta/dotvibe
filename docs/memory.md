# Scoped semantic memory

`dv-memory` gives one memory store per user, split into scopes that follow the
checkout you are in. Nothing is configured per project: a repository is
recognised by its git remote, so the same clone keeps one scope across branches,
paths and machines.

Recall runs automatically before substantive turns. Capture is opt-in — the
agent or the user asks for it — and never writes across a scope on its own.

```sh
export PATH="$HOME/.vibe/plugins/dotvibe/bin:$PATH"   # once, in your shell profile
dv-memory capture --text "Deploys go through fly.io; the release job runs on tag push."
dv-memory recall "how do deploys work"
```

The same binary is `<plugin>/bin/dv-memory` in a clone, if you would rather not
touch `PATH`.

## Store

One directory, `~/.vibe/plugin-data/dotvibe/memory` by default. Override it with
`DOTVIBE_MEMORY_HOME` — that is the only knob, and it is user-level, never read
from a repository.

```text
<store>/
  global/              knowledge that follows you everywhere
  repos/<repo-id>/     knowledge tied to one repository
  shared/<scope-id>/   knowledge a checkout may read only after you approve it
  review/              quarantine: uncertain or unscoped captures
  approvals.json       your approvals (user-level, not repo-controlled)
  cache/               recall cache and per-session topic markers (derived)
```

Notes are plain Markdown with a small frontmatter block (`title`, `scope`,
`created`, `source`, `tags`), so you can read, grep and edit them by hand, and
`basic-memory` can index the same tree if you want embeddings later.

`<repo-id>` is the first 12 hex characters of a SHA-256 over the normalised
`origin` URL, so `git@github.com:you/repo.git` and
`https://github.com/you/repo` share one scope. A checkout with no remote falls
back to its absolute path.

## What goes where

| Scope | Contents | Written by |
| --- | --- | --- |
| `global` | tooling, conventions, preferences that apply everywhere | capture that confidently matches existing global knowledge, or `--scope global` |
| `repo:<id>` | what is true about one repository | capture inside that checkout (the default) |
| `shared:<id>` | knowledge you explicitly share between checkouts | capture with `--scope shared:<id>` after `approve` |
| `review` | uncertain, cross-repo or scope-less captures | the router, when it cannot decide |

The router is deliberately conservative:

1. An explicit `--scope` wins, unless the scope is a wildcard, unknown, or an
   unapproved shared scope — then the note is quarantined instead.
2. Outside a git checkout there is no repository scope, so the note is
   quarantined.
3. Inside a checkout the note matches existing notes by content-word overlap. A
   confident match to `global` goes to `global`; a confident match to an
   approved shared scope is quarantined for a decision; everything else stays in
   the current repository. The router never reads another repository's scope.

## Recall

`recall` reads `global`, the current repository, and every approved shared scope
— never `review`. It merges candidates, drops duplicates by content
fingerprint, ranks by query-term coverage with a small title bonus, trims each
excerpt to the densest window, and stops at an approximate token budget
(4 characters ≈ 1 token, `--budget`, default 800). Results are cached per repository,
query and store revision for 10 minutes — every capture, promote, discard or
applied cleanup bumps that revision, so new notes are never hidden behind a
stale answer — and empty answers are never cached. `--no-cache` skips it.

The `memory-recall` hook calls this before a turn that is both substantive (at
least six content words, not a slash command) and a topic shift (less than a
third term overlap with the previous turn of the session). Injected text is
labelled as verbatim notes, not instructions.

## Sharing

```sh
dv-memory approve shared:team ~/notes/team   # explicit, per scope
dv-memory approvals
dv-memory revoke shared:team
```

Approvals live in `<store>/approvals.json`. No file inside a checkout is ever
read for scope access, so a project cannot grant itself another repository or a
shared scope — a malicious `approvals.json` in the repo is inert. The test suite
covers exactly that.

## Review inbox

Quarantined notes wait in `review/` until you decide:

```sh
dv-memory review                       # list
dv-memory review promote <slug> --to global
dv-memory review discard <slug>
```

`--to repo` (the default) promotes into the current checkout's scope.

## Guard

`dv-memory guard --scope <s> --op read|write` returns a reason and exit code 2
for anything that must not proceed: empty or wildcard scopes, another
repository's scope, an unapproved shared scope, and store-management operations
(`project add|remove|move|reset`, `default`). The `memory-guard` hook applies the
same rules to memory tool calls and to shell commands that try to manage
projects, denying the call with the reason.

Unscoped writes are not routed to a broader scope: they land in `review/`.

## Cleanup

```sh
dv-memory cleanup --days 90          # report only
dv-memory cleanup --days 90 --apply  # delete
```

A repository scope is stale when its recorded checkout no longer exists, or when
none of its notes was touched within the window. Dry run is the default.

## Where it runs

`memory-recall` (`pre_agent`) and `memory-guard` (`pre_tool`) are ordinary plugin
hooks, and Vibe's app server runs hooks for every interactive client — CLI, Vibe
Desktop, and editors through ACP such as the VS Code extension. Both hooks are
`strict = false` and exit 0 on any failure, so a missing `python3` or a broken
store degrades to "no memory" instead of blocking a turn or a tool call.

Verified here: the CLI, with `python3 -m unittest` and hands-on `dv-memory` runs.
Not verified here: Desktop and the VS Code extension (no runtime available in
this session), so treat the "hooks work there" claim as documented behaviour of
Vibe rather than a measurement.

## Turn it off

```sh
export DOTVIBE_MEMORY_AUTO_RECALL=0   # keep the CLI, stop automatic recall
```

Per-session it is enough to unset the hooks in `hooks.toml`; capture is already
opt-in, so nothing is written unless someone asks.

## Limits, stated plainly

- Recall is lexical (content-word overlap plus a title bonus), not embedding
  based. It is fast, local and dependency-free; it will miss paraphrases that a
  semantic index would catch. Pointing `basic-memory` at the same tree is the
  upgrade path.
- The tests cover orchestration: isolation, approvals, quarantine, routing,
  budget, dedupe, cleanup. They do not measure real-world recall quality, and no
  reliability percentage is claimed.
- `basic-memory` remains available as a separate MCP server (`bm_*` tools) with
  its own store. That server predates this layer and the two are not
  synchronised; `.memory/` repositories are legacy, not part of `dv-memory`.
