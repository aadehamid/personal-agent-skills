# Use CrossHair for pure-Python contract checks where applicable

Status: Decided  
Date: 2026-12-18  
Answers: [2026-12-18-crosshair-symbolic-checks-answers.md](2026-12-18-crosshair-symbolic-checks-answers.md)

## Context

Pure Python validation, parsing, and boundary functions often pass example-based unit tests while failing on `NaN`, `inf`, extreme integers, empty or whitespace-padded strings, and subtle boundary inequalities. On a consuming repository, a small CrossHair probe found two real release-gate defects in under two seconds using zero added runtime dependencies (`uv run --no-project --with crosshair-tool --with z3-solver`).

## Decision

The owner wrote:

> yes please. also do yu think we should add it to the way of working skills so that it si available to all agents

> please always use cross hari where appplicable

## Alternatives considered

- **Make CrossHair a mandatory gate in every repository.** Non-Python repositories, I/O-heavy paths, and numerical solvers cannot run symbolic Python execution directly, so a universal gate would stall work.
- **Leave CrossHair out of the shared skill.** Agents working in other repositories would miss a fast way to find edge-case counterexamples in pure-Python logic.

## Evidence

- The owner's verbatim words in the answers file.
- Official CrossHair documentation (`https://crosshair.readthedocs.io/en/latest/introduction.html`).

## Implementation choices

These are the agent's choices, not the owner's words.

- Add one short conditional subsection ("Symbolic checks for pure Python (CrossHair)") to `skills/engineering/way-of-working/references/guardrails.md`, keeping CrossHair out of `SKILL.md` so always-loaded context stays small.
- Keep CrossHair complementary to unit tests, property-based tests, and dedicated SMT or model-checking tools. State when to run it, how to run it without adding runtime dependencies, and when to skip it.
