# Skills vendored from upstream

These are copies, not forks. Upstream is the source of truth; local edits here
are a bug report waiting to happen.

| Skill | Source | Refresh |
| --- | --- | --- |
| `ponytail` | `pi-ponytail` npm package (`skills/ponytail/SKILL.md`) | re-copy from `~/.pi/agent/npm/node_modules/pi-ponytail/` |
| `caveman` | https://github.com/JuliusBrussee/caveman (`skills/caveman/`), Apache-2.0 | `npx skills add JuliusBrussee/caveman -a vibe` or re-copy from upstream |
| `grilling` | https://github.com/mattpocock/skills (`skills/productivity/grilling/`) | re-copy from upstream |
| `perfect-docs` | https://github.com/mattpocock/skills (`skills/in-progress/perfect-docs/`) | re-copy from upstream |
| `function-rhythm` | `pesonamalang.id` `.agents/skills/function-rhythm/` — **locally generalized** from TypeScript-only to any language | re-copy from upstream and re-apply the generalization |

These skills ship inside the `dotvibe` plugin, so Vibe exposes them prefixed:
`/dotvibe:caveman`, `/dotvibe:ponytail`, etc. Skills installed with
`npx skills add` into `~/.agents/skills/` are unaffected and stay unprefixed.

The skills here are deliberately generic — this is a global, device-wide setup.
Project-specific rules belong in each project's own `./.vibe/`, not here.

`flatten-fake-layers` (pesonamalang.id, Alex Nahas, MIT) is deliberately **not**
here: its detector is TypeScript-only, and this is a global setup — it belongs in
a project-scope plugin (`./.vibe/plugins/flatten-fake-layers/`) inside TS repos.

`karpathy-guidelines` is not a skill: it lives in
`ai.mistral.vibe/knowledge/karpathy-guidelines/` (source:
https://github.com/multica-ai/andrej-karpathy-skills, MIT), so the agent
reads it on demand as `dotvibe:karpathy-guidelines` instead of loading it
every session.
