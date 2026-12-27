---
name: ontology-validation
description: >-
  Read-only check that an RDF ontology candidate returns the exact answer a question requires, not just a row: one
  typed term, or every row of a typed answer set with its units, tolerances, order and named graphs, under an
  answer contract frozen before the run; then a readiness verdict per intended use from those results, held-out
  cases, exceptions and the owner's authorization. Also shows an ontology with labelled made-up records that can
  be removed again, and says which billed order lines have enough receipt evidence. Use when someone asks whether a
  query returns exactly an expected value or set of rows; whether a candidate is ready for a use; when a reviewer
  must validate a third-party package without editing it; when writing an answer contract or readiness profile;
  for a demo of an ontology; or to check invoices against receipts. Not for building or releasing an
  ontology (the ontology skill), loading stores (rdf-store), or presence and absence regression alone (the
  ontology skill's run_regression.py).
---

# Ontology validation

You check a candidate. You never edit it and never approve a release: a pass is evidence for the people who
decide, not a decision. `scripts/check_answer.py` checks each contract; `scripts/check_readiness.py` weighs those
results for each intended use; `scripts/demo.py` shows an ontology with made-up records; `scripts/receipts.py`
compares invoices with receipts. Each docstring holds its
file formats, its rules and its exit codes.

Use Python 3.11 or later for the TOML files. If uv picks an older interpreter,
set `UV_PYTHON` to a compatible version for this session.

## The steps

0. **When you start without the coordinator, check the request first.** Run
   `uv run --no-project --python=">=3.11" python scripts/check_request.py request.toml --authority authority.toml --tools tools.toml`
   with the request, authority roster and tools profile from ontology-engineering's templates. It runs the
   coordinator's own checks: a review allows reading and testing, and beyond that only an install, network fetch,
   tracker write, delegation or paid call that the request asks for and someone granted. Any other kind of request goes back to
   ontology-engineering's `route.py`.
   A `NOTE` names a holder whose reach the roster does not state: ask the owner, record the answer there and run again.
   When a request has several targets and a grant names none, a `NOTE` says how to correct it: take the targets from the giver's recorded words,
   or write `targets = 'none'` when they meant work that uses no target, such as opening web pages.
   A `LIMIT` names a target that must stay out of an allowed action: nothing taken from it goes into that action.
   Done when it exits 0 without a `NOTE` and allows read and test, or you have reported each STOP line to the owner and stopped.
1. **Pin the candidate.** List every RDF file the questions run on: the released packages, or the files the
   reviewer was handed. Treat them as read-only.
   Done when you can name every candidate file, and each sits outside the folder you will write the report to.
2. **Freeze each expectation before any run.** For each question that needs an exact answer, copy a template
   beside its query and fill it from the **basis**: the source of the expected answer, written before you look at
   what the candidate returns. Use `templates/answer-contract.toml` when the answer is one term, and
   `templates/answer-set-contract.toml` when it is a set of rows; state there any unit variable, numeric tolerance,
   fixed order or named graph the basis gives. Write every expected term in N-Triples, with its datatype or language.
   Done when every contract names its basis, its expected terms, its graph scope and its inference mode. A question
   with no basis has no contract; tell the person which ones and why.
3. **Run presence and absence as they are.** Questions that only ask whether a row exists, or that none does,
   stay with the ontology skill's runner, unchanged:
   `uv run --no-project --with rdflib python ../ontology/scripts/run_regression.py --expected <expected.csv> --queries <dir> <candidate>...`
   (paths from this skill's folder; `references/regression.md` in the ontology skill gives the inventory format).
   Done when the runner's exit code and its coverage line are recorded.
4. **Run the exact check.**
   `uv run --no-project --python=">=3.11" --with rdflib python scripts/check_answer.py --contract <contract.toml> [--contract ...] --report <report.json> <candidate>...`
   Done when the run ended with exit 0, 1 or 3 and the report file exists. Exit 2 is an input you must fix: read
   its ERROR line, correct the contract, query or path, and run again.
5. **Report each contract's verdict.** Give PASS, FAIL or BLOCKED, the diagnostic, the expected and observed terms
   (for an answer set, the mismatch: its rows, variable and policy), the remedy from the report, and each
   candidate's SHA-256 before and after. Give the person the report path.
   Done when every contract has its verdict and every BLOCKED names what blocked it.
6. **Weigh readiness per use, when asked whether a candidate is ready.** Copy `templates/readiness-profile.toml`
   and list, for each intended use, its critical, held-out and noncritical contracts, as the people accountable
   for that use agree them; freeze it before step 4. Add exceptions or an authorization only from records their
   owners wrote (`templates/readiness-exceptions.toml`, `templates/readiness-authorization.toml`). Then run
   `uv run --no-project --python=">=3.11" --with rdflib python scripts/check_readiness.py --profile <readiness.toml> --evidence <report.json> [--exceptions <file>] [--authorization <file>] --report <readiness-report.json> <candidate>...`
   with the same candidate files as step 4.
   Done when the run ended with exit 0 or 1, and you have given each use its status with the reasons, every check
   that is not a pass, and every exception or authorization the script did not apply, with why.
7. **Show an ontology with made-up records, when asked for a demonstration.** Copy `templates/demo-setup.toml` and
   `templates/demo-pack.toml`; keep the pack in a folder of its own, apart from the ontology. Then use
   `uv run --no-project --python=">=3.11" --with rdflib python scripts/demo.py on|off|status <session.toml>` and
   `... scripts/demo.py ask <session.toml> <question id> [--demo] [--export <new.json>]`.
   Give the mode and the label with every answer you repeat. When the person wants the demonstration gone for good,
   switch it off and ask them to delete the pack's folder.
   Done when the demonstration is off again, the `model_sha256` that `off` prints is the one `on` printed,
   and `... scripts/demo.py scan <pack> --model <file> <path> ...` exits 0 on whatever leaves the project: the
   release, its ZIP and a text export of the project's memory. Name each export with the label to the person.
8. **Check invoice lines against receipts, when asked.** Needs permitted CSV extracts and a policy in text; for now
   only Oracle Fusion Cloud 26D has a layout. Ask whoever made the extracts to confirm the product, the release and
   up to which date the receipts are complete, then copy `templates/receipt-evidence.toml`. To find the policy's
   passages, run ontology-discovery's `terms.py` with the project's approved vocabulary and name its report under
   `[mentions]`; the person accountable for the policy says which passage applies to which order line. Run
   `uv run --no-project --python=">=3.11" python scripts/receipts.py <setup.toml> --report <new.json>`.
   Done when every order line has its answer, every "unknown" its reason and what would settle it, and the named
   reviewer has the report.

## Rules

- **BLOCKED means not evaluated.** An exact-answer contract evaluates one row and one variable on the merged default
  graph. An answer-set contract evaluates a multiset of rows, in any order or as listed, with tolerances and units,
  on the default graph or on the listed named graphs alone. Neither evaluates inference, FROM, FROM NAMED or a SERVICE call to a
  remote endpoint: those are BLOCKED. Report a blocked contract as a missing check, never as a pass.
- **A tolerance or a unit comes from the basis.** Declare a tolerance only when the basis states the precision, and
  a unit variable whenever the answer carries units. The check never converts between units or datatypes.
- **A fixed order needs a total order.** Use `order = 'as-listed'` only when the basis fixes the order, and give the
  query an ORDER BY that puts every row in its own place; the check cannot detect rows that tie.
- **The expectation follows its basis.** When a check fails, the remedy is in the candidate or the query. Change
  an expected term only when its basis changes, and say so with the new basis in the contract.
- **A candidate that changed during the run fails.** The report then shows both hashes. Run again on a copy that
  nothing else writes.
- **Readiness is per use, and a pass is never an authorization.** A use is blocked when it has no held-out case or
  a critical or held-out check did not pass for any reason, a missing or stale report included. It is pilot only
  when a noncritical check did not pass and no valid exception excuses it. With every check passed or excused it is
  ready for authorization; only a recorded authorization naming that use, the baseline digest (the profile with
  every contract and query it lists) and the candidate digests makes it authorized, and none lifts a blocked use. Never write an exception or an authorization
  yourself.
- **Evidence counts only for the exact bytes, read the same way.** A report whose contract or query changed since it
  ran is stale, and one produced from other candidate content, or from the same bytes under another name or in
  another folder (another format or base IRI), does not count. A report that shows `check_answer.py` did not write
  it is refused: a field missing, extra, of the wrong shape or at odds with its contract, results with different
  candidates, or a pass its recorded observations do not give. A report edited so that the fields the check relies
  on agree with each other is not detected, so rely only on evidence you produced in step 4.
  After any change, run step 4 again; never edit a report.
- **"No operational data connected" is the answer.** Say it as it is: neither zero, nor a value from the
  demonstration. When a live source is unavailable, report that and stop; a demonstration needs its own session file.
- **A demonstration shows the scenarios it names.** It is no evidence of how the organization works or that the
  ontology is complete. Keep its records out of the ontology, of project memory and of a release.
- **A difference between invoice and receipts is a finding, not a verdict.** Repeat `receipts.py`'s answer as it
  is. Say that a hold exists only when the report quotes its record, and pass on every hold listed as not placed. "Unknown" never means that goods did not
  arrive. Tolerances and exceptions are quoted; the reviewer applies them.
- **Write only the report.** `demo.py` writes only its switch file and a new export. The answer check refuses a
  report path that is a candidate, a contract or a query, or
  another name for one (a link, or a name that differs only in case). It writes the report before it prints, so a
  report it cannot write prints no verdict and exits 2. `check_readiness.py` refuses the same way for its inputs.
