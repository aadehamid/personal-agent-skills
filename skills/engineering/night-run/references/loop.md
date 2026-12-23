# The loop for one item

Each item in the queue runs this loop. It is the project's own pull-request loop (way-of-working's `changing.md` and `before-push.md`, where installed), with the changes that matter when no one is watching.

1. **Branch.** Make one branch per concern, in its own worktree, so reviewers see only that branch's changes. Stack a branch only when it builds on an unmerged branch. Log the stack and merge in order. When the branch below lands, [rebase the next branch](#rebase-a-branch). The whole-diff review of that stacked branch starts a new batch for the round limit.
2. **Build.** [Check requirements and permission](#verification-while-the-owner-is-away) before design and before marking the item complete. Write tests that pin values by hand, not values computed by the code under test.
3. **Sweep, then check.** Start this step before a rebase, before recording a [conflict resolution](#verify-a-conflict-resolution) and before committing any change or fix. Sweep first. Run the project's sweep command if it has one, and search every claim the change makes in each wording it can take (way-of-working's `before-push.md`, item 4). Where way-of-working is installed, follow `before-push.md` from the start, including verification before commit and items 2 to 5. Restore any deliberate break before staging or recording a change. Run the check command once on the resulting head for the first push, each fix and each rebase. Way-of-working's `before-push.md`, item 6, says whether that one run goes before step 4's review or beside it.
4. **Independent review.** Run the independent reviewer the brief names for this PR, with way-of-working's script for it where one exists: each run writes a new report file and exits non-zero when no report appears. Started any other way, give each run a new report path, wait until the reviewer's process ends, and count the review only if that file exists and is newer than the start. If your agent can run a long command in the background and be told when it ends, use that. Round 1 reviews the full diff. Later reviews on the same history cover the fix commits and say which findings each fix closes. [Rebasing requires a full review](#rebase-a-branch). Fix every finding or answer it in the PR description. For a fix, return to step 3 before committing, then repeat this review within the round limit.
5. **Open the pull request.** Use the project's PR format. Name the decisions the PR relies on, and mark the ones made under the delegation.
6. **PR review.** The PR's current reviewer is the brief's PR reviewer, or its stand-in once the stand-in has taken over (see "When a tool stalls"). After each push, leave the PR alone until that reviewer answers: no push, no force-push and no edit to the description. Fix a HOLD on the same branch. If the fix needs a rebase, follow [Rebase a branch](#rebase-a-branch) from the start. Otherwise return to step 3 before committing the fix and repeat step 4 for the fix commits. Push once the required checks and review are complete, then wait for the current reviewer again.
7. **Watch and merge.** Watch the pull request until the current reviewer and CI have both answered for the latest push. A verdict on an older commit is not the current verdict. Merge only when the brief's merge rule holds. Record the merge on the PR, then clean up the branch and worktree. A worktree that holds part of the proof kit (`SKILL.md` step 7) stays, with a log entry that says so. End the reviewer sessions for that branch. Log the merge.

## Verification while the owner is away

Use the verification checkpoint in way-of-working where installed.
Identify what could go wrong and retain the project's required checks.
If the host or `disable-model-invocation: true` reserves a workflow for
the user, leave it for the user to invoke. Stop before an unapproved
install, charge or use of elevated privileges, even on a local machine.
Log what is missing, who can provide it and what it blocks. Continue
independent authorized work as the brief allows.

Check the current revision. If a required result is missing, stale or
inconclusive, or a counterexample remains open, keep the affected claim
blocked. Save the output, limits, failing control and restored run with
the handoff. Follow the brief's stop conditions.

## Rebase a branch

Follow this sequence for every rebase, including an author correction.

- **Before rebasing**, wait for the current reviewer's answer to the latest push on an open PR. Check the review limit, including the stacked case in step 1. If no round remains, stop and log the blocker. Start step 3. Fetch and inspect the new base. Fix all HOLD findings that can be resolved on the current base first.
- **During the rebase**, use the default branch as the new base once a stacked branch's parent lands. [Verify every conflict resolution](#verify-a-conflict-resolution) before `git rebase --continue`.
- **After rebasing**, finish any HOLD fix that required the new base. Run all of step 3 on the resulting head, even after a clean replay. Have the independent reviewer check the whole diff against the new base and say what changed since the last reviewed head. Omit `--since`. Comparing the old and new heads can show only changes from the new base and miss the branch's own edits.
- **Before pushing** to an existing PR with `git push --force-with-lease`, confirm it is still open. Follow steps 5 to 7 as applicable. Wait for the current PR reviewer's verdict and CI on the new head.

## Verify a conflict resolution

Follow “Verify a conflict resolution” in way-of-working's `references/before-push.md` where installed. Otherwise use these checks for any operation that stops at a conflict.

1. Treat the resolution as an edit, including one Git supplied or staged automatically. Read the files and verify the intended behavior against the new base.
2. Restore any deliberate break before staging, recording with `git rerere`, committing or running any `--continue` command. Check that the staged resolution matches the one you verified.
3. A reset can leave Git's recorded resolution in place. Correct any wrong cached resolution and test a retry in a disposable copy.

## Decisions

- **Record each decision where its question lives:** a decision record, the document that asked, or the PR. Quote the evidence that settles it.
- **Mark it as delegated.** Each record says it was made under the owner's delegation, and names the delegation record.
- **Keep the owner's words separate from yours.** Quote only words the owner typed as theirs. Your reasoning goes in the context or evidence section.
- **Log it.** Add a `Decided` entry with a pointer to where the decision is recorded.

## When a tool stalls

- **A reviewer stops responding, or a queued prompt never starts.** End its session and start a new one on the same commit. If it stalls a second time, log it as Stalled, leave the pull request open if one is open, and move to the next item that does not depend on it. Do not swap in another tool for that role. The only other tool to hand is usually the one behind the other review, such as Cursor (the Cursor agent CLI) while the Cursor bot gives the verdict, and the merged commit's two reviews must come from different tools. With way-of-working's scripts, a second non-zero exit of `pi-review.sh` is that second stall. An independent reviewer that is not available, as way-of-working's "Who reviews" defines it (`agy-review.sh` exit 1, for example), has not stalled: take the next one in that order. This point covers a reviewer you started; a PR reviewer that is not available is the next point, and its stand-in is the one switch the brief allows.
- **The PR reviewer is not available for a push**, by the brief's rules (by default, way-of-working's "Who reviews", with its wait). Start the stand-in on the same commit yourself, and log the switch. The stand-in is the PR's current reviewer for every later push on this PR, and the independent reviewer switches with it, as the brief says. Run the new independent reviewer on the head commit at once, and fix or answer its findings: the merged commit's two reviews must come from different tools. A late answer from the PR reviewer is read as a comment, not as the verdict.
- **An item depends on another open pull request.** Log the dependency and move to the next item. Come back after that PR merges.
- **A local service dies**, for example a container killed for memory. Restart it, rerun the step that used it, and log it. Run fewer reviewers at once if it happens again.
