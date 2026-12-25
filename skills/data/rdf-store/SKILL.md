---
name: rdf-store
description: >-
  Gated method for loading RDF releases (Turtle, N-Triples, N-Quads) into a triple store and proving by a round trip that nothing was lost. Use when loading an ontology or any RDF dataset into Apache Jena Fuseki or another SPARQL 1.1 store; storing RDF in Databricks as a Delta table and reading it back; exporting a store's copy to N-Quads or Turtle; skolemizing blank nodes before a load; comparing two RDF datasets for loss with RDF Dataset Canonicalization (RDFC-1.0); checking that a store, an export or a migration kept every triple, literal, datatype, language tag and named graph; or delivering a release to a consumer who relies on its answers, its version and its freshness.
---

# RDF store

Load releases into a store in **gated** steps; each step ends on its "Done when" gate. The release files are the master copy: a store holds a copy that must come back **isomorphic**, and the round trip is the proof.

Scope: RDF files into a store and back out. Building the ontology belongs to the `ontology` skill; projecting it into a labelled property graph (Neo4j, Aura) belongs to `ontology-to-lpg`, whose multi-store plan uses this skill for its triple-store hops. Loading a release is an optional part of stage 6 of the `ontology` skill's build (`ontology/references/stages.md`).

The script is `scripts/rdfstore.py`; run it with `uv run --no-project --with pyoxigraph python scripts/rdfstore.py <command>` (add `--with databricks-sql-connector` for Databricks). Its docstring lists every command and option; it refuses an option a command does not take, before touching any file or store.

Use Python 3.11 or later for the TOML files. If uv picks an older interpreter,
set `UV_PYTHON` to a compatible version for this session.

## The steps

1. **Name the graphs.** Read `references/no-loss.md`, "Graphs".
   Done when: `rdfstore.py pack --out <dataset.nq> [--graph FILE=IRI]... <file>...` exits 0, so every file has one graph name, no two files share one, and no quad sits in the default graph.
2. **Skolemize, when a consumer needs stable IRIs for blank nodes** (a property graph, an index, a link from elsewhere). Read `references/no-loss.md`, "Skolemization". The hash proof works with blank nodes, so a store-only round trip may skip this step.
   Done when: `rdfstore.py skolemize --authority <https://your-host> --out <dir> <file>...` wrote every file, the output holds no `_:` label, and a second run writes byte-identical files.
3. **Connect to the store.** Read `references/stores.md` for the supplied endpoint configuration. For a new round trip, use a dedicated Graph Store Protocol dataset or a dedicated Databricks Delta target. For a separate export, use the readable dataset or table that holds the existing copy.
   Done when: for a round trip, you have confirmed the exact target is dedicated to this load and the run has exclusive write access. For Fuseki, verify that the data, query and supplied update URLs address that same dataset and that the stored default graph and every named graph contain zero triples. For Databricks, verify that the warehouse answers `SELECT 1` and the target table is new or approved for replacement. A connectivity check alone cannot establish either condition.
4. **Round trip.** `rdfstore.py roundtrip --store fuseki|databricks <store options> --report <report.json> <file>...` publishes the dataset, exports everything the store holds, and compares. With Fuseki, pass `--update` so the whole dataset goes in one request. Existing triples cause exit 1 before any write and produce no report. With Databricks, the staging table replaces the live one only when its copy matches.
   Done when: it exits 0 and prints `PASS the store's copy has the same RDFC-1.0 hash`; the report's `hashes_equal` is true. Equal counts without equal hashes are a fail: counts miss a changed value.
5. **Read a failure.** On exit 1 with a report, read its `diff` (quads missing from and extra in the store's copy, with their numbers in `missing` and `extra`) and `graph_counts`; read `references/no-loss.md`, "Reading a diff", before you change anything. Exit 1 with `FAIL a store request or write failed` writes no report. Read the message. For every Fuseki retry, follow the target checks in step 3 with a fresh, empty dataset.
   Done when: you can name the cause of every missing and extra quad, fixed it in the load or the store, and step 4 passes.
6. **Export a copy, when a consumer needs one** (a rebuild of another store, a Turtle file per graph). `rdfstore.py export --store ... --out <dataset.nq> [--ttl-dir <dir>]`. For Fuseki export, pass `--gsp` and `--query`. `--out` must be a new file and `--ttl-dir` an empty or new folder; the outputs are written all together or not at all.
   Done when: `rdfstore.py compare <packed release.nq> <dataset.nq>` exits 0.
7. **Deliver to a consumer, when somebody relies on the copy.** Read `references/delivery.md`. Fill `templates/delivery.toml` with the consumer, the release files and the questions it relies on. `deliver.py ask <delivery.toml>` answers the questions from the files alone. For a store, `deliver.py load <delivery.toml> --slot <name>` loads the release beside the copy in use and switches only when the graphs, the datatypes, the triples and the answers all pass.
   Done when: a consumer of files has `ask` exit 0; a consumer of a store has `load` exit 0 and `deliver.py status <record.json> --contract <delivery.toml>` print `current`.

## Rules that apply at every step

- **The hash is the proof; counts are a quick look.** `references/no-loss.md`, "The proof".
- **Export everything the store holds,** never only what you loaded, so a leftover graph shows as extra.
- **Keep credentials out of arguments and logs.** Put the Databricks token in its env file outside the repository. The script redacts that token from messages and reports. Use credential-free URLs for the Fuseki requests.
- **A right answer does not excuse lost data, and complete data does not excuse a wrong answer.** Check both, each by itself.
- **A store's copy is disposable.** Rebuild it from the release files; never fix a release by editing its copy in a store.

## Files

- `scripts/rdfstore.py`: `skolemize`, `pack`, `roundtrip`, `export` and `compare`; exit 0 on a pass, 1 on a failed check or request, 2 on bad input (found before any store is touched).
- `scripts/deliver.py`: `ask`, `load` and `status` for one consumer's delivery; exit 0 when it is delivered or current, 1 when not, 2 on bad input. It needs `--with pyoxigraph --with rdflib` and the `ontology-validation` skill beside this one.
- `templates/delivery.toml`: one consumer's delivery file.
- `scripts/test_deliver.py`: its tests; `RDF_STORE_LIVE_SLOTS` runs them on two Fuseki datasets, which the run empties.
- `scripts/test_rdf_store.py`: the offline tests and opt-in live checks, run by the repository's check script; live tests run when `RDF_STORE_LIVE_FUSEKI` or `RDF_STORE_LIVE_DATABRICKS` is set. `scripts/testdata/` holds W3C RDFC-1.0 test cases.
- `references/no-loss.md`: graphs, skolemization, the proof and reading a diff.
- `references/delivery.md`: slots, the four checks, the record, and what to do with each state.
- `references/stores.md`: Fuseki and other Graph Store Protocol stores, and the Databricks Delta table.
