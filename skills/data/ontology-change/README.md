# ontology-change

An agent skill that takes a filled change request for a released ontology, in any domain, to a new, checked release. It checks the request, classifies the change, traces the modules and competency questions it touches, shows the plan and waits for a yes, builds the next release from the released one, runs the checks and the competency questions, rehearses the store loads, gets the release approved, cuts it, and brings the stores in step.

The skill holds the order and the stops, not the ontology rules. Each ontology rule it applies is in the `ontology` skill's references (`release.md`, `regression.md`, `governance.md`, `foundations.md`, `new-module.md` and `external-ontologies.md`), its Step 9, 10 and 11 gates and its release checklist, and the store reload is in the `ontology-to-lpg` skill's `references/multi-store.md`. The skill links to each one. Its own rules are the order, the stops, the refusal procedure and the handling of secrets and filled requests.

Some releases ship their own guide for changes, with commands that check, propose, apply and load. For such a release the skill uses the guide's commands and forms for the matching steps, and every step, gate and order of the skill still applies. The agent runs no guide command that would skip or reorder one of them.

A new module's first release belongs to the `ontology` skill (`references/new-module.md`). At step 3 this skill hands only the new module there; the rest of the request stays here.

This README is for people. Agents read `SKILL.md`.

## Files

| Path | Who reads it | What it does |
|---|---|---|
| `SKILL.md` | the agent | The steps, the rule for a release with its own guide, the refusal procedure and the rules. |
| `templates/change-request.md` | the requester, the role that gives the go-ahead, and the agent | The change request: what changes and why, the evidence, the requester's role, the terms affected, the go-ahead, and the agent's record of the change, which holds the release approval. |
| `README.md` | you | This page. |
| `SOURCES.md` | you | Where the skill comes from, and when to check it again. |

## Status

- Rewritten on 2026-12-14 as a domain-neutral workflow. The earlier version was written for one project's release that ships its own update guide; it named that release's files, form questions and roles. That project keeps its own copy of the earlier version. The rule for a release with its own update guide keeps the earlier version's use of the guide's commands, inside the same steps as any other release.
- The earlier version was rehearsed by fresh agents on scratch copies of that release, through the propose, yes and apply steps. The rewritten skill is not rehearsed yet, on either path.
- Open: rehearse the skill on a release with no update guide and on one with a guide, in a domain unrelated to the `ontology` skill's worked examples, through steps 1 to 9, and with a store for steps 8 and 10.
- The move to any domain is decided: `docs/decisions/2026-12-14-domain-neutral-ontology-skills.md` in this repository. The decision of 2026-11-22 covers the earlier version.
