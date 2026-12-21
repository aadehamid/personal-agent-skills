# Sources

This file lists what the ontology-engineering skill draws on: what the skill took from each, the version or date used, and how to check for a newer one. Agents do not read it. All text in the skill is our own wording.

## 1. The owner's decisions

- **What it is:** `docs/decisions/2026-12-21-ontology-project-record.md` and `docs/decisions/2026-12-21-ontology-request-routing.md` in this repository, each with the owner's words and the recommendations they approved in its answers file.
- **What the skill took:** a versioned project record that any agent can resume from without the conversation or a memory store; and routing that sends each kind of request to its own skill, allows only the actions asked for, permitted for the kind and granted by someone the authority roster allows, and stops when no route qualifies.
- **How to check for an update:** read `docs/decisions/README.md` for a later record that changes the skill's scope.

## 2. Interview companions

The skill offers these by name and never runs them. It reads only their names and the versions a host's tools profile lists.

| Source | Version | Where used | What was taken |
|---|---|---|---|
| grill-with-docs, `skills/engineering/grill-with-docs/SKILL.md` in https://github.com/mattpocock/skills | commit `abeeaf9`, installed 2026-11-20 | `scripts/request.py`, `interview` | The name, and its use: one interview that sharpens a plan and records decisions as it goes. Offered when the decisions fit one session. |
| wayfinder, `skills/engineering/wayfinder/SKILL.md` in the same repository | the revision installed 2026-12-19; the install lock records no commit | `scripts/request.py`, `interview` | The name, and its use: a map of decision tickets that spans sessions. Offered when decisions span sessions or depend on each other. |

How to check for updates: compare each skill's `SKILL.md` at the repository's head with the installed copy. A changed name or purpose means `interview` and `templates/tools.toml` need the same change.

## 3. Formal checkers and pstack workflows

The skill routes each property to a checker and offers the pstack workflows that apply. It runs none of them. A missing checker blocks its claim; a missing workflow is still offered, marked not installed.

| Source | Version | Where used | What was taken |
|---|---|---|---|
| CrossHair, https://crosshair.readthedocs.io/ | 0.0.118 with z3-solver 5.5.0.0 | `scripts/request.py`, `VERIFIER`; `scripts/test_route.py` and `scripts/test_resume.py` contracts, run by `scripts/check.sh` | The checker for a pure function and a bounded theorem. The repository's own pin, from `docs/decisions/2026-12-18-crosshair-symbolic-checks.md`. |
| TLC, the TLA+ model checker, https://github.com/tlaplus/tlaplus | not pinned; a route pins the version the tools profile lists | `scripts/request.py`, `VERIFIER` | The checker for a race between agents or processes. |
| Lean 4, https://lean-lang.org/ | not pinned; a route pins the version the tools profile lists | `scripts/request.py`, `VERIFIER` | The checker for a general theorem, used only when the property warrants it. |
| pstack (`cursor/plugins`): create-formal-verification-skill, maintain-formal-verification-skill, statechart | 0.15.51, commit `6e5454d3`, from `docs/decisions/2026-12-20-pstack-formal-verification.md` | `scripts/request.py`, `WORKFLOWS` | The workflow names and which checker each serves. A workflow is offered, and runs only after the caller says yes. |

How to check for updates: read the pstack decision record for a later version, and the CrossHair decision record for a new pin. TLC and Lean are not run by this repository, so nothing here needs their newer versions.
