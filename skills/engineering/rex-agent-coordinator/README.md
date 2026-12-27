# rex-agent-coordinator

Lets one agent coordinate others that work in Rex panes. A small helper watches the panes you choose. When a worker finishes, gets blocked or fails, the helper puts a notice in a private inbox and can wake the coordinating agent.

The helper uses the Rex command that you installed. It never types into a terminal, never reads a screen, and keeps none of the workers' text. Today it can wake a Perplexity Computer session. Any other agent reads the inbox itself, for example every 20 minutes.

This README is for people. Agents read `SKILL.md` and the files it points to.

## Files

| Path | Read by | What it does |
|---|---|---|
| `SKILL.md` | agent | The steps: your permission, the setup, the proof that the wake-up works, a coordinator turn, the fallback, and handing over or closing |
| `references/operations.md` | agent, when needed | The configuration, the private folder, what to do when something is wrong, the systems it was tested on, and the limits |
| `references/providers.md` | agent, when needed | Which agents can be woken, what was proved, and how to add Codex, Claude Code or another agent |
| `scripts/coordinator.py` | agent runs it | The helper. Python 3.11 or later, with nothing to install |
| `scripts/test_coordinator.py` | `scripts/check.sh` and the Windows check | Tests with stand-ins for Rex and Perplexity |
| `templates/config.example.json` | agent copies it | A configuration without real IDs |
| `SOURCES.md` | you | Where the design came from |
| `README.md` | you | This file |

## What you decide

The agent asks you which panes to watch, who coordinates, when it ends, and whether it may wake the coordinator, which can cost credits. Your configuration and its folder hold real IDs. The helper refuses to keep them in a Git repository.

To stop it at any time, put an empty file named `STOP` in its private folder.

## Status

- Not tested live: waking a real Perplexity session. The probe in `SKILL.md`, step 4, does that with your yes.
- Tried on macOS with a separate real Rex 1.0.1 server and a stand-in for Perplexity.
- Not tried with the real programs on Windows and Linux. The tests run there with stand-ins.
- Open: adapters for Codex and Claude Code. `references/providers.md` names what is missing.
