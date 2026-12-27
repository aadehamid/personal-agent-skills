# A "CI Win" pull request waits for a stated measurement

Status: Decided, both that the automation waits and what counts as a gain. Three details are Proposed.  
Date: 2026-12-25  
Answers: [2026-12-25-ci-win-measurement-answers.md](2026-12-25-ci-win-measurement-answers.md), and item c of [2026-12-25-open-items-answers.md](2026-12-25-open-items-answers.md) for what counts as a gain

## Context

This is the agent's account. A pull request with the label "CI Win" claims to make CI faster. The Cursor automation reviews pull requests here and merges on its own MERGE verdict.

On 25 December 2026 it gave [pull request 263](https://github.com/aadehamid/personal-agent-skills/pull/263) a MERGE verdict while the `ci` run that would measure it was still going. That whole run took 297 seconds. The five newest runs on `main` before it took 226 to 270. The agent closed the pull request before it merged. It used the owner's GitHub account, so GitHub shows the owner's name there.

[Pull request 262](https://github.com/aadehamid/personal-agent-skills/pull/262) had merged on one measured run. The four whole `ci` runs on `main` before it took 231 to 270 seconds, and the two after it 226 and 269, so its gain is not established.

## Decision

The agent's message held five questions. The owner answered the first three. Two of those concern this record:

> 2. **Pull request 262.** Keep it or revert it? I recommend keeping it. It is correct, but do not count it as a speed gain.
> 3. **The Cursor automation.** Should it wait for a stated measurement before it merges a "CI Win" pull request? I recommend yes.

The owner answered on 25 December 2026:

> yes to 1-3

### What counts as a gain

The agent asked later that day:

> **c.** Count a "CI Win" only when a run beats the fastest of the last five on `main`. I recommend yes.

The owner answered "c. yes".

The question did not name these details, so they stay the agent's proposal, and no reviewer enforces them:

- The measure is the seconds of a whole `ci` run.
- The five runs are the newest successful ones on `main`. The run that has to beat them is a finished, successful run of the pull request's head.
- Without such a run, the pull request can still merge for another reason, without the label.

## Consequences

- The rule that a reviewer applies is in [REVIEW_STANDARDS.md](../../REVIEW_STANDARDS.md).
- Pull request 262 stays merged. Nobody counts it as a speed gain.
- A small gain can be real and still not show, because runs on `main` differ by more than 30 seconds.
- `REVIEW_STANDARDS.md` cannot force the automation to follow it. Its instructions are in the Cursor dashboard, which only the owner can change. On 26 December 2026 the owner first reported that they did not mention the file ([the follow-up](2026-12-25-open-items-answers.md#the-follow-up-26-december-2026)), and later that they had added a text that does ([the text](2026-12-25-open-items-answers.md#the-text-for-the-automation-26-december-2026)). The agent cannot read the dashboard. Whether the automation applies the file shows in its reviews.

## Alternatives considered

- **Merge on the reviewer's reading of the numbers.** Pull request 263 passed that review and was slower.
- **Turn automatic merging off for "CI Win" pull requests.** The owner was asked for a wait, not for this.
