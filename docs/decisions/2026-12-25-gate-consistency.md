# Each repository names its gates, and a check keeps the list true

Status: Decided. The wording in the skill and this repository's list are the agent's, Proposed.  
Date: 2026-12-25  
Answers: [2026-12-25-older-issues-answers.md](2026-12-25-older-issues-answers.md) for the permission to do the work. The answer of 23 December 2026 on the rule itself is saved privately.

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

## Evidence

- `gh api repos/aadehamid/personal-agent-skills/branches/main/protection` answered "Branch not protected" on 25 December 2026, and `gh api repos/aadehamid/personal-agent-skills/rulesets` answered `[]`. So GitHub does not hold back a merge when CI fails. The reviewer does, by instruction, and so does the merge script of the way-of-working skill where someone uses it, for the one check it was given. `scripts/gates.yaml` says so.
- The first version of `scripts/test_gates.py` read the settings of each workflow to judge them. A reviewer found 13 weakened copies that it did not report: ten changed a workflow, one the hook and two the list. The second version compares fingerprints. It weakens a copy of the hooks, the workflows and the list, 11 of the reviewer's and the agent's cases among them, and expects each to be reported.

## Consequences

- Every change to the pre-push hook or to a workflow fails the check until someone records its new fingerprint. That includes a harmless change, such as a new version of an action. The new value shows in the pull request, where the reviewer sees it.
- A person can record the new value without reading the entry. The check cannot prevent that.
- The check does not see a review, or another gate that no file starts, being taken off the list.
- The check does not show that a gate ran. It does not see a step taken out of `scripts/check.sh`, which a reviewer sees in the pull request.
- Three more topics in the comments on issue 241 stay proposals: numerical contracts, whether a verified function is the one that runs, and whether a proof covers the case in question.

## Not decided

- Whether GitHub should require the `check` result before a merge. That is a setting of the repository, and the owner's to change.
