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
pane (`scripts/rex-session.sh` prints a session; Rex 1.0.1 may set only
`REX_BLOCK`) and outside Herdr, `herdr-review.sh` hands off to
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

## Entire

Entire (entire.io) records agent sessions and links each to its commit. A repository uses it when it tracks `.entire/settings.json`. The hook rule is in `guardrails.md`, "A session recorder that installs git hooks". The observations behind this part are in `SOURCES.md`, section 8.

- **CLI.** Install from `https://docs.entire.com`. Verify with `entire version`, then `entire status` and `entire doctor` from the repository, on each computer that commits. A computer with CLI 0.4.4 gave a commit an ID with no record behind it. Checked on CLI 0.14.1, 2026-12-25.
- **What records a session.** A hook file in each agent's project settings: `.claude/settings.json`, `.codex/hooks.json`, `.cursor/hooks.json`, `.agents/hooks.json` (Antigravity) and `.pi/extensions/entire/index.ts`. Kimi has none.
- **Without the `entire` command.** Each command that Entire wrote in the four JSON files calls Entire only where `command -v entire` finds it. The session-start command of Claude Code and of Codex then returns a notice that the CLI is missing, and `git commit` prints one. The Pi extension has no such test: it puts `export GIT_TERMINAL_PROMPT=0` before a `bash` command that does not already contain `GIT_TERMINAL_PROMPT=`, with Entire or without it, so Git in that command fails where it would have asked at the terminal.
- **Codex needs a trusted project and one approval in each clone.** Entire records no Codex session in a project that Codex does not trust. The owner starts `codex` in the main checkout and approves the hooks with `/hooks`; that also covers its worktrees. Until then `entire doctor` prints `Codex hook trust: REVIEW NEEDED`, Entire records a session only if the run has `--dangerously-bypass-hook-trust`, and Codex on a screen waits at "Hooks need review", so `rex-review.sh`, `hc-review.sh` and `herdr-review.sh` stop there. `codex exec` does not stop. After the approval, Entire records `codex exec` in a trusted project without the flag, and Codex on a screen asks nothing about hooks. Leave the approval to the owner: hooks run outside the sandbox. Checked on Codex 0.180.0, 2026-12-25.
- **Pi needs a trusted folder.** Its `~/.pi/agent/trust.json` lists the folders it trusts, and one entry covers the folders inside it. Where Pi does not trust the folder, a run without a screen needs `--approve` (`pi --approve -p`) for Entire to record the session.
- **A refused stop needs one more hook.** When a stop hook, such as a goal, refuses a stop and Claude Code goes on working, Entire keeps the session as idle until the next prompt, and a commit made then gets no `Entire-Checkpoint` trailer. `scripts/entire-resume.sh` is for that gap: as a `PreToolUse` hook with an empty matcher in `.claude/settings.json`, it tells Entire that the turn goes on, and in each test the commit then had its trailer. Copy it into the repository, or point at the skill's copy there, so that every clone has it. `entire enable` and `entire configure --force` leave the entry as it is; `entire agent add claude-code --force` keeps it and changes the order of the entries. Checked on macOS with CLI 0.14.1, 2026-12-25, which does not do this itself.
- **The Cursor app needs three more hooks.** CLI 0.14.1 reads a chat from `~/.cursor/projects/<project>/agent-transcripts/`. The Cursor app wrote it elsewhere, and only after the turn, so a commit waited up to 50 seconds, had no conversation and could be linked to an older chat. `scripts/entire-cursor-chat.py` writes the prompts and tool calls where Entire looks. Start it from `.cursor/hooks.json` for `beforeSubmitPrompt`, before Entire's own entry, for `preToolUse` and for `afterShellExecution`:
  - End each command with `2>/dev/null; exit 0`. Cursor's agent host, Grok, documents that exit 2 refuses a tool, and `python3` gives 2 for a script that is missing.
  - Put the name of the event at the end of the command. Grok also documents that it starts one of two hooks with the same command.
  - Copy the script into the repository, or point at the skill's copy there. `entire enable`, `entire configure --force` and `entire agent add cursor --force` keep the entries.
  - After a command, the script empties the lines that Entire has saved with a commit. It reads their number from `checkpoint_transcript_start` in Entire's state file. Entire leaves that at 0 while the chat has uncommitted files, so nothing is emptied then. A commit from elsewhere, by hand or by another chat, starts no hook of this chat, so its lines wait for its next command.
  - A prompt also empties each record that has not changed for a week, in every project. That is for what no commit saved: a chat without a commit, or with a file still uncommitted. A later commit then shows none of the emptied prompts and tool calls, so commit within the week.
  - Entire can link a commit to a second chat too: one that has uncommitted files in the same checkout and was active in the last 24 hours. The app does not report that a chat stopped, so an open chat counts as active. Give each chat its own worktree, or commit its files before another chat commits.
  - The empty lines stay, with their length: after a record was deleted, the next commit of its chat was linked to another chat too. Entire remembers the lines and the bytes that it has read.
  - Two limits stay. The record has no replies and no tool results. Nothing tells Entire that a chat in the app has ended, so a commit made by hand can be linked to every Cursor chat that is still open; `entire session stop <id>` ends one.

  This version ran in the Cursor app on macOS with the model `grok-4.7` and CLI 0.14.1 on 2026-12-26. The commit was linked to its own chat only, and the lines that Entire had saved were emptied. The cleanup after a week and the limit on commits by hand were seen in a simulation with the real `entire` command. Not tried on Windows.
- **A commit can still miss its trailer.** The trailer is part of the commit message, and Entire added none to a `git commit -m` in the middle of a rebase. So finish a conflict with `git add` and `git rebase --continue`, and leave the trailer in the message. Only link a commit that is not pushed. The command rewrites it and the commits after it, so do this before the review and the push:
  1. Print the commits of the branch, newest first, each with its ID: `git log --format='%h %s %(trailers:key=Entire-Checkpoint,valueonly)' origin/main..`.
  2. Show the owner each commit without an ID that an agent session made, and ask whether to rewrite it. A merge commit needs none. The command of step 3 has `--force`, which skips Entire's own question, so the owner's answer comes first. Without `--force` it prints what it would do, and on a terminal it then asks.
  3. With the owner's agreement, take the newest of them first, so that the older hashes stay valid: `entire session attach <session-id> --agent claude-code --commit <hash> --force`, with the session that made the commit.
  4. Print the list again. Each commit you attached now has an ID. Run the check and the review on the new hashes.

  Leave a pushed commit as it is. Entire keeps a link to one in a checkpoint and not in the commit, and where `push_sessions` is on, it uploads the transcript at once.
- **What it adds to a prompt.** Its hook tells the agent that Entire is on and asks for one `echo "Entire-Session-Intent: ..."` call per session. A reviewer sees the same text.

## Verification tools

Start with the project's documented commands and approved pins. Resolve
the actual executable, runtime and installed version in the environment
that will run the check. Compare them with the pin and platform support.
Confirm the backend with a safe local example and a failing control before
claiming coverage. Record unsupported combinations and the claim they block.

Check first-run behavior before launching anything. A package runner,
model checker or skill may fetch dependencies, write a cache or start a
service. Use only authorized resources. Offline, use approved local artifacts
and disable downloads (for uv, set `UV_OFFLINE=1` and
`UV_PYTHON_DOWNLOADS=never`). If a dependency is missing, name it and
continue the independent checks that can run. Never silently install,
upgrade or change a pin.

## pstack (optional)

Use the original [pstack catalogue](https://github.com/cursor/plugins/tree/6e5454d3122958dd6a90e7299668a37cf2440ec3/pstack)
to identify [formal and behavioral workflows](formal-verification.md#choose-a-pstack-workflow).
Version 0.15.51 is a reviewed example. Check the active host's catalogue,
resolve the installed link, and read the provider manifest
(`.cursor-plugin/plugin.json`), checkout revision and local changes. Record
unknown provenance explicitly. Compare the installed frontmatter with the
host's invocation controls. Presence on disk establishes neither permission
nor backend availability.

All five verification workflows in that revision set
`disable-model-invocation: true`. Ask the user to invoke the relevant slash
command explicitly. Where permitted, read the installed instructions as
reference material. Do not call a restricted skill automatically, copy
upstream code or prompts, or imitate its invocation with a wrapper. Report
local work as such. The project owns its properties, harness and checks.
Check Statechart's runtime and pins independently. Its TLA+ setup can
install TLC and Java through mise and a Lean run can write package files.

- **Only with installation or update authorization**, run `./scripts/update-pstack.sh` from `personal-agent-skills`. It clones or pulls `cursor/plugins` into `~/Projects/cursor-plugins`, links skills (excluding `unslop`) into `~/.agents/skills`, `~/.claude/skills`, `~/.hermes/skills` (when `~/.hermes` exists), and existing `~/.hermes/profiles/*/skills`, and links subagents into `~/.claude/agents`. When `~/.agents/skills/unslop/SKILL.md` exists, it also points any cached Cursor `pstack` plugin's `skills/unslop` (matched by `.cursor-plugin/plugin.json` naming `pstack`) at that alias and moves the original folder to `~/.local/share/pstack-unslop-backup`. Cursor installs `pstack` from its own marketplace into `~/.cursor/plugins/cache/*/*/*/skills/`.
- **Check the inventory.** This read-only probe reports the formal trio and the behavioral pair. Exit 0 means each of the three formal files exists in at least one listed root. The two behavioral files are reported separately from that exit condition. Check the paths for the chosen host before use.
  ```bash
  python3 -c '
  import json, pathlib, sys
  formal = ("create-formal-verification-skill", "maintain-formal-verification-skill", "statechart")
  skills = formal + ("create-verification-skill", "maintain-verification-skill")
  home = pathlib.Path.home()
  roots = [home / ".agents/skills", home / ".claude/skills", home / ".hermes/skills"]
  roots += sorted(p for p in (home / ".hermes/profiles").glob("*/skills") if p.is_dir())
  found = {s: [str(r / s / "SKILL.md") for r in roots if (r / s / "SKILL.md").is_file()] for s in skills}
  for s, paths in found.items():
      print(f"{s}: " + (", ".join(paths) if paths else "MISSING in installed roots"))
  if not all(found.values()):
      def is_pstack(p):
          try:
              return json.loads((p / ".cursor-plugin/plugin.json").read_text(encoding="utf-8")).get("name") == "pstack"
          except (OSError, ValueError, AttributeError):
              return False
      for c in sorted(p for p in (home / ".cursor/plugins/cache").glob("*/*/*") if is_pstack(p)):
          hits = [s for s in skills if (c / "skills" / s / "SKILL.md").is_file()]
          if hits: print(f"cursor-cache (not active root unless running Cursor): {c} -> {hits}")
  sys.exit(0 if all(found[s] for s in formal) else 1)
  '
  ```
- **When absent or unavailable**, follow the [local fallback](guardrails.md#formal-verification-skills-pstack-optional).

## tla-py pilot

Assess [tla-python 0.4.1](https://github.com/theexperiencecompany/tla-py/releases/tag/v0.4.1)
only as an optional trial. Its [metadata](https://github.com/theexperiencecompany/tla-py/blob/v0.4.1/pyproject.toml)
requires Python 3.12 or later. Check the [supported subset](https://github.com/theexperiencecompany/tla-py/blob/v0.4.1/docs/python-support.md)
and [CLI](https://github.com/theexperiencecompany/tla-py/blob/v0.4.1/docs/cli.md)
against the installed version. Translation excludes some constructs, including
objects in models with async actions. The Python engine executes code directly.
Review side effects and isolate model runs.

The default TLC backend can download a pinned 1.8.0 jar on first use.
`TLA2TOOLS_JAR` selects the pilot's jar. A native check may instead read
`TLA2TOOLS` and pin another release. Preserve that pin. Verify artifact identity,
Java compatibility and Statechart support independently before any comparison.
Disabling the [result cache](https://github.com/theexperiencecompany/tla-py/blob/v0.4.1/src/tla_py/tlc_cache.py)
does not disable downloads. Follow the [event-order checks](formal-verification.md#check-retries-locks-and-progress).
