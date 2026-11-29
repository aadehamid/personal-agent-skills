# The fast path

The fast path sends a small, low-risk change through no-mistakes (v1.106.1 or later) instead of `ce-simplify-code` and the independent review. no-mistakes runs its review, test, document and lint steps in a disposable worktree, then pushes and opens the pull request. The owner chose it on 2026-11-28 as a second path, to run beside the full path until `path-ledger.py report` shows which serves better (`SOURCES.md`, 1u). Each change takes one path.

## Which path

Take the fast path only when every one of these holds:

- One concern, under about 150 changed lines.
- No decision record, figure, count or ID list, and nothing outward-facing: published documents, repository settings, messages to people.
- No change to a shared script that checks, reviews or merges: this skill's scripts, a check script, CI, a hook.

Otherwise, or when in doubt, take the full path (`changing.md`, "The flow"). The owner can name the path for any change.

## Setup, once per repository

- `no-mistakes init` in the repository adds the gate remote `no-mistakes`, and `no-mistakes doctor` passes.
- no-mistakes' reviewer is a different model from the writer's. The global `agent` in `~/.no-mistakes/config.yaml` names it: `codex` when Claude writes the change, `claude` when Codex writes it. `auto` picks Claude first.
- Keep Antigravity out of no-mistakes. It starts `agy` with `--dangerously-skip-permissions` and its own prompt, without the lock in `agy-review.sh`, and in the trial that review found nothing.

## Steps

1. Branch from the current main, make the change, and commit it.
2. Do `before-push.md` items 1 to 5 as on the full path. no-mistakes' review step is item 6.
3. Write the intent to a file: what the owner set out to do and why, in their words where you have them.
4. Run `no-mistakes axi run --intent-file <file> --skip ci --wait 9m` as a background job. `--skip ci` ends the run once the pull request opens: its CI step rebases and pushes on its own, and a push while the PR reviewer reads wastes the round (`changing.md`, "Watching a pull request"). When the wait ends first, read `no-mistakes axi status` and run `no-mistakes axi run` again to reattach.
5. At each gate, reproduce every finding first. Then `no-mistakes axi respond --action fix --findings <ids> --ignore <ids>`, and keep each ignored finding with its reason for the PR body.
6. When the pull request opens, run `~/.agents/skills/way-of-working/scripts/path-ledger.py mark <number> --path fast --agent <your name>`. Check its body against `changing.md`, "What the body says", and add the no-mistakes version, its reviewer agent and the ignored findings.
7. From here the full path's rules apply unchanged: the PR review in `changing.md`, "Who reviews", watching the pull request, and `after-merge.sh`. no-mistakes merges nothing.

## Measuring the paths

Every pull request on either path carries its path and agent labels (`mark`), and a fix for a bug a merged pull request let through says `Fixes a defect from #N` in its body. `path-ledger.py report` reads those from GitHub across the owner's repositories and prints, per path: pull requests, median minutes from first commit to merge, median lines changed, PR-review holds per pull request, and escaped defects per pull request. `--by-agent` splits each path by the agent that wrote the change, and `--since` limits the window. It rebuilds a Relate graph of them each run, for questions the table does not answer.

Bring the report to the owner once each path has about ten merged pull requests. Fewer make the medians noise. The owner decides which path stays.
