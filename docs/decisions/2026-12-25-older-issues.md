# Which of five older issues to act on

Status: Decided, with the wording of the rules.  
Date: 2026-12-25  
Answers: [2026-12-25-older-issues-answers.md](2026-12-25-older-issues-answers.md), and items b and e of [2026-12-25-open-items-answers.md](2026-12-25-open-items-answers.md)

## Context

This is the agent's account. Five issues from October, November and December 2026 waited for the owner. [Issue 243](https://github.com/aadehamid/personal-agent-skills/issues/243) lists three patterns from another project, and [issue 245](https://github.com/aadehamid/personal-agent-skills/issues/245) lists four from a post. The question to the owner named one of each.

## Decision

> yes but make sure some of these are still valid

The owner gave this answer to the question in the answers file, which lists what to do with each issue.

The agent wrote the wording of the two new rules, on corrections and on flaky tests. The owner accepted it later that day: "e. accepted".

## Evidence

The agent checked each issue on 25 December 2026.

| Issue | Still valid? | What follows |
|---|---|---|
| [241](https://github.com/aadehamid/personal-agent-skills/issues/241), one rule on consistent gates | Yes. `guardrails.md` still says that a local run and a CI run "cannot differ", and it has no list of gates. | Its own pull request. This repository only. |
| 243, ask once whether a correction becomes a rule | Yes. No file of the way-of-working skill said it. | The rule is in `improving.md`, "When the owner corrects you". |
| 245, the rule on flaky tests | Yes. No file of the skill named flaky tests. | The rule is in `guardrails.md`, "One check script, run everywhere". |
| [108](https://github.com/aadehamid/personal-agent-skills/issues/108), bring three skills up to the release copies | Not as written. It compares copies from November, and those skills have changed here since. `gh release list -R aadehamid/downstream_oil_and_gas_ontology_release` named no release of KPI Store 1.2. The owner said later that day that it has shipped. | It no longer has to wait. The issue stays open: its list of differences needs a new comparison before any change. |
| [85](https://github.com/aadehamid/personal-agent-skills/issues/85), a shared library for the review scripts | Ready to close. `git merge-tree --write-tree c2d30257 a0e95c44`, which merges the branch into that day's `main`, reported conflicts. | Closed, and the branch is deleted. |

## Alternatives considered

- **The other patterns in issues 243 and 245.** The question named one pattern of each, so the others are not adopted.
