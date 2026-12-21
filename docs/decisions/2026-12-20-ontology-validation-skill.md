# An ontology-validation skill

Status: Decided  
Date: 2026-12-20  
Answers: [2026-12-20-ontology-validation-skill-answers.md](2026-12-20-ontology-validation-skill-answers.md)

## Context

The ontology skill's `scripts/run_regression.py` checks presence and absence: a query returns at least one row, or none. It cannot say whether the row holds the right value. A query that returns 11 where the answer is 10 passes it. Before this decision, the ontology skill's `references/regression.md`, rule 13, sent exact results to a project harness, and no skill provided one. Rule 13 now points to this skill's check for one exact term or an exact answer set.

The owner's design interview for the ontology skills settled the skill inventory on 20 December 2026. Two of its questions, quoted in the answers file, bear on this repository's data skills. Four questions from an earlier round, also quoted there, set the rules for readiness.

## Decision

The owner approved the round that holds both questions, numbered 86 and 90, as recommended:

> Approve Round 14 Q86 to Q94 as recommended and update the architecture and graph

The agent's recommendations it approved, quoted from the answers file:

86. Should we preserve the five existing data skills and add four entry points?

> Yes. Retain ontology, ontology-change, rdf-store, ontology-to-lpg and ontology-visualization. Add ontology-engineering, ontology-discovery, ontology-validation and ontology-lifecycle. Keep every specialist callable independently. One distribution does not mean every run requires all tools.

90. Should ontology-validation be a separately callable companion?

> Yes. Reuse existing checks and add typed answer comparisons, named graph and inference profiles where required, consumer replay and a use-specific evidence report. Preserve presence checks for questions that only ask about existence. No independent release authority.

The owner also approved the earlier round that holds the readiness questions, numbered 34, 37, 40 and 41, as recommended. The first line of that answer, 19 December 2026:

> Approve Round 8 Q34 to Q42 as recommended and update the architecture and graph. Comments below:

The agent's recommendations it approved, quoted from the answers file:

34. Should each project agree on an acceptance profile before modeling begins?

> Yes. Define intended uses, excluded uses, consumers, critical questions, risk, mandatory checks, tolerances and accountable reviewers. Freeze the baseline before evaluation. Changes require review.

37. Should discovery and entity resolution be evaluated against unseen, independently reviewed evidence?

> Yes. Measure precision and recall by type, false merges, missed matches, missed exceptions and unsupported promotions. Set risk-based thresholds in advance. Investigate each critical failure rather than hiding it in an average.

40. Should technical review, domain certification and release authorization be separate decisions?

> Yes. Use independent cross-family review for agent-authored technical changes. An authorized domain expert validates meaning and expected answers. The owner or delegate authorizes the exact package and scope. No automated reviewer can substitute for that authority.

41. Should readiness be decided per intended use, with hard blockers and tightly controlled exceptions?

> Yes. Report blocked, pilot only, ready for authorization or authorized for a named scope. Critical failures, missing mandatory evidence and unresolved material conflicts block the affected use. Only noncritical exceptions may be accepted, with a named owner, mitigation, expiry and retest trigger.

## Alternatives considered

These are the agent's summary, not the owner's words.

- **Add exact comparison to `run_regression.py`.** One script, but the presence contract would change for every project that runs it, and the decision keeps presence checks for questions that only ask about existence.
- **Leave exact results to each project's harness.** No shared contract, so each project would re-derive the datatype, multiplicity and scope rules, and a missing check would look the same as a passed one.

## Evidence

- The answers file holds the questions, the recommendations and the owner's words. The comments after the first line of the Round 8 answer are about other tools; the answers file leaves them out.
- On 20 December 2026 the owner instructed the implementation to begin, in these words among others (all quoted in the answers file):

  > Demonstrate the failing case before implementing the solution. Use the existing upstream tools and preserve backward compatibility. Apply formal verification and CrossHair where relevant.

## Implementation choices

These are the agent's choices, not the owner's words.

- The first increment is `skills/data/ontology-validation/scripts/check_answer.py`: one row, one variable, RDF term equality, the merged default graph and no inference, under a versioned TOML contract (`exact-answer/1`). Any other mode is reported as BLOCKED, never as a pass. Named graph and inference profiles, multi-row answer sets, consumer replay and the use-specific report are later increments.
- The second increment adds a second contract version to the same script, `answer-set/1`: every row of a typed answer set, compared as a multiset, in any order or as listed, with an absolute tolerance per numeric variable, a unit variable per value, and either the default graph or listed named graphs that must be present. Inference stays `none` and any other profile is BLOCKED. `exact-answer/1` contracts run unchanged. Rows pair by a maximum bipartite matching, because a tolerance makes acceptance non-transitive; CrossHair checks the pairing against every one-to-one pairing of up to three rows (`scripts/test_answer_set.py`, `match_up_to_three`).
- The third increment adds `skills/data/ontology-validation/scripts/check_readiness.py`, the use-specific evidence report question 90 names. It applies the owner's approval of questions 34, 37, 40 and 41, quoted in the answers file: a readiness profile frozen before evaluation lists each intended use's critical, held-out and noncritical answer contracts; each use is reported as blocked, pilot only, ready for authorization or authorized; a missing, stale or mismatched report counts as not passing, so it blocks a use when the check is critical or held-out and leaves the use pilot only when the check is noncritical and no exception excuses it; an exception applies only to a noncritical check, for its named use and candidate digests, through its expiry date; and only a recorded authorization naming the use, the profile digest and the candidate digests gives `authorized`. The profile digest is taken over the frozen baseline: the profile's bytes and the digest of every contract and query it lists, so a check changed under its own file name makes an authorization stale, as question 34 asks for baseline changes to be reviewed. Evidence counts only for the candidates read the same way (format and base IRI as well as bytes), and only from a report whose fields the readiness check relies on agree with what `check_answer.py` writes: its shape, one list of candidates, fields that agree with the contract, and for a pass, the verdict `check_answer.py`'s own judgement gives for the observations it records. A report edited so that those fields agree with each other cannot be detected, so the evidence relied on should be produced by the person relying on it. Passing checks never authorize a use, so the skill still holds no release authority. CrossHair checks the status logic (`scripts/test_readiness.py`, `judge_up_to_two`). At the owner's request on 20 December 2026, a bounded proof covers the evidence, exception and authorization guards, and `scripts/verify_guards.py` shows each guard's removal caught; the skill README's "Readiness proof" section records its bounds.
- The skill reuses the ontology skill's presence runner: it imports `run_regression.uses_dataset` for queries that name a dataset, and its tests run the unchanged runner on the same candidates. The ontology skill must therefore sit beside it. The runner's test does not look for SERVICE calls, so this skill checks for them itself and leaves the runner unchanged.
- rdflib reads and queries the candidate and the expected term. CrossHair checks the verdict logic, with integers standing in for terms (`scripts/test_check_answer.py`, `judge_up_to_three`).
