# way-of-working

Hamid's engineering standard for working with coding agents on any project. It covers how decisions get recorded, how changes move through pull requests, which checks a project needs and how the standard improves after each project. `SOURCES.md` lists incidents and tool references behind the guidance. The method and examples apply across projects.

Start with the [verification checkpoint](SKILL.md#verification-checkpoint)
when choosing checks or deciding what their results support. The
[reading exercise](references/formal-verification.md#evaluate-the-instructions)
tests how agents use the guidance. Agents start in `SKILL.md`.

## Files

| Path | Read by | What it does |
|---|---|---|
| `SKILL.md` | agent, every run | The session-start list, the eight rules, and the pointers to each reference. Its description makes agents load it when starting on a project, setting up guardrails, recording a decision, preparing a PR or running a retro. |
| `references/deciding.md` | agent, before a decision | Decision interviews (grill-with-docs), decision records, Proposed vs Decided, amendments. |
| `references/changing.md` | agent, before a PR | The PR flow, watching PRs, cross-repo changes, rules that save review rounds. |
| `references/before-push.md` | agent, before every push | The six checks, the independent-review command and how to handle its findings, plus proving a new check fails. |
| `references/guardrails.md` | agent, when a project lacks any of them or a list of its gates, when adding, changing or skipping a gate, before a one-off count script, when changing pure-Python contracts, or when creating/maintaining formal verification | The order to build the guardrails in, the shared deterministic tool, the one check script run by CI and a pre-push hook, the list of a project's gates, conditional CrossHair symbolic checks for pure Python, optional `pstack` formal-verification workflows, and the split between mechanical rules and judgement rules. |
| `references/formal-verification.md` | agent, before design, when verified behavior changes and before claiming completion | How to choose a check, demonstrate that it catches a fault, state its limits and keep the evidence current. |
| `references/verification-evidence.md` | agent, if a project wants a structured verification record | How to check evidence, review and changes to inputs. |
| `schemas/verification-evidence.json` | record producers and reviewers | JSON Schema for plans, results and reviews. |
| `scripts/verification_evidence.py` | agent or CI, on request | Checks the record against the plan, Git inputs, artifacts and independent review. |
| `references/documents.md` | agent, when writing project docs | One place per meaning, method vs record, moving approved text, handover notes. |
| `references/tools.md` | agent, when locating helper skills or checking verifier support | Where to look, how to check versions and permissions, and which tools can start downloads. |
| `references/fast-path.md` | agent, before a small, low-risk change | The second path: which changes qualify, and how no-mistakes takes one to an open pull request. How `path-ledger.py` compares the two paths. |
| `references/improving.md` | agent, after a costly session | The retro loop and where each lesson goes. |
| `scripts/herdr-review.sh` | agent, before a push | Runs the independent review in a Herdr pane, waits, and prints the report and its file path. Inside Rex and outside Herdr, or with `--host rex`, it hands the same arguments to `rex-review.sh`; in a Herdr app terminal outside both, or with `--host hc`, to `hc-review.sh`. |
| `scripts/rex-review.sh` | agent, before a push, through `herdr-review.sh` | Runs the same review in a Rex pane: a split beside the agent's pane, or a new tab when that window already holds two. It reads the reviewer's state from the pane's process and screen, because the reviewer CLIs report no status to Rex. |
| `scripts/hc-review.sh` | agent, before a push, through `herdr-review.sh` | Runs the same review in a child terminal of the Herdr app (herdr-core's `hc`). It reads a reported status first and falls back to the screen; it ends and removes the reviewer's terminal after a report. |
| `scripts/entire-resume.sh` | Claude Code, as a `PreToolUse` hook in a repository that uses Entire | Tells Entire that a turn goes on after a goal or another stop hook refused the stop, so that Entire can link the next commit. It never refuses a tool. `references/tools.md`, "Entire", says how to wire it. |
| `scripts/entire-cursor-chat.py` | Cursor, as a `beforeSubmitPrompt`, a `preToolUse` and an `afterShellExecution` hook in a repository that uses Entire | Writes the prompts and tool calls of a Cursor app chat where Entire looks for them, so that Entire can link a commit to its chat. After a command of the chat, it empties what Entire has saved with a commit. A prompt empties what has not changed for a week, and a later commit then does not show it. It never refuses a prompt or a tool. `references/tools.md`, "Entire", says how to wire it. |
| `scripts/rex-session.sh` | the review scripts | Prints the ID of the Rex session that holds this terminal, or nothing outside Rex. It asks Rex when only `REX_BLOCK` is set. |
| `scripts/review-evidence.sh` | the review scripts, for `--attach` | Copies the outside files and folders a review was handed into one folder with a `MANIFEST.txt`, so the reviewer reads a fixed copy. It refuses a missing path and a folder holding a link or special file. |
| `scripts/agy-review.sh` | agent, before a push | Runs Antigravity (`agy`) as the independent reviewer in a fresh clone, where it can read files and cannot run commands, under a per-run lock that leaves web search as the known gap. It counts a review only when agy exits 0 and the first line is READY or FIX, because agy also exits 0 with no review. |
| `scripts/pi-review.sh` | agent, before a push or as the PR reviewer | Runs Pi through Ollama in a fresh clone, as the independent reviewer (a report file) or the PR reviewer (a MERGE or HOLD comment). Inside Herdr it runs in its own tab. |
| `scripts/watch-pr.sh` | agent, while a PR is open | Polls a pull request every 30 seconds and exits on its first new event: a merge or close, a review or comment of any kind, or a finished check. |
| `scripts/merge-on-verdict.sh` | agent, when it may merge on the PR reviewer's verdict | Waits for the review bot's MERGE or HOLD on a given head and for the required check, then merges with `--match-head-commit` only on MERGE plus a passed check. |
| `scripts/stop-cursor-review.sh` | agent, when the Cursor bot is not available | Cancels the bot's run on a pull request's head through Cursor's Cloud Agents API, found through the bot's check run, and labels the pull request `review-takeover` so the bot's automation can skip it. Exit 3 says what it could not do, and the stand-in starts anyway; exit 4 says the pull request moved to a new head, and it stops and labels nothing. |
| `scripts/guard-check-running.py` | Claude Code, as a `PreToolUse` hook | Refuses an Edit, Write, MultiEdit or NotebookEdit inside a repository whose `scripts/check.sh` is running. It does not see shell edits. With `--list` it prints the running checks, for use before a shell edit. `references/guardrails.md` says how to wire it. |
| `scripts/path-ledger.py` | agent, when a PR opens; owner, to compare the paths | Labels a pull request with its path and agent, and reports per path, from GitHub, pull requests, median minutes to merge, median lines, holds and escaped defects, through a Relate graph rebuilt each run. |
| `scripts/after-merge.sh` | agent, after a merge | Syncs `main`, moves open pull requests based on the merged branch to `main`, and deletes the branch on both sides, only if all its commits are in `main`. |
| `scripts/fixtures/` | Rex review tests | Terminal samples the tests use to recognize reviewer state. |
| `scripts/test_herdr_review.py`, `scripts/test_rex_review.py`, `scripts/test_entire_resume.py`, `scripts/test_entire_cursor_chat.py`, `scripts/test_hc_review.py`, `scripts/test_pi_review.py`, `scripts/test_agy_review.py`, `scripts/test_review_evidence.py`, `scripts/test_pr_scripts.py`, `scripts/test_stop_cursor_review.py`, `scripts/test_guard_check_running.py`, `scripts/test_path_ledger.py` | the repo's `scripts/check.sh` | Test the fourteen scripts in the rows above against fake `herdr`, `rex`, `hc`, `gh`, `curl`, `ollama`, `agy` and `entire` commands, real throwaway git repositories, a real running check script, and real `relate` where it is installed. |
| `SOURCES.md` | you | Where each rule came from. |
| `README.md` | you | This file. |

## Adopting it on a new project

The order is in `references/guardrails.md` under "A project with nothing yet". That is the authoritative version, for you and for agents alike; this file does not repeat it, because two copies of a procedure drift.

After the first heavy session, run a retro and put each lesson in one place (`references/improving.md`). A lesson that holds only for one project goes in that project's own files, never in this skill.

## Status

Started 2026-10-06 from one project.

- The [reading exercise](references/formal-verification.md#evaluate-the-instructions) covers verification decisions. The tasks, answer keys and scoring plan live outside the installed skill in `scripts/fixtures/way-of-working/` in the source repository. Its `README.md` explains how to run the exercise and summarize observed decisions. Starting a repository, preparing a PR with a figure and recording a decision from a vague request still need their own cases.
- **Narrow evidence so far.** The lessons come from a few Python and Markdown repositories. Expect changes as other kinds of project use it.
- **A review gate between the stages.** The skill gives the implementing agent the command to run an independent review, and tells it to reproduce each finding and re-review after fixing. It is still the agent's job to run it: a hook that refuses to push without one is not built yet.
