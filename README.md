# dotvibe

A [Mistral Vibe CLI](https://docs.mistral.ai/vibe/code) **plugin** that bundles a
personal coding setup into one install: skills, hooks, subagents, an MCP server,
plus the two user-level files a plugin can't ship (`AGENTS.md`, `config.toml`).

Built around a "sustain" model tier — cheap models for exploration and mechanical
work, frontier models only where judgement is needed.

## What's inside

| Component | What you get |
| --- | --- |
| Skills | `/dotvibe:caveman` (terse answers), `/dotvibe:ponytail` (minimal, YAGNI-first), `/dotvibe:grilling` (stress-test a plan), `/dotvibe:handoff` (compact a session into a handoff doc) — generic on purpose; project- or language-specific things belong in each project's own `.vibe/` |
| Knowledge | `dotvibe:karpathy-guidelines`, `dotvibe:perfect-docs`, `dotvibe:function-rhythm` — standing guidelines the agent reads on demand, no slash command needed |
| Subagents | `dotvibe:scout`, `dotvibe:worker`, `dotvibe:researcher`, `dotvibe:delegate`, `dotvibe:reviewer`, `dotvibe:oracle` |
| Hooks | `dotvibe:rtk-rewrite`, `dotvibe:cymbal-remind`, `dotvibe:cymbal-nudge` (all `strict = false`, degrade silently) |
| MCP | `pi-web-access` web search/fetch server (powers `dotvibe:researcher`) and the optional, legacy `basic-memory` server — see [Web search](#web-search-pi-web-access) and [Memory](#memory) |
| Memory | `bin/dv-memory`: one Markdown store split into global, per-repository, approved-shared and quarantine scopes, with automatic recall, guarded sharing and cleanup — see [Memory](#memory) |
| User config | `config.toml` with a five-alias model catalog, linked to `~/.vibe/config.toml`; also enables the built-in `herdr` plugin (see [herdr pane](#herdr-pane)) |
| Instructions | `AGENTS.md` with voice, scope, and delegation rules, linked to `~/.vibe/AGENTS.md` |

## Install

```sh
git clone https://github.com/yarabramasta/dotvibe.git
cd dotvibe
./install.sh --dry-run   # show what would happen
./install.sh             # install the plugin, backing up anything real it replaces
```

The script copies this repo to `~/.vibe/plugins/dotvibe/` — Vibe loads every
subdirectory there as a user plugin in every session — and links `AGENTS.md` and
`config.toml` into `~/.vibe` (existing files are moved to `<name>.pre-dotvibe.bak`,
never deleted). Re-running it is a no-op.

Then start a new Vibe session (or `/reload-plugins` in a running one) and check
`/plugins` lists `dotvibe`:

```sh
vibe
/plugins
```

## Subagents

Spawned via `agents.spawn`, named `dotvibe:<name>`:

| Subagent | Model alias | Edits | Purpose |
| --- | --- | --- | --- |
| `dotvibe:scout` | `glm-flash-low` | no | Fast read-only codebase exploration |
| `dotvibe:worker` | `ds-flash-low` | yes | Mechanical, fully-specified edits |
| `dotvibe:researcher` | `ds-flash-high` | no | Web research via `pi-web-access`, sourced brief |
| `dotvibe:delegate` | `ds-flash-high` | yes | Self-contained side tasks |
| `dotvibe:reviewer` | `large4-high` | no | Adversarial read of a change |
| `dotvibe:oracle` | `glm53-max` | no | Ambiguous or high-stakes reasoning |

Plan mode is Vibe's stock plan agent; the plugin ships no replacement.

## Models

Plugins can't ship model definitions, so the alias catalog lives in the
user-level `config.toml`:

| Alias | Vendor model | Thinking |
| --- | --- | --- |
| `glm-flash-low` | `zai-glm-5-3-flash` | low |
| `ds-flash-low` | `deepseek-v4-1-flash-1017` | low |
| `ds-flash-high` | `deepseek-v4-1-flash-1017` | high |
| `large4-high` | `mistral-large-4-0` | high |
| `glm53-max` | `zai-glm-5-3` | max |

## Web search (pi-web-access)

Mistral's built-in web search connector is paid and metered, so this plugin does
not rely on it. Instead it ships [`pi-web-access`](https://www.npmjs.com/package/pi-web-access)
— the web-search extension from Pi coding agent — as a stdio MCP server
(`npx -y pi-web-access`), reusing `~/.pi/agent/web-search.json` at its default
path. It provides `web_search`, `fetch_content`, `get_search_content` and
`source_check`, which is what `dotvibe:researcher` is built around.

**Turning it off:** if you don't want it (or don't have Pi's config), disable its
tools in `~/.vibe/config.toml`:

```toml
disabled_tools = ["pi-web-access_*"]
```

`dotvibe:researcher` then runs without web tools. Alternatively, delete
`mcp.json` from the installed plugin at `~/.vibe/plugins/dotvibe/` and run
`/reload-plugins`. Note: a `[[mcp_servers]]` entry in your `config.toml` with the
same name also disables the plugin's server — keep the name unique.

## Memory

`bin/dv-memory` is the plugin's memory layer: one Markdown store under
`~/.vibe/plugin-data/dotvibe/memory`, automatically scoped to the checkout you
are in, with a private review inbox for anything it cannot place. Recall runs on
substantive turns through the `dotvibe:memory-recall` hook, bounded by a token
budget; capture is opt-in (`dv-memory capture`), and shared scopes need an
explicit `dv-memory approve`. Full design, CLI reference and limits:
[docs/memory.md](docs/memory.md).

```sh
export PATH="$HOME/.vibe/plugins/dotvibe/bin:$PATH"   # or call bin/dv-memory
dv-memory capture --text "Deploys go through fly.io; the release job runs on tag push."
dv-memory recall "how do deploys work"
dv-memory review                 # quarantined captures awaiting a decision
dv-memory cleanup --days 90      # stale repo knowledge, dry run
```

The older `basic-memory` MCP server still ships in `mcp.json` as an optional,
separate tool with its own store; its `.memory/` per-repo convention is legacy
and not part of `dv-memory`.

## Prerequisites

All optional — each missing binary just disables the feature that needs it:

| Binary | Purpose |
| --- | --- |
| `vibe` | the CLI itself |
| `python3` | hook scripts and `dv-memory` (stdlib only, no packages) |
| `npx` | `pi-web-access` MCP server (web search only; optional) |
| `uvx` | `basic-memory` MCP server (optional, legacy; not used by `dv-memory`) |
| `rtk` | command rewriting (`dotvibe:rtk-rewrite`) |
| `cymbal` | repo indexing and navigation nudges |
| `ruff` | the repo's own post-edit lint hook |

## Layout

```text
plugin.json                 plugin manifest (ai.mistral.vibe extension)
mcp.json                    pi-web-access + basic-memory MCP servers
bin/dv-memory               scoped memory CLI
bin/bm-mcp                  legacy basic-memory launcher
docs/memory.md              memory design, CLI reference, limits
tests/                      memory tests (python3 -m unittest discover -s tests)
install.sh                  installer
config.toml                 user-level model config        ->  ~/.vibe/config.toml
AGENTS.md                   operating instructions          ->  ~/.vibe/AGENTS.md
skills/                     plugin skills
ai.mistral.vibe/
  hooks.toml + hooks/       plugin hooks (dotvibe:-prefixed)
  memory/dv_memory.py       scoped memory core (stdlib only)
  agents/                   subagents (dotvibe:-prefixed)
.vibe/                      project-local config for this repo only
```

## herdr pane

The shipped `config.toml` sets `enabled_plugins = ["herdr"]`, turning on Vibe's
built-in [herdr](https://docs.mistral.ai/vibe/code/cli/plugins) plugin. Inside a
herdr pane it shows whether Vibe is working, waiting, or idle, and resumes the
session after a herdr restart. Outside herdr it does nothing. **On/off:** remove
the `enabled_plugins` line from `~/.vibe/config.toml` (or set
`disabled_plugins = ["herdr"]`) to turn it off.

## Notes

- Skills and subagents are plugin-prefixed (`/dotvibe:caveman`, `dotvibe:scout`).
- A running session pins plugin content; `/reload-plugins` or a new session picks up changes.
- The plugin format is experimental — a Vibe update can break it.
- Skills in `skills/` are vendored from upstream; see `skills/README.md` for sources.
