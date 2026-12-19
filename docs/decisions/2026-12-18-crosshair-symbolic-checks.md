# Use CrossHair for pure-Python contract checks where applicable

Status: Decided  
Date: 2026-12-18  
Answers: [2026-12-18-crosshair-symbolic-checks-answers.md](2026-12-18-crosshair-symbolic-checks-answers.md)

## Context

Pure-Python validation, parsing, and boundary functions can pass example-based unit tests while failing on `NaN`, `inf`, extreme integers, padded strings, and subtle boundary inequalities. On a consuming repository, a small CrossHair probe run unpinned (`uv run --no-project --with crosshair-tool --with z3-solver`, which resolved `crosshair 0.0.118` and `z3-solver 5.5.0`) found two real release-gate defects in under two seconds with zero added runtime dependencies.

In Turn 2 of that session (`2026-12-19T02:45:26Z`), after the agent asked whether to add an ADR and CrossHair step in the consuming repository, the owner wrote: `"yes please. also do yu think we should add it to the way of working skills so that it si available to all agents"`. The agent recommended adding one short conditional paragraph to `references/guardrails.md` (quoted in full in the answers file). Sixty-three minutes later (`2026-12-19T03:49:03Z`), the owner sent the Turn 3 instruction quoted below.

## Decision

> please always use cross hari where appplicable

## Alternatives considered

- **Make CrossHair a mandatory gate in every repository.** Non-Python repositories, I/O-heavy paths, and external solvers cannot run symbolic Python execution directly, so a universal gate would stall work.
- **Leave CrossHair out of the shared skill.** Agents working in other repositories would miss a fast way to find edge-case counterexamples in pure-Python logic.

## Evidence

- The owner's verbatim words and the full agent recommendations in the answers file.
- CrossHair introduction documentation (`https://crosshair.readthedocs.io/en/latest/introduction.html`), checked 2026-12-18 alongside `crosshair-tool==0.0.118` and `z3-solver==5.5.0.0`.
- Live fixture checks on 2026-12-18 confirming exit codes: contract-free and `assert`-only modules (without `--analysis_kind=asserts`) exit `0` with `WARNING: Targets found, but contain no checkable functions.` on `stderr`; a timed-out condition exits `0` silently by default and prints `info: Not confirmed.` on `stdout` with `--report_all`; `--analysis_kind=asserts` and a broken PEP 316 `post:` contract exit `1` with counterexamples.
- Verified PyPI latest versions on 2026-12-18: `crosshair-tool 0.0.118` and `z3-solver 5.5.0.0`.

## Implementation choices

These are the agent's choices, not the owner's words.

- Put the detailed CrossHair rule in `skills/engineering/way-of-working/references/guardrails.md`, and add short trigger pointers in `SKILL.md`, `references/before-push.md`, and `README.md` so agents working in established Python repositories reach it.
- Pin tested versions (`crosshair-tool==0.0.118`, `z3-solver==5.5.0.0`), invoke `python` (not `python3`) under `uv run --no-project` for Windows portability, document required contract syntax (`pre:`/`post:`/`raises:` or `--analysis_kind=asserts`), require proving a deliberate violation fails first, and record CrossHair in `skills/engineering/way-of-working/SOURCES.md`.
