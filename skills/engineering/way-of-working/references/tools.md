# Locate helper skills

Search for `SKILL.md` in the host's installed skill roots first. Exclude virtual
environments, dependency directories, and caches from content searches. If a
helper is absent there, search plugin caches for that helper's `SKILL.md`.
A plugin file that can be read is not necessarily installed in the host's catalog.
Report that distinction; install or link it only within the user's authorization.

## Herdr

Herdr TUI (the `herdr` CLI) is the terminal multiplexer the independent review prefers
(`before-push.md`); Rex and the Herdr app, below, are the other hosts.
Install and verify it once per machine:

- **Binary.** Install from the herdr repo's install instructions
  (`https://github.com/herdrdev/herdr`). Verify with `command -v herdr` and
  `herdr --version`.
- **Skill.** Link the `herdr` skill into the shared skill root and every agent's
  skills folder, the same way other skills are linked. The skill lives at
  `skills/herdr/SKILL.md` in the herdr repo. It is what tells an agent how to
  drive Herdr; without it, the review recipe has no instructions to follow.
- **Server.** Start the Herdr server and confirm it is running with `herdr status`.
  The review commands need a live server. The server starts when Herdr launches;
  if `herdr status` reports it not running, start it per the herdr docs.
- **Agent integration.** For an agent to be recognized and controlled inside a
  Herdr pane, install its integration with `herdr integration install <name>`
  (for example `hermes`, `codex`, `claude`). This gives session-resume after a
  server restart and reliable lifecycle state.

## Rex

Rex (Superlogical, beta) is the second host for the independent review. Inside a Rex
pane (`REX_SESSION` set) and outside Herdr, `herdr-review.sh` hands off to
`rex-review.sh` (`before-push.md`, "In Rex").

- **App and CLI.** The macOS app is open to beta testers
  (`https://www.superlogical.com/rex/docs/installation`). The app ships the `rex` CLI
  and puts it on the path of its own panes. Verify with `rex whoami --json` from a Rex pane.
- **Skill.** `rex skill setup` installs a `rex` skill stub that runs `rex __internal skill`,
  the guide for the installed version.
- **What it cannot tell.** Rex shows the status a program reports with OSC 7501
  (`https://www.superlogical.com/rex/docs/build/program-status`). On 2026-10-24 Claude Code
  reported one; Kimi Code 2.3.1, the Cursor agent CLI 2026.10.22 and Codex CLI 0.164.0 did
  not. So `rex-review.sh` reads the reviewer's state from the pane's process and the bottom
  of its screen, and a reported status, when one appears, comes first.

## Herdr app (hc)

The Herdr app is the third host for the independent review. It runs on herdr-core, whose CLI
is `hc`, and is a separate program from Herdr TUI: the two share no terminals (herdr.dev FAQ,
"How is it different from Herdr TUI?", 2026-10-29). In an hc terminal (`HC_TERMINAL_ID` set)
outside Herdr TUI and Rex, `herdr-review.sh` hands off to `hc-review.sh` (`before-push.md`,
"In the Herdr app").

- **App and CLI.** Install from `https://herdr.dev/download/`. Verify with `command -v hc`
  and `hc server status`.
- **Guides.** `hc --skill` prints the current manual for driving agents with `hc`;
  `~/.config/herdr-app/AGENTS.md` covers the window itself (layouts, keys, mods).
- **What it tells.** `hc get <t>` gives a status only for a program that reports one with
  OSC 7501. On 2026-10-29 Codex CLI 0.166.0 reported one and the Cursor agent CLI
  2026.10.22 did not; Kimi Code was not checked. `hc-review.sh` reads a reviewer that reports
  none from its screen.

## no-mistakes

no-mistakes runs the fast path (`fast-path.md`): a local gate remote and a background daemon that review, test and document a pushed branch in a disposable worktree, then push it and open the pull request.

- **Binary.** Install from `https://github.com/kunchenguid/no-mistakes`. Verify with `no-mistakes --version` (v1.106.1 or later) and `no-mistakes doctor` from the repository.
- **Skill.** `no-mistakes init` also installs a `/no-mistakes` skill in `~/.claude/skills` and `~/.agents/skills`. The commands in `fast-path.md` are enough to drive a run.
- **Configuration it trusts.** Per-repository settings come only from `.no-mistakes.yaml` on the default branch; machine settings, the reviewer `agent` among them, from `~/.no-mistakes/config.yaml`.

## pstack (optional)

Optional workflow skills from `cursor/plugins`, including `create-formal-verification-skill`, `maintain-formal-verification-skill`, and `statechart`. All three set `disable-model-invocation: true`, so agents cannot call them via a skill tool; ask the owner to invoke the slash command or read the installed `SKILL.md` directly when permitted.

- **Install or update.** Run `./scripts/update-pstack.sh` from `personal-agent-skills`. It clones or pulls `cursor/plugins` into `~/Projects/cursor-plugins`, links skills (excluding `unslop`) into `~/.agents/skills`, `~/.claude/skills`, `~/.hermes/skills` (when `~/.hermes` exists), and existing `~/.hermes/profiles/*/skills`, and links subagents into `~/.claude/agents`. When `~/.agents/skills/unslop/SKILL.md` exists, it also points any cached Cursor `pstack` plugin's `skills/unslop` (matched by `.cursor-plugin/plugin.json` naming `pstack`) at that alias and moves the original folder to `~/.local/share/pstack-unslop-backup`. Cursor installs `pstack` from its own marketplace into `~/.cursor/plugins/cache/*/*/*/skills/`.
- **Verify installed.** Check exact paths in installed skill roots first (exits `0` only if all three skills exist as regular files or symlinks to regular files in at least one installed root; prints missing names and exits `1` otherwise):
  ```bash
  python3 -c '
  import json, pathlib, sys
  skills = ("create-formal-verification-skill", "maintain-formal-verification-skill", "statechart")
  home = pathlib.Path.home()
  roots = [home / ".agents/skills", home / ".claude/skills", home / ".hermes/skills"]
  roots += sorted(p for p in (home / ".hermes/profiles").glob("*/skills") if p.is_dir())
  found = {s: [str(r / s / "SKILL.md") for r in roots if (r / s / "SKILL.md").is_file()] for s in skills}
  for s, paths in found.items():
      print(f"{s}: " + (", ".join(paths) if paths else "MISSING in installed roots"))
  if not all(found.values()):
      def is_pstack(p):
          try:
              return json.loads((p / ".cursor-plugin/plugin.json").read_text()).get("name") == "pstack"
          except (OSError, ValueError, AttributeError):
              return False
      for c in sorted(p for p in (home / ".cursor/plugins/cache").glob("*/*/*") if is_pstack(p)):
          hits = [s for s in skills if (c / "skills" / s / "SKILL.md").is_file()]
          if hits: print(f"cursor-cache (not active root unless running Cursor): {c} -> {hits}")
      sys.exit(1)
  '
  ```
- **When absent.** Still run any already-committed project-local verify skills, all direct checks in `scripts/check.sh`, and any heavier pre-push checks documented outside `scripts/check.sh`, and note that `pstack` was unavailable.
