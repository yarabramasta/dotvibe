#!/usr/bin/env bash
# Link this repo's Vibe config into ~/.vibe and ~/.agents.
#
# Strict symlink boundary: ~/.vibe and ~/.agents are NEVER symlinked as whole
# directories. Vibe writes .env, vibehistory, trusted_folders.toml,
# connector_bootstrap_cache.json, logs/, plugins/, cache/ and more into
# ~/.vibe, and `npx skills add` writes into ~/.agents/skills. Only the specific
# tracked files and subdirectories below are linked, one at a time.
#
# Idempotent: safe to re-run. An existing real file or directory is moved aside
# to <name>.pre-dotvibe.bak once, never deleted.

set -euo pipefail

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
VIBE_DIR="$HOME/.vibe"
SKILLS_DIR="$HOME/.agents/skills"
DRY_RUN=0

[[ "${1:-}" == "--dry-run" ]] && DRY_RUN=1

log() { printf '%s\n' "$*"; }
run() {
    if (( DRY_RUN )); then
        log "  would: $*"
    else
        "$@"
    fi
}

# link <source> <target>
# Links source to target. If target exists as a real file/dir it is backed up
# once; if it is already the right symlink it is left alone.
link() {
    local src="$1" dst="$2"

    if [[ ! -e "$src" ]]; then
        log "SKIP  $dst (missing source: $src)"
        return 0
    fi

    if [[ -L "$dst" ]]; then
        if [[ "$(readlink "$dst")" == "$src" ]]; then
            log "ok    $dst"
            return 0
        fi
        log "LINK  $dst (repointing from $(readlink "$dst"))"
        run rm -f "$dst"
    elif [[ -e "$dst" ]]; then
        local backup="$dst.pre-dotvibe.bak"
        if [[ -e "$backup" ]]; then
            log "WARN  $dst exists and $backup already exists; leaving both alone"
            return 0
        fi
        log "BACK  $dst -> $backup"
        run mv "$dst" "$backup"
    else
        log "LINK  $dst"
    fi

    run ln -s "$src" "$dst"
}

log "dotvibe -> $VIBE_DIR, $SKILLS_DIR"
(( DRY_RUN )) && log "(dry run: nothing is written)"

run mkdir -p "$VIBE_DIR" "$SKILLS_DIR"

# ~/.vibe: tracked files, one at a time.
link "$REPO/vibe/.vibe/config.toml" "$VIBE_DIR/config.toml"
link "$REPO/vibe/.vibe/hooks.toml"  "$VIBE_DIR/hooks.toml"
link "$REPO/vibe/.vibe/AGENTS.md"   "$VIBE_DIR/AGENTS.md"
link "$REPO/vibe/.vibe/hooks"       "$VIBE_DIR/hooks"
link "$REPO/vibe/.vibe/prompts"     "$VIBE_DIR/prompts"
link "$REPO/vibe/.vibe/agents"      "$VIBE_DIR/agents"

# ~/.agents/skills: per-skill links. An existing skill directory is backed up.
for skill_dir in "$REPO"/agents/.agents/skills/*/; do
    [[ -d "$skill_dir" ]] || continue
    link "${skill_dir%/}" "$SKILLS_DIR/$(basename "$skill_dir")"
done

log "done."
