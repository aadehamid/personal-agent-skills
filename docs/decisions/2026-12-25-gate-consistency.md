# Each repository names its gates, and a check keeps the list true

Status: Decided, with the wording in the skill and the rule on GitHub, its settings included. This repository's list of gates is the agent's, Proposed.  
Date: 2026-12-25  
Answers: [2026-12-25-older-issues-answers.md](2026-12-25-older-issues-answers.md) for the permission to do the work, and items e and g of [2026-12-25-open-items-answers.md](2026-12-25-open-items-answers.md) for the wording and the rule on GitHub, and the follow-up of 26 December 2026 in the same file for two settings of that rule. The answer of 23 December 2026 on the rule itself is saved privately.

## Context

This is the agent's account. [Issue 241](https://github.com/aadehamid/personal-agent-skills/issues/241) holds a rule on consistent verification gates. On 23 December 2026 the owner approved the principle and held back the work. On 25 December the agent asked about five older issues, and for this one it proposed "do it, this repository only".

The skill said that one script "called by both CI and the hook" means "a local run and a CI run cannot differ". That was not true even here. It also had no list of gates and no check for a gate that is quietly weakened.

## Decision

On 23 December 2026 the owner chose to add the rule to the shared skill:

> Verification gate consistency is a shared engineering requirement and belongs in the shared way-of-working skill.

On 25 December 2026 the owner answered the question about the five issues:

> yes but make sure some of these are still valid

The first quotation is one sentence of a longer private answer, and its line breaks are left out. That answer lists 18 requirements. The table says where each one went.

| Requirement | Where it is |
|---|---|
| 1 to 4: name, class and describe each gate, in one place | "Name the gates" in `guardrails.md`, step 1 |
| 5: not only an agent's memory | step 2 |
| 6 and 13: a check for drift, with proof that it sees drift | step 6; here, `scripts/test_gates.py` |
| 7: a justified difference between local and CI is allowed and written down | step 3; here, `differs` in `scripts/gates.yaml` |
| 8 and 9: the exact revision, and no silent pass | step 4 |
| 10: exceptions | step 5 |
| 11, 12 and 15: approvals, the existing evidence rules, no tool required | the paragraph after the steps |
| 14 and 16: in proportion, and stronger local rules stay | the opening paragraph |
| 17: its own record, review and pull request | this record |
| 18: no change to other repositories | the last paragraph; none was changed |

The agent wrote the wording in the skill. The owner accepted it on 25 December 2026: "e. accepted". The question did not name the list in `scripts/gates.yaml`, so the list stays Proposed.

### GitHub requires the check

The agent asked:

> **g.** Turn on the GitHub rule that blocks merges into `main` in `personal-agent-skills` until `check` passes. This changes a GitHub setting, so I need a clear yes.

The owner answered "g. yes". The rule is a ruleset named "main needs a passing check". It asks for one result, `check` from GitHub Actions, on `main`. It does not ask for a review, or for a branch that is up to date with `main`.

The question did not name two settings that the agent chose. The agent asked about them on 26 December 2026. [The follow-up](2026-12-25-open-items-answers.md#the-follow-up-26-december-2026) has the whole question, with its recommendation and the downside. It ended:

> Do you want to keep both GitHub settings: nobody can skip the check, and it also covers direct pushes to `main`?

The owner answered under number 3, the number of this question:

> 3. I am good with this

To take the rule out, delete that ruleset in the settings of the repository.

## Evidence

- `gh api repos/aadehamid/personal-agent-skills/branches/main/protection` answered "Branch not protected" on 25 December 2026, and `gh api repos/aadehamid/personal-agent-skills/rulesets` answered `[]`. So GitHub did not hold back a merge when CI failed. That evening the agent made the ruleset, and `gh api repos/aadehamid/personal-agent-skills/rules/branches/main` then named `check` as required.
- The first version of `scripts/test_gates.py` read the settings of each workflow to judge them. A reviewer found 13 weakened copies that it did not report: ten changed a workflow, one the hook and two the list. The second version compares fingerprints. It weakens a copy of the hooks, the workflows and the list, 11 of the reviewer's and the agent's cases among them, and expects each to be reported.

## Consequences

- Every change to the pre-push hook or to a workflow fails the check until someone records its new fingerprint. That includes a harmless change, such as a new version of an action. The new value shows in the pull request, where the reviewer sees it.
- A person can record the new value without reading the entry. The check cannot prevent that.
- The check does not see a review, or another gate that no file starts, being taken off the list.
- The check does not show that a gate ran. It does not see a step taken out of `scripts/check.sh`, which a reviewer sees in the pull request.
- Three more topics in the comments on issue 241 stay proposals: numerical contracts, whether a verified function is the one that runs, and whether a proof covers the case in question. Amended on 28 December 2026: the owner approved a rule on each, with the text in [the later answers](2026-12-28-three-verification-rules-answers.md). A table that sorts kinds of calculation is not part of it.
- The rule also covers a push straight to `main`. Nobody has tried one since.
- The rule may not hold while the repository is private. On 22 November 2026 GitHub refused branch protection here for that reason ([the reading](2026-11-22-faster-checks.md)). Nobody has tried a ruleset on the private repository.
