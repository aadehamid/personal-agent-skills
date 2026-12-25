# The fast path

The fast path sends a small, low-risk change through no-mistakes (v1.106.1 or later) instead of `ce-simplify-code`, the independent review and the manual push. no-mistakes runs its review, test, document and lint steps in a disposable worktree, then pushes and opens the pull request. The owner chose it on 2026-11-28 as a second path, to run beside the full path until `path-ledger.py report` shows which serves better (`docs/decisions/2026-11-28-fast-path.md` in personal-agent-skills; `SOURCES.md`, 1u). Each change takes one path.

## Which path

Apply the [verification checkpoint](../SKILL.md#verification-checkpoint) before
choosing this path. Keep all required checks and their failing controls.

Take the fast path only when every one of these holds:

- One concern, under about 150 changed lines.
- No decision record, figure, count or ID list, and nothing outward-facing: published documents, repository settings, messages to people.
- No change to a shared script that checks, reviews or merges: this skill's scripts, a check script, CI, a hook.
- The project requires no PR-body section (`merge-on-verdict.sh --require-section`): no-mistakes writes the body, and the fast path does not edit it.

Otherwise, or when in doubt, take the full path (`changing.md`, "The flow"). The owner can name the path for any change.

## Setup

A repository is ready for the fast path when all four checks below pass, on this machine, in that repository's clone. Run them before the first fast-path change in a repository and in every new session. When one fails, do its fix, then run the checks again from the top. When a fix is not yours to make, take the full path and tell the owner which check failed.

1. **The binary.** Run `no-mistakes --version`. It prints v1.106.1 or later.
   Fix: ask the owner to install it (`tools.md`, "no-mistakes"). The installer pipes a script from the network into `sh`, so an agent does not run it unasked.
2. **Health.** Run `no-mistakes doctor` from the clone. It exits 0, every line under "System" shows ✓, and so does the line for the reviewer agent that "Steps", step 3, picks. Other agents may show "not found"; they are not used.
   Fix: for the daemon line, `no-mistakes daemon start` starts it. For any other failing line, and for a reviewer agent that shows "not found", ask the owner to install or sign in to it, and take the full path meanwhile.
3. **The gate.** Run `git remote get-url no-mistakes`, then `test -d` on the path it prints. The path is under `~/.no-mistakes/repos/` and the directory exists.
   Fix: run `no-mistakes init` from the clone's main checkout. It adds the `no-mistakes` remote and a local bare repository with a hook, and records the clone in no-mistakes' database. It changes no tracked file. Each clone on each machine needs its own `init`; a linked worktree shares its main checkout's. It also installs a `/no-mistakes` skill; on the fast path, follow the steps below, not that skill.
4. **The lint command on the default branch.** Run `git fetch -q origin && git remote set-head origin -a && git show origin/HEAD:.no-mistakes.yaml`. `set-head -a` asks GitHub for the current default branch, so a missing or stale `origin/HEAD` cannot mislead the check. The file prints `lint: "scripts/check.sh"` under `commands:`, with the project's check script in place of `scripts/check.sh` if it has another name.
   Fix: through the full path (`changing.md`, "The flow"), as its own pull request, add the file, or add the `lint` key to the one already there and keep its other keys:

   ```yaml
   # no-mistakes reads this file only from the default branch. Its lint step runs the
   # check script, so every head it pushes, its own fix commits included, has passed it.
   commands:
     lint: "scripts/check.sh"
   ```

   The fast path for this repository starts after that pull request merges. no-mistakes trusts the file only from the default branch, so a copy on a feature branch does nothing. Its lint step runs after its review, test and document steps and before its push. A repository without a check script gets one first (`guardrails.md`, "A project with nothing yet").

The reviewer setting is a fifth condition, but it changes between runs, so "Steps", step 3, checks it before every run.

## Steps

1. Branch from the current main and make the change. Follow the [pre-commit verification steps](before-push.md#before-every-push), restore any deliberate break, then commit.
2. Do `before-push.md` items 2 to 5. no-mistakes' lint step is item 1 and its review step is item 6.
3. **Check no-mistakes' reviewer before every run.** It is the global `agent` in `~/.no-mistakes/config.yaml`, one setting for every repository and agent on the machine; `auto` picks Claude first, and a run has no flag to choose it. It must be neither the writer's model nor the PR reviewer the "Who reviews" table in `changing.md` names: `codex` when Claude writes and the Cursor bot reviews, `claude` when Codex writes. `no-mistakes runs` lists the runs of the current repository only, so before changing it, ask the owner whether another agent is on a fast-path run. Never name Antigravity there: no-mistakes starts `agy` with `--dangerously-skip-permissions` and its own prompt, without the lock in `agy-review.sh`, and in the trial that review found nothing.
4. Write the intent to a file: what the owner set out to do and why, in their words where you have them.
5. Run `no-mistakes axi run --intent-file <file> --skip ci --wait 9m` as a background job. `--skip ci` ends the run once the pull request opens: its CI step rebases and pushes on its own, and a push while the PR reviewer reads wastes the round (`changing.md`, "Watching a pull request"). When the wait ends first, read `no-mistakes axi status` and reattach with `no-mistakes axi run --wait 9m`, which keeps the run's intent.
6. At each gate, reproduce every finding. Check the [pre-commit requirements](before-push.md#before-every-push) for the proposed fixes. If the tool would commit a fix before you can meet those requirements on the fix itself, stop before requesting it and take the [full path](changing.md#the-flow). Otherwise use `no-mistakes axi respond --action fix --findings <ids> --ignore <ids>`. no-mistakes commits the fixes itself, and its lint step runs the check script on them before it pushes.
7. When the pull request opens, run `~/.agents/skills/way-of-working/scripts/path-ledger.py mark <number> --path fast --agent <your name>`. Post one comment with anything missing from [the required PR evidence](changing.md#what-the-body-says), including the evidence for each affected property. Include the no-mistakes version, its reviewer agent, each ignored finding with its reason and any `Fixes a defect from #N` line on a line of its own. Never edit the description.
8. From here follow the full path for PR review, [watching the pull request](changing.md#watching-a-pull-request) and `after-merge.sh`. no-mistakes merges nothing. On a HOLD, first run `no-mistakes sync` to move the local branch to the head no-mistakes pushed. Follow the full path's HOLD procedure on that branch, starting before the fix commit. Use the independent reviewer in the "Who reviews" order and push the fix to `origin`.

## Measuring the paths

Every pull request on either path carries its path and agent labels (`mark`), and a fix for a bug a merged pull request let through says `Fixes a defect from #N`, on a line of its own, in its body or in a comment from its author. `path-ledger.py report` reads those from GitHub across the owner's repositories and prints, per path: pull requests, median minutes from first commit to merge, median lines changed, PR-review holds per pull request, and escaped defects per pull request. `--by-agent` splits each path by the agent that wrote the change, and `--since` limits the window. It rebuilds a Relate graph of them each run, for questions the table does not answer. A fix with no path label is not read, so label every pull request.

Bring the report to the owner once each path has about ten merged pull requests. Fewer make the medians noise. The owner decides which path stays.
