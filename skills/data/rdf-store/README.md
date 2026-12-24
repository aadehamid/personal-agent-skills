# rdf-store

An agent skill for loading RDF releases into a triple store and proving that nothing was lost. The agent loads each release file as its own named graph, exports everything the store holds, and compares the two sides by their RDF Dataset Canonicalization (RDFC-1.0) hash. Equal hashes mean every triple, literal, datatype, language tag and graph came back, and nothing was added.

It supports two stores: Apache Jena Fuseki (or any store that speaks the SPARQL 1.1 Graph Store Protocol), and a Delta table in Databricks, on Free Edition or Enterprise. The skill was split out of `ontology-to-lpg` on 2026-10-24, so the projection skill keeps Neo4j and Aura and this one keeps the triple stores. Loading a release and proving the round trip is an optional part of stage 6, the knowledge graph, in the `ontology` skill's `references/stages.md`.

This README is for people. Agents read `SKILL.md` and the files it points to.

## How to use it

1. Obtain the data, query and update URLs for the same empty, dedicated Fuseki dataset. Keep exclusive write access for the round trip. Use the example URLs below for a local server listening on port 13031.
2. Round-trip your releases:

   ```sh
   uv run --no-project --with pyoxigraph python scripts/rdfstore.py roundtrip --store fuseki \
     --gsp http://127.0.0.1:13031/ds/data --query http://127.0.0.1:13031/ds/query \
     --update http://127.0.0.1:13031/ds/update --report report.json <release>.ttl ...
   ```

   The command exits 0 when the store's copy has the same hash. A mismatch produces a diff and exit 1. If the target already contains triples, the command exits 1 before any write and produces no report. Follow step 1 with a fresh dataset before any retry.

3. For Databricks, put the workspace address, token, warehouse path, catalog and schema in an env file outside any repository, and run the same command with `--store databricks --env <file>` (and `--with databricks-sql-connector`). The rows go to a staging table first; the live table is replaced only when the staging copy matches.
4. To get a store's copy back as files, run `rdfstore.py export --store ... --out copy.nq --ttl-dir ttl/`. For Fuseki, supply the existing dataset's `--gsp` and `--query` URLs. The export reads the dataset without writing to it.

5. To serve a consumer that relies on certain answers, fill in `templates/delivery.toml` and run `scripts/deliver.py load`. It loads a release beside the copy in use and switches only when the data and the answers both pass. `references/delivery.md` explains it.

## Tested on

On 2026-12-22 `deliver.py` ran against two Fuseki 6.2.0 datasets: a release was delivered, a later one that lost a named graph was rejected although its question was still answered correctly, and the earlier copy stayed in use. The releases were small, made-up ones.


On 2026-10-24 and 25 the 33 graphs of an 11-module enterprise ontology's newest releases (36,575 quads, 1,995 of them with blank nodes) round-tripped with equal hashes through Fuseki 6.2.0, published in one update request, and through a Delta table on a Databricks serverless SQL warehouse, by way of a staging table; the Databricks load took about 70 seconds. The Databricks copy exported back to N-Quads compared equal to the release. The skolemized copy round-tripped through Fuseki too.

## On Windows

On each change, CI runs the tests that need no running store on Windows Server 2025 with Python 3.11, in an account without administrator rights. It also starts the scripts in Windows PowerShell, by the commands that this skill prints. Neither WSL nor Docker is used. Windows 10 and 11 have not been tried.

- Not run there: anything against a real Fuseki or Databricks. The Fuseki image is not built there either. A test only compares its two Dockerfiles.

## Files

- `SKILL.md`: the steps the agent follows.
- `scripts/rdfstore.py` and `scripts/test_rdf_store.py`: the tool and its tests.
- `scripts/testdata/rdfc10-cases.json`: three blank-node cases from the W3C RDFC-1.0 test suite, with their expected output, which the tests compare byte for byte.
- `scripts/deliver.py` and `scripts/test_deliver.py`: delivery to one consumer, and its tests.
- `templates/delivery.toml`: a delivery file to fill in.
- `references/`: the proof, the stores and delivery.
- `docker/`: the disposable local Fuseki for maintainers: `README.md` (how to start and remove it, and how to update its pins), `compose.yaml`, `fuseki/Dockerfile` (Fuseki 6.2.0 with its checksums) and `test_fuseki_image.py`, which checks that this recipe and the copy in `ontology-to-lpg` use the same build steps and pins. It stays in the maintained checkout; a staged copy of the skill leaves it out.
- `SOURCES.md`: every source, with its version and date.
- `README.md`: this file.
