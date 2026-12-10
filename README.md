# dotvibe

A [Mistral Vibe CLI](https://docs.mistral.ai/vibe/code) **plugin** (Agent Plugins
1.0 format) bundling skills, hooks, subagents, and an MCP server, plus the two
user-level files a plugin cannot ship (`AGENTS.md`, `config.toml`).

Built for a "sustain" model tier — cheap models for exploration and mechanical work,
frontier models only where judgement is needed.

## Layout

```text
plugin.json                 plugin manifest (ai.mistral.vibe extension, schemaVersion 1)
mcp.json                    pi-web-access MCP server
install.sh                  the installer (replaces the old link-vibe.sh)
config.toml                 user-level config: models, compaction  ->  ~/.vibe/config.toml
AGENTS.md                   static operating instructions           ->  ~/.vibe/AGENTS.md
skills/                     plugin skills (prefixed: /dotvibe:caveman)
ai.mistral.vibe/
  hooks.toml                plugin hooks (dotvibe:-prefixed, ${PLUGIN_ROOT} paths)
  hooks/                    python hook scripts
  agents/                   subagents (dotvibe:-prefixed)
.vibe/                      project-local config for THIS repo (not part of the plugin)
```

## Install

```sh
./install.sh --dry-run   # show what would happen
./install.sh             # install the plugin, backing up anything real it replaces
```

Then start a new session (or `/reload-plugins` in a running one) and check
`/plugins` lists `dotvibe`. Project plugins only run in trusted folders:

```sh
cd ~/Development/github.com/yarabramasta/dotvibe && vibe --trust
```

Or inside Vibe: `/trusted-folders`.

### Why a plugin and not symlinks

Vibe loads every subdirectory of `~/.vibe/plugins/` as a user plugin, so the
whole setup installs with one copy — no per-file symlinking. `~/.vibe` itself is
**never** symlinked as a whole directory: Vibe writes live state into it
(`.env`, `vibehistory`, `trusted_folders.toml`, `logs/`, `cache/`,
`plugin-data/`) and a directory symlink would push that state into git or clobber
it. Only `AGENTS.md` and `config.toml` are linked individually, with existing
real files moved to `<name>.pre-dotvibe.bak` once, never deleted. The script is
idempotent: re-running it is a no-op.

### Plugin behavior worth knowing

- Skills and subagents are **prefixed**: `/dotvibe:caveman`, `dotvibe:scout`.
- A running session pins plugin content; run `/reload-plugins` (or start a new
  session) after updating the plugin.
- The plugin format is experimental — a Vibe update can break it.
- `plan` mode is Vibe's stock plan agent; this plugin ships no replacement.

## Models

Aliases keep the intent visible in `config.toml` and in `/model`. Plugins cannot
ship model definitions, so the catalog lives in the user-level `config.toml`.
Every entry carries `auto_compact_threshold = 120000` to override the catalog
default of 400000, and an explicit `alias` because Vibe keys its internal model
map by alias, falling back to `name` — two entries on the same vendor model
would otherwise collide.

| Alias | Vendor model | Thinking | Used by |
| --- | --- | --- | --- |
| `glm-flash-low` | `zai-glm-5-3-flash` | low | `dotvibe:scout`, compaction, smart-approve |
| `ds-flash-low` | `deepseek-v4-1-flash-1017` | low | `dotvibe:worker` |
| `ds-flash-high` | `deepseek-v4-1-flash-1017` | high | session default, `dotvibe:researcher`, `dotvibe:delegate` |
| `large4-high` | `mistral-large-4-0` | high | `dotvibe:reviewer` |
| `glm53-max` | `zai-glm-5-3` | max | `dotvibe:oracle` |

`deepseek-v4-1-flash-1017` accepts only `off`/`low`/`high`/`max` — `medium` is
rejected by the endpoint with HTTP 400, which is why the middle tier is `low`.

## Subagents

All six are plugin subagents (`ai.mistral.vibe/agents/`), spawned via
`agents.spawn` and named `dotvibe:<name>`. Plugins cannot define user-selectable
agents, which is why plan mode is Vibe's stock agent.

| Subagent | Model | Edits | Purpose |
| --- | --- | --- | --- |
| `dotvibe:scout` | `glm-flash-low` | no | Fast read-only codebase exploration |
| `dotvibe:worker` | `ds-flash-low` | yes | Mechanical, fully-specified edits |
| `dotvibe:researcher` | `ds-flash-high` | no | Web research via `pi-web-access`, sourced brief |
| `dotvibe:delegate` | `ds-flash-high` | yes | Self-contained side tasks |
| `dotvibe:reviewer` | `large4-high` | no | Adversarial read of a change |
| `dotvibe:oracle` | `glm53-max` | no | Ambiguous or high-stakes reasoning |

`main.toml` is reserved by Vibe for hook matching; never name an agent that.

## Hooks

All hooks are `strict = false`, so a missing binary degrades to a warning instead
of denying tool calls or ending turns. They ship in the plugin as
`dotvibe:<name>` and address their scripts through `$PLUGIN_ROOT`.

| Hook | Point | Fires on | Does |
| --- | --- | --- | --- |
| `dotvibe:rtk-rewrite` | `pre_tool` | `bash` | Rewrites verbose shell commands through `rtk` |
| `dotvibe:cymbal-remind` | `session_start` | — | Injects cymbal navigation reminders as context |
| `dotvibe:cymbal-nudge` | `pre_tool` | `bash`, `process_start`, `read_file` | Suggests a cymbal equivalent when reaching for grep |

`rtk-rewrite` needs a wrapper because Vibe sends the qualified name
`file_system.bash` while `rtk hook vibe` only rewrites when it sees the literal
`bash`; the hook's own `match` still fires thanks to leaf-name matching, so the
no-op stayed hidden behind `strict = false`. The wrapper normalizes the name
first.

### Project (`./.vibe/hooks.toml`)

`project-lint` — `post_tool` on `edit`/`write_file`, lints the single edited
file. Deliberately scoped to what this repo actually is: `ruff` for Python
(pinned `--select E4,E7,E9,F`, auto-format with a re-read note), `bash -n` for
shell, stdlib `tomllib` for TOML. No whole-repo builds, 15s per tool, silent
unless something changed or failed.

Project hooks only run when the folder is trusted.

## Skills

`caveman` and `ponytail` are vendored here and ship inside the plugin, so Vibe
loads them as `/dotvibe:caveman` and `/dotvibe:ponytail`. See
`skills/README.md` for upstream sources and how to refresh them.

## Prerequisites

Required for the hooks to do anything (all optional — each degrades silently):

| Binary | Purpose |
| --- | --- |
| `vibe` | the CLI itself; plugins need a recent version |
| `rtk` | command rewriting |
| `cymbal` | repo indexing, navigation nudges |
| `python3` | hook scripts |
| `npx` | `pi-web-access` MCP server |
| `ruff` | Python formatting and linting |

## MCP

`pi-web-access` is declared in the plugin's `mcp.json` and runs over stdio via
`npx -y pi-web-access`, reusing `~/.pi/agent/web-search.json` at its default
path. It provides `web_search`, `fetch_content`, `get_search_content` and
`source_check`, which is what the `dotvibe:researcher` subagent is built
around. If a `[[mcp_servers]]` entry in `config.toml` uses the same name, Vibe
disables the plugin's server — keep the name unique.

## Conventions worth knowing

- Top-level keys in `config.toml` must stay **above** the first `[[...]]` table.
- `[compaction_model]` needs a full `ModelConfig` (`name`, `provider`, `alias`,
  `thinking`); a bare `model = "..."` is silently dropped.
- Hook timeout field is `timeout`, not `timeout_s`.
- `strict = true` is only legal on `pre_tool`, `post_tool`, `pre_agent`, `pre_llm`
  and `post_llm`.
- Plugin `mcp.json` requires the exact 1.0.0 `$schema` and `mcpServers` as its
  only top-level key, or Vibe loads none of its servers.
- Plugin subagent files need `schema_version = 1` and snake_case keys.
