# Which of five older issues to act on

Status: Decided. The wording of the rules is the agent's, Proposed.  
Date: 2026-12-25  
Answers: [2026-12-25-older-issues-answers.md](2026-12-25-older-issues-answers.md)

## Context

This is the agent's account. Five issues from October, November and December 2026 waited for the owner. [Issue 243](https://github.com/aadehamid/personal-agent-skills/issues/243) lists three patterns from another project, and [issue 245](https://github.com/aadehamid/personal-agent-skills/issues/245) lists four from a post. The question to the owner named one of each.

## Decision

> yes but make sure some of these are still valid

The owner gave this answer to the question in the answers file, which lists what to do with each issue.

## Evidence

The agent checked each issue on 25 December 2026.

| Issue | Still valid? | What follows |
|---|---|---|
| [241](https://github.com/aadehamid/personal-agent-skills/issues/241), one rule on consistent gates | Yes. `guardrails.md` still says that a local run and a CI run "cannot differ", and it has no list of gates. | Its own pull request. This repository only. |
| 243, ask once whether a correction becomes a rule | Yes. No file of the way-of-working skill said it. | The rule is in `improving.md`, "When the owner corrects you". |
| 245, the rule on flaky tests | Yes. No file of the skill named flaky tests. | The rule is in `guardrails.md`, "One check script, run everywhere". |
| [108](https://github.com/aadehamid/personal-agent-skills/issues/108), bring three skills up to the release copies | Not as written. It compares copies from November, and those skills have changed here since. No published release of KPI Store 1.2 was found. | Nothing yet. It stays open. |
| [85](https://github.com/aadehamid/personal-agent-skills/issues/85), a shared library for the review scripts | Ready to close. The branch had conflicts with `main`. | Closed, and the branch is deleted. |

## Alternatives considered

- **The other patterns in issues 243 and 245.** The question named one pattern of each, so the others are not adopted.
