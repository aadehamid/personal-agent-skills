# Three rules on what a check covers and how it runs

Status: Decided. The wording in the skill is the agent's, Proposed.  
Date: 2026-12-28  
Answers: [2026-12-28-three-verification-rules-answers.md](2026-12-28-three-verification-rules-answers.md)

## Context

This is the agent's account. A review of the checks in one project ended with nine lessons for the shared rules, and three more came up on the way. [The record on gates](2026-12-25-gate-consistency.md) and older text cover most of them. The agent compared the lessons with the `way-of-working` skill and proposed text for what was missing. That record left three topics as proposals. The second rule below takes them up.

## Decision

The agent asked for three text changes, each with its own pull request, and recommended all three:

> 1. Every excused check needs a reason and another control that covers it.
> 2. A result counts only for the function and limits that were really checked.
> 3. Tests need permission to use live services, sessions take turns with full checks, and an unfinished formal check may run once more. That last part depends on Q67.
>
> ➡️ Yes, all three.

Q67 was a separate question. The option that the owner chose there sets the conditions of the repeat:

> (a) Repeat that one check once, alone, and record both results. Never repeat a check that found an error.

The message ended with one question for both. The part left out names the project that Q67 is about, and only that project gets the repeat in its own gate:

> Do you approve the three rule changes in your Home repository (Q66), and building option (a) [...] (Q67)?

The owner answered on 28 December 2026:

> I approved

[The answers file](2026-12-28-three-verification-rules-answers.md) has the longer text of each rule.

| Rule | Where it is |
|---|---|
| 1 | "Name the gates" in `guardrails.md`, step 5 |
| 2 | Not in the skill yet. Its pull request follows |
| 3 | Not in the skill yet. Its pull request follows |

## Evidence

- In the reviewed project, a gate let 57 formal checks end without a result, and the repository gave no reason for any of them.
- A verified mixing function was not the one that the application called.
- A runtime guard limited five inputs. Two proofs limited two and four of them.
- A value of exactly 15 was computed as 15.000000000000002 and held against a limit of 15.
- Three of 34 CI runs failed because a formal check ended without a result, each on a slow machine and without a counterexample.

## Consequences

- No other repository changes because of this record. Each one needs its owner's approval.
- An agent or a reviewer has to apply these rules. [The evidence checker](../../skills/engineering/way-of-working/scripts/verification_evidence.py) can reject a result whose revision or inputs changed. No script here shows that an application calls the verified function, or that another control covers an excused check.
- An unfinished formal check gets one repeat on the same code, alone, and both results are recorded. An error gets no repeat. After a fix, every affected check runs afresh, as before.
