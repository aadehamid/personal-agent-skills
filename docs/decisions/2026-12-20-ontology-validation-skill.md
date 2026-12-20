# An ontology-validation skill

Status: Decided  
Date: 2026-12-20  
Answers: [2026-12-20-ontology-validation-skill-answers.md](2026-12-20-ontology-validation-skill-answers.md)

## Context

The ontology skill's `scripts/run_regression.py` checks presence and absence: a query returns at least one row, or none. It cannot say whether the row holds the right value. A query that returns 11 where the answer is 10 passes it. Before this decision, the ontology skill's `references/regression.md`, rule 13, sent exact results to a project harness, and no skill provided one. Rule 13 now points to this skill's check for one exact term.

The owner's design interview for the ontology skills settled the skill inventory on 20 December 2026. Two of its questions, quoted in the answers file, bear on this repository's data skills.

## Decision

The owner approved both recommendations as written (see the answers file).

On "Should we preserve the five existing data skills and add four entry points?":

> Yes. Retain ontology, ontology-change, rdf-store, ontology-to-lpg and ontology-visualization. Add ontology-engineering, ontology-discovery, ontology-validation and ontology-lifecycle. Keep every specialist callable independently. One distribution does not mean every run requires all tools.

On "Should ontology-validation be a separately callable companion?":

> Yes. Reuse existing checks and add typed answer comparisons, named graph and inference profiles where required, consumer replay and a use-specific evidence report. Preserve presence checks for questions that only ask about existence. No independent release authority.

## Alternatives considered

These are the agent's summary, not the owner's words.

- **Add exact comparison to `run_regression.py`.** One script, but the presence contract would change for every project that runs it, and the decision keeps presence checks for questions that only ask about existence.
- **Leave exact results to each project's harness.** No shared contract, so each project would re-derive the datatype, multiplicity and scope rules, and a missing check would look the same as a passed one.

## Evidence

- The answers file holds the questions, the recommendations and the owner's words.
- On 20 December 2026 the owner instructed the implementation to begin, and asked for the failing case first, the existing upstream tools, backward compatibility, and CrossHair where relevant (quoted in the answers file).

## Implementation choices

These are the agent's choices, not the owner's words.

- The first increment is `skills/data/ontology-validation/scripts/check_answer.py`: one row, one variable, RDF term equality, the merged default graph and no inference, under a versioned TOML contract (`exact-answer/1`). Any other mode is reported as BLOCKED, never as a pass. Named graph and inference profiles, multi-row answer sets, consumer replay and the use-specific report are later increments.
- The skill reuses the ontology skill's presence runner: it imports `run_regression.uses_dataset` for queries that name a dataset, and its tests run the unchanged runner on the same candidates. The ontology skill must therefore sit beside it.
- rdflib reads and queries the candidate and the expected term. CrossHair checks the verdict logic, with integers standing in for terms (`scripts/test_check_answer.py`, `judge_up_to_three`).
