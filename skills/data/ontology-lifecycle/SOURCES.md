# Sources

This file lists what the ontology-lifecycle skill draws on. Agents do not read it.

## 1. The owner's decision

- **What it is:** `docs/decisions/2026-12-23-missed-change.md` in this repository, with the approved recommendations in its answers file.
- **What the skill took:** scheduled comparison beside notifications, one case per subject, restrictions approved in advance, a deputy and an escalation contact, and no edit on detection. From `docs/decisions/2026-12-23-case-closure.md` it took what has to be shown before a case closes, and when it opens again. From `docs/decisions/2026-12-23-retirement.md` it took the three stages and what each one needs.

## 2. Code of the neighbouring skills

- **What it is:** `assurance.py`, `reading.py`, `rollout.py` and `impact.py` of `skills/data/ontology-change/scripts/`, `check_packages.py` of `skills/data/ontology/scripts/`, `check_answer.py` of `skills/data/ontology-validation/scripts/`, and `terms.py`, `extract.py` and `trace_claim.py` of `skills/data/ontology-discovery/scripts/`.
- **What the skill took:** `scripts/watch.py` calls them to compare checked code, to read TOML tables, to look at a consumer's store and copies, and to check a terminology report and what may be read. `scripts/retire.py` calls them to read the consumer register and the packages, and to ask the history questions. They hold no copy.
- **What it copies:** `scripts/request.py` from `skills/data/ontology-engineering/scripts/`, byte for byte.
- **How to check for an update:** the tests of this skill run those files as they are in this repository.

## 3. Formal checks

- **What it is:** the four maintenance results (in sync, updated, bug, blocked) in `skills/engineering/way-of-working/references/formal-verification.md`.
- **What the skill took:** the words and their meaning. The code is separate, because it has to run without that skill.
- **Tools:** the tests use `tla2tools.jar` 1.7.4, CrossHair 0.0.118, spaCy 3.8.21 and rdflib, as the other tests here do. A scan needs none of them.
