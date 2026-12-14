# Sources

This file lists what the ontology-change skill draws on. Agents do not read it.

## 1. The owner's decision

- **What it is:** `docs/decisions/2026-11-22-ontology-change-skill.md` in this repository, with the owner's words and the recommendation they answered in its answers file.
- **What the skill took:** its scope (a filled request to a released, loaded change), the rule that it gives no command of its own where a release ships its own guide, the yes before an apply, and the master copy in this repository.
- **What changed since:** the decision covered one project's release. The skill now serves any released ontology, after an audit of the ontology skills against the goal that they build and maintain an ontology in any domain. No decision record holds the owner's words for that move yet (README, "Status").

## 2. The ontology skill's rules

- **What it is:** `skills/data/ontology/references/` in this repository: `release.md` (classification, deprecation, approval, candidates, the cut, the catalog and keeping copies in step), `regression.md` (the question table, locked questions and statuses), `governance.md` (roles, review and privacy), `foundations.md` (the evidence order), `new-module.md` and `shacl.md`; and `skills/data/ontology-to-lpg/references/multi-store.md` for the stores.
- **What the skill took:** the rules each step names, by file and number. The skill links to them and restates none.
- **How to check for an update:** when a pull request renumbers or moves a rule in one of those files, check each citation in `SKILL.md` against the new text. The files are in this repository, so there is no `upstream/` snapshot.
