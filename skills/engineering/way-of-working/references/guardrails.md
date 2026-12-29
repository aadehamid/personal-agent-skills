# Guardrails

Read this when a project lacks a shared tool, a check script, CI, a list of its gates or a review standards file, when adding, changing or skipping a gate, when you are about to write a one-off script to count or classify something, when changing pure-Python parsing, boundary, or validation contracts, or when creating or maintaining formal verification for high-risk invariants.

## A project with nothing yet

A repository with no `AGENTS.md`, no check script and no CI is not a reason to work without them. It is the case this skill exists for, and building them is the first work on such a repository. One concern per pull request, in this order:

Start at the first step you do not find, not at step 1. A repository that already has `AGENTS.md` resumes at step 2, and only the steps still missing are the work. **The order is not finished until every step exists**: a session that lands one of them has not discharged it, and the next session picks up at the first step still missing.

1. **`AGENTS.md`.** The project's working rules and pointers. Keep it short: it points at other files rather than restating them. Start from the session-start list in `SKILL.md`, keep what applies, drop what does not, and add what this project needs. Every project's `AGENTS.md` carries two standing rules so all agents working in the repo behave the same, regardless of which agent they are:
   - **Writing.** Before writing anything a person will read, load the `clear-writing` skill and follow it — every reply, status update, email, doc, README, commit and PR description, post, and any text the user asks to edit. It applies to subagents too.
   - **Working on a repository.** Before changing anything, load the `way-of-working` skill and follow it — how decisions get recorded, the pull request every change goes through, the checks before each push, the independent review before a PR opens, watching an open PR until it merges, and the retro that improves the standard.
2. **`scripts/check.sh`, CI and the pre-push hook.** One script running every check that a local run and CI share, called by both CI and the hook, so that the two run the same checks. A check that needs another system or belongs to a release can have its own script and workflow. Name it in the project's list of gates ("Name the gates" below), with any difference between the two. The sections below have the detail and the conditions for installing the hook. **The hook's install line goes into the `AGENTS.md` you wrote at step 1** — the project's own file, so a fresh clone of that project can wire the hook. It never goes into this skill: the install line names one project's path, and every other repository loads this skill.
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

- One script runs every check that a local run and CI share: the project's gates, all tests, the shared tool's consistency checks, and a test that published figures in documents match the tool.
- It fails if the checks change the working tree. Comparing content hashes is not enough by itself: a guard built that way passed every ordinary run while missing four changes — an untracked file rewritten (names were recorded, not contents), a file named `-` (a bare `-` operand is read as standard input even after `--`), a dropped executable bit, and an index change. Snapshot four things and fail on any difference, each pinned to what it has to observe:
  - **Contents.** Open each non-ignored path, tracked or untracked, and hash the bytes read. Do not hand the path to a hasher that may read standard input: `sha256sum -- -` hashes empty input, so an untracked file named `-` can be rewritten with the snapshot unchanged.
  - **Filesystem entry, not the file behind it.** An untracked script that loses its execute bit changes neither its contents nor git's status. A symlink retargeted to a different path holding the same bytes changes neither, because opening it follows the link. Snapshot the entry type, the permission bits, and for a symlink the link text itself — read the link, not through it, and keep its **exact bytes**. A shell's `$(readlink -- link)` drops a trailing newline, so a retarget to a target name ending in one hashes the same before and after; `os.readlink` and `stat -c '%N'` keep it and see the change.
  - **Index blobs.** `git status` records a change *category*, not a blob id: a staged blob can be replaced while the porcelain letter is already `MM`. Snapshot the blob id and mode of every index entry (`git ls-files -s`).
  - **git's own view of status**, which covers renames and staging the four above do not name directly.

  A read that fails **aborts the comparison**. Skipping the path drops it from both snapshots, so they match, and a check that rewrote a file the guard could not read still passes. A language where reads raise gives that for free; in a shell the status must be taken from the read itself, because a pipeline's status is its last command's, not the failing one's.
- CI runs it on every PR. A pre-push hook runs it locally. **Give the hook a way to be installed** — a `scripts/bootstrap.sh` that sets `core.hooksPath` and installs anything the checks need, or, if the project prefers fewer files, the one-line `git config` command written into the project's `AGENTS.md`. Either way say where it is, and put it in the session-start steps of the project's `AGENTS.md` (step 2 of the order above): a hook nobody installs is a hook that never runs, and a fresh clone is exactly where that happens.
- Set up the hook only in the simple case, where all of these hold: `git config core.hooksPath` prints nothing; `ls "$(git rev-parse --git-path hooks)"` shows only `*.sample` files; no tool installs hooks (Git LFS, pre-commit); and `git worktree list` shows one worktree. In any other case, change no hook configuration: report what you found and ask the owner how to wire the check in, because an existing or shared hook setup can serve other worktrees or repositories.
- In the simple case: add `scripts/hooks/pre-push` that runs the check script, track it as executable (`git update-index --chmod=+x scripts/hooks/pre-push`; `git ls-files -s` shows `100755`), and set `git config core.hooksPath scripts/hooks`. Git silently skips a missing or non-executable hook, so a successful push proves nothing. Have the hook skip a push whose every ref is a delete: git passes one line per ref on standard input, a delete's local object name is all zeros, and a delete sends no commits to check. On one project, deleting eleven merged branches took 90 minutes of checks. A run with no lines, as `git hook run pre-push` gives, still runs the checks.
- **A session recorder that installs git hooks (Entire) keeps the gate in a tracked file of its own.** `entire enable` writes its own `pre-push` into the `core.hooksPath` folder and moves the project's hook to `pre-push.pre-entire`, which it leaves untracked, so another clone gets no gate (`SOURCES.md`, section 8). With the owner's recorded decision to use Entire, set it up like this:
  - Track both files as executable: Entire's `pre-push`, and the gate as `pre-push.pre-entire`. Track Entire's `commit-msg`, `post-commit`, `post-rewrite` and `prepare-commit-msg` the same way.
  - Change the gate in `pre-push.pre-entire` only. Keep every file whose second line is `# Entire CLI hooks` exactly as Entire wrote it: Entire replaces such a file whole, so a gate written into one is lost without a copy.
  - Test the pair through real pushes to a scratch remote, with a stand-in `entire` command and with none: the gate runs, a delete-only push skips it, a failing gate leaves the remote unchanged, and each hook is tracked as `100755`. A real push fails when Git cannot start the hook, as with a broken first line or a file that is not executable in the checkout; a test that starts the hook with `sh` passes in both cases. Entire's hook passes a gate that is missing or not executable without a word.
  - Keep CI running the same check. Entire's hook also leaves the gate out, without a word, when `ENTIRE_CHAINING_PRE_PUSH` already has a value where the push starts. The hook sets it to 1 before it starts the gate, so that a push the gate makes is not checked again. Record the rule with tests: an empty value runs the gate, any other value leaves it out, and a push made by the gate goes through.
  - Keep `push_sessions` false in `.entire/settings.json` until the owner names where transcripts go. Entire uploads them to `origin` by default, where everyone who reads the repository reads them. For a public repository, name a private one in `strategy_options.checkpoint_remote` of the tracked settings, and push once to check that the new `refs/entire/` ref is in the private repository and not on `origin`. Entire 0.14.1 ignores that tracked setting when another account owns `origin` or the remote of the push; there, set it with `entire configure --local --checkpoint-remote`.
  - After `entire agent add` or `entire doctor --force`, run `git status --short`. Both write the git hooks again, and restore Entire's text in a `pre-push` that held a gate.
  - Then prove the hook with the two `git hook run pre-push` runs below. Done when `entire doctor` reports the git hooks as OK and `git status --short` prints nothing after `entire enable` runs once more.

  These stay with the owner: `entire login`, `entire enable --global`, a mirror, and turning upload on.
- **A flaky test keeps running.** A flaky test passes and fails on the same code. Never turn its failure green without a word. Where a project sets aside the failure of a flaky integration or UI test by hand, the test still runs in every check that may run it, and its result is printed. An open issue names an owner and an end date, and from that date its failure blocks again. No tool sets a failure aside by itself on a critical path, a contract check or a formal check.
- **An unfinished formal check may run once more.** This covers a run that ends without a result, for example a timeout on a slow machine. You or the gate may repeat that one check once, alone. Record both results. Without a result in the repeat, the check stays inconclusive, and a required one still blocks. A check that found a counterexample or reported an error gets no repeat, even if it ran out of time afterwards: keep the output and investigate it ([Check correspondence](formal-verification.md#check-correspondence)).
- **A test that uses a live service runs only on request.** It needs a flag set for that run and the owner's authorization. A credential file on the computer is no authorization. "All tests" in a check means every test except these. Run the others with an empty home folder and with usage reporting off, and pass in the few settings a tool needs, such as its cache folder.
- **Take turns with full checks.** Full checks that overlap on one computer slow each other down, and formal checks then run out of time. When several sessions share a computer, agree on the order with them before you start one, and wait for your turn. `guard-check-running.py --list` (below) helps to find a running check. It reserves nothing, and it can miss a run.
- **Tests that build their own git repository must drop inherited `GIT_*` variables.** Git runs a hook with `GIT_DIR` set, and absolute inside a worktree, so a test's `git -C <temp>` follows it to the repository being pushed: its `init`, `config` and `commit` land there. Remove every `GIT_*` variable before the test's first git call, and test that a decoy `GIT_DIR` is left untouched.
- Prove the hook runs: `git hook run pre-push` (Git 2.36 or later) must print the check script's output and exit 0. Then make one check fail on purpose and confirm `git hook run pre-push` exits non-zero; restore it.
- **Leave a folder alone while its check script runs.** The check reads the tree it checks, so an edit during the run either fails it ("the checks changed the working tree") or passes a check that never saw the edit, and the run is thrown away. A written rule did not hold: on one night run an agent edited a worktree during its check five times. For Claude Code, wire `scripts/guard-check-running.py` as a `PreToolUse` hook on `Edit|Write|MultiEdit|NotebookEdit` in `~/.claude/settings.json`, with the command `python3 ~/.agents/skills/way-of-working/scripts/guard-check-running.py`. It finds a running check by the script file a `bash`, `sh`, `zsh` or `dash` process holds open, so it sees the check whatever flags or path started it (not under another shell, such as `ksh` or `fish`), and refuses an edit inside that check's repository. It does not see shell edits (`sed -i`, a redirect, `git commit`). Before one of those, run the guard with `--list`, which prints each running check's process and repository, and wait. A `ps` or `pgrep` search for the name also matches any shell whose command text only mentions it.
- **Give each CI job a time limit of about twice its longest recent run.** When a job is cancelled at its limit, raise the limit to that level in one step, and find out why the job got slower. On one project the limits rose in small steps (check 45, 75, 120, 180 minutes; stores 120, 180, 300) while the test suite grew from 26 to 61 minutes, and each step cost another cancelled run of 45 minutes to three hours. A cancelled job reports no failure, so read which step it was in before you call it slow: every finished step may have passed.
- Pin CI actions to tags that exist (check with `gh api repos/<owner>/<repo>/git/ref/tags/<tag>`).

## Name the gates

A gate is a check whose failure stops something: a push, a merge or a release. Each project keeps **one list of its gates**, and the project's own stronger rules stay in force. Use what is there: a small project can meet all of this with a short table beside its check script. The rule asks for no tool, language, agent or CI service.

1. **List every gate once.** Point at the script or workflow that runs it instead of copying its steps. Give each gate:
   - an ID, and the requirement it protects;
   - its class: local, CI, release, conditional, scheduled, qualification by an engineer or domain expert, external integration, or advisory. Use only the classes that apply. An advisory check stops nothing, so list one only where a reader could take it for a gate;
   - the command or workflow, and where it runs;
   - what a failure stops, and what enforces that. Say so when only a person or an agent does;
   - where it applies: the condition, what it needs installed, who must authorize it, and the evidence it leaves.
2. **Start every mandatory mechanical gate from a hook, CI or a release workflow.** An agent's memory is not enough.
3. **Explain each difference between a local run and a CI run** in the list, and have it approved the way the project approves a change. Report a local pass as a local pass. It proves nothing about CI, integration or release.
4. **Count a pass only for the revision and dependencies it ran on.** A missing prerequisite, a skipped or unfinished check, a timeout, old evidence and an unclear result are each reported as what they are, never as a pass.
5. **Write down each exception**: its scope, reason, approver and the date or event for a new look, the requirement it touches, and another control that covers this requirement. [Test that control](formal-verification.md#test-the-control) before you rely on it. An exception excuses the run. The requirement still stands, and a release still needs its own approval.
   - When a gate excuses several checks by name, such as checks that may end without a result, each name needs all of this for itself.
   - When a check that may end without a result reaches one, have the gate report it. Then end its exception, so that the gate requires the check again. A flaky test keeps its own rule above.
6. **Compare the list with the hooks and workflows by script**, where that is practical, as a step of the check. The simple way is a fingerprint: the list holds the SHA-256 of each hook and workflow, and any change to one fails the check until someone reads the entry again and records the new value. It also reports a hook that is not executable, and a hook or workflow that no gate names. Prove it on a copy: weaken a gate, skip it, remove it and add an unlisted one, and expect a report each time. A script that reads the settings to judge whether a gate got weaker misses cases: a reviewer found 13 that the first one in personal-agent-skills missed. No such comparison shows that a gate ran. It does not see a change inside the script that a gate runs, or a review that someone takes off the list.

A gate run stays inside what the owner approved for installs, credentials, telemetry, outside access and spending. Evidence follows [verification-evidence.md](verification-evidence.md), and formal checks follow [formal-verification.md](formal-verification.md). A project takes a formal tool because its own risk calls for it, not because another project uses one.

Adopting this in another repository is a change to that repository, with its owner's approval.

## Symbolic checks for pure Python (CrossHair)

Use CrossHair wherever a pure Python function enforces a testable contract,
including parsing, matching, authorization, dates, numeric boundaries,
allowlists, eligibility and validation. For a mixed workflow, check the real
pure decision where practical and keep direct I/O tests. A simpler surrogate
covers only its own logic. Skip symbolic execution for non-Python code,
I/O-heavy paths and external solvers. Explain relevant exclusions.

Use the repository's approved versions. This tested example adds no runtime
dependency. First [check tool access](tools.md#verification-tools) and set
`target` to an importable module or qualified function name.

```bash
PYTHONDONTWRITEBYTECODE=1 uv run --no-project --with crosshair-tool==0.0.118 --with z3-solver==5.5.0.0 \
  python -m crosshair check --per_condition_timeout=10 --report_all "$target"
```

On Windows PowerShell or `cmd.exe`, set `PYTHONDONTWRITEBYTECODE=1` separately
and use that shell's target syntax on one line. Set `PYTHONPATH` for a `src/`
layout or intra-package imports. Supply additional approved `--with` packages
only for imports that need them. Keep checked modules free of side effects.

- List the expected functions and conditions before running. Write active
  PEP 316 contracts (`pre:`, `post:`, `raises:` as appropriate). For
  `--analysis_kind=asserts`, leading assertions are preconditions. A function
  with only a later assertion can be skipped. Check a subsequent assertion.
  Selecting asserts alone drops the default PEP 316 mode. To retain both,
  specify `--analysis_kind=PEP316,asserts`.
- Inspect both streams and the exit status. Account for **every** expected
  condition. Compare each result with an independently reviewed inventory
  of targets and contracts. Match by identity, reject duplicates and extras,
  and rerun the complete affected check after correcting gaps. A confirmed
  subset cannot cover a missing condition. No active
  contracts can give `WARNING: Targets found, but contain no checkable functions.`
  on stderr and exit 0. A timeout can also exit 0 silently without `--report_all`.
  With it, `info: Not confirmed.` on stdout is inconclusive. Distinguish
  timeouts, unsupported operations, missing output and verifier errors.
  Test unsupported paths directly and seek an authorized equivalent
  for a mandatory claim that remains open.
- [Test the control](formal-verification.md#test-the-control). Confirm the
  deliberate violation gives the expected counterexample and exit 1.
  Check failure propagation and the restored run before trusting a pass.

Pair symbolic checks with examples, property tests and dedicated formal tools
where applicable. Include edge cases such as `NaN`, `inf`, oversized integers
and whitespace. A confirmation covers only the analyzed contract and paths.
Wire recurring checks into `scripts/check.sh`.

## Formal verification skills (pstack, optional)

[Choose a method](formal-verification.md#choose-a-method) for costly failures
that ordinary tests rarely reach, including concurrency, retries, state
machines, parsing, conservation and boundary invariants. Use the original
[pstack workflows](formal-verification.md#choose-a-pstack-workflow) alongside
the project's solvers and tests when present, authorized and supported.
[Check invocation restrictions](tools.md#pstack-optional) first. If user
invocation is required, request it. [Maintain coverage](formal-verification.md#maintain-coverage)
explains the in-branch run, drift, bug triage and when to advance the pointer.

Review generated files before committing. Put fast verification commands in
`scripts/check.sh` so CI and the hook run them. Document heavier checks
separately and require them before pushing. Keep the workstation plugin
out of CI dependencies.

If pstack is absent or unavailable, still run the committed project-local
verification skills, all direct checks in `scripts/check.sh` and the heavier
pre-push checks. Report what was unavailable and any unmet obligation.

## Mechanical rules in code, judgement in a review file

Classify each rule. A rule a script can check (a figure, a status match, a required section, a file pattern) goes in the check script. A rule that needs judgement (a claim matches its record, a change landed, the right population was counted) goes in a short review standards file the reviewer reads, each rule with the incident that taught it. The review file references the instruction file's requirements; it does not restate them.

## Done when

The project has the shared tool with tests, the check script running in CI and the hook, a review standards file holding only judgement rules, and recurring CrossHair checks where pure Python contracts apply. For high-risk invariants that warrant formal checks, use the installed pstack workflows to create and maintain project-local skills when authorized and supported. Run their fast checks in `scripts/check.sh`. Report unavailable support and keep unmet requirements open.
