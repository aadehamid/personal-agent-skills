# Guardrails

Read this when a project lacks a shared tool, a check script, CI or a review standards file, when you are about to write a one-off script to count or classify something, when changing pure-Python parsing, boundary, or validation contracts, or when creating or maintaining formal verification for high-risk invariants.

## A project with nothing yet

A repository with no `AGENTS.md`, no check script and no CI is not a reason to work without them. It is the case this skill exists for, and building them is the first work on such a repository. One concern per pull request, in this order:

Start at the first step you do not find, not at step 1. A repository that already has `AGENTS.md` resumes at step 2, and only the steps still missing are the work. **The order is not finished until every step exists**: a session that lands one of them has not discharged it, and the next session picks up at the first step still missing.

1. **`AGENTS.md`.** The project's working rules and pointers. Keep it short: it points at other files rather than restating them. Start from the session-start list in `SKILL.md`, keep what applies, drop what does not, and add what this project needs. Every project's `AGENTS.md` carries two standing rules so all agents working in the repo behave the same, regardless of which agent they are:
   - **Writing.** Before writing anything a person will read, load the `clear-writing` skill and follow it — every reply, status update, email, doc, README, commit and PR description, post, and any text the user asks to edit. It applies to subagents too.
   - **Working on a repository.** Before changing anything, load the `way-of-working` skill and follow it — how decisions get recorded, the pull request every change goes through, the checks before each push, the independent review before a PR opens, watching an open PR until it merges, and the retro that improves the standard.
2. **`scripts/check.sh`, CI and the pre-push hook.** One script running every mechanical gate, called by both CI and the hook, so a local run and a CI run cannot differ. The sections below have the detail and the conditions for installing the hook. **The hook's install line goes into the `AGENTS.md` you wrote at step 1** — the project's own file, so a fresh clone of that project can wire the hook. It never goes into this skill: the install line names one project's path, and every other repository loads this skill.
3. **The shared tool** for the figures the project's documents quote, with its tests.
4. **A review standards file.** Near-empty at first. It grows from findings a reviewer actually made, each with the incident that taught it. An incident is a claim about the past, so read the commit or run the command that shows it before writing it. A first draft of one such file named the wrong evidence three times — a figures tool faulted for a record its count comparison did not read, a guard faulted for a blind spot its own status line already covered, a repair faulted for losing blob ids it had never stored — and each was rewritten only after the history was read. The commits stay in that project's own file; the rule here is what to do before writing one.
5. **Decision records.** A folder with an index, and agreement with the owner on how a skipped question is read (`references/deciding.md`).

**The first pull request is the exception.** Rule 3 and `before-push.md` require the check script to pass before every push, and on a bare repository there is not one yet — an agent that treats this as absolute cannot push at all. Until step 2 lands, the check before a push is the project's own build and test command; if the project has none, say so in the pull request body rather than implying one ran. Nothing else about the flow changes: one concern, a pull request, the owner merges.

The check script starts with the gates the project already has. It gains the shared tool's consistency checks when step 3 lands, not before — the tool does not exist yet, and a check script that names a missing tool fails on its own first run.

Say what you are about to do and why before the first of these lands. An owner who did not ask for a check script is owed the reason, and may have one already.

The work you were asked to do is not lost by this: it waits behind the guardrails, and lands on a repository where every later change is checked.

## Shared, deterministic tools

Every agent that writes its own counting script counts differently, and each difference becomes a wrong figure in a document. Build one tool in the repo instead, and make every agent use it.

- **What it answers:** the figures documents quote, one item's status, the items in one work item, a repo-wide search that also matches text split across lines, and consistency checks such as decision records against their index.
- **How it computes:** run the project's existing scripts as they are (in a temporary copy if they write files) rather than reimplementing their logic. Define each population once, in code, from the source file's structure.
- **What it prints:** the files it read and the commit, so a PR body can quote the line; `--json` for agents.
- **How it is trusted:** tests that pin today's figures, tests that break the input on purpose (reformatting, citations, wrapped lists) and expect the same answer, and a test that the tool never writes to the repo.

Before writing any script to count or classify, check whether the shared tool already answers the question. If it does not, extend the tool, not a private script.

## One check script, run everywhere

- One script runs every mechanical check: the project's gates, all tests, the shared tool's consistency checks, and a test that published figures in documents match the tool.
- It fails if the checks change the working tree. Comparing content hashes is not enough by itself: a guard built that way passed every ordinary run while missing four changes — an untracked file rewritten (names were recorded, not contents), a file named `-` (a bare `-` operand is read as standard input even after `--`), a dropped executable bit, and an index change. Snapshot four things and fail on any difference, each pinned to what it has to observe:
  - **Contents.** Open each non-ignored path, tracked or untracked, and hash the bytes read. Do not hand the path to a hasher that may read standard input: `sha256sum -- -` hashes empty input, so an untracked file named `-` can be rewritten with the snapshot unchanged.
  - **Filesystem entry, not the file behind it.** An untracked script that loses its execute bit changes neither its contents nor git's status. A symlink retargeted to a different path holding the same bytes changes neither, because opening it follows the link. Snapshot the entry type, the permission bits, and for a symlink the link text itself — read the link, not through it, and keep its **exact bytes**. A shell's `$(readlink -- link)` drops a trailing newline, so a retarget to a target name ending in one hashes the same before and after; `os.readlink` and `stat -c '%N'` keep it and see the change.
  - **Index blobs.** `git status` records a change *category*, not a blob id: a staged blob can be replaced while the porcelain letter is already `MM`. Snapshot the blob id and mode of every index entry (`git ls-files -s`).
  - **git's own view of status**, which covers renames and staging the four above do not name directly.

  A read that fails **aborts the comparison**. Skipping the path drops it from both snapshots, so they match, and a check that rewrote a file the guard could not read still passes. A language where reads raise gives that for free; in a shell the status must be taken from the read itself, because a pipeline's status is its last command's, not the failing one's.
- CI runs it on every PR. A pre-push hook runs it locally. **Give the hook a way to be installed** — a `scripts/bootstrap.sh` that sets `core.hooksPath` and installs anything the checks need, or, if the project prefers fewer files, the one-line `git config` command written into the project's `AGENTS.md`. Either way say where it is, and put it in the session-start steps of the project's `AGENTS.md` (step 2 of the order above): a hook nobody installs is a hook that never runs, and a fresh clone is exactly where that happens.
- Set up the hook only in the simple case, where all of these hold: `git config core.hooksPath` prints nothing; `ls "$(git rev-parse --git-path hooks)"` shows only `*.sample` files; no tool installs hooks (Git LFS, pre-commit); and `git worktree list` shows one worktree. In any other case, change no hook configuration: report what you found and ask the owner how to wire the check in, because an existing or shared hook setup can serve other worktrees or repositories.
- In the simple case: add `scripts/hooks/pre-push` that runs the check script, track it as executable (`git update-index --chmod=+x scripts/hooks/pre-push`; `git ls-files -s` shows `100755`), and set `git config core.hooksPath scripts/hooks`. Git silently skips a missing or non-executable hook, so a successful push proves nothing. Have the hook skip a push whose every ref is a delete: git passes one line per ref on standard input, a delete's local object name is all zeros, and a delete sends no commits to check. On one project, deleting eleven merged branches took 90 minutes of checks. A run with no lines, as `git hook run pre-push` gives, still runs the checks.
- **Tests that build their own git repository must drop inherited `GIT_*` variables.** Git runs a hook with `GIT_DIR` set, and absolute inside a worktree, so a test's `git -C <temp>` follows it to the repository being pushed: its `init`, `config` and `commit` land there. Remove every `GIT_*` variable before the test's first git call, and test that a decoy `GIT_DIR` is left untouched.
- Prove the hook runs: `git hook run pre-push` (Git 2.36 or later) must print the check script's output and exit 0. Then make one check fail on purpose and confirm `git hook run pre-push` exits non-zero; restore it.
- **Leave a folder alone while its check script runs.** The check reads the tree it checks, so an edit during the run either fails it ("the checks changed the working tree") or passes a check that never saw the edit, and the run is thrown away. A written rule did not hold: on one night run an agent edited a worktree during its check five times. For Claude Code, wire `scripts/guard-check-running.py` as a `PreToolUse` hook on `Edit|Write|MultiEdit|NotebookEdit` in `~/.claude/settings.json`, with the command `python3 ~/.agents/skills/way-of-working/scripts/guard-check-running.py`. It finds a running check by the script file a `bash`, `sh`, `zsh` or `dash` process holds open, so it sees the check whatever flags or path started it (not under another shell, such as `ksh` or `fish`), and refuses an edit inside that check's repository. It does not see shell edits (`sed -i`, a redirect, `git commit`). Before one of those, run the guard with `--list`, which prints each running check's process and repository, and wait. A `ps` or `pgrep` search for the name also matches any shell whose command text only mentions it.
- **Give each CI job a time limit of about twice its longest recent run.** When a job is cancelled at its limit, raise the limit to that level in one step, and find out why the job got slower. On one project the limits rose in small steps (check 45, 75, 120, 180 minutes; stores 120, 180, 300) while the test suite grew from 26 to 61 minutes, and each step cost another cancelled run of 45 minutes to three hours. A cancelled job reports no failure, so read which step it was in before you call it slow: every finished step may have passed.
- Pin CI actions to tags that exist (check with `gh api repos/<owner>/<repo>/git/ref/tags/<tag>`).

## Symbolic checks for pure Python (CrossHair)

Use CrossHair on pure-Python functions that enforce contracts, parsing rules, boundary checks, or validation gates (dates, numeric bounds, allowlists, eligibility rules). Run it with no runtime dependency change:

```bash
PYTHONDONTWRITEBYTECODE=1 uv run --no-project --with crosshair-tool==0.0.118 --with z3-solver==5.5.0.0 \
  python -m crosshair check --per_condition_timeout=10 <module>
```

On Windows PowerShell or `cmd.exe`, set `PYTHONDONTWRITEBYTECODE=1` separately before the command. Set `PYTHONPATH` when checking a `src/`-layout package or file with intra-package imports, and pass extra `--with` packages only if the module imports them. CrossHair checks only functions with active contracts: write PEP 316 `pre:`/`post:`/`raises:` docstrings, or pass `--analysis_kind=asserts` for `assert`-based checks (note that `--analysis_kind=asserts` replaces the default PEP 316 kind unless both are listed, e.g. `--analysis_kind=PEP316,asserts`). Without active contracts, `crosshair check` prints `WARNING: Targets found, but contain no checkable functions.` to `stderr` and exits `0`. In default reporting mode, timed-out conditions also exit `0` silently (`stdout` and `stderr` empty); pass `--report_all` while tuning or checking coverage so timeouts appear on `stdout` as `info: Not confirmed.`. Before trusting a passing run, confirm a deliberate violation exits `1`.

Keep each checked module side-effect-free and bounded with a per-condition timeout. Pair CrossHair with example-based tests, property-based tests, and dedicated formal tools (such as Z3 or Quint); symbolic execution finds edge-case counterexamples such as `NaN`, `inf`, oversized integers, or whitespace bypasses rather than proving whole-system correctness. Skip CrossHair on non-Python code, I/O-heavy paths, and external solvers, and state the skip when it matters. Wire recurring CrossHair checks into `scripts/check.sh` once a repository has them.

## Formal verification skills (pstack, optional)

Where a bug is costly and ordinary tests rarely reach the failing case (concurrency, retries, state machines, parsers, conservation, or boundary invariants), use `pstack`'s optional formal-verification skills alongside the repository's existing assurance stack (for example Z3, Quint/Apalache, Hypothesis, CrossHair, or OR-Tools). All three upstream skills set `disable-model-invocation: true`, so an agent cannot invoke them through a skill tool; ask the owner to run the slash command or read the installed `SKILL.md` directly when permitted. See `references/tools.md` ("pstack (optional)") to check whether they are installed; if `pstack` is absent on a host, still run any already-committed project-local verify skills, all direct checks in `scripts/check.sh`, and any heavier pre-push checks documented outside `scripts/check.sh`, and note that `pstack` was unavailable.

- **`create-formal-verification-skill`:** Generate a project-local verify skill tied to exact files, runnable commands, and a sync commit (always pin an already-landed default-branch commit; see `references/changing.md` on pinning PR SHAs under squash or rebase merges). Prove each check fails on a deliberate break before relying on it, and restore the break before committing.
- **`maintain-formal-verification-skill`:** Run in a separate verification-only change after external merges, edits that skipped the project-local verify skill, or after an in-branch refactor PR lands: diff from the sync commit against landed default-branch commits, distinguish verification drift from real bugs, and advance the sync commit only after confirming alignment. For an in-branch refactor before pushing, run and update the project-local verify skill itself, restore any deliberate break before committing, and leave its sync commit at the last landed default-branch commit.
- **`statechart`:** Visualize TLA+/TLC counterexamples or Lean 4 proofs when a repository uses those tools.

Wire fast generated verification commands into `scripts/check.sh` so CI and the pre-push hook run them rather than keeping a parallel gate only inside a skill; document heavier checks separately and gate them before push. Pick the lowest-cost tool that answers the question and avoid duplicating an existing tool (for example, keep Quint/Apalache rather than adding TLA+/TLC for the same finite-bound model).

## Mechanical rules in code, judgement in a review file

Classify each rule. A rule a script can check (a figure, a status match, a required section, a file pattern) goes in the check script. A rule that needs judgement (a claim matches its record, a change landed, the right population was counted) goes in a short review standards file the reviewer reads, each rule with the incident that taught it. The review file references the instruction file's requirements; it does not restate them.

## Done when

The project has the shared tool with tests, the check script running in CI and the hook, a review standards file holding only judgement rules, recurring CrossHair checks wired in where pure-Python contracts apply, and — where high-risk invariants warrant them and `pstack` is installed — project-local formal-verification skills created and maintained via `pstack` with fast checks wired into `scripts/check.sh`.
