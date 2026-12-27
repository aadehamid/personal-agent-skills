# Personal agent skills

My own skills for Claude Code and other agents. Each skill is a folder with a `SKILL.md`, filed under a category.

## Home Repo

This repository is also my Home Repo: the place I start an agent session when a
task spans more than one repo.

`AGENTS.md` holds the shared catalog of those repos: each name, what it is for,
its GitHub remote, branch notes, and whether to read that repo's own
`AGENTS.md` first. Local checkout paths stay in `AGENTS.local.md`, a gitignored
overlay on each machine. An agent looks in that overlay first when the file
exists, including in the main checkout when the session is a secondary git
worktree. If there is no local path, it clones from the remote in `AGENTS.md`.

Start a session here for cross-repo work, or when I want the full shared context
in one place. For work in a single repo, start in that repo as usual. The
skills install globally, so this repo is a map and a shared home, not a daily
requirement.

Open `home-repo.code-workspace` in Cursor to work in this repo and the catalog
siblings in one window. Clone each catalog remote as a sibling of this checkout
(`../<name>`), matching the paths in that file. Keep non-sibling local paths in
`AGENTS.local.md`. Do not commit those paths into the workspace file.

To have new Cloud Agent sessions clone every catalog remote as a workspace
folder, add those remotes on the Cloud environment named
`personal-agent-skills`.

## Skills

| Category | Skill | What it does |
|---|---|---|
| engineering | [way-of-working](skills/engineering/way-of-working/SKILL.md) | Hamid's engineering standard for agent work on any repo: recorded decisions, PRs for every change, checks before every push, shared deterministic tools and guardrails, and a retro loop that improves the standard. |
| engineering | [night-run](skills/engineering/night-run/SKILL.md) | Lets an agent work through a goal while you are away. You approve a written brief before you leave. The agent uses the pull-request loop and reports decisions, results and blocked steps in a morning summary. |
| engineering | [consistency-graph](skills/engineering/consistency-graph/SKILL.md) | Builds a graph from a project's own sources on every run and checks where they disagree, with an impact query for a planned change. Starts each project's tool from a tested template. |
| engineering | [relate-project-memory](skills/engineering/relate-project-memory/SKILL.md) | Gives a repository one Relate memory that every coding agent reads and saves through `scripts/memory.sh`. An installer copies and updates the tested script, Cypher and tests; the skill adapts the rest to the project's rules. |
| engineering | [rex-agent-coordinator](skills/engineering/rex-agent-coordinator/SKILL.md) | Lets one agent coordinate others that work in Rex panes. A helper watches the panes you choose, puts a notice in a private inbox when one is done, blocked or failed, and can wake a Perplexity Computer session. Other agents read the inbox themselves. It never types into a terminal. |
| planning | [project-discovery](skills/planning/project-discovery/SKILL.md) | Turns an idea or existing project into a tailored documentation package, with guided discovery, reference assessment, interactive or batch drafting, approval tracking, and review. |
| writing | [clear-writing](skills/writing/clear-writing/SKILL.md) | Writes and edits plain, clear prose for people. Uses a subset of ASD-STE100, an anti-AI-tell pattern list, a re-pitch mode for messages that did not land, and a calibrate mode that tunes the rules from past sessions. |
| writing | [unslop](skills/writing/unslop/SKILL.md) | Alias: catches calls to unslop (for example from pstack) and routes them to clear-writing. |
| writing | [wait-what](skills/writing/wait-what/SKILL.md) | Type `/wait-what` when Claude's last message did not make sense. Runs clear-writing's re-pitch mode. |
| data | [ontology](skills/data/ontology/SKILL.md) | Builds an ontology for any domain (a business ontology, a taxonomy, a catalogue) from scratch in gated steps (W3C stack), reuses public ontologies by mapping, keeps a reversible history of which records describe one thing, explains what the evidence supports on a date, and hands the result to ontology-to-lpg for a Neo4j projection. |
| data | [ontology-visualization](skills/data/ontology-visualization/SKILL.md) | Builds and maintains readable ontology viewers across domains, with a playbook for source fidelity, layers, connections, usability, updates after each release and presentation-only changes. It also lets a reader find a rule and its exception, compare two revisions and comment on one claim in Plannotator: the comment is tied to exactly what they read, the steward's answer appears on that revision, and an old approval never counts for a new one. For colleagues who were not there, it builds a teaching guide that quotes each decision from its source, says which steps were not done, and tells a model's counterexample in plain words. |
| data | [ontology-to-lpg](skills/data/ontology-to-lpg/SKILL.md) | Projects a W3C ontology into a Neo4j property graph in gated steps: design rules, released inputs with listed gaps, check, reason, load with n10s, and a verify step that proves the graph is a complete, repeatable copy (another property graph needs its own loader; the design rules still apply); a review of the loaded graph against Neo4j's modeling anti-patterns, and the shapes as a Data Modeling MCP model for Arrows and Mermaid. `run_projection.py` runs it all, with the copy to Aura, Jena and Databricks round trips and a rebuild from any store, from one run configuration, for released packages or plain RDF files. A separate run of `replay.py` checks that a consumer's questions get the approved answers from the graph, and fails only the uses that lost a date or qualifier they need. `measure.py` calculates a derived measure again from its source entries and says whether a stored figure is stale. |
| data | [rdf-store](skills/data/rdf-store/SKILL.md) | Loads RDF releases into Jena Fuseki, any SPARQL 1.1 store or a Databricks Delta table, one named graph per file, and proves nothing was lost by a round trip compared with RDF Dataset Canonicalization (RDFC-1.0). It can also deliver a release to one consumer beside the copy in use, and switch only when the data and the answers both pass. |
| data | [ontology-engineering](skills/data/ontology-engineering/SKILL.md) | Coordinates ontology work. It routes a request (new work, a read-only review, a change or an incident) to the one skill that serves it, with only the actions its grants allow: a review never edits, releases or deploys, drafting never grants approval, and a grant from outside the authority roster stops the route. It holds billable work within the cost owner's limits: workers reserve before each call under one lock, so two cannot spend the last of the allowance twice, a call whose cost is unknown is never retried blind, and a deterministic route that meets the bar on held-out tasks is chosen before any model. It lets agents and applications read through one local service that decides every query, conclusion, search, passage and export by caller and purpose, and stops kept answers too once a permission is withdrawn. It also resumes a project on any computer with Linux, macOS or Windows from its portable project record, without the original conversation or a memory store: it hashes every file the record lists again and reports the approved baseline, the next action and whether it is ready, the open decisions and who must answer them, the unresolved approvals, and every recorded check or approval that a changed or missing file has made stale. Evidence, definitions, instances and memory stay in separate roles; memory is a pointer that can never stand as evidence, and a memory summary is checked against the records, which always win. |
| data | [ontology-validation](skills/data/ontology-validation/SKILL.md) | Checks, without editing anything, that an ontology candidate returns the exact answer a question requires: one typed term, or every row of a typed answer set with its units, tolerances, order and named graphs, under an answer contract written beforehand, then a readiness verdict per intended use from those results, held-out cases, exceptions and the owner's authorization. A wrong value with the right row count fails; an unsupported graph scope or inference mode is reported as blocked, never passed; passing checks never authorize a use. Also shows an ontology with labelled made-up records that can be switched off and removed, and says which billed order lines have enough receipt evidence. Runs beside the ontology skill's presence runner. |
| data | [ontology-discovery](skills/data/ontology-discovery/SKILL.md) | Starts ontology work from the sources: records each document or interview with its permission, version and identity, then traces a proposed claim, its exception and any contrary evidence to the exact lines they cite, also in a Word, PowerPoint, email, PDF or transcript file. The review packet keeps the source's own words apart from inference, keeps unreadable material unresolved, rejects a lossy compiled copy and withholds restricted evidence, its title and location included. Optionally finds candidate terms, claims and exceptions with spaCy rules, offline, with offsets in the original file, measures what such an extraction found and missed against a key, lets two open models on the computer point at possible exceptions, and reads a workbook's cells with their types, units and references, protected columns denied. Shows a clause and a cell a person has joined side by side, with every disagreement visible. Lists the conditions, exceptions, amounts and dates that limit a claim, and what a draft of it leaves out. Finds the approved vocabulary terms a document already uses, as candidates. Before a new term is proposed, compares it with existing ones and records an expert's ruling to map, import, reject or call it a gap, or says why the decision is still open. Never approves a claim. |
| data | [ontology-change](skills/data/ontology-change/SKILL.md) | Takes a filled change request for a released ontology, in any domain, to a new, checked, approved and loaded release with the ontology skill's release rules. It first tests a trial candidate to see which answers and consumers would break, with the plan shown and a yes before anything is written, and it moves an affected consumer over with a way back. A release that ships its own update guide is changed with that guide's commands. |
| data | [ontology-lifecycle](skills/data/ontology-lifecycle/SKILL.md) | Watches what a released ontology rests on. It finds a source, checked code, exception, checker or vocabulary that changed although nobody said so, opens one case for it, stops the uses it reaches under rules approved in advance, and names who has to act. It edits no ontology: a false alarm is dismissed with evidence, and a real change goes to ontology-change. The case closes when every consumer was found with the repair and its owner accepted it, and opens again when one is found with the old answer. It also says whether a term or a release may be deprecated, lose support or be retired. |
| research | [knowledge-ingest](skills/research/knowledge-ingest/SKILL.md) | Turns saved sources into a linked knowledge base (Obsidian vault or wiki), one article or a backlog of hundreds, and resumes where the last session stopped. Every claim must trace to a source; a mechanical gate (the `kb` CLI) and an independent review catch what the author misses. |

Maintainers can start a [disposable local Fuseki server](skills/data/rdf-store/docker/README.md) when they need a test endpoint.

Installed from elsewhere, not stored here:

| Skill | Install | What it does |
|---|---|---|
| retro | `npx skills add mattpocock/skills --skill retro -g` | Reviews a session and ranks improvements to the agent environment. |
| writing-for-agents | `npx skills add mattpocock/skills --skill writing-for-agents -g` | Writing documents an agent reads: skills, CLAUDE.md, AGENTS.md. Clear-writing hands those to it. |
| lavish | `npx skills add kunchenguid/lavish-axi --skill lavish -g` | Opens an agent's plan, comparison, diagram or report as a local web page you mark up, and sends your notes back to the agent. Use it for reviews and approvals when the agent runs on your own machine. |

## Layout

```
skills/<category>/<skill-name>/
  SKILL.md        required. The only file agents load by default.
  README.md       required. For people: what each file does, plus a Status section with open items. Agents never read it.
  SOURCES.md      required if the skill draws on outside work: what was taken, versions, how to check for updates.
  upstream/       local-only snapshots of those sources (gitignored), so an update check is a diff.
  references/     docs the skill reads when needed
  scripts/        code the skill runs
  cli/            a command-line tool the skill uses (Python package with pyproject.toml), installed by --tools
  evals/          test prompts, inputs, and grader
config/           global instruction sections and the poteto-mode guide
distribution/     what a release candidate holds: one declaration for each profile, with its pinned packages
workspaces/       eval run outputs (not tracked)
```

Category names are short and lowercase: `writing`, `coding`, `data`, `engineering`, `ops`, `research`. Add a new one when no existing category fits.

## Run the checks

`scripts/check.sh` runs every check of this repository. The pre-push hook and
CI call it. It runs its steps side by side, one per core and at most 8 at a
time. It prints each step's output whole when the step ends, and it ends with
the slowest steps and their seconds.

- `scripts/check.sh --jobs 1`, or `CHECK_JOBS=1`, runs one step at a time in
  the order of the file, with the output as it comes. Use it to follow one
  failing step.
- `scripts/check.sh --shard 2/6` runs the second of six shards. The six
  shards together run every step once. CI gives each shard its own machine.
  `step_seconds` in the script lists the seconds of the slow steps, and the
  script gives each step to the shard that needs the least time with it. A
  step beside a longer one costs a machine no time while a core is free, so
  a very slow step can get a machine to itself. When a step gets slow, add it
  to `step_seconds`. A shard that has no step ends with exit 2,
  because a run that checks nothing must not pass.
- `scripts/check.sh --list` prints the numbered steps and runs nothing.

A step must be able to run beside every other step. It makes its own
temporary folders and writes nothing into the repository.

The three steps that run CrossHair are declared with `step_alone`. CrossHair
gives each condition 10 seconds by the clock, so these steps need a core that
nothing else uses. On a machine with fewer than two cores for each step that
runs at the same time, they run first, one at a time. A CI machine has 4
cores and runs 4 steps at a time, so they run alone there. Declare a new step
that proves things within a time limit the same way.

Two of those steps are the two parts of the reviewed contracts:
`scripts/check_contracts.py --part 1/2` and `--part 2/2`. Part K checks
target K and every second target after it, so that two CI machines share the
work. Each part reads both inventories whole before it checks anything.
Without `--part`, the script checks every target.

`scripts/gates.yaml` lists the gates of this repository: what each one
protects, where it runs, what it stops, and where a local run differs from CI.
When a hook or a workflow changes, `scripts/test_gates.py` fails until you read
its entry again and record the new fingerprint, which the test prints. GitHub
refuses a merge into `main` until the `check` result passes. It does not wait
for the other gates.

## Check on Windows

The data skills and rex-agent-coordinator have to run on Windows. The CI job
`windows` runs `scripts/check_windows.sh` when a change touches one of them. The
script takes their test commands from `scripts/check.sh`, so add a test there
and it runs on Windows too. It takes the test of the git hooks as well. In Git Bash on a Windows computer, run it
from the repository root. It needs uv.

The script runs the commands side by side, one per core, and prints each
command's output when all of them have ended. `CHECK_JOBS=1` runs one at a
time. CI runs it on two machines: `--shard 1/2` on one and `--shard 2/2` on
the other.

## Capture agent sessions with Entire

[Entire](https://github.com/entireio/cli) records an agent's session and links
it to the commit that the session produced. This repository is set up for it.
The owner set the goal and confirmed the design. Both are in
[the record of 25 December 2026](docs/decisions/2026-12-25-entire.md).

| Tracked path | What it is |
|---|---|
| `scripts/hooks/pre-push` | Entire's hook, which Git starts. It calls Entire, where Entire is installed, and then starts the gate. |
| `scripts/hooks/pre-push.pre-entire` | This repository's gate. It runs `scripts/check.sh`. |
| `scripts/hooks/commit-msg`, `post-commit`, `post-rewrite`, `prepare-commit-msg` | Entire's hooks. They link a commit to its session and never stop a commit. |
| `.entire/settings.json` | Entire's settings for this repository. |
| `.claude/settings.json`, `.codex/hooks.json`, `.cursor/hooks.json`, `.agents/hooks.json`, `.pi/extensions/entire/index.ts` | What tells Entire about a session of Claude Code, Codex, Cursor, Antigravity and Pi. |

To use it, [install Entire](https://docs.entire.com) and set the hooks path as
[AGENTS.md](AGENTS.md) says. `entire status` then prints `Enabled`. After a
commit from a session that Entire recorded, `entire checkpoint list` shows the
session, and `entire checkpoint explain <id>` shows its prompt and tool calls.

- **Change the gate only in `pre-push.pre-entire`.** Entire replaces a hook
  that carries its marker, `# Entire CLI hooks`, whole and without a copy.
- **Leave what Entire wrote as it is.** When a new version of Entire changes a
  file, commit the changed file through a pull request. `.claude/settings.json`
  and `.cursor/hooks.json` also hold entries of this repository's own, named
  below. Keep them.
- **Transcripts go to a private repository.** This one is public, so
  `.entire/settings.json` names `aadehamid/entire-transcripts`, and `git push`
  sends them there. Entire tries that before it starts the gate, so a push that
  the gate stops can still have uploaded them. On a clone's first push from a
  terminal, Entire can ask how to upload. With the manual answer, transcripts
  wait for `entire checkpoint push`. If another account owns `origin` or the
  remote you push to, Entire ignores the setting. Then first run
  `entire configure --local --checkpoint-remote github:aadehamid/entire-transcripts`.
  Entire also keeps transcripts in the `.git` folder, so a checkout in a folder
  that syncs, such as Dropbox, syncs them too. A commit that Entire links when it
  is made carries an `Entire-Checkpoint` trailer, which is public and holds an ID.
- **Trust the project in Codex, and approve its hooks once.** Start `codex` in
  the main checkout and approve them with `/hooks`. That also covers its
  worktrees. Entire records no Codex session in a project that Codex does not
  trust. Until the approval, `codex` on a screen stops at "Hooks need review",
  which holds up the review scripts that start it. `codex exec` does not stop,
  but until the approval Entire records it only if the run has
  `--dangerously-bypass-hook-trust`. After the approval it needs no flag.
- **One hook in `.claude/settings.json` is this repository's own.** It
  starts `entire-resume.sh` before each tool. Without it, a commit made after a
  stop hook refused a stop had no ID in the tests, nor here while a goal was
  set. With it, such a commit had its ID, also with a real goal. A commit can
  still miss its ID after a rebase. The "Entire" part of
  [the tools reference](skills/engineering/way-of-working/references/tools.md)
  says how to find and link one.
- **Three entries in `.cursor/hooks.json` are this repository's own.** They start
  `entire-cursor-chat.py` for each prompt and tool call in the Cursor app, and
  after each command.
  Without it, Entire linked some commits of the app to the wrong chat. The script
  writes the prompts and tool calls, without replies, to `~/.cursor/projects/`.
  When the chat commits, it empties what Entire saved. After a commit from
  elsewhere, it waits for the chat's next command. Your next prompt in Cursor
  also empties each record that has not changed for a week, saved or not. If files
  stay uncommitted that long, their later commit does not show the older prompts
  and tool calls.
  Entire can link a commit to another Cursor chat too, if that chat has
  uncommitted files in the same checkout and was active in the last 24 hours. Give
  each chat its own worktree, or commit its files first. A commit by hand can be
  linked to open chats in the same way. It was tested on macOS only.
- **Kimi is not set up.** Entire has no hooks for it.
- **Entire's hook decides whether the gate starts.** It leaves the gate out in
  two cases, and says nothing about the gate in either:
  `ENTIRE_CHAINING_PRE_PUSH` already has a value where the push starts, or
  `pre-push.pre-entire` is missing or not executable. The hook sets that
  variable to 1 before it starts the gate, so a push that the gate itself makes
  is not checked again. When the `entire` command fails, the hook stops the
  push before the gate. CI runs `scripts/check.sh` on every pull request.

`scripts/test_hook_chain.py` holds the pair together. It starts each hook with
a stand-in for `entire` and with none, and it makes real pushes to a repository
of its own, so that Git starts the hook. It is a step of `scripts/check.sh` and
of the Windows check. What Entire's files do on a machine without Entire is in
the way-of-working skill, in the "Entire" part of
[its tools reference](skills/engineering/way-of-working/references/tools.md).

## Check CrossHair coverage

From the repository root, run
`uv run --no-project --python=">=3.11" python scripts/check_contracts.py`.
The hook and CI run it through `scripts/check.sh`. The checks outside
a uv project use Python 3.11 or later for `tomllib`. If you set `UV_PYTHON`,
choose a compatible interpreter.
Each function needs its own reviewed entry in [the inventory](scripts/crosshair.toml).
The [readiness inventory](skills/data/ontology-validation/scripts/readiness-contracts.toml)
travels with the skill. Its paths start in that skill's scripts folder.
The [inventory test](scripts/test_check_contracts.py) checks tracked Python
docstrings against both inventories. Stage new files before running it.
It compares the functions that declare contracts and the lines of their
postconditions. A `pre:` alone can trigger a CrossHair check. The scan
also flags unsupported declarations for review, including `raises:`,
`post[items]:`, class invariants and spaces before a delimiter. A flag
does not mean CrossHair can check that form. Extend the coverage check
under review or use supported syntax without changing the obligation.

Record the signature followed by every `pre:` and `post:` in source order.
Use a module function with typed positional arguments, a return annotation
and a plain triple-quoted docstring. Put one expression on each physical
line. The checker rejects unusual line separators, even in comments.
It compares Python syntax and finds the current lines. You can move the
function or change spacing. Include a deliberate change to a contract
and its inventory in the same review.
Check any change to the meaning of a helper, a type or a constant separately.
Add a failing example and confirm the restored code passes.

The pinned [CrossHair CLI](https://github.com/pschanely/CrossHair/blob/960888f9631ae82be72790e16aad19e7509426af/crosshair/main.py#L606-L644)
reports source locations. Run it fresh on one function at a time in a
trusted, unchanged checkout. A pass requires exit zero, empty stderr and
exactly one complete confirmation per expected location in any order.
A saved line at the same path and position cannot identify which revision
or expression produced it. The check covers the declared properties and
analyzed paths. It cannot establish that the specifications are sufficient.

## Evaluate verification guidance

Use the [reading exercise](scripts/fixtures/way-of-working/README.md) to
compare how agents handle verification decisions. Run it separately from
CI. The regular checks test the links, fixtures and score calculation.

## Check a verification record

[Run the evidence example](scripts/fixtures/way-of-working/evidence/README.md)
to compare a plan with local checks and an independent review. The
[optional format](skills/engineering/way-of-working/references/verification-evidence.md)
can sit alongside a project's existing reports.

## Stage portable ontology skills

Use Python 3.11 or later for the ontology tools. If uv picks an older
interpreter, set `UV_PYTHON` to a compatible version for the session.

Use the reviewed source commit to copy the ontology skills into a release. The default selection is ontology, RDF store, ontology-to-LPG and ontology visualization, with the skills they need: ontology-validation, ontology-engineering and ontology-discovery. Repeat `--skill` to select a different set from the supported skills. Selecting ontology-change also stages ontology, ontology-validation, ontology-to-LPG and RDF store, selecting ontology-lifecycle stages ontology-change and ontology-discovery with all of theirs, and selecting ontology-to-LPG also stages ontology, because their documents link into those skills' references. Ontology visualization runs inside ontology-engineering's reader, which reads passages with ontology-discovery's script. RDF store and ontology-to-LPG also bring ontology-validation, whose answer checker their scripts import.

```sh
python3 scripts/stage_ontology_skills.py --commit "$reviewed_commit" --out "$release/skills"
python3 scripts/stage_ontology_skills.py --commit "$reviewed_commit" --out "$release/skills" --check
```

The copy reads Git objects and preserves the file bytes and executable modes. The portable RDF Store and ontology-to-LPG skills use supplied endpoints. Local Docker provisioning and its tests stay in the maintained checkout. Rehearse the copied skills in the release environment to verify their runtime and documentation dependencies. The file check refuses missing or changed files, links, and extra files or directories. Windows checks the file bytes because its filesystem does not expose the Git executable bit.

The copy never holds `calibration.md`, which is personal.

### Stage a release candidate

`scripts/release_candidate.py` stages a whole profile from [`distribution/`](distribution/) as a folder, a ZIP or both, with
its licences, pinned packages and tools. `core` is the nine ontology skills with clear-writing. `discovery`, `formal` and
`local-nlp` are optional and separate. It downloads and installs nothing.

```sh
python3 scripts/release_candidate.py lock core --commit "$reviewed_commit" \
  --private-terms scripts/neutrality-terms.local.txt --out candidate.json
python3 scripts/release_candidate.py stage --lock candidate.json --reviewed "$digest" \
  --private-terms scripts/neutrality-terms.local.txt --out "$release/core" --zip "$release/core.zip"
```

1. `lock` refuses a file, licence, import, link or private detail that should not be there, and names each. Put it right in
   the skill or, after looking at it, in the declaration.
2. Read `candidate.json`. To see only what is new since the last one, run
   `release_candidate.py compare <old> candidate.json`. Then pass the digest that `lock` printed to `stage`.
3. For an optional profile with upstream skills, clone the upstream repository yourself, and add
   `--upstream <name>=<clone>` and a `--mode`. The refusal names what is missing.

Whoever receives it follows [INSTALL.md](distribution/INSTALL.md), which is also in the core. The script's docstring lists
every check and its limits. A staged candidate is not certified, and without a licence for this repository it is for the
owner's own computers only. When a change makes a skill use a new package, program or path, add it to
`distribution/core.toml` in the same pull request; the repository's tests refuse it otherwise.

### Rehearse the installation

`scripts/rehearse_install.py` installs the candidate of the checked-out commit as a receiver does, from Git and from the
ZIP, and uses it: without the checkout, without a network, after a move, an upgrade, a refused upgrade, a way back and a
removal. The `install` workflow runs it on a new macOS and a new Linux machine when `distribution/` or the staging script
changes. Start the workflow yourself before a release. On your own computer, leave out `--remove-source`:

```sh
python3 -B scripts/rehearse_install.py /tmp/rehearsal --old "$commit_in_use" --quick
```

`$commit_in_use` is the version that people have now; its core skills have to differ from the checked-out ones. `--quick` leaves out most
of the skills' own tests. The result is a table and `result.json`. `NOT_RUN` names what was not tried and why.

## Install on a machine

```bash
git clone https://github.com/aadehamid/personal-agent-skills.git
cd personal-agent-skills
./scripts/link-skills.sh --global --tools
npx skills add mattpocock/skills --skill writing-for-agents --skill retro -g
npx skills add kunchenguid/lavish-axi --skill lavish -g
./scripts/update-pstack.sh   # optional: pstack from cursor/plugins, without its unslop
```

The lavish skill runs `npx -y lavish-axi`, so it needs Node 22 or newer but no
separate npm install. `npx skills add` asks which agents to link; to skip that
question, put `-y` at the end (`... --skill lavish -g -y`).

lavish-axi sends anonymous usage telemetry by default; its README's "Telemetry"
section lists what is sent. To turn it off for zsh shells and the agents started
from them, add this line to `~/.zshenv`:

```bash
export LAVISH_AXI_TELEMETRY=0
```

For Claude Code, also add `"LAVISH_AXI_TELEMETRY": "0"` to the `env` block of
`~/.claude/settings.json`. An agent that starts outside zsh and outside Claude
Code needs the variable set in its own environment.

Checked against lavish-axi 0.1.99, published on npm on 26 November 2026 (UTC):
its `package.json`, its `skills/lavish/SKILL.md`, and the "Quick Start" and
"Telemetry" sections of its README (https://github.com/kunchenguid/lavish-axi).

Configure the pre-push hook following the conditions and command in
[AGENTS.md](AGENTS.md).

Check that `retro/SKILL.md` and `writing-for-agents/SKILL.md` exist in both
`~/.agents/skills` and your agent's skill directory. A Claude plugin cache alone
does not make a skill discoverable in Codex. On this machine, both were installed
from `mattpocock/skills` revision `b0618bc436ad893b3c5e84e55fba86586d34a404`
and linked into Codex's skills directory. New sessions may need to refresh their
skill catalog.

`--tools` installs each skill's command-line tool with `uv tool install --editable` (needs [uv](https://docs.astral.sh/uv/)). Today that is `kb`, the validation CLI for knowledge-ingest. A skill that needs per-project setup says so in the "Set up on a machine" section of its README.

`--global` adds missing sections of `config/global-snippet.md` to existing instruction files. It checks Claude's `~/.claude/CLAUDE.md`, Codex's `~/.codex/AGENTS.md` and the instruction files in detected agent roots (`CLAUDE.md`, `AGENTS.md`, their lowercase variants, `GEMINI.md` or `.goosehints`). It does not create missing instruction files. The snippet tells agents to load clear-writing before writing prose and way-of-working before changing a repository. `--claude-md` remains an alias.

The snippet's third section is for pstack's poteto-mode. It points agents at `~/.agents/poteto-mode-split.md`, which `--global` links to `config/poteto-mode-split.md`. That file sets the workflow from deciding to shipping, sized to the change, and says which work poteto-mode leads and which belongs to clear-writing, way-of-working and night-run. Cursor keeps its global rules in its settings, so the script cannot reach it. Paste the poteto-mode section under Cursor Settings › Rules, or keep it in `~/.cursor/rules/`, where pstack puts its own rules.

To pick up work on another machine, also read the "Status" section in each skill's README. It lists the open items. To check sources for updates, first rebuild the local `upstream/` snapshots as described in that skill's `SOURCES.md`.

The script symlinks each skill into `~/.agents/skills/`, then into the skills folder of every agent on the machine. It finds agent folders by looking for existing links into `~/.agents/skills`, which is how `npx skills add -g` installs skills. `~/.claude/skills` is always included. Re-run it after you add a skill or install a new agent. Use `--dry-run` to see what it would change.

`update-pstack.sh` clones or pulls `cursor/plugins` into `~/Projects/cursor-plugins` and links pstack's skills into `~/.agents/skills`, `~/.claude/skills`, `~/.hermes/skills` (when `~/.hermes` exists), and existing `~/.hermes/profiles/*/skills`, leaving out pstack's unslop (the alias here replaces it). It leaves alone any file, folder or link it did not create. It also links pstack's subagents into `~/.claude/agents` and, when `~/.agents/skills/unslop/SKILL.md` exists, points any cached Cursor pstack plugin's `skills/unslop` (matched by `.cursor-plugin/plugin.json`) at the alias while moving the original folder to `~/.local/share/pstack-unslop-backup`. Re-run it to update pstack. To keep the old `update-pstack` command, run `ln -s "$PWD/scripts/update-pstack.sh" ~/.local/bin/update-pstack`.

## Add a skill

1. Create `skills/<category>/<skill-name>/SKILL.md`.
2. Add a `README.md` next to it with a table of every file: its path, who reads it (agent or you), and what it does. Use [clear-writing's README](skills/writing/clear-writing/README.md) as the model. Do not link to the README from `SKILL.md`, or agents will start to read it.
3. If the skill draws on outside sources, add `SOURCES.md` and local `upstream/` snapshots. Use clear-writing's as the model. Restate outside material in your own words and link to it. Do not commit third-party text unless its license allows it.
4. Run `./scripts/link-skills.sh`.
5. Add a row to the table above.
