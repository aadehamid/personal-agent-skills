# Sources

What this skill was built from. Agents do not read this file.

| Source | What was taken | Version or date | How to check for updates |
|---|---|---|---|
| The owner's request, passed on by another agent, 2026-12-27 | The scope: a helper on the installed Rex command, collection apart from delivery, explicit panes, a silent first look, the 45-second look, one monitor, an end time, STOP, a 20-minute fallback, a probe, and an inbox for agents without an adapter | 2026-12-27 | Ask the owner |
| A private one-night monitor of the owner | The working order of checks: a chosen list of panes, events that trigger a look, a fixed notice, a recipient checked before each send. Read only. Its names, paths and IDs were left out. | 2026-12-27 | It is private, and not maintained |
| Rex, <https://www.superlogical.com/rex/docs/build/program-status.md> and `rex block inspect --json` | The states, root and child records, `updated_at`, the shape of `program_status_changed` and `program_status_removed`, and, seen on a separate test server, that `rex events` sends a first line (`client_connected`) once it delivers | Rex 1.0.1, API revision 31; protocol revision 0.4 | Compare `rex block inspect BLOCK --json` with `read_status` and `read_event` |
| Perplexity CLI, <https://github.com/perplexityai/perplexity>, `docs/automation/headless-exec.md` and `docs/reference/cli-commands.md` | `exec --resume`, what a time limit does to the turn, the exit codes, and the session states | CLI 2026.12.26, read 2026-12-27 | Read both pages again and compare the exit codes with `Perplexity.halting` |
| `codex queue --help`, `codex exec resume --help`, `claude --help` | The candidates in `references/providers.md` | codex-cli 0.180.0 and Claude Code 2.1.358 | Run the help again |
