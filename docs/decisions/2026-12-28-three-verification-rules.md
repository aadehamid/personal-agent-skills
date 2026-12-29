# Three rules on what a check covers and how it runs

Status: Decided. The wording in the skill is the agent's, Proposed.  
Date: 2026-12-28  
Answers: [2026-12-28-three-verification-rules-answers.md](2026-12-28-three-verification-rules-answers.md)

## Context

This is the agent's account. A review of the checks in one project ended with nine lessons for the shared rules, and three more came up on the way. [The record on gates](2026-12-25-gate-consistency.md) and older text cover most of them. The agent compared the lessons with the `way-of-working` skill and proposed text for what was missing. That record left three topics as proposals. The second rule below takes them up.

Q67, in the same message, asked about one project whose formal check runs out of time on a slow machine. The owner's one answer covers both. The agent reads it this way: the rule for every project is item 3 of Q66, on the conditions of the option chosen in Q67. Work in that project's own gate belongs to that project.

[The answers file](2026-12-28-three-verification-rules-answers.md) also has the longer text of each rule, from the plan that the message named.

| Rule | Where it is |
|---|---|
| 1 | "Name the gates" in `guardrails.md`, step 5 |
| 2 | "Test the control" and "Check correspondence" in `formal-verification.md` |
| 3 | The three bullets on repeats, live services and turns under "One check script, run everywhere" in `guardrails.md` |

## Decision

The quotes are without their Markdown and the two marker symbols, and "[...]" marks a part about another repository. The question:

> Q66 - Add the missing shared rules to Home?: Three small text changes are left, each with its own pull request:
> 1. Every excused check needs a reason and another control that covers it.
> 2. A result counts only for the function and limits that were really checked.
> 3. Tests need permission to use live services, sessions take turns with full checks, and an unfinished formal check may run once more. That last part depends on Q67.

The recommendation:

> Yes, all three.

The option of Q67 that the message recommended:

> (a) Repeat that one check once, alone, and record both results. Never repeat a check that found an error.

The question at the end of the message:

> Do you approve the three rule changes in your Home repository (Q66), and building option (a) [...] (Q67)?

The owner's answer, 28 December 2026:

> I approved

## Alternatives considered

These are the agent's summary, not the owner's words.

- **Add all nine lessons as new text.** Most of them were in the skill already, and a second copy of a rule can drift from the first.
- **Enforce the rules by script.** A script can see that an entry names another control. It cannot judge whether that control covers the requirement, or whether an application calls the verified function.
- **Leave the rules to each project.** Each project would then have to meet the same gaps before it writes them down.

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
