# ontology-validation

An agent skill that checks, without editing anything, whether an RDF ontology candidate returns the exact answer a question requires. The ontology skill's `run_regression.py` asks whether a query returns a row. This skill asks whether the one row it returns holds exactly the expected term: the right value, datatype and language. A query that returns 11 where the answer is 10 passes a presence check and fails here.

Each question gets an answer contract, a small TOML file written from an independent basis before the check runs. It names the query, the variable, the expected term in N-Triples, and the scope the check may assume: one row, RDF term equality, the default graph, no inference. A contract that asks for anything else is reported as BLOCKED (not evaluated), never as a pass. The script hashes every candidate file before and after the run and fails if one changed.

The skill reuses the ontology skill's presence runner. It runs that runner unchanged for presence and absence questions, and borrows its test for queries that name a dataset. So the ontology skill must sit beside this one, at `../ontology`.

This README is for people. Agents read `SKILL.md`.

## Files

| Path | Who reads it | What it does |
|---|---|---|
| `SKILL.md` | the agent | The steps from pinning a candidate to reporting each verdict, and the rules for BLOCKED results and expectations. |
| `scripts/check_answer.py` | the agent | The exact-answer check. Its docstring gives the command line, the contract fields, the comparison rules and the exit codes. Needs rdflib. |
| `scripts/test_check_answer.py` | the check script | Tests for `check_answer.py`, run beside the ontology skill's presence runner on the same candidates, plus every short list of observations and a bounded CrossHair contract for the verdict logic. |
| `templates/answer-contract.toml` | the agent and the person who supplies the expected answer | The contract to copy for each question, with each field explained. |
| `SOURCES.md` | maintainers | The standards and tools the check relies on, their versions, and how to check for updates. |
| `README.md` | you | This page. |

## Status

- Added on 2026-12-20. Decided in `docs/decisions/2026-12-20-ontology-validation-skill.md`.
- Version 1 of the contract (`exact-answer/1`) checks one row and one variable by RDF term equality, on the merged default graph, without inference. The tests cover a wrong value, a wrong datatype or language, a missing row, a duplicate row, several values, an unbound variable (also when it is the only variable projected), a value invalid for its datatype, each unsupported mode, named-graph input, a query that names a dataset or calls a remote endpoint, a candidate changed during the run or named twice, a report path that names an input by another name (before or during the run) or cannot be written, and a run with the network refused.
- rdflib may rewrite a lexical form as it reads it: `"010"^^xsd:integer` reads as `"10"`, but `"10.00"^^xsd:decimal` keeps its trailing zeros. The comparison uses the forms rdflib reads, so write the expected term in that form.
- JSON-LD candidates are refused: rdflib fetches a remote `@context` while parsing, which would put content outside the pinned files and their hashes into the verdict. Convert them to Turtle or N-Triples first.
- The check reads each candidate once and parses the graph from the bytes it hashed, so the verdict always comes from the content its hash names. It hashes the file again after the queries and fails if the file changed.
- Iterating an rdflib result skips a solution in which no projected variable is bound. The check reads `Result.bindings`, which keeps every solution, so such a row counts as unbound.
- rdflib reads a value invalid for its datatype as something else (`"yes"^^xsd:boolean` reads as false) and marks it ill-typed. The check fails it as `invalid-value`.
- CrossHair confirms the verdict logic over all paths for zero to three rows, with integers standing in for terms. A property test judges every list of up to four observations over four terms. Longer lists are not checked. A symbolic string has unbounded lengths and never confirms, so the reading of terms is covered by the tests through the command line instead.
- Open, each with what it needs:
  - Multi-row answer sets, units, numeric precision, ordering and named-graph scope: new contract fields and their tests.
  - A readiness verdict per intended use, built from several contracts and held-out cases.
  - `scripts/stage_ontology_skills.py` does not stage this skill yet. Add it with the ontology skill as its dependency, and test the staged copy.
  - No fresh agent has rehearsed `SKILL.md` yet.
