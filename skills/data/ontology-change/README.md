# ontology-change

An agent skill that takes a filled change request for a released ontology, in any domain, to a new, checked release. It checks the request, classifies the change, traces the modules and competency questions it touches, tests a trial candidate to see which answers and consumers break, shows the plan and waits for a yes, builds the next release from the released one, runs the checks and the competency questions, rehearses the store loads, gets the release approved, cuts it, brings the stores in step, and moves each affected consumer over with a way back.

The skill holds the order and the stops, not the ontology rules. Each ontology rule it applies is in the `ontology` skill's references (`release.md`, `regression.md`, `governance.md`, `foundations.md`, `new-module.md` and `external-ontologies.md`), its Step 9, 10 and 11 gates and its release checklist, and the store reload is in the `ontology-to-lpg` skill's `references/multi-store.md`. The skill links to each one. Its own rules are the order, the stops, the refusal procedure and the handling of secrets and filled requests.

Some releases ship their own guide for changes, with commands that check, propose, apply and load. For such a release the skill uses the guide's commands and forms for the matching steps, and every step, gate and order of the skill still applies. The agent runs no guide command that would skip or reorder one of them.

A new module's first release belongs to the `ontology` skill (`references/new-module.md`). At step 3 this skill hands only the new module there; the rest of the request stays here.

This README is for people. Agents read `SKILL.md`.

## Files

| Path | Who reads it | What it does |
|---|---|---|
| `SKILL.md` | the agent | The steps, the rule for a release with its own guide, the refusal procedure and the rules. |
| `templates/change-request.md` | the requester, the role that gives the go-ahead, and the agent | The change request: what changes and why, the evidence, the requester's role, the terms affected, the go-ahead, and the agent's record of the change, which holds the release approval. |
| `references/impact.md` | the agent | How to assess a change before anyone decides on it, how to read the result, and what to do about a formal check that has gone out of date. |
| `scripts/impact.py` | the agent | Compares the baseline with a trial candidate: the exact packages, every question's answer, every consumer in the register. It writes only a report. |
| `scripts/assurance.py` | the agent | Says which formally checked properties still match the code, and what changed for the others. |
| `references/rollout.md` | the agent | How to move one consumer to the new release and back, what `status` means, and what a switch cannot undo. |
| `scripts/rollout.py` | the agent | Plans the move, loads the approved release beside the old one, switches the store there and back, and says whether the consumer may use what it reads. |
| `scripts/reading.py` | the scripts | Reads and checks the TOML files that `impact.py` and `rollout.py` take. |
| `formal/Rollout.tla`, `formal/Rollout.cfg`, `formal/RolloutRecovery.cfg` | a maintainer | The model of a move that can break off anywhere: what always holds, and under which conditions the old release comes back. |
| `scripts/test_impact.py`, `scripts/test_assurance.py`, `scripts/test_rollout.py` | a maintainer | Their tests. `test_rollout.py` also runs the model. |
| `templates/assessment.toml` | the agent | The exact baseline, candidate, data, class and go-ahead of one request. |
| `templates/register/register.toml`, `templates/register/till.toml` | the project and each consumer's owner | The one register of consumers: who states that it is complete, and one file per consumer. |
| `templates/questions.toml` | the project | The one catalogue of questions, each with its answer contract. |
| `templates/rollout/rollout.toml` | the agent | One consumer's move: both sides, every copy, the answers that change, the roles and the stop conditions. |
| `templates/rollout/approval.toml` | the agent | The approver's words about one exact plan. |
| `templates/rollout/consequences.toml`, `templates/rollout/corrections.toml` | the agent, with the consumer's owner | What was done and cannot be switched back, and the dated evidence behind it. |
| `templates/verified.toml` | the project | The map from each formally checked property to its code, its check and the commit it was confirmed at. |
| `README.md` | you | This page. |
| `SOURCES.md` | you | Where the skill comes from, and when to check it again. |

## Assessing a change

A field that only adds something can still break a consumer. In the example of the templates, a bakery adds an allergen field to its loaves. The package checks pass, and so does a regression that asks whether the question returns rows. The shop's till reads exactly two fields and stops at a third. `impact.py` runs the till's own question on both sides, calls the change breaking and asks for a major version.

The script needs Python 3.11 or later, rdflib and pySHACL, with the `ontology` and `ontology-validation` skills beside this one. `assurance.py` needs git and no packages.

**What it does not do:**

- It knows only the consumers in the register. A role has to state that the list is complete, and the script cannot check that statement or any other person's words.
- It compares answers and shapes, not meanings. It lists each definition that is worded differently; a person reads it and answers the meaning-change test.
- A consumer's assumption counts as tested when its record names a question for it. Whether that question tests it is for the owner to judge.
- A question counts as a test of a term when it fails on the baseline without that term. That shows that the answer depends on the term, not that it covers everything the consumer does with it.
- A question is asked of the graph as it is, without inference, as `ontology-validation` does.
- It assesses one trial candidate. Moving a consumer over is the work of `rollout.py`, below.
- `assurance.py` finds changed, renamed and removed Python functions and new uses of a protected name. For another language it compares whole files. It runs no check, and it sees no use through another name; such a change still makes the property unknown when it is in scope. It leaves out `__pycache__` folders.

## Moving a consumer over

A store can be right while its consumer is wrong. In the example, the store goes from bread 1.0.0 to 2.0.0 and back, and its own check says "current" each time. A tablet at the counter was offline and still shows the other release. `rollout.py status` looks at the store and at every listed copy, compares contents and not version numbers, and tells the till to stop until all of them agree.

Going back does not undo what people did meanwhile. An invoice that was held under a limit that had changed stays held until somebody puts it right. `status` keeps saying "repair open" until that repair is on record, and it shows both answers: what was known on that day, and what is known now.

The script needs rdflib and pyoxigraph, and the `ontology`, `ontology-validation` and `rdf-store` skills beside this one.

**What it does not do:**

- It refreshes no copy. It names who has to.
- It stops no program. The consumer has to ask `status` and do what it says.
- It sees only the copies and consequences that somebody listed, and it cannot check anybody's words.
- It loads triple stores only, through `deliver.py`.

To run the tests, with `TLA2TOOLS` naming `tla2tools.jar` for those that run a real model:

```bash
cd scripts
uv run --no-project --python=">=3.11" --with rdflib --with pyshacl --with pyoxigraph python -m unittest test_impact test_assurance test_rollout
```

## On Windows

On each change, CI runs the tests of these scripts on Windows Server 2025 with Python 3.11, in an account without administrator rights. It also starts the scripts in Windows PowerShell, by the commands that this skill prints. Neither WSL nor Docker is used. Windows 10 and 11 have not been tried.

- Skipped there: a test of a file's execute bit, which Windows does not have. The TLA+ models and the CrossHair conditions are checked on Linux. The rehearsal on two Fuseki datasets has not run there.

## Status

- Assessing a change was added on 2026-12-22 and decided in `docs/decisions/2026-12-22-change-impact.md`. It was tried on the made-up bakery and, for the outdated check, on this repository's own access model. It has not been used on a project's real register yet.
- Moving a consumer over was added on 2026-12-23 and decided in `docs/decisions/2026-12-23-consumer-rollout.md`. It was rehearsed there and back on two Apache Jena Fuseki datasets with made-up data. No real consumer has been moved with it yet.
- Rewritten on 2026-12-14 as a domain-neutral workflow. The earlier version was written for one project's release that ships its own update guide; it named that release's files, form questions and roles. That project keeps its own copy of the earlier version. The rule for a release with its own update guide keeps the earlier version's use of the guide's commands, inside the same steps as any other release.
- The earlier version was rehearsed by fresh agents on scratch copies of that release, through the propose, yes and apply steps. The rewritten skill is not rehearsed yet, on either path.
- Open: rehearse the skill on a release with no update guide and on one with a guide, in a domain unrelated to the `ontology` skill's worked examples, through steps 1 to 9, and with a store for steps 8 and 10.
- The move to any domain is decided: `docs/decisions/2026-12-14-domain-neutral-ontology-skills.md` in this repository. The decision of 2026-11-22 covers the earlier version.
