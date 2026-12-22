# Stores

## Jena Fuseki, and any Graph Store Protocol store

Use a running Fuseki server outside the release workspace. For a round trip, use a dedicated, empty dataset with writes enabled. For a local server with a dataset named `/ds`, these are the endpoints:

- Graph Store Protocol: `http://127.0.0.1:<port>/ds/data`
- SPARQL query: `http://127.0.0.1:<port>/ds/query`
- SPARQL update: `http://127.0.0.1:<port>/ds/update`

`roundtrip --store fuseki --gsp <data URL> --query <query URL> --update <update URL>` works with any store that implements the SPARQL 1.1 Graph Store HTTP Protocol (indirect graph identification, `?graph=<IRI>`), the SPARQL 1.1 Protocol and SPARQL 1.1 Update.

- **Publishing.** With `--update`, the whole dataset goes in one request. SPARQL 1.1 Update says a store should apply a request atomically. A store that applies only part of a failed request can leave some graphs loaded. Without `--update`, each HTTP PUT loads one graph. If a PUT fails after earlier requests succeeded, the earlier graphs remain. A failed write exits 1 and produces no report. A hash mismatch exits 1 with a diff after the write. `deliver.py` was tested against live Fuseki datasets that lost a graph or changed a value after the write. A request that is applied only in part was tested with a stand-in server, not with Fuseki.
- **Blank nodes stay in one graph.** Each graph travels as its own document, so a blank node that occurs in two graphs cannot survive the trip; the run refuses such a dataset (exit 2) before any request. Skolemize it, or keep each blank node in one graph.
- **Exporting.** Use `export --store fuseki --gsp <data URL> --query <query URL> --out <new file>` against a readable dataset. Export uses its existing graphs and needs only the data and query endpoints. The script lists the store's named graphs with a SPARQL query, reads each back with HTTP GET as N-Triples, and reads the default graph with `?default`. Each graph is a separate document, so its blank nodes are standardized apart from every other graph's.

Before every load or retry, verify that the data, query and supplied update URLs address the same fresh, empty and dedicated dataset. Keep exclusive write access. Check the stored default graph with `?default` and query the full dataset for any triples in named graphs. Check the endpoint configuration when a proxy or query view can hide stored graphs. The loader checks for named graph triples over SPARQL and reads the stored default graph before writing. If either check finds triples, the loader exits 1 before writing and produces no report. Keep the target exclusive for the duration of the load because the check and write are separate requests.

The Fuseki client sends unauthenticated requests and refuses `--env`. Use a trusted connection and credential-free endpoint URLs.

To keep serving an earlier release while a new one loads, use `deliver.py` with two datasets (`delivery.md`).

## Databricks: a Delta triple table

`roundtrip --store databricks --env <file> [--table <name>]` writes the dataset to a Delta table in Unity Catalog and reads it back, from this machine over the Databricks SQL connector. The env file, outside any repository, holds `DATABRICKS_HOST`, `DATABRICKS_TOKEN`, `DATABRICKS_HTTP_PATH` (the SQL warehouse's), `DATABRICKS_CATALOG` and `DATABRICKS_SCHEMA`. The schema must exist. The run touches two tables: `<table>` (default `rdf_quads`) and a staging table of its own, `<table>__staging_<random>`, so two runs on one table never verify or promote each other's rows.

- **Staging, then one replace.** The rows go into the run's staging table, which the script exports and compares first. Only a staging copy with the same hash replaces `<table>`, in one `CREATE OR REPLACE TABLE <table> AS SELECT * FROM <staging>`, a single Delta transaction; the staging table is dropped whatever happens, and the live table is read back and compared again, since that is what consumers see. When two runs target one table, the last to replace it wins. A failure or a mismatch before the replace leaves the previous `<table>` as it was (the report says `"published": false`).
- **Unsupported terms are refused first.** RDF 1.2 triple terms and literals with a base direction stop the run with exit 2 before any statement runs.
- **The token** is removed from every message the script prints and from the report, including the connector's own errors and any data value that holds it; errors about the env file name the setting, never its value.

The table is N-Quads as columns:

| Column | Holds |
|---|---|
| `subject` | an IRI, or `_:label` for a blank node (an IRI always has a scheme, which cannot start with `_`) |
| `predicate` | an IRI |
| `object` | the IRI, `_:label` for a blank node, or the literal's lexical form |
| `object_kind` | `iri`, `bnode` or `literal`: the same text can be any of the three, so the kind has its own column |
| `datatype` | a literal's datatype IRI; NULL for a language-tagged literal and for an IRI or blank node |
| `lang` | a literal's language tag, else NULL |
| `graph` | the named graph's IRI; NULL for the default graph |

Every value travels base64-encoded inside the INSERT and is decoded in SQL (`decode(unbase64(...), 'UTF-8')`), so no text from the data is ever read as SQL, whatever quotes or backslashes it holds. Rows go in batches of 2,000 per statement.

**Both editions.** Free Edition gives one small serverless SQL warehouse and limits outbound internet to trusted domains, so every transfer runs from this machine; never push from a notebook to an outside service. Enterprise runs the same path; a job in the workspace can do the same work where its network policy allows the destination, and its result counts only when its hash equals this script's.

The table is a store, not a reasoner or a SPARQL endpoint: query it with SQL, or `export` it to N-Quads (and Turtle, one file per graph) to rebuild a triple store or a property graph.
