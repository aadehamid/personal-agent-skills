#!/usr/bin/env bash
# Update Compound Engineering (EveryInc/compound-engineering-plugin) and sync
# its skills into every agent on this machine.
#
# The clone lives in ~/Projects/compound-engineering-plugin. Each CE skill is
# copied into ~/.agents/skills (the shared source of truth), then linked into
# every agent's skills folder: ~/.claude/skills, the default ~/.hermes/skills,
# and each ~/.hermes/profiles/*/skills. Claude and Codex also install CE as a
# plugin from their own marketplaces; this script keeps the shared copies in
# step with the latest release so every agent (including Hermes profiles that
# do not use those marketplaces) sees the same skills.
#
# Safe to re-run. It replaces only CE's own copies in ~/.agents/skills and
# links it owns; a real folder or another provider's link is left alone. It
# removes links whose CE skill no longer exists upstream. Older unmarked
# copies are left alone. Review them and move them aside before reinstalling.
#
# Usage: ./scripts/update-ce.sh [--dry-run]
# Optional: ln -s "$PWD/scripts/update-ce.sh" ~/.local/bin/update-ce
set -euo pipefail
command -v python3 >/dev/null || { echo "update-ce needs python3" >&2; exit 1; }
repo="$HOME/Projects/compound-engineering-plugin"
src="$repo/skills"
shared="$HOME/.agents/skills"
# ~/.claude/skills always; other agents only if they are installed.
agent_dirs=("$HOME/.claude/skills")
[ -d "$HOME/.hermes" ] && agent_dirs+=("$HOME/.hermes/skills")
# Every Hermes profile is an agent too; link CE into each one.
for p in "$HOME"/.hermes/profiles/*/skills; do
  [ -d "$p" ] && agent_dirs+=("$p")
done
dry=false
if [ "$#" -eq 1 ] && [ "$1" = "--dry-run" ]; then
  dry=true
elif [ "$#" -ne 0 ]; then
  echo "usage: $0 [--dry-run]" >&2
  exit 2
fi
run() { if $dry; then echo "would: $*"; else "$@"; fi; }

if [ -d "$repo/.git" ]; then
  run git -C "$repo" pull --ff-only --quiet
else
  run mkdir -p "$(dirname "$repo")"
  run git clone --quiet https://github.com/EveryInc/compound-engineering-plugin "$repo"
fi
if [ ! -d "$src" ]; then echo "no CE clone yet; run without --dry-run first"; exit 0; fi
echo "CE $(grep -m1 '\"version\"' "$repo/package.json" | tr -dc '0-9.') at $(git -C "$repo" rev-parse --short HEAD)"

# Resolve the optional ~/.local/bin/update-ce link before locating the helper.
helper="$(python3 -c 'from pathlib import Path; import sys; print(Path(sys.argv[1]).resolve().with_name("ce_sync.py"))' "$0")"
exec python3 "$helper" "$src" "$shared" "$dry" "${agent_dirs[@]}"
