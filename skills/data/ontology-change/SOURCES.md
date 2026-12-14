# Sources

This file lists what the ontology-change skill draws on. Agents do not read it.

## 1. The owner's decision

- **What it is:** `docs/decisions/2026-11-22-ontology-change-skill.md` in this repository, with the owner's words and the recommendation they answered in its answers file.
- **What the skill took:** its scope (a filled request to a released, loaded change), the use of a release's own guide for its commands, the yes before an apply, and the master copy in this repository.
- **What changed since:** the decision covered one project's release. The skill now serves any released ontology, under `docs/decisions/2026-12-14-domain-neutral-ontology-skills.md`, the owner's decision that the ontology skills serve any domain.

## 2. The ontology skill's rules

- **What it is:** `skills/data/ontology/references/` in this repository: `release.md` (classification, deprecation, approval, the verify command, candidates, the gate before a release, the cut, the catalog, the store-load rehearsal and keeping copies in step), `regression.md` (locked questions, queries and the questions an edit affects), `governance.md` (saving the approver's words, the release checklist, review, and customer inputs kept out of the repository), `foundations.md` (the evidence order), `new-module.md` and `external-ontologies.md` (mappings); the `ontology` skill's `SKILL.md` for the Step 9, 10 and 11 gates and its `templates/release-checklist.md`; and `skills/data/ontology-to-lpg/references/multi-store.md` for the stores.
- **What the skill took:** the rules each step names, by file and number. The skill links to them and restates none.
- **How to check for an update:** when a pull request renumbers or moves a rule in one of those files, check each citation in `SKILL.md` against the new text. The files are in this repository, so there is no `upstream/` snapshot.
