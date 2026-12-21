# Sources

This file lists what the ontology-validation skill draws on: what the skill took from each, the version or date used, and how to check for a newer one. Agents do not read it. All text in the skill is our own wording.

## 1. The owner's decision

- **What it is:** `docs/decisions/2026-12-20-ontology-validation-skill.md` in this repository, with the owner's words and the recommendations they approved in its answers file.
- **What the skill took:** a separately callable companion that keeps presence checks, adds typed answer comparisons, and holds no release authority.
- **How to check for an update:** read `docs/decisions/README.md` for a later record that changes the skill's scope.

## 2. The ontology skill's presence runner

- **What it is:** `skills/data/ontology/scripts/run_regression.py` and `skills/data/ontology/references/regression.md` in this repository.
- **What the skill took:** `uses_dataset`, imported unchanged, for queries that name a dataset; the question inventory format; and rule 13, which now points here for one exact term or an exact answer set. The runner itself runs unchanged for presence and absence.
- **How to check for an update:** when a pull request changes `run_regression.py`, run `test_check_answer.py` and `test_answer_set.py`, which import the runner and run it on the same candidates. The files are in this repository, so there is no `upstream/` snapshot.

## 3. Standards

| Source | Version | Where used | What was taken |
|---|---|---|---|
| RDF 1.1 N-Triples, https://www.w3.org/TR/n-triples/ | W3C Recommendation, 25 February 2014 | `scripts/check_answer.py`, `N_TRIPLES_TERM` and `show` | The grammar of one term: `IRIREF`, `BLANK_NODE_LABEL`, `STRING_LITERAL_QUOTE` with `ECHAR` and `UCHAR`, `LANGTAG`, and a datatype IRI. The expected term must match it whole; printed terms use its escapes. Restated as a regular expression. |
| RDF 1.1 Concepts and Abstract Syntax, https://www.w3.org/TR/rdf11-concepts/ | W3C Recommendation, 25 February 2014 | `scripts/check_answer.py`, `term_key` | Term equality: a literal is its lexical form with a datatype or a language tag, and a literal with no datatype is an `xsd:string`. |
| SPARQL 1.1 Query Language, https://www.w3.org/TR/sparql11-query/ | W3C Recommendation, 21 March 2013 | `scripts/check_answer.py`, `read_query`, `select_rows` and `evaluate_set` | SELECT solutions and unbound variables (§16.1); solution sequences as multisets with an order only under `ORDER BY` (§15.1), which is why `as-listed` needs one; the dataset, `FROM`, `FROM NAMED` and `GRAPH` (§13): the default graph scope blocks all of them, and the named scope allows `GRAPH` over the candidates' named graphs. |
| RDF 1.1 TriG, https://www.w3.org/TR/trig/ | W3C Recommendation, 25 February 2014 | `scripts/check_answer.py`, `load` and `named_graphs` | A dataset of a default graph and named graphs, which the named scope reads. |
| SPARQL 1.1 Federated Query, https://www.w3.org/TR/sparql11-federated-query/ | W3C Recommendation, 21 March 2013 | `scripts/check_answer.py`, `uses_service` | `SERVICE` and `SERVICE SILENT` call a remote endpoint, so a query that uses them is blocked. |

How to check for updates: open each URL and compare its date with the one above. The exact tolerance comparison uses Python's own `decimal` and `fractions` modules, with no outside source. RDF 1.2 and SPARQL 1.2 are in progress at the W3C; when they become Recommendations, check the term grammar and the `GRAPH` and `SERVICE` forms against them.

## 4. Tools

- **rdflib 7.6.0** (https://github.com/RDFLib/rdflib), on Python 3.12.13, checked on 2026-12-20. rdflib brings in pyparsing unpinned, so the version depends on the resolver: uv 0.12.3 on the author's machine installed pyparsing 3.3.3, and a fresh resolve elsewhere installs 3.3.4 (released 2026-12-16). The tests passed with both on 2026-12-20. The skill reads candidates, parses the expected term and runs queries with it. Behaviour the tests pin, so a change shows: a valid integer literal is rewritten as rdflib reads it (`"010"` reads as `"10"`) while a decimal keeps its trailing zeros (a double, `"1.0E1"` reading as `"10.0"`, was checked by hand and is not pinned). Behaviour the check works around, checked by hand: iterating a result skips a solution with no projected variable bound, so the check reads `Result.bindings`; an invalid value such as `"yes"^^xsd:boolean` is read as another value and marked ill-typed, which the check fails as `invalid-value` (pinned by a test); and the JSON-LD parser fetches a remote `@context` (checked with the network refused), which is why the check refuses JSON-LD candidates. The test pins the refusal, not the fetching. Behaviour the answer-set check relies on, pinned by tests: a `Dataset` puts Turtle triples and TriG triples outside any graph block in its default graph, and `GRAPH ?g` reaches only the named graphs; `CompValue.get` returns the key's own name for a missing key, so the check tests for `ORDER BY` by membership; and a `Dataset` merges a graph named `urn:x-rdflib:default`, however it is spelled, into its default graph, so the check parses each candidate a second time into a graph whose default context is a blank node and refuses one that names that graph (the test parses the plain name, a prefixed name and escaped forms in TriG and N-Quads; a `@base` spelling makes rdflib's own parser fail). Checked by hand, with only the refusal pinned: a relative graph name resolves against the file's own address, so `graphs` must be absolute IRIs. Checked by hand: a double read from a file is rewritten (`"NaN"` reads as `"nan"`) while the same literal in a query's `VALUES` is not, which is why a tolerance compares values that are not finite by value; the tests pin that comparison. How to check for an update: `uv run --no-project --with rdflib python -c "import rdflib; print(rdflib.__version__)"`, then run `test_check_answer.py` and `test_answer_set.py`.
- **CrossHair 0.0.118 with z3-solver 5.5.0.0** (https://crosshair.readthedocs.io/). It checks the verdict logic's contract, `judge_up_to_three`, and the answer-set pairing's contract, `match_up_to_three`, in `scripts/check.sh`, as `docs/decisions/2026-12-18-crosshair-symbolic-checks.md` asks. How to check for an update: the versions pinned in `scripts/check.sh`.
