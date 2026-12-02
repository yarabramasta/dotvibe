# Skills vendored from upstream

These are copies, not forks. Upstream is the source of truth; local edits here
are a bug report waiting to happen.

| Skill | Source | Refresh |
| --- | --- | --- |
| `ponytail` | `pi-ponytail` npm package (`skills/ponytail/SKILL.md`) | re-copy from `~/.pi/agent/npm/node_modules/pi-ponytail/` |
| `caveman` | https://github.com/JuliusBrussee/caveman (`skills/caveman/`), Apache-2.0 | `npx skills add JuliusBrussee/caveman -a vibe` or re-copy from upstream |

`~/.agents/skills/` is linked per-skill, one symlink per skill directory — never
the parent directory. `npx skills add` owns that directory too, and a parent
symlink would hide every skill npx installs after setup.
