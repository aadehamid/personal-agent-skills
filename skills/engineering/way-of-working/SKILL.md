---
name: way-of-working
description: >-
  An engineering standard for agent work on any repository: how decisions are recorded, how every change goes through a pull request, the checks that run before every push, the shared tools and guardrails that replace one-off scripts, and the retro loop that improves the standard. Use when starting or onboarding to a project, setting up a repo's guardrails (check script, CI, pre-push hook, review standards), recording a decision, preparing or fixing a pull request, or running a retrospective.
---

# Way of working

The owner decides. The agent supplies evidence, options and a recommendation, and does the work through pull requests that a reviewer merges or holds. `SOURCES.md` records the incidents and references behind the rules.

## First, find the project's own versions

Read the project's `AGENTS.md`, its review standards file, its check script, and its decision records. Where the project has its own rule, it wins over this skill. Where it lacks one, propose adding it, using the references below.

When locating helper skills, read `references/tools.md` before searching.

Before design, identify what could go wrong and what existing checks cover. For risky changes, pure Python contracts or edits to verified behavior, [choose a method](references/formal-verification.md#choose-a-method) before implementing.

## Session start

Do this before any other work in a repository. Reading the project's files comes first, then bringing the repository up to the standard.

1. **Read the project's files** — `AGENTS.md`, its review standards file, its check script, its decision records — **and check every step of the order in `references/guardrails.md` under "A project with nothing yet"**. That order also covers the shared tool and CI, which the project has rather than files you read. When a step is missing, build it before doing anything else, starting at the first step you do not find: a repository with none of them is the case that order exists for, and one missing a single step is the same order, resumed.
2. **Run the check script** — the one script called by CI and by the pre-push hook. Land it before other work, because every later change depends on it.
3. **Check the hook is wired and working.** `git config core.hooksPath` should point at the tracked hook and the hook should be executable, but that proves nothing on its own: an executable hook that does nothing passes it, and git skips a missing or non-executable hook without a word. Run the verification in `references/guardrails.md` — `git hook run pre-push` exits 0, and exits non-zero when a check is deliberately broken. Wire it if it is not, under the conditions in that same reference. A shared or existing hook setup serves other work, so report what you found and ask instead of overwriting it.
4. **Check for open pull requests** — yours and anyone's. Watch each one until it merges, before starting unrelated work. The mechanism and cadence are in `references/changing.md`.
5. **Check which reviewers are available**, because the reviewer table in `references/changing.md` ("Who reviews") tries them in order. Antigravity: `agy --version` runs and `agy models` lists `gemini-4-neon-xhigh`; start it only through `agy-review.sh`, which for that run turns outside access off and denies commands, MCP tools and writes (web search stays open), so the saved `allowNonWorkspaceAccess` needs no change. Kimi: `kimi --version` runs and `~/.kimi-code/config.toml` lists `kimi-code/k3.1-pro`. Pi: `command -v ollama` prints a path and `ollama launch pi --help` runs. Codex: `codex --version` runs. The Cursor agent CLI: `cursor-agent --version` runs. Tell the owner before the first review which ones are missing.
6. **Ensure the review host is ready.** Inside a Rex pane (`REX_SESSION` set) and not inside Herdr TUI, only the Rex check below applies. In a terminal of the Herdr app (`HC_TERMINAL_ID` set) and inside neither, only the Herdr app check below applies. In both cases Herdr TUI need not be installed. Otherwise the independent review (`references/before-push.md`) prefers Herdr TUI, so confirm its prerequisites before you need them:
   - **Herdr binary:** `command -v herdr` prints a path. If it does not, install Herdr (see `references/tools.md`) before relying on the Herdr review path.
   - **Herdr skill:** the `herdr` skill is linked into this agent's skills directory (for example `~/.agents/skills/herdr`, or the agent's own skills folder). If it is missing, link it from the herdr repo's `skills/herdr` (see `references/tools.md`). The skill is what tells an agent how to drive Herdr; without it, the review recipe in `before-push.md` has no instructions to follow.
   - **Server running:** `herdr status` should report the server running. If it is not, start it (see `references/tools.md`). The review commands need a live server.
   - **Inside Rex:** `rex whoami --json` answers (see `references/tools.md`, "Rex"). The same review command then runs the review in Rex, through `rex-review.sh`.
   - **In the Herdr app:** `HC_TERMINAL_ID` is set and `hc ls` answers (see `references/tools.md`, "Herdr app (hc)"). The same review command then runs the review there, through `hc-review.sh`.
7. **Match the reader.** Any communication with a person — every reply, status update, email, doc, README, commit and PR description, post, and any text the user asks to edit — follows the clear-writing skill. Documents for agents follow writing-for-agents.

When a step cannot be done — no permission to change CI, a shared hook setup, another owner's pull request — say what you found and ask. Do not skip it silently.

## The rules

1. **On the record.** Nothing is Decided or Approved without the owner's recorded words, quoted in a decision record. A merge decides nothing. A skipped question in a decision round means "agreed with the recommendation" only if the owner has said so. Read `references/deciding.md` before recording a decision or running a decision interview.
2. **Every change is a pull request.** One concern per PR. A reviewer merges or holds; fix holds on the same branch. Watch open PRs and finish them before starting unrelated work. Read `references/changing.md` before opening a PR. Refine the code with `ce-simplify-code` before the checks and review, so the diff you ship is the code you intend. A small, low-risk change can take the fast path instead: read `references/fast-path.md`.
3. **Check before every push.** Start the [before-push checklist](references/before-push.md#before-every-push) before committing a change or fix and before rebasing. Check the rebased head even when Git finds no conflicts.
4. **Shared, deterministic tools.** Figures, item status and repo-wide searches come from one tested tool in the repo, never from a script an agent writes for the occasion or from memory. Mechanical rules run in one check script, in CI and a pre-push hook. Read `references/guardrails.md` when a project lacks them, when you are about to write a one-off counting script, when changing pure-Python parsing, boundary, or validation contracts (CrossHair), or when creating or maintaining formal verification for high-risk invariants (`pstack`, optional).
5. **Claim only what has landed.** A document states as done only what is merged; anything in an open PR is pending, with its number.
6. **One source of truth per rule.** A rule lives in one place; other documents point to it. Instruction files hold pointers, not detail. Read `references/documents.md` when writing or restructuring project documents.
7. **Write for the reader.** Any communication with a person — every reply, status update, email, doc, README, commit and PR description, post, and any text the user asks to edit — follows the clear-writing skill. Documents for agents follow writing-for-agents.
8. **Improve the standard.** After a session with repeated review rounds, run a retro and put each lesson in exactly one place. Read `references/improving.md`.

Before claiming completion, [record evidence](references/formal-verification.md#record-evidence) for each affected property. A timeout is inconclusive. Keep claims blocked while required evidence is missing or coverage has drifted.

Done when: the work is merged through PRs that passed the check script and an independent review, every decision it relies on is recorded with the owner's words, and nothing it claims is still pending.
