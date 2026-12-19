# Use CrossHair for pure-Python contract checks where applicable

Status: Decided  
Date: 2026-12-18  
Answers: [2026-12-18-crosshair-symbolic-checks-answers.md](2026-12-18-crosshair-symbolic-checks-answers.md)

## Context

Pure-Python validation, parsing, and boundary functions can pass example-based unit tests while failing on `NaN`, `inf`, extreme integers, padded strings, and subtle boundary inequalities. On a consuming repository, a small CrossHair probe run unpinned (`uv run --no-project --with crosshair-tool --with z3-solver`, which resolved `crosshair 0.0.118` and `z3-solver 5.5.0`) found two real release-gate defects in under two seconds with zero added runtime dependencies.

## Decision

Turn 2 owner reply (answering the Turn 1 recommendation quoted in full in the answers file, which asked whether to add an ADR and CrossHair step in the consuming repository):

> yes please. also do yu think we should add it to the way of working skills so that it si available to all agents

Turn 2 agent recommendation (inline Markdown formatting stripped; list markers retained):

> Yes, as a short conditional guideline in way-of-working, not as a mandatory gate for every repository.
>
> It fits best as one paragraph in references/guardrails.md (in personal-agent-skills/skills/engineering/way-of-working/) that tells agents:
> - When to use it: On pure, deterministic, type-annotated Python contract functions such as release gates, timestamp parsers, policy predicates, and topology pin checks (uv run --no-project --with crosshair-tool --with z3-solver crosshair check).
> - What it catches: Boundary floats, NaN, inf, and unexpected strings without hand-written edge cases.
> - What it does not do: It does not prove correctness and works poorly with C extensions, I/O, or non-deterministic code, so keep Hypothesis, Z3, dReal4, and Quint where they already apply.
>
> That avoids burdening non-Python or ontology-only repos while making the tool discoverable to every agent. I will queue the PPC CrossHair ADR and scripts/check.sh PR after #128 and #129, and I can open the matching personal-agent-skills PR afterward too if you want.

Turn 3 owner reply (sent 63 minutes later, at `2026-12-19T03:49:03Z`):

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
