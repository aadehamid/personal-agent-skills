---
name: ontology-validation
description: >-
  Read-only check that an RDF ontology candidate returns the exact answer a question requires, not just a row:
  one typed term per question, under an answer contract frozen before the run, with graph scope and inference
  stated. Use when someone asks whether a query returns exactly an expected value; when a reviewer must validate
  a candidate or a third-party package without editing it; or when writing an answer contract for a competency
  question. Not for building or releasing an ontology (the ontology skill), loading stores (rdf-store), or
  presence and absence regression alone (the ontology skill's run_regression.py).
---

# Ontology validation

You check a candidate. You never edit it and never approve a release: a pass is evidence for the people who
decide, not a decision. The script is `scripts/check_answer.py`; its docstring holds the contract fields, the
comparison rules and the exit codes.

## The steps

1. **Pin the candidate.** List every RDF file the questions run on: the released packages, or the files the
   reviewer was handed. Treat them as read-only.
   Done when you can name every candidate file, and each sits outside the folder you will write the report to.
2. **Freeze each expectation before any run.** For each question that needs an exact answer, copy
   `templates/answer-contract.toml` beside its query and fill it from the **basis**: the source of the expected
   answer, written before you look at what the candidate returns. Write the expected term in N-Triples, with its
   datatype or language.
   Done when every contract names its basis, its expected term, its graph scope and its inference mode. A question
   with no basis has no contract; tell the person which ones and why.
3. **Run presence and absence as they are.** Questions that only ask whether a row exists, or that none does,
   stay with the ontology skill's runner, unchanged:
   `uv run --no-project --with rdflib python ../ontology/scripts/run_regression.py --expected <expected.csv> --queries <dir> <candidate>...`
   (paths from this skill's folder; `references/regression.md` in the ontology skill gives the inventory format).
   Done when the runner's exit code and its coverage line are recorded.
4. **Run the exact check.**
   `uv run --no-project --with rdflib python scripts/check_answer.py --contract <contract.toml> [--contract ...] --report <report.json> <candidate>...`
   Done when the run ended with exit 0, 1 or 3 and the report file exists. Exit 2 is an input you must fix: read
   its ERROR line, correct the contract, query or path, and run again.
5. **Report each contract's verdict.** Give PASS, FAIL or BLOCKED, the diagnostic, the expected and observed terms,
   the remedy from the report, and each candidate's SHA-256 before and after. Give the person the report path.
   Done when every contract has its verdict and every BLOCKED names what blocked it.

## Rules

- **BLOCKED means not evaluated.** Version 1 evaluates one row, one variable, RDF term equality, the merged default
  graph and no inference. Anything else (a multi-row answer set, a unit or precision tolerance, named graphs,
  inference, a SERVICE call to a remote endpoint) is BLOCKED. Report it as a missing check, never as a pass.
- **The expectation follows its basis.** When a check fails, the remedy is in the candidate or the query. Change
  an expected term only when its basis changes, and say so with the new basis in the contract.
- **A candidate that changed during the run fails.** The report then shows both hashes. Run again on a copy that
  nothing else writes.
- **Write only the report.** The script refuses a report path that is a candidate, a contract or a query, or
  another name for one (a link, or a name that differs only in case). It writes the report before it prints, so a
  report it cannot write prints no verdict and exits 2.
