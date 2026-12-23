# Sources

This file lists what the ontology-change skill draws on. Agents do not read it.

## 1. The owner's decision

- **What it is:** `docs/decisions/2026-11-22-ontology-change-skill.md` in this repository, with the owner's words and the recommendation they answered in its answers file.
- **What the skill took:** its scope (a filled request to a released, loaded change), the use of a release's own guide for its commands, the yes before an apply, and the master copy in this repository.
- **What changed since:** the decision covered one project's release. The skill now serves any released ontology, under `docs/decisions/2026-12-14-domain-neutral-ontology-skills.md`, the owner's decision that the ontology skills serve any domain.

- **The assessment of a change:** `docs/decisions/2026-12-22-change-impact.md`, with the approved recommendations in its answers file.
- **The move of a consumer:** `docs/decisions/2026-12-23-consumer-rollout.md`, with the approved recommendations in its answers file.

## 2. The ontology skill's rules

- **What it is:** `skills/data/ontology/references/` in this repository: `release.md` (classification, deprecation, approval, the verify command, candidates, the gate before a release, the cut, the catalog, the store-load rehearsal and keeping copies in step), `regression.md` (locked questions, queries and the questions an edit affects), `governance.md` (saving the approver's words, the release checklist, review, and customer inputs kept out of the repository), `foundations.md` (the evidence order), `new-module.md` and `external-ontologies.md` (mappings); the `ontology` skill's `SKILL.md` for the Step 9, 10 and 11 gates and its `templates/release-checklist.md`; and `skills/data/ontology-to-lpg/references/multi-store.md` for the stores.
- **What the skill took:** the rules each step names, by file and number. The skill links to them and restates none.
- **How to check for an update:** when a pull request renumbers or moves a rule in one of those files, check each citation in `SKILL.md` against the new text. The files are in this repository, so there is no `upstream/` snapshot.

## 3. Code of the neighbouring skills

- **What it is:** `skills/data/ontology/scripts/check_packages.py` and `check_shapes.py`, and `skills/data/ontology-validation/scripts/check_answer.py`. For the move of a consumer: `skills/data/rdf-store/scripts/deliver.py` and `skills/data/ontology/scripts/conclusions.py`.
- **What the skill took:** `scripts/impact.py` calls them for a package's integrity, versions and shapes, and for the answers. It holds no copy. It differs on purpose from `check_packages.closure`, which loads the highest version when two paths disagree: an assessment leaves that open. `scripts/rollout.py` calls `deliver.py` for every load, switch and look at a store, and `conclusions.py` for the two dated answers. It adds the approval, the other copies and the consequences.
- **How to check for an update:** the tests of this skill run those files as they are in this repository.

## 4. Formal checks

- **What it is:** the rules on assurance after a change in `skills/engineering/way-of-working/references/verification-evidence.md`, "Reassess changes".
- **What the skill took:** that a changed, missing or unverifiable input makes a check stale, whatever its saved result says. `scripts/assurance.py` is separate code, because it works on functions and names and has to run without that skill.
- **TLC:** the tests that run a real model use `tla2tools.jar` 1.7.4, as the other TLA+ tests here do.
