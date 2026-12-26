# Working in personal-agent-skills

Before writing for a person, load `clear-writing`, including for replies, status
updates and review descriptions. Before changing the repository, load
`way-of-working`. These rules apply to subagents too. The maintained skills are
under `skills/writing/clear-writing/` and `skills/engineering/way-of-working/`.
For agent-facing documents, also use `writing-for-agents` when available.

Start with `README.md` for the layout and skill packaging requirements.
Keep reusable methods independent of a consuming project's decisions and data.
Use `REVIEW_STANDARDS.md` for review and `docs/decisions/README.md` when a change
depends on an owner's decision.

Every change goes through the review and pull-request process in
`way-of-working`. Run `scripts/check.sh` before each push. CI calls the same
script. `scripts/gates.yaml` lists every gate and where the two runs differ. Before installing the tracked pre-push hook, follow the conditions in
`skills/engineering/way-of-working/references/guardrails.md`. When those
conditions permit installation, run `git config core.hooksPath scripts/hooks`.
Git starts `scripts/hooks/pre-push`, which Entire wrote. The gate is
`scripts/hooks/pre-push.pre-entire`. Before changing a file in `scripts/hooks`
or running an `entire` command that sets something up, read "A session recorder
that installs git hooks" in that same reference.

Use `scripts/link-skills.sh --dry-run` to inspect the installation inventory.
Run installation from the maintained checkout after the change lands, so links
do not depend on a temporary worktree. Leave unrelated files and worktrees alone.

## Other Repos

This is the Home Repo: run the agent from here for work that spans repositories.

Two files map the other repos:

- This file (committed) is the catalog of remote repositories and URLs. Each
  entry below names the repo, what it is for, its GitHub remote, branch notes,
  and whether to read that repo's own `AGENTS.md` first.
- `AGENTS.local.md` (gitignored, per-machine) is an optional overlay that maps
  those names to local checkout paths. Keep local filesystem paths in that
  overlay. `.gitignore` lists the file, so a fresh clone does not have it.

`home-repo.code-workspace` opens this checkout plus every catalog repo as
sibling folders (`../<name>`).

### Reach a repo

1. If `AGENTS.local.md` exists next to this file, look up the repo name there.
   In a secondary `git worktree` the overlay is missing, so read it from the
   main checkout. If the overlay maps the name to a path that exists, use that
   checkout.
2. Otherwise clone from the remote URL in the catalog below. On a Cursor Cloud
   agent, clone into `/agent/repos/<name>` and register that folder as a
   workspace folder. On a laptop, clone as a sibling of this checkout
   (`../<name>`) unless the overlay already gave a path.
3. If the name is in neither file, ask the owner for the repo.
4. Use a `git worktree` when several agents work the same repo at once.

Some skills' `SOURCES.md` files link other repos as the source of a rule.
Those links are not this catalog.

### Formal verification across catalog repos

Per [2026-12-20-pstack-formal-verification.md](docs/decisions/2026-12-20-pstack-formal-verification.md),
all writable catalog repositories (excluding read-only
`downstream_oil_and_gas_ontology_release`) adopt `pstack`'s optional
formal-verification skills (`create-formal-verification-skill`,
`maintain-formal-verification-skill`, and `statechart` when TLA+/TLC or Lean 4
is used) alongside their existing verification stacks. See
`skills/engineering/way-of-working/references/guardrails.md` for the reusable
rule. Rollout pull requests across the writable sibling repositories are
pending unless noted in each repository's own docs.

### Overlay format

Map catalog names to local checkout paths only. Remotes stay in this file.

```
- `enterprise-performance-model`: <local checkout path>
```

### Catalog

- `downstream_oil_and_gas_ontology_release`: published release output of
  `enterprise-performance-model` (EPM 1.0, read-only; regenerate from EPM).
  Remote: https://github.com/aadehamid/downstream_oil_and_gas_ontology_release.
  The `ds-business-process/1.0` branch holds the DS business-process release
  (https://github.com/aadehamid/downstream_oil_and_gas_ontology_release/tree/ds-business-process/1.0).
  Reach it with `git fetch origin ds-business-process/1.0` in the same
  checkout.
- `enterprise-performance-model`: Enterprise Performance Model (source of
  truth for the downstream release). Remote:
  https://github.com/aadehamid/enterprise-performance-model. Read its
  `AGENTS.md` first.
- `industrial-context-engineering`: ISA-95 SCADA harmonization to UNS
  (renamed from `scada_harmonization`). Remote:
  https://github.com/aadehamid/industrial-context-engineering. Read its
  `AGENTS.md` first.
- `enterprise-people-graph`: LIONG people graph. Remote:
  https://github.com/aadehamid/enterprise-people-graph. Read its `AGENTS.md`
  first.
- `engineering-drawing-intelligence`: engineering drawing to graph (renamed
  from `Engineering_Drawing_to_Graph`). Remote:
  https://github.com/aadehamid/engineering-drawing-intelligence. Read its
  `AGENTS.md` first.
- `enterprise-context-engineering`: enterprise context engineering. Remote:
  https://github.com/aadehamid/enterprise-context-engineering.
- `pearland-petroleum-corporation`: Pearland Petroleum Corporation downstream
  enterprise simulation. Remote:
  https://github.com/aadehamid/pearland-petroleum-corporation. Read its
  `AGENTS.md` first.
- `tar-twin-frozen-worklist-demo`: TAR twin frozen worklist demo. Remote:
  https://github.com/aadehamid/tar-twin-frozen-worklist-demo. Read its
  `AGENTS.md` first.
- `downstream-backcasting`: operational backcasting for downstream oil and
  gas, from the refinery plan through delivery and financial close. Remote:
  https://github.com/aadehamid/downstream-backcasting. Read its `AGENTS.md`
  first.
- `procure-to-pay-ontology`: procure-to-pay ontology (private). Remote:
  https://github.com/aadehamid/procure-to-pay-ontology.
