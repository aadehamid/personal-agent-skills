---
name: ontology-to-lpg
description: >-
  Gated method for projecting an ontology built on the W3C stack (RDF, RDFS, OWL, SKOS, SHACL) into a Neo4j labelled property graph, loaded with n10s (neosemantics). Another property graph needs its own loader; the design rules still apply. Use when loading an OWL, RDF or SKOS ontology into Neo4j; configuring or debugging n10s (neosemantics); deciding whether a term becomes a node, a relationship or a property; modelling a relationship that carries its own properties (qualified relations or RDF 1.2 reifiers); validating a projection with SHACL in the graph, a round-trip diff or a determinism check; checking that a loaded graph still gives a consumer the approved answers; calculating a derived measure or KPI again from its sources, or finding out whether a stored figure is stale after a correction, a unit change or a new formula; copying the verified graph to Aura, where n10s does not run; or loading the same data into a SPARQL 1.1 triple store.
---

# Ontology to labelled property graph

Project the ontology in **gated** steps. Each step ends on its "Done when" gate; start the next step only when the gate is met. The Turtle release is the master copy: the graph is a projection that can be rebuilt from it at any time.

Scope: from design rules to a verified, repeatable graph. Building the ontology itself (identity, taxonomy, shapes, releases) belongs to the `ontology` skill, whose Step 1 records the projection policy and whose Step 12 hands over to step 2 here (an optional part of stage 6 of the build, taken where its policy 10 calls for a projection, `ontology/references/stages.md`); application Cypher and graph data-modelling advice belong to a graph-database skill.

Target: this skill loads Neo4j with n10s. For another property graph, only these parts apply: steps 1 to 4; `references/design-rules.md` except rule 5 (the SHORTEN rename); `references/inputs.md`; `references/pipeline.md`, rules 1, 2 and 4 to 7 (rule 3 guards the n10s round trip, though the step 3 scripts still apply its refusals); `references/running.md`, rule 2 for ROBOT; of the rules under "Rules that apply at every step", the master-copy rule, the rule-gap rule, and the pin rule for the ROBOT checksum and the manifest; and the `rdf-store` round trips, run with `run_projection.py --only project,jena,databricks` and configured as `references/run-config.md` says for those three steps. Then load the files step 4 checked with that graph's own loader (step 5). In the repository, CI runs the file checks of steps 2 to 4 and `build.py manifest --verify`, and the manifest and `inferred.nt` are committed from the same run. Every other step, rule, script and reference in this skill is for Neo4j, including `references/running.md` rule 3's report, `build.py check-report` and step 7's passing report.

Use Python 3.11 or later for the TOML files. If uv picks an older interpreter,
set `UV_PYTHON` to a compatible version for this session.

## First, find where the projection stands

1. Read the project's projection policy (`references/design-rules.md`, "Where the Rule 4 choice is recorded"), configuration, manifest and last report, if they exist.
2. Read the project's own projection method, if it has one. Its rules win where they conflict with this skill. The scripts here implement version 2.3 only and have no switch for older behaviour (no `--include-indirect` reasoning, an `onto.import` of `merged.ttl`, the `xsd:` prefix rule); a project pinned to an earlier version keeps using its own scripts and reads `references/versions.md` for what changed.
3. Name the current step and its open gate before you do any work.

## The steps

Before you work on a step, read the reference it names. The scripts run with `uv run --no-project --python=">=3.11" --with rdflib python <script>` (add `--with pyshacl` for `validate_data.py`, `--with neo4j` for `load_verify.py`).

1. **Design rules.** Read `references/design-rules.md`. Apply it before the ontology's first release.
   Done when: a recorded place (the projection policy, `references/design-rules.md`, "Where the Rule 4 choice is recorded") holds the Rule 4 option (4a or 4b) and its reason; for the library example, the template configuration's `rule4_reason` is that record. If no module is released yet, stop here: apply the design rules in the ontology build, and return at step 2 after the first release.
2. **Inputs and rule check.** Read `references/inputs.md`; copy `templates/projection-config.json` and copy the Rule 4 option and reason into it.
   Pass many shape files as repeated `--shapes` options built in an array, which bash and zsh both keep apart (zsh does not split a plain variable). Build it from the configuration's pins, so each module contributes the shapes of its pinned release only, then add the whole-graph shape files: `SHAPES=(); while read -r f; do SHAPES+=(--shapes "$f"); done < <(uv run --no-project python -c 'import json,sys; [print(f"{sys.argv[2]}/{m}/{v}/shapes.ttl") for m, v in sorted(json.load(open(sys.argv[1]))["packages"].items())]' projection-config.json releases); SHAPES+=(--shapes <whole-graph shapes.ttl>)`, then pass `"${SHAPES[@]}"`. Build the data list the same way with `{m}.ttl`.
   Done when: `check_projection_rules.py --config <config> --shapes <shapes>... --releases <folder> <data>...` exits 0, so every released module is pinned at its newest version; every namespace the data and shapes use for predicates or classes (your own, as `own_namespaces` lists them, and the standard ones) has exactly one prefix; every qualified-relation class is registered with its ends and their shapes; and every listed rule gap has a fix and still occurs. Under Rule 4b the script stops with exit 2: run the checks in Jena or RDF4J, or stop and ask the owner.
3. **Check.** Read `references/pipeline.md`, rules 1 to 3.
   Done when: `validate_data.py --config <config> --shapes <shapes>... <data>...` exits 0: the data conforms to every shape with SHACL-AF on, and no value is refused.
4. **Reason and serialise.** Read `references/pipeline.md`, rules 4 to 7, and `references/running.md`, rule 2 (the ROBOT checksum); use `build.py merge`, ROBOT, `build.py loadable`, `build.py inferred` and, on the first run, `build.py manifest` without `--verify`.
   Done when: `build.py check-serialised --loadable loadable.nt --inferred inferred.nt` exits 0, so both files are in byte order without duplicates, every line is exactly one N-Triples triple (no blank line, no comment, a final newline), no triple of `loadable.nt` is repeated in `inferred.nt`, and `inferred.nt` holds only IRI-to-IRI `rdf:type` and `rdfs:subClassOf` triples whose object is outside the OWL and RDFS namespaces; `validate_data.py` exits 0 over both files together; `build.py manifest` has recorded the input fingerprint.
5. **Load.** Steps 1 to 4 need no Neo4j. If the target is another property graph, load the files steps 1 to 4 checked with that graph's own loader; the rest of this skill is for Neo4j ("Target" above). For Neo4j, use an empty, dedicated, named Neo4j database with n10s and APOC; read the external verification instructions in `references/running.md` and the checks in `references/pipeline.md`, rules 8 to 14; run `load_verify.py --env <file>` with the validated inputs; and keep the env file outside the repository.
   Done when, for another property graph: its own loader has loaded `loadable.nt` and `inferred.nt`. For Neo4j: the loader reads back `listShapes()` and every compiled row has a passing case or a verified no-op. A row with status `no case` requires a case in `--manual-cases`.
6. **Verify.** Read `references/pipeline.md`, rules 15 to 17. The same run checks the mutant, round-trips the graph and compares the hashes of the sorted and shuffled loads.
   Done when: `load_verify.py` exits 0 and `build.py check-report` passes on its report. Use add-on I if the user requests a second Neo4j copy.
   Before a consumer relies on the graph for an answer, read `references/replay.md` and run `replay.py`: it asks the consumer's questions of the approved release and of the graph, and fails each use whose dates, qualifiers or other required statements were lost.
   Before a consumer relies on a calculated figure, or when its source, unit or formula changes, read `references/measure.md` and run `measure.py`: it calculates the figure again from the source entries and says whether the stored one still holds.
7. **Run it in the repository.** Read `references/running.md`.
   Done when: CI runs the file checks, `build.py manifest --verify` detects changed inputs, and the manifest, `inferred.nt` and passing report are committed from the same run.

For add-ons a consumer asks for (superclass labels, language keys, exact decimals, units, provenance, business keys; module tags, the module graph and the walk across modules in Neo4j and a triple store, add-on F; copying the verified graph to Aura or another Neo4j without n10s; one release record per module in the graph, add-on M; a Cypher 25 `GRAPH TYPE` from the shapes; the shapes' element types as a Data Modeling MCP model for Arrows and Mermaid, add-on L; counts that tie a SPARQL 1.1 triple store to the projection; loading a triple store or a Databricks Delta table with a no-loss round trip is the `rdf-store` skill) and the anti-patterns to review against, by hand or with `model_review.py`, read `references/add-ons.md`. When the same release must live in triple stores and in Neo4j or Aura with proof that nothing was lost (what each store holds, skolemize, load the stores, project, copy, rebuild from a store), read `references/multi-store.md`; its sections "The data flow, box by box" and "The validation path, V1 to V14, and GRAPH TYPE, G1 to G4" explain the two diagrams in `references/diagrams/` and map every check to its rule. When the user asks what to learn first, or for exercises, read `references/learning-path.md`.

Once the steps have passed by hand, run them again, with every store and every check, through `run_projection.py` and a run configuration (`templates/run-config.json`). It runs steps 2 to 6, add-ons F, H, I, J, K and M, the `rdf-store` skill's round trips through Jena and Databricks, and a rebuild from any store's copy, each step skippable. It first asks for a choice: released packages (recommended) or plain RDF files, with no pins and, without shapes, default shapes derived from the data. Read `references/run-config.md` before you write the configuration. A project needs no scripts of its own around this skill's.

## Related Neo4j skills

Neo4j publishes agent skills in `neo4j-contrib/neo4j-skills` (plugin 1.0.1, commit `39247b9`). None of them covers RDF, SHACL or n10s; use them beside this skill:

- `neo4j-ontology-skill`: Neo4j's own Ontology Graph Specification, a different thing from a W3C ontology;
- `neo4j-cypher-skill`, `references/graph-type.md`: the Cypher 25 `GRAPH TYPE` syntax that add-on H emits;
- `neo4j-modeling-skill`: graph data-modelling advice, background for design rules 1 and 2; `model_review.py` checks its anti-patterns, and `references/design-rules.md` says where this skill departs from it;
- `neo4j-cli-tools-skill`: `cypher-shell` and `neo4j-admin`;
- `neo4j-import-skill`: bulk import with `neo4j-admin database import` at the sizes of `references/running.md`, rule 6, and its post-import checks.

## Rules that apply at every step

- **The Turtle release is the master copy;** never edit the graph to fix the ontology.
- **Generate every statement** (configuration, prefixes, multivalued list, in-graph shapes) from the ontology and the configuration: `references/pipeline.md`, rule 8.
- **Silence is not a pass:** a check counts only once it has been seen to fail (`references/pipeline.md`, rules 14 and 15).
- **A rule gap is listed or fixed, never ignored:** `references/inputs.md`, rule 5.
- **Pin and fingerprint everything a result depends on:** `references/running.md`, rules 2 and 3.

## Templates and scripts

Copy from `templates/`: `projection-config.json` (the configuration), `run-config.json` (the run configuration `run_projection.py` reads), `projection-report.json` (the report's shape; it fails `check-report` until filled), and `library-module.ttl` with `library-shapes.ttl` (a small module that passes every check and gives the reasoner one inference to keep). The scripts in `scripts/`:

- `check_projection_rules.py`: the design rules, package pins, refusals and release exceptions;
- `validate_data.py`: pySHACL with every shape, plus the refusals;
- `build.py`: `merge`, `loadable`, `inferred`, `check-serialised`, `cypher --output`, `graph-type --output`, `data-model --output`, `manifest [--verify]` and `check-report`;
- `shell.py`: the one quoting helper every script prints through, so anything printed can be pasted into a shell safely;
- `in_graph_shapes.py`: the import-safe shapes (only what would break n10s left out, each with its reason) and an advisory prediction of what n10s will compile; it gates nothing;
- `load_verify.py`: the load and verification of a dedicated Neo4j database, gated on what `listShapes()` reads back;
- `copy_graph.py`: add-on I, copies the verified graph to another Neo4j and compares graph hashes;
- `replay.py`: asks each use's questions of the approved release and of the graph, fails only the uses that lost what they need, and writes a loss report for a named reviewer (`references/replay.md`; `templates/projection-uses.toml`);
- `measure.py`: calculates a derived measure from the entries known at a cutoff, compares it with approved figures and with the graph, and says whether an earlier calculation is current, superseded or stale (`references/measure.md`; `templates/derived-measure.toml`);
- `release_record.py`: add-on M, writes one `:ModuleRelease` node per module from the release's own files and the report, and proves the graph hash did not move (`records`, `write`, `check`);
- `module_tags.py`: add-on F, tags every node and relationship with its package (`tag`, `check`), builds the module graph (`modules`) and writes its SPARQL CONSTRUCT (`construct`);
- `explore.py`: add-on F, the walk from any node across modules in Neo4j and in a SPARQL store, compared answer for answer (`walk`, `compare`), and the paste-able SPARQL walk (`sparql-walk`); the paste-able forms are in `queries/`;
- `run_projection.py`: one run configuration drives every step, store and check, and the rebuild from a store with its two comparisons (`references/run-config.md`);
- `model_review.py`: reviews a loaded graph against the anti-patterns of Neo4j's `neo4j-modeling-skill` that a projection keeps (`references/add-ons.md`, "Reviewing the loaded graph");
- `triplestore.py`: add-on J, loads the same files into a SPARQL 1.1 store and checks per-graph and per-predicate counts, and with `--projection-report` the three-way counts against the n10s export (the no-loss round trip itself is the `rdf-store` skill);
- `test_projection.py`, `test_engine_gate.py`, `test_modeling.py`, `test_explore.py`, `test_release_record.py`, `test_run_projection.py`, `test_replay.py` and `test_measure.py`: the tests of all of them (the parts that need no database or store), run by the repository's check script, once without the neo4j driver and once with it (`--with neo4j`, the driver the scripts run with; the fakes then read `neo4j.Query` objects) (`uv run --no-project --python=">=3.11" --with rdflib --with pyshacl --with mcp-neo4j-data-modeling==0.8.2 python -m unittest test_projection test_engine_gate test_modeling test_explore test_release_record test_run_projection test_replay test_measure`; the pinned package is what `test_modeling` checks the data-model validator against).

Exit codes: 2 means bad input for every script. `check_projection_rules.py`, `validate_data.py` and `build.py` exit 0 on a pass and 1 with one line per failure. `load_verify.py` prints a quoted JSON summary and every constraint n10s did not compile, then exits 0 and writes the report only when every check passed, and 1 otherwise; `replay.py` exits 1 when a use fails and 3 when a use is only blocked; `measure.py` exits 1 when a figure is not confirmed or an earlier calculation is not current; `build.py check-report` passing means steps 5 and 6 are done.
