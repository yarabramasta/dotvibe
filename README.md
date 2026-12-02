# dotvibe

Dotfiles for the [Mistral Vibe CLI](https://docs.mistral.ai/vibe/code): config, hooks,
agents, prompts and shared skills, linked into `~/.vibe` and `~/.agents`.

Built for a "sustain" model tier — cheap models for exploration and mechanical work,
frontier models only where judgement is needed.

## Layout

```text
vibe/.vibe/            ->  ~/.vibe/
  config.toml             models, compaction, MCP, subagent limits
  hooks.toml              global hooks (strict = false everywhere)
  AGENTS.md               static operating instructions
  hooks/                  python hook scripts
  prompts/                system prompt fragments
  agents/                 agent + subagent profiles
agents/.agents/skills/ ->  ~/.agents/skills/  (one symlink per skill)
link-vibe.sh           the linker
.vibe/                 project-local config for THIS repo (not linked)
```

## Install

```sh
./link-vibe.sh --dry-run   # show what would happen
./link-vibe.sh             # link, backing up anything real it replaces
```

Then trust the folder so project-level `.vibe/` may run:

```sh
cd ~/Development/github.com/yarabramasta/dotvibe && vibe --trust
```

Or inside Vibe: `/trusted-folders`.

### The symlink boundary

`~/.vibe` is **never** symlinked as a whole directory. Vibe writes live state into it
(`.env`, `vibehistory`, `trusted_folders.toml`, `connector_bootstrap_cache.json`,
`logs/`, `plugins/`, `cache/`) and symlinking the directory would push that state into
git or clobber it. Only tracked files and subdirectories are linked, one at a time.

`~/.agents/skills` is likewise linked **per skill**, not wholesale — `npx skills add`
owns that directory and a parent symlink would hide everything it installs later.

Existing real files are moved to `<name>.pre-dotvibe.bak` once, never deleted, and the
script is idempotent: re-running it is a no-op.

## Models

Aliases keep the intent visible in `config.toml` and in `/model`. Every entry carries
`auto_compact_threshold = 120000` to override the catalog default of 400000, and an
explicit `alias` because Vibe keys its internal model map by alias, falling back to
`name` — two entries on the same vendor model would otherwise collide.

| Alias | Vendor model | Thinking | Used by |
| --- | --- | --- | --- |
| `glm-flash-low` | `zai-glm-5-3-flash` | low | `scout`, compaction, smart-approve |
| `ds-flash-low` | `deepseek-v4-1-flash-1017` | low | `worker` |
| `ds-flash-high` | `deepseek-v4-1-flash-1017` | high | session default, `researcher`, `delegate` |
| `large4-high` | `mistral-large-4-0` | high | `reviewer` |
| `glm53-max` | `zai-glm-5-3` | max | `oracle` |

`deepseek-v4-1-flash-1017` accepts only `off`/`low`/`high`/`max` — `medium` is rejected
by the endpoint with HTTP 400, which is why the middle tier is `low`.

## Agents

`plan` is user-facing (`agent_type = "agent"`, selectable with `--agent plan`); the other
six are subagents, spawned by the agent via `agents.spawn`.

| Agent | Type | Model | Edits | Purpose |
| --- | --- | --- | --- | --- |
| `plan` | agent | `ds-flash-high` | no | Explore, then propose a plan before any change |
| `scout` | subagent | `glm-flash-low` | no | Fast read-only codebase exploration |
| `worker` | subagent | `ds-flash-low` | yes | Mechanical, fully-specified edits |
| `researcher` | subagent | `ds-flash-high` | no | Web research via `pi-web-access`, sourced brief |
| `delegate` | subagent | `ds-flash-high` | yes | Self-contained side tasks |
| `reviewer` | subagent | `large4-high` | no | Adversarial read of a change |
| `oracle` | subagent | `glm53-max` | no | Ambiguous or high-stakes reasoning |

An `agent_type = "agent"` profile cannot set `safety` or `permission = "always"` — only
the approval policy decides what runs unprompted, and Vibe reports anything else as
ignored. That is why `plan.toml` omits both.

`main.toml` is reserved by Vibe for hook matching; never name an agent that.

## Hooks

All hooks are `strict = false`, so a missing binary degrades to a warning instead of
denying tool calls or ending turns.

### Global (`~/.vibe/hooks.toml`)

| Hook | Point | Fires on | Does |
| --- | --- | --- | --- |
| `rtk-rewrite` | `pre_tool` | `bash` | Rewrites verbose shell commands through `rtk` |
| `cymbal-remind` | `session_start` | — | Injects cymbal navigation reminders as context |
| `cymbal-nudge` | `pre_tool` | `bash`, `process_start`, `read_file` | Suggests a cymbal equivalent when reaching for grep |

`rtk-rewrite` needs a wrapper because Vibe sends the qualified name `file_system.bash`
while `rtk hook vibe` only rewrites when it sees the literal `bash`; the hook's own
`match` still fires thanks to leaf-name matching, so the no-op stayed hidden behind
`strict = false`. The wrapper normalizes the name first.

### Project (`./.vibe/hooks.toml`)

`project-lint` — `post_tool` on `edit`/`write_file`, lints the single edited file.
Deliberately scoped to what this repo actually is: `ruff` for Python (pinned
`--select E4,E7,E9,F`, auto-format with a re-read note), `bash -n` for shell, stdlib
`tomllib` for TOML. No whole-repo builds, 15s per tool, silent unless something changed
or failed.

Project hooks only run when the folder is trusted.

## Skills

`caveman` and `ponytail` are vendored here and linked individually into
`~/.agents/skills`, so both Pi and Vibe load them unprefixed (`/caveman`, `/ponytail`).
See `agents/.agents/skills/README.md` for upstream sources and how to refresh them.

## Prerequisites

Required for the hooks to do anything (all optional — each degrades silently):

| Binary | Purpose |
| --- | --- |
| `vibe` ≥ 3.1.1 | `session_start` hooks |
| `rtk` | command rewriting |
| `cymbal` | repo indexing, navigation nudges |
| `python3` | hook scripts |
| `npx` | `pi-web-access` MCP server |
| `ruff` | Python formatting and linting |

GNU Stow is **not** used — `link-vibe.sh` handles linking.

## MCP

`pi-web-access` runs over stdio via `npx -y pi-web-access` and reuses
`~/.pi/agent/web-search.json` at its default path. It provides `web_search`,
`fetch_content`, `get_search_content` and `source_check`, which is what the
`researcher` subagent is built around.

## Conventions worth knowing

- Top-level keys in `config.toml` must stay **above** the first `[[...]]` table.
- `[compaction_model]` needs a full `ModelConfig` (`name`, `provider`, `alias`,
  `thinking`); a bare `model = "..."` is silently dropped.
- Hook timeout field is `timeout`, not `timeout_s`.
- `strict = true` is only legal on `pre_tool`, `post_tool`, `pre_agent`, `pre_llm` and
  `post_llm`.
- `[[mcp_servers]]` requires `name`, `transport` and `command`.
