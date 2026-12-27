# Providers

A provider is the way to wake a coordinator. Workers need none: Rex shows the status of any program that reports one.

## What is known

Two different columns. Never report the first as the second.

| Agent | Worker status seen in Rex (macOS, Rex 1.0.1, 2026-12-27) | Coordinator wake-up by this helper |
|---|---|---|
| Perplexity Computer | Yes: `idle`, `working`, `done` | Built, and tested with a stand-in only. Not tested live: use the probe. |
| Claude Code | Yes: `working`, `done` | None. Use `inbox`. |
| Codex | Yes: `idle` | None. Use `inbox`. |
| Any other agent | Look with `discover` | None. Use `inbox`. |

`blocked` and `error` were not seen for any of the three on that day.

## inbox

Sends nothing. The coordinator finds notices when it takes a turn, so its speed is that of the fallback schedule or of the person who starts the turn. It works for a coordinator that can run the helper on the monitor's computer.

## perplexity

- Before each send, `perplexity computer session show URL --json` must give the configured `id` and `web_url`, a session that is neither archived nor a side chat, and the status `completed`, `cancelled` or `failed`.
- The send is `perplexity computer exec --resume URL` with the fixed notice. The CLI's output is the coordinator's answer, so it is thrown away.
- There is no time limit on the send, because the CLI stops the session's turn when a limit passes.
- Each send is one turn and uses the account's credits.
- The session must be able to run the helper: it has to work on the monitor's computer, not in the cloud.

## Add a provider

Any other name in the configuration is refused. To support one, add a class beside `Perplexity` in `scripts/coordinator.py`, with stand-in tests, through a reviewed pull request. It needs all of these:

1. **An exact recipient.** An ID that cannot mean another session. Never "last", a name or a picker.
2. **A look that changes nothing** and gives (it is this session, it has no running turn). Any doubt is a no.
3. **A program name** that the coordinator's pane reports to Rex as `effective_app`.
4. **A send that continues that same session**, takes the notice as one argument or on standard input, needs no terminal, and raises no permission. It must not make a second copy of the coordinator.
5. **Known exit codes** for the failures that only a person can end.
6. **A live probe** with the owner's yes. Until it is acknowledged, the table above says "not tested live".

Candidates, read from the help text only and never run:

- **Codex** (codex-cli 0.180.0): `codex queue --thread UUID --message TEXT`, or `codex exec resume UUID`. Open: whether an open Codex pane takes the queued message, whether two processes on one thread disturb each other, and which command gives point 2.
- **Claude Code** (2.1.358): `claude --bg --resume UUID`. Its help says that it starts a copy when the session is already running. That breaks point 4 for a coordinator that is open in a pane.
