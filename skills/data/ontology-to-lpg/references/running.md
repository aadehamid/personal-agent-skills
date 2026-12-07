# Running the projection: where each step runs, pins, reports and scale

Serves the load step (rule 5, the named Neo4j endpoint) and the running step. Read it before the first load, when setting up the projection in a repository or its CI, and before each rerun. The scripts named here are in this skill's `scripts/`.

## Rules

1. **Split the steps by what they need.** The file-only CI jobs run these checks (each line is `uv run --no-project --with rdflib python3 <script> ...`, with `--with pyshacl` for `validate_data.py`):

   ```bash
   check_projection_rules.py --config <config> --shapes <shapes>... --releases <folder> <data>...
   validate_data.py --config <config> --shapes <shapes>... <data>...
   build.py loadable --output <temporary>/loadable.nt <data>...
   build.py check-serialised --loadable <temporary>/loadable.nt --inferred inferred.nt
   validate_data.py --config <config> --shapes <shapes>... <temporary>/loadable.nt inferred.nt
   build.py manifest --config <config> --shapes <shapes>... --loadable <temporary>/loadable.nt \
     --inferred inferred.nt --output projection-manifest.json --verify <data>...
   build.py check-report --manifest projection-manifest.json --report projection-report.json
   ```

   Run ROBOT with Java 11 or later, then use `load_verify.py` with a provisioned Neo4j database. The report carries the result into the file-only CI check.

   When running `run_projection.py` offline, prepare uv's cache with the Python environment used by each selected step. The runner starts separate uv processes. Its file-only projection step uses RDFLib, PySHACL and the Neo4j Python driver. This step reads files and opens no database connection. Run the documented command in a fresh environment with the prepared cache and network disabled to verify the offline prerequisites.

2. **Pin every tool by version, and every downloaded jar by its SHA-256, and check the checksums before each run.** Record the versions in the configuration's `versions`, which the manifest copies. For the tested versions:

   | Jar | Download URL | SHA-256 |
   |---|---|---|
   | n10s 2025.06.1 | https://github.com/neo4j-labs/neosemantics/releases/download/2025.06.1/neosemantics-2025.06.1.jar | `4c461087e08405c7cb472ecfefc043e9e8ed93628ed74988e4fda1f1bac54b3e` |
   | ROBOT 1.9.10 | https://github.com/ontodev/robot/releases/download/v1.9.10/robot.jar | `16a73c074f3df359a7338a84b4e0788785fe06117f931bb9796e9619ea776105` |

   Check with `shasum -a 256 <jar>`. If a checksum differs, stop: the file is not the one these rules were tested with. Take the n10s jar that matches the Neo4j version (n10s 2025.06.1 is built for Neo4j 2025.06). Record the Neo4j version and the exact n10s and APOC artifacts installed on the target. Use `--plugins-dir` with a local copy of those installed JARs to record their SHA-256 values in the report.

3. **Commit a manifest and a report that go stale on their own.** `build.py manifest` writes the manifest: the SHA-256 of each data and shape file, the triple counts, the input fingerprint (`pipeline.md`, rule 5), the shapes fingerprint (the SHA-256 of every shape file's bytes, concatenated in the order given), the Rule 4 option and its reason, the release exceptions and the versions; with `--verify` it fails when the committed manifest differs. `load_verify.py` writes the report, in the shape of `templates/projection-report.json`. Its fields:

   | Field | Meaning |
   |---|---|
   | `input_fingerprint`, `shapes_fingerprint` | As in the manifest. |
   | `import_requests` | Inline mode only. The number of requests for each input on the first load. The keys are `ontology`, `shapes`, `loadable` and `inferred`. |
   | `left_out_before_import` | One object per term the import-safe shapes leave out: `{"shape": <IRI or blank-node id>, "constraint": <predicate IRI>, "reason": <text>}` (`pipeline.md`, rule 13). |
   | `compiled`, `not_compiled`, `prediction_differences` | The `listShapes()` rows as read from the engine; each constraint of the shapes file with no matching row (target, path, param and value); and where the `in_graph_shapes.py` prediction and the engine differ, for information (`pipeline.md`, rule 13). |
   | `shapes_import_rows`, `in_graph_shape_constraints` | The rows the shapes import returned, and the `listShapes()` count (`pipeline.md`, rule 11). |
   | `shacl_violations_in_graph` | Violations after the load; must be 0. |
   | `fail_cases` | One object per compiled row: its target, path, param and value, the Cypher (generated, or from `--manual-cases`), the focus, the expected path and components, the components reported on that path, and a status: `passed`, `no-op`, `failed` or `no case` (`pipeline.md`, rule 14). |
   | `mutant`, `in_graph_mutant_violations` | The mutant's focus and property, its violations (must be above 0) and the violations after the restore (must be 0). |
   | `export_rows`, `schema_rows_skipped`, `roundtrip_lost`, `roundtrip_added` | The raw export rows, the schema rows left out, and the triples lost and added; the last two must be 0. |
   | `determinism_hash_sorted`, `determinism_hash_shuffled` | Must be equal (`pipeline.md`, rule 17). |
   | `separator`, `renamed`, `rename_lossless` | What the kept graph puts between a prefix and a local name: `"__"` (n10s's own) unless the run gave `--separator`. With another value, `renamed` counts the labels, relationship types, node property keys and relationship property keys the run renamed, and `keys`, the distinct property keys over both kinds, the count the first reports gave (`{"labels", "rels", "node_keys", "rel_keys", "keys"}`; `{}` under n10s's names) and `rename_lossless` must be `true`: the dump of every node and relationship before the rename, with those renames applied, equalled the dump after, on both loads (`pipeline.md`, rule 11). A run whose rename is not proven writes no report, so a report with `rename_lossless` anything but `true`, or a separator other than `"__"` or a non-zero count in `renamed` without it, fails `check-report`, `copy_graph.py` and `triplestore.py`, under the one rule `load_verify.py` itself applies. |
   | `nodes`, `relationships`, `schema_relationships` | Counts after the sorted load: every `:Resource` node (schema nodes included), every relationship between two `:Resource` nodes, and how many of those are schema relationships from `onto.import` (their type starts with `n4sch` and the separator: `n4sch__` under n10s's names). To compare data between runs, use `nodes` and `relationships` minus `schema_relationships` (the data relationships); the schema part changes whenever a class or property is added. |
   | `versions`, `plugin_jars_sha256` | The configuration's versions, and each jar's SHA-256 in the plugins folder. |
   | `export_predicate_counts` | Triples per predicate in the export, schema rows left out; the triple-store add-on compares a store with it (`add-ons.md`). |
   | `passed` | `true`: `load_verify.py` writes the report only when every check passed. |
   | `samples` | Up to ten lost or added triples, five violations and five failed cases. |

   `build.py check-report` fails when the report's fingerprints differ from the manifest's, or when any check in it did not pass: it needs `passed: true`, at least one fail case, a non-empty `compiled` list (a missing or empty one fails), a fail case for every row in it and every case `passed` or `no-op`, a mutant that caught a violation and was restored, equal hashes, zero round-trip differences, and `rename_lossless: true` whenever the report names a separator other than n10s's or states the field at all. The template, with its empty values, fails on purpose. A report is written only at the end of a run that passed: `load_verify.py` deletes the report and `<report>.failed` when it starts, before it reads any flag, writes a temporary file beside the report and renames it into place only after every check passed. A run that stops leaves no report: a failed check writes its details to `<report>.failed` (exit 1), a driver, network or file error writes nothing (exit 1), and bad input writes nothing (exit 2). *Why:* a projection result that outlives its inputs, or a run that did not finish, is a false pass, and a shape can change while the loaded triples do not.

4. **Commit `inferred.nt`, the manifest and the report together, after one full workstation run.** Keep `loadable.nt`, `merged.ttl` and the downloads out of the repository; they are rebuilt from the Turtle files. *Why:* the three describe one run, and CI compares them with each other.

5. **Load into a fresh, dedicated Neo4j database.** Verify the provisioned server has the pinned n10s and APOC procedures. Keep the connection file outside the repository and set `NEO4J_URI`, `NEO4J_USERNAME`, `NEO4J_PASSWORD` and `NEO4J_DATABASE`.

   ```bash
   uv run --no-project --with rdflib --with pyshacl --with neo4j python3 scripts/load_verify.py \
     --env <connection.env> --config <config> --shapes <shapes> --merged merged.ttl \
     --loadable loadable.nt --inferred inferred.nt --report projection-report.json <data>...
   ```

   Repeat `--shapes` for each shape file. The loader sends the inputs as request parameters and checks for existing nodes and constraints before the first write. It replaces its first load with the shuffled input for the determinism check. On exit 1 or 2, inspect the reported cause and use a fresh dedicated database for the next verification. On exit 0, run `build.py check-report` with the manifest and report from this run. [Neo4j database selection](https://neo4j.com/docs/python-manual/current/transactions/#_database_selection) · [n10s data import](https://neo4j.com/labs/neosemantics/4.3/import/) · [n10s SHACL import](https://neo4j.com/labs/neosemantics/4.3/validation/)

6. **Change only the loader as the graph grows:**

   | Size | Loader | What changes |
   |---|---|---|
   | Inputs within the request limits | n10s `rdf.import.inline` | Each ontology or shape document sent in one request must fit in 32 MiB of UTF-8. The same limit applies to an N-Triples document with blank nodes. The loader batches other N-Triples by complete lines. |
   | Bulk loads outside the inline limits | Generate node and relationship CSVs from `loadable.nt` and `inferred.nt` with the same mapping, then `neo4j-admin database import` | Only the load step |
   | Incremental updates | Load each delta with n10s (MERGE by `uri`); delete with `n10s.rdf.delete` | Add a periodic full rebuild and compare hashes |

   Measure the byte sizes and check server limits before selecting the loader. The mapping rules apply to each load method. Run the same content and shape checks after loading.

7. **Explore a graph read-only through the official Neo4j MCP server.** Neo4j's MCP server (https://github.com/neo4j/mcp, README at commit `1210b0e8f0`, read 2026-10-24) gives an agent `get-schema`, `read-cypher`, `write-cypher` and `list-gds-procedures` on a running Neo4j. Point it at the verified local graph or its Aura copy with `NEO4J_MCP_READ_ONLY=true`, which disables `write-cypher`. That is a guard, not a boundary: the README warns that `read-cypher` relies on Neo4j classifying each query as read-only, and "custom procedures or functions incorrectly classified as read-only by Neo4j may bypass this check". For a hard boundary, give the server a database user with read-only privileges (on Aura, a read-only role), and do not install custom procedures you have not reviewed. *Why:* the graph is a projection of the Turtle release; a fix made through the server would be lost at the next rebuild and would break the hash that proves the copy (`add-ons.md`, add-on I).
