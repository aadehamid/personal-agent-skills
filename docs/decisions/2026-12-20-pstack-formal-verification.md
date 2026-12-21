# Use pstack formal-verification skills alongside existing stacks

Status: Decided  
Date: 2026-12-20  
Answers: [2026-12-20-pstack-formal-verification-answers.md](2026-12-20-pstack-formal-verification-answers.md)

## Context

On 2026-12-20, `scripts/update-pstack.sh` updated `pstack` (`cursor/plugins`, version `0.15.51`, commit `6e5454d3`) on the operator's workstation, installing three formal-verification workflow skills: `create-formal-verification-skill`, `maintain-formal-verification-skill`, and `statechart`. Repeated review rounds on a consuming repository's delivery contract showed that formal checks drift when they are not tied to exact files, runnable commands, sync commits, and deliberate break tests.

## Decision

> then make sure to use pstack formal verification then. Let us document this as what PPC should also use it where relevant in addition to other tools for formal verification.

> /goal approve go ahead. Also the Pstack formal verificatio should be adopted by all siblings repo in this home repo not only PPC.

## Alternatives considered

- **Replace existing solvers and model checkers with `pstack`.** `pstack` provides agent workflow skills, not replacement solvers; repositories keep their existing stacks (for example Quint/Apalache, `z3-solver`, Hypothesis, CrossHair, and OR-Tools).
- **Make `pstack` mandatory on hosts where it is not installed.** `scripts/update-pstack.sh` is optional, so repositories without `pstack` keep running any committed project-local verify skills, direct checks in `scripts/check.sh`, and heavier pre-push checks documented outside `scripts/check.sh`.

## Evidence

- The owner's verbatim words in the answers file.
- Local `cursor/plugins` checkout updated on 2026-12-20 (`pstack 0.15.51`, commit `6e5454d3`): `pstack/skills/create-formal-verification-skill/SKILL.md`, `pstack/skills/maintain-formal-verification-skill/SKILL.md`, and `pstack/skills/statechart/SKILL.md`.

## Implementation choices

These are the agent's choices, not the owner's words.

- Keep the reusable workflow guidance in `skills/engineering/way-of-working/references/guardrails.md`, with routing pointers in `SKILL.md`, `references/before-push.md`, `README.md`, `references/tools.md`, and `SOURCES.md`.
- Keep the Home Repo catalog rollout policy in `AGENTS.md` (not inside the reusable `way-of-working` skill), stating pending adoption across sibling repositories until each PR lands.
