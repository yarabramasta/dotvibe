#!/usr/bin/env bash
# Install dotvibe as a user-level Vibe plugin.
#
# 1. Copies this repo (minus .git) to ~/.vibe/plugins/dotvibe/ — Vibe loads
#    every subdirectory of ~/.vibe/plugins/ as a user plugin in every session.
# 2. Links the two user-level files that cannot live in a plugin (plugins
#    cannot ship model aliases or always-on instructions) into ~/.vibe:
#    AGENTS.md and config.toml.
#
# ~/.vibe itself is never symlinked: Vibe writes live state into it (.env,
# vibehistory, trusted_folders.toml, logs/, cache/, plugin-data/), and a
# directory symlink would push that state into git.
#
# Idempotent: safe to re-run. An existing real file is moved aside to
# <name>.pre-dotvibe.bak once, never deleted.

set -euo pipefail

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
VIBE_DIR="$HOME/.vibe"
PLUGIN_DIR="$VIBE_DIR/plugins/dotvibe"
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

log "dotvibe plugin -> $PLUGIN_DIR"
log "dotvibe user files -> $VIBE_DIR"
(( DRY_RUN )) && log "(dry run: nothing is written)"

if (( DRY_RUN )); then
    log "  would: copy $REPO (minus .git) to $PLUGIN_DIR"
else
    mkdir -p "$VIBE_DIR/plugins"
    tmp="$PLUGIN_DIR.tmp.$$"
    cp -R "$REPO" "$tmp"
    # Install source, not scratch state: no git metadata, no caches, no bytecode.
    rm -rf "$tmp/.git" "$tmp/.ruff_cache"
    find "$tmp" -name '__pycache__' -type d -prune -exec rm -rf {} +
    find "$tmp" \( -name '*.pyc' -o -name '.DS_Store' \) -delete
    rm -rf "$PLUGIN_DIR"
    mv "$tmp" "$PLUGIN_DIR"
    log "ok    $PLUGIN_DIR"
fi

# User-level files that stay outside the plugin.
link "$REPO/AGENTS.md"   "$VIBE_DIR/AGENTS.md"
link "$REPO/config.toml" "$VIBE_DIR/config.toml"

log "done. Start a new session or run /reload-plugins to pick up the plugin."
