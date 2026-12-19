#!/usr/bin/env bash
# Link every skill in this repo into ~/.agents/skills, then into the skills
# folder of every agent on this machine (Claude Code, Factory, Windsurf, Kiro, ...).
#
# A skill is any folder under skills/ with a SKILL.md.
# An agent folder is any folder under ~ that already holds a symlink into
# ~/.agents/skills. That is how `npx skills add -g` installs skills, so agents
# set up by that tool are found without a hard-coded list. ~/.claude/skills is
# always included.
#
# Safe to re-run. It never replaces a real folder, only symlinks.
#
# Usage: ./scripts/link-skills.sh [--dry-run] [--global] [--tools]
#   --global     add missing sections of config/global-snippet.md to existing
#                instruction files (Claude's ~/.claude/CLAUDE.md, Codex's
#                ~/.codex/AGENTS.md, and any detected agent root that holds a
#                CLAUDE.md, AGENTS.md, claude.md, agents.md, GEMINI.md or
#                .goosehints), and link config/poteto-mode-split.md
#                to ~/.agents/poteto-mode-split.md, where the snippet points.
#                Without these lines, agents rarely load the writing skill on
#                their own. --claude-md is kept as an alias for the same thing.
#   --tools      also install each skill's command-line tool: any skill with a
#                cli/pyproject.toml is installed with `uv tool install --editable`,
#                so edits to the repo take effect without a reinstall. Needs uv.
set -euo pipefail
repo="$(cd "$(dirname "$0")/.." && pwd)"
shared="$HOME/.agents/skills"
dry=false
global=false
tools=false
for arg in "$@"; do
  case "$arg" in
    --dry-run) dry=true ;;
    --global|--claude-md) global=true ;;
    --tools) tools=true ;;
    *) echo "unknown option: $arg" >&2; exit 2 ;;
  esac
done

run() { if $dry; then echo "would: $*"; else "$@"; fi; }

# Make a relative link at $2 that points to $1, the same form npx skills uses.
link() {
  local src="$1" dst="$2" rel
  if [ -e "$dst" ] && [ ! -L "$dst" ]; then
    echo "skip $dst: a real folder is already there"
    return
  fi
  # Resolve both parent directories, not the shared skill link itself.
  rel="$(python3 -c 'import os, sys
from pathlib import Path
src, dst = map(Path, sys.argv[1:])
source = src.parent.resolve() / src.name
parent = dst.parent.resolve()
same_parent = source.parent == parent or (parent.exists() and source.parent.exists() and parent.samefile(source.parent))
if not (same_parent and src.name == dst.name):
    print(os.path.relpath(source, parent))' "$src" "$dst")"
  [ -n "$rel" ] || return 0
  run ln -sfn "$rel" "$dst"
}

agent_dirs() {
  python3 - "$HOME" "$shared" <<'PY'
import os
from pathlib import Path
import sys

home, shared = (Path(p).resolve() for p in sys.argv[1:])
def identity(path):
    try:
        stat = path.stat()
        return stat.st_dev, stat.st_ino
    except OSError:
        return os.path.realpath(path)

claude = home / ".claude/skills"
agents = {identity(claude): claude}
shared_id = identity(shared)
skip = {identity(home / name) for name in ("Dropbox", "Library", ".Trash")} | {shared_id}
for root, dirs, files in os.walk(home):
    folder = Path(root)
    if identity(folder) in skip or "\n" in root:
        dirs.clear()
        continue
    dirs[:] = [d for d in dirs if d not in (".git", "node_modules") and "\n" not in d
               and identity(folder / d) not in skip]
    # os.walk does not descend through links, but directory links are in dirs.
    for name in dirs + files:
        link = folder / name
        try:
            if not link.is_symlink():
                continue
            target = folder / os.readlink(link)
            # Path strips trailing slashes and dots. Never follow the skill itself.
            if target.name != ".." and identity(target.parent) == shared_id:
                agents.setdefault(identity(folder), folder)
                break
        except (OSError, RuntimeError):
            continue  # inaccessible or cyclic link
    if len(folder.relative_to(home).parts) >= 4:
        dirs.clear()
for folder in sorted(agents.values()):
    print(folder)
PY
}

run mkdir -p "$shared" "$HOME/.claude/skills"
dirs="$(agent_dirs)"
echo "agent folders: $(echo "$dirs" | wc -l | tr -d ' ')"

# Skip dependency folders: a Python venv can hold packages that ship their own
# SKILL.md (typer does), and those must not be linked as skills.
find "$repo/skills" -name SKILL.md -not -path '*/node_modules/*' -not -path '*/.venv/*' \
  -not -path '*/site-packages/*' | while read -r f; do
  dir="$(dirname "$f")"
  name="$(basename "$dir")"
  # The shared copy points at this repo. Agent folders point at the shared copy.
  if [ -e "$shared/$name" ] && [ ! -L "$shared/$name" ]; then
    echo "skip $name: $shared/$name is a real folder"
    continue
  fi
  run ln -sfn "$dir" "$shared/$name"
  while IFS= read -r agent; do
    link "$shared/$name" "$agent/$name"
  done <<< "$dirs"
  if ! $dry; then echo "linked $name"; fi
done

if $global; then
  snippet="$repo/config/global-snippet.md"
  link "$repo/config/poteto-mode-split.md" "$HOME/.agents/poteto-mode-split.md"
  # Existing instruction files: Claude's CLAUDE.md, Codex's AGENTS.md,
  # and any other agent root that already holds one of the names below (Gemini
  # reads GEMINI.md, Goose .goosehints). The agent_dirs() list is skills
  # folders; their parent is the agent root.
  # Resolve aliases once, including case variants on case-insensitive disks.
  targets="$(python3 -c '
from pathlib import Path
import sys
home = Path(sys.argv[1])
files = [home / ".claude/CLAUDE.md", home / ".codex/AGENTS.md"]
for folder in sys.stdin:
    root = Path(folder.rstrip("\n")).parent
    for name in ("CLAUDE.md", "AGENTS.md", "claude.md", "agents.md", "GEMINI.md", ".goosehints"):
        files.append(root / name)
seen = set()
for path in files:
    if not path.is_file():
        continue
    info = path.stat()
    key = info.st_dev, info.st_ino
    if key not in seen:
        print(path)
        seen.add(key)
' "$HOME" <<< "$dirs")"
  while IFS= read -r target; do
    [ -n "$target" ] || continue
    # Append only the sections the target does not already carry. A heading alone
    # proves nothing, because the target may hold a heading of the same name with
    # different text under it. Presence is the section's marker, or, for an
    # install made before markers existed, its instruction line.
    missing="$(python3 - "$snippet" "$target" <<'PY'
import pathlib, sys

src, dst = pathlib.Path(sys.argv[1]), pathlib.Path(sys.argv[2])
have = dst.read_text() if dst.exists() else ""

blocks, cur = [], []
for line in src.read_text().splitlines(keepends=True):
    if line.startswith("# ") and cur:
        blocks.append("".join(cur))
        cur = []
    cur.append(line)
if cur:
    blocks.append("".join(cur))

def identity(block):
    lines = block.splitlines()
    for i, line in enumerate(lines):
        if line.startswith("<!-- way-of-working-snippet:"):
            instruction = next((l.strip() for l in lines[i + 1:] if l.strip()), "")
            return line.strip(), instruction
    raise SystemExit(f"snippet section has no marker comment: {lines[0]!r}")

out = []
for block in blocks:
    tag, instruction = identity(block)
    if tag in have or (instruction and instruction in have):
        continue
    out.append(block.rstrip() + "\n")
sys.stdout.write("\n".join(out))
PY
)"
    if [ -z "$missing" ]; then
      echo "$target already has every snippet section"
    elif $dry; then
      echo "would: append the missing section(s) of $snippet to $target"
    else
      { [ -s "$target" ] && echo; printf '%s' "$missing"; } >> "$target"
      echo "added the missing section(s) to $target"
    fi
  done <<< "$targets"
fi

if $tools; then
  if ! command -v uv >/dev/null 2>&1; then
    echo "skip tools: uv is not installed (https://docs.astral.sh/uv/)" >&2
  else
    find "$repo/skills" -path '*/cli/pyproject.toml' -not -path '*/node_modules/*' \
      -not -path '*/.venv/*' -not -path '*/site-packages/*' | while read -r py; do
      cli="$(dirname "$py")"
      run uv tool install --editable --force "$cli"
      if ! $dry; then echo "installed tool from ${cli#$repo/}"; fi
    done
  fi
fi
