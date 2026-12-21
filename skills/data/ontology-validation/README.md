# ontology-validation

An agent skill that checks, without editing anything, whether an RDF ontology candidate returns the exact answer a question requires. The ontology skill's `run_regression.py` asks whether a query returns a row. This skill asks whether the rows it returns hold exactly the expected terms: the right values, datatypes, languages and units, each answer as many times as the contract expects it. A query that returns 11 where the answer is 10 passes a presence check and fails here.

Each question gets an answer contract, a small TOML file written from an independent basis before the check runs. An exact-answer contract names the query, one variable and one expected term in N-Triples. An answer-set contract names several variables and every expected row, and may add a numeric tolerance, a unit variable, a fixed order or the named graphs the answer depends on. Both state the scope the check may assume, and neither runs inference. A contract that asks for anything else is reported as BLOCKED (not evaluated), never as a pass. The script hashes every candidate file before and after the run and fails if one changed.

A second script, `check_readiness.py`, turns those results into a readiness verdict for each intended use of the candidate: blocked, pilot only, ready for authorization, or authorized. A profile agreed before the checks run lists each use's critical checks, its held-out cases (expected answers labelled independently and kept out of the build) and its noncritical checks. A result counts only when it came from the exact contract, query and candidate files under assessment. A noncritical check that did not pass can be excused by an exception that names its owner, its expiry and its scope. Passing checks never authorize a use: only the owner's recorded authorization does, for the exact digests it names.

The skill reuses the ontology skill's presence runner. It runs that runner unchanged for presence and absence questions, and borrows its test for queries that name a dataset. So the ontology skill must sit beside this one, at `../ontology`.

This README is for people. Agents read `SKILL.md`.

## Files

| Path | Who reads it | What it does |
|---|---|---|
| `SKILL.md` | the agent | The steps from pinning a candidate to reporting each verdict, and the rules for BLOCKED results and expectations. |
| `scripts/check_answer.py` | the agent | The check, for both kinds of contract. Its docstring gives the command line, the contract fields, the comparison rules and the exit codes. Needs rdflib. |
| `scripts/answer_set.py` | `check_answer.py` | The answer-set logic that reads no RDF: the exact tolerance comparison, the cell diagnostics, the row pairing and the verdict. |
| `scripts/test_check_answer.py` | the check script | Tests for exact-answer contracts, run beside the ontology skill's presence runner on the same candidates, plus every short list of observations and a bounded CrossHair contract for the verdict logic. |
| `scripts/check_readiness.py` | the agent | The readiness verdict per use. Its docstring gives the command line, the profile, exception and authorization formats, the statuses and the exit codes. Reads no candidate RDF, but needs rdflib to read the contracts. |
| `scripts/readiness.py` | `check_readiness.py` | The readiness logic that reads no files: which report results count for a check, whether an exception applies, and each use's status. |
| `scripts/test_readiness.py` | the check script | Tests for the readiness verdict on real reports from `check_answer.py`, every small combination of outcomes, and the four parts of the readiness proof below. |
| `scripts/verify_guards.py` | the check script | Replaces each guard of the readiness proof in a scratch copy, expects a counterexample (a timeout or crash fails), then confirms every part on the code as it is. |
| `scripts/test_answer_set.py` | the check script | Tests for answer-set contracts through the command line, every pairing of up to three by three rows, every small answer set, and a bounded CrossHair contract for the pairing. |
| `templates/answer-contract.toml` | the agent and the person who supplies the expected answer | The exact-answer contract to copy for a question whose answer is one term, with each field explained. |
| `templates/answer-set-contract.toml` | the agent and the person who supplies the expected answer | The answer-set contract to copy for a question whose answer is a set of rows. |
| `templates/readiness-profile.toml` | the agent and the people accountable for each use | The readiness profile to copy: each intended use and its critical, held-out and noncritical contracts. |
| `templates/readiness-exceptions.toml` | the owner of an exception | An exception for one noncritical check that did not pass, with its owner, mitigation, expiry, retest trigger and digests. |
| `templates/readiness-authorization.toml` | the release owner or delegate | An authorization of named uses for exact profile and candidate digests. |
| `SOURCES.md` | maintainers | The standards and tools the check relies on, their versions, and how to check for updates. |
| `README.md` | you | This page. |

## Readiness proof

**Property.** A use reads as ready for authorization only when every critical and held-out check has a pass from the current contract and query, read from exactly the assessed candidate content (any order) that did not change during the run, and its noncritical check passes the same way or is excused by an exception for that use, unexpired on the assessment date and naming exactly that content. It reads as authorized only when, in addition, an authorization names that use, the profile digest and exactly that content. **Harm if it breaks:** a use is offered for release on stale, borrowed or expired evidence.

**Covered code.** `readiness.py`: `check_outcome`, `run_digests`, `same_digests`, `exception_state`, `judge_use`. `check_readiness.py`: `authorization_state`, `assess`. Reading files, hashing and parsing TOML are outside it; the tests through the command line cover those.

**Parts, tools and bounds.** All four run on the real functions, with CrossHair 0.0.118 and z3-solver 5.5.0.0 at 10 seconds per condition.

| Part | Function in `test_readiness.py` | Tool | Bound |
|---|---|---|---|
| 1. One result counts only when it is an exact pass | `one_check_counts_only_an_exact_pass` | CrossHair, every path | one result; five candidate listings (same, reordered, subset, with an extra copy, other content); a changed or unchanged run; three statuses |
| 2. An exception excuses only in scope | `exception_valid_only_in_scope` | CrossHair, every path | four roles, expiry and assessment date within four days, five listings |
| 3. An authorization applies only when exact | `authorization_valid_only_when_exact` | CrossHair, every path | given or not, this use or another, this profile or another, five listings |
| 4. `assess` combines the parts into the verdict | `FormalVerdict` with `never_false_ready` | every case enumerated (61,440) | one use with one critical, one held-out and one noncritical check, each with its own digests and evidence of one of eight shapes that between them give every outcome of `check_outcome` for one result (an exact pass, a fail, blocked, no result, an older contract, an older query, other candidate content, a candidate changed during the run); one exception for any check, this use or another, unexpired or expired, exact or not; one authorization of five kinds (none, valid, another use, another profile, other content) |

CrossHair could not exhaust part 4 within 300 seconds per condition, so it is enumerated. Part 4 takes each check's evidence in all eight shapes, so every outcome reaches `judge_use` through `assess`. It holds the exception's dates and listings and the authorization's listing to two values each; parts 2 and 3 cover the rest of those on the functions that judge them. `judge_up_to_two` covers the status rule alone, and `JudgeProperties` gives `judge_use` every outcome directly.

**Assumptions and exclusions.** Each check has at most one report result in the proof; results that disagree are covered by the tests (`conflicting-evidence`). The digests are taken as given: the proof does not show that `check_answer.py` hashed the right bytes, which its own tests cover. More than one use or exception at a time is covered by the tests, not by the proof. The check reads one authorization file. A pass here is a bounded result, not a general proof, and it never authorizes a release.

**Run it.** From `scripts/`: `uv run --no-project --with crosshair-tool==0.0.118 --with z3-solver==5.5.0.0 --with rdflib python verify_guards.py`. The check script runs it. It replaces twelve guards in turn in a scratch copy of this skill and the ontology skill, and must print `CAUGHT` with a counterexample for each, then `HOLDS` for every part on the code as it is.

**Reading a failure.** `MISSED` means a proof no longer notices a removed guard: the proof has drifted from the code, so update the part. `UNCLEAR` means the run gave no verdict (a run past ten minutes, a crash, a syntax error in the copy, or an error beside a counterexample): fix the guard text or the bound, never count it as caught. `BROKEN` with a counterexample is a bug in the code unless the change meant to alter the rule; if it did, the rule change needs the owner's recorded decision before the property changes, never a weaker property to make it pass. `STALE` means the guarded code changed: re-read it, then update the guard text in `verify_guards.py`.

**Kept in step.** The guard texts in `verify_guards.py` must match the covered code exactly once, so any edit to a guard fails the check until someone looks. Confirmed against the code in the commit that last changed this section.

## Status

- Added on 2026-12-20. Decided in `docs/decisions/2026-12-20-ontology-validation-skill.md`.
- Version 1 of the contract (`exact-answer/1`) checks one row and one variable by RDF term equality, on the merged default graph, without inference. The tests cover a wrong value, a wrong datatype or language, a missing row, a duplicate row, several values, an unbound variable (also when it is the only variable projected), a value invalid for its datatype, each unsupported mode, named-graph input, a query that names a dataset or calls a remote endpoint, a candidate changed during the run or named twice, a report path that names an input by another name (before or during the run) or cannot be written, and a run with the network refused.
- rdflib may rewrite a lexical form as it reads it: `"010"^^xsd:integer` reads as `"10"`, but `"10.00"^^xsd:decimal` keeps its trailing zeros. The comparison uses the forms rdflib reads, so write the expected term in that form.
- JSON-LD candidates are refused: rdflib fetches a remote `@context` while parsing, which would put content outside the pinned files and their hashes into the verdict. Convert them to Turtle or N-Triples first.
- The check reads each candidate once and parses the graph from the bytes it hashed, so the verdict always comes from the content its hash names. It hashes the file again after the queries and fails if the file changed.
- Iterating an rdflib result skips a solution in which no projected variable is bound. The check reads `Result.bindings`, which keeps every solution, so such a row counts as unbound.
- rdflib reads a value invalid for its datatype as something else (`"yes"^^xsd:boolean` reads as false) and marks it ill-typed. The check fails it as `invalid-value`.
- Answer-set contracts (`answer-set/1`) were added on 2026-12-20 beside version 1, which runs unchanged. They compare every row as a multiset, in any order or as listed (`as-listed` needs `ORDER BY` in the query). A tolerance compares values of one datatype in exact rational arithmetic from their lexical forms, so a value on the boundary passes and one just past it fails. A unit variable is checked just before the value it qualifies, so a wrong unit is reported as `wrong-unit`. With `graph_scope = 'named'` the candidates are read as a dataset, the query reads the listed named graphs alone, and a listed graph that is missing or empty fails as `missing-graph` even when every row still matches. The tests cover a wrong unit, an extra duplicate and a missing graph at an identical row count, rows in an unlisted graph or the default graph, a permitted reorder, the precision boundary and one step past it, doubles that are not finite, a candidate changed during the run, each blocked mode, and FROM NAMED and SERVICE with the network refused.
- `order = 'as-listed'` needs an ORDER BY that gives every row its own place. The check confirms an ORDER BY is there, but cannot detect rows that tie, whose order rdflib does not fix.
- Rows pair by a maximum bipartite matching, because a tolerance makes acceptance non-transitive: pairing each expected row with its first acceptable row can strand a later one that a full pairing would serve. CrossHair confirms the pairing over all paths against every one-to-one pairing of three by three rows, and a test tries every such relation.
- CrossHair confirms the verdict logic over all paths for zero to three rows, with integers standing in for terms. A property test judges every list of up to four observations over four terms. Longer lists are not checked. A symbolic string has unbounded lengths and never confirms, so the reading of terms is covered by the tests through the command line instead.
- Readiness verdicts (`check_readiness.py`) were added on 2026-12-20. They read `check_answer.py` reports and change nothing about them. The tests cover a planted false match that a held-out case catches while every other check passes, and its correction; a noncritical failure, with and without a valid exception; an exception on its expiry day and the day after, for a critical or held-out check, for another use and for another candidate; reports for a changed contract or query, for another candidate digest, from a run whose candidate changed, from more files than are assessed, and reports that disagree; missing reports; a use with no held-out case; and authorizations that are valid, for another candidate or profile, for another use, and given for a blocked use; one contract named through a symbolic link, a hard link, a case variant or a `..` path, and a contract reached from a folder that holds another query; malformed digests, blank diagnostics, a NUL byte in a path, and a report with a key given twice or a NaN.
- A held-out case is only as independent as its basis. The script checks that each use has one and that it passes; it cannot check who labelled the expected answer or that the build never saw it. The profile's basis and each contract's basis record that.
- CrossHair confirms over all paths that a use is authorized only when every required check passes, a held-out case exists, every noncritical check passes or is excused and the authorization is valid, and that a failed required check always blocks. A test also judges every small combination of outcomes, exceptions and authorizations. The readiness proof above covers the evidence, exception and authorization guards.
- Open, each with what it needs:
  - Inference profiles: only `none` is evaluated; any other profile is BLOCKED until a reasoner and its tests are chosen.
  - Relative tolerances and unit conversion: an answer-set contract compares absolute differences and units as written.
  - Domain certification as its own record: the readiness check takes the domain authority's acceptance from each contract's basis and does not record it separately.
  - Excluded uses from the profile: a use the profile leaves out simply gets no verdict.
  - Readiness from checks other than answer contracts, such as SHACL results or package checks: the profile lists answer contracts only.
  - `scripts/stage_ontology_skills.py` does not stage this skill yet. Add it with the ontology skill as its dependency, and test the staged copy.
  - No fresh agent has rehearsed `SKILL.md` yet.
