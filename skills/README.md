# Skills vendored from upstream

These are copies, not forks. Upstream is the source of truth; local edits here
are a bug report waiting to happen.

| Skill | Source | Refresh |
| --- | --- | --- |
| `ponytail` | `pi-ponytail` npm package (`skills/ponytail/SKILL.md`) | re-copy from `~/.pi/agent/npm/node_modules/pi-ponytail/` |
| `caveman` | https://github.com/JuliusBrussee/caveman (`skills/caveman/`), Apache-2.0 | `npx skills add JuliusBrussee/caveman -a vibe` or re-copy from upstream |
| `grilling` | https://github.com/mattpocock/skills (`skills/productivity/grilling/`) | re-copy from upstream |
| `perfect-docs` | https://github.com/mattpocock/skills (`skills/in-progress/perfect-docs/`) | re-copy from upstream |
| `karpathy-guidelines` | https://github.com/multica-ai/andrej-karpathy-skills (`skills/karpathy-guidelines/`), MIT | re-copy from upstream |
| `function-rhythm` | `pesonamalang.id` `.agents/skills/function-rhythm/` — **locally generalized** from TypeScript-only to any language | re-copy from upstream and re-apply the generalization |
| `flatten-fake-layers` | `pesonamalang.id` `.agents/skills/flatten-fake-layers/` (Alex Nahas), MIT | re-copy from upstream |

These skills ship inside the `dotvibe` plugin, so Vibe exposes them prefixed:
`/dotvibe:caveman`, `/dotvibe:ponytail`. Skills installed with `npx skills add`
into `~/.agents/skills/` are unaffected and stay unprefixed.
