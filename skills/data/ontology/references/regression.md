# Competency questions as regression tests

Serves Step 11, and Step 1 where the competency questions are written. Read it before you write a competency-question query, add a class or property, land a module, or cut a release.

The competency questions are the exam the owner approved and locked at Step 1 (`foundations.md`). This step turns them into SPARQL and keeps running them. A build that generalizes an existing release also runs the migration test in `generalization.md`, rule 10, and finds subtrees as its rule 11 says.

## Trace every element to a question

1. **Trace every class and property to at least one competency question or explicit requirement, in a table kept with the questions:** per question, the classes and properties it needs. *Why:* an element no question or requirement needs is scope nobody asked for. The rule follows the requirement gate of the ontology-builder skill in Going Meta S03E07 (7 April 2026; `SOURCES.md`): "An ontology element is eligible only if it is required to answer at least one competency question or explicit requirement."
2. **List what was left out on purpose, each with its reason** (no question needs it, no source supports it, parked with a trigger), including terms of a reused vocabulary you chose not to use. *Why:* the next reviewer can then tell a deliberate omission from a gap, and nobody re-adds it unasked.
3. **Treat a question the model cannot answer as a modelling gap, not a bad question.** Change a locked question only by the owner's recorded decision. The one exception is a question of a module under `new-module.md`, rule 9, asked of records kept outside the ontology: that the package alone returns nothing is not a gap, so keep the records out and test the question on the package plus the module's example graph (rule 10). *Why:* editing the exam to fit the model hides the gap.

## Write the queries

4. **Write one SPARQL query per tested part of a question.** A question with three parts gets three queries, named after the question and part (`q21a-roles-are-dated.rq`). *Why:* a part that fails is then named by its own query, not hidden in a combined one.
5. **Make each query either return rows or, marked "(must be none)", return none.** The mark goes in the query file, on its first non-blank line, as a comment (`# Loans with no due date (must be none)`); a mark only in the questions table is not read. An `ASK` query passes when it answers true, or false when marked. A must-be-none query states a rule the graph keeps ("every process in the deployment’s approved RACI scope has an Accountable role", scoped as `organization.md`, rule 11 describes). Select the harness in rule 13. *Why:* every saved query needs a stated pass condition.
6. **Test only the part the graph supplies** where a question depends on a system outside the ontology (a catalog page, an assistant). *Why:* the regression tests the ontology, and the rest is the consumer's test.
7. **Run a clean baseline and isolated counterexamples in the project's tests.** Use the same dataset layout, query graph selection and entailment settings as the intended release query. Assert the clean result first. For a must-be-none query, expect an empty SELECT result or ASK false. For each way the rule can be broken, put one violation in the graph that holds the corresponding release facts. Mutate a conforming record or use independently verified published terms. Check that the clean query covers the intended population (rule 8). For SELECT, compare the projected variables, bound RDF terms, unbound cells and duplicate counts to an independently specified expected result. Preserve blank-node identity within the result independent of serialized identifiers. Compare order when the query defines it. For ASK, require true after each isolated violation. Check that removing a required fact changes the positive result as expected. Query errors fail the test. *Why:* a query that reads the wrong graph or matches only its own fixture can appear to pass. [SPARQL 1.1 Query Language](https://www.w3.org/TR/sparql11-query/) · [SPARQL 1.1 Entailment Regimes](https://www.w3.org/TR/sparql11-entailment/)
8. **Check a query's population against the whole before you trust its count:** count what the query selects, the rows it returns and the rows it leaves out, and confirm they add up. *Why:* a filter on one concept kind silently drops concepts that carry no kind.
9. **Make every identity link reach every identity query.** When a module adds a link saying two IRIs are one thing (`skos:exactMatch`, `owl:sameAs`), every query that tells same-named things apart follows it and compares alternative as well as preferred labels. Its test pins each linked pair's two IRIs, not only the word they share. *Why:* a query that pairs each node with itself returns the same words.

## Give every question a status

10. **Start the harness early, before most questions can pass, and give each question one status:**
    - **drafted:** written at Step 1, not yet locked or not yet run; the elements it names are expected, and their names may change until Step 3;
    - **answerable:** all its queries run on the released packages, or, for a question of a module under `new-module.md`, rule 9, on the released packages plus that module's example graph;
    - **partial:** the graph part runs and the rest is named, with what it waits for; it closes Step 11 only by a recorded decision (rule 11);
    - **waiting:** it names the step, module or decision it waits for.
    A question parked by a recorded decision (rule 11) has the status **parked**. In `regression/expected.csv`, which `scripts/run_regression.py` reads, the statuses are written `drafted`, `answerable`, `partial` (with the rest in `waits_for`), `waiting:<what it waits for>` and `parked:<decision>`; only answerable and partial rows list query files. A module's pull request moves its questions to answerable. *Why:* the status list is the build's progress, and a question with no named wait has been forgotten.
11. **Park a question, or leave it partial or waiting, only by a recorded decision that names its reason and what it waits for;** the Step 11 gate in `SKILL.md` is the rule. *Why:* a question set aside without a record has quietly left the exam the owner locked.
12. **Pin the counts a harness test checks by hand, and expect each new query to change them.** A test that pins how many queries fail on an empty graph, or which question is the example of a waiting one, moves with every module that adds a query or answers that question. *Why:* a stale pin fails for the wrong reason, and the fix that silences it can hide a real regression.

## Run it every time

13. **Run the full suite from the check script after every module lands and before every release.** Use the released packages and the applicable example graphs from `new-module.md`, rule 9. Use `scripts/run_regression.py` for presence checks over RDF graph inputs merged into a single graph without runtime inference. The runner exits with an input error if a file contains named-graph triples. Use a project harness if the data or query uses named graphs or if the test requires runtime inference or exact results. The selected harness must check the question statuses against rules 10 and 11. Run the counterexamples from rule 7 in the same check script. *Why:* a change in one module can break a query another module answers.

    Use `regression/expected.csv` to check coverage against the approved question list. Every runnable query file belongs to an answerable or partial question, and every query listed for either status must exist and run. Check the files supplied to the runner against the selected package manifests and the fixtures required by rule 9 of `new-module.md`. A project runner may keep this information in its own registry. Test both a query file missing from the inventory and a listed query or required package missing from the run.

    Keep the command and its result with the selected package manifests. Record the source commit when the project uses Git. Run against the verified packages in a separate directory if rebuilding outputs could change the inputs. If the harness compares exact answers, compare the new results with the last approved expected results. Verify each added, removed or changed row against the decision before updating its expected answer.

14. **Run the whole check suite, not only the module's tests, before a review.** *Why:* a new source, value or node can break a check in another module, such as the rule that every cited source has an evidence tier.


For an edit to an existing module, use the changed predicates and terms to find the questions affected across the package selection. For example, a new citation can change the source inventory, the evidence classification query and the number of sources for the term. Run the affected queries on the candidate with their registered fixtures. Where the project checks exact answers, compare rows before updating the expected answers. Record the added and removed rows explained by the approved change. Investigate any remaining differences.

Finish staging the files that the validator checks before running the release suite. Record the source commit and the package index or input manifest digest. Use a clean checkout. Verify the listed file digests before and after replay, or replay a verified read-only snapshot. If staging changes the checked files during validation, discard that run and repeat it against the completed selection.

## Compare RDF content

When a regression compares RDF content across serializations or blank-node labels, canonicalize both RDF datasets with RDFC-1.0 and compare their canonical N-Quads. Load relative IRIs with the intended base. Keep named graphs in the dataset. Pin the canonicalizer version and record which asserted or materialized data entered the comparison. A changed result identifies a difference in RDF statements. Use entailment tests to check whether the difference changes inferred answers.

For a digest, take SHA-256 over the UTF-8 canonical N-Quads. The `rdf-store` skill's `scripts/rdfstore.py` implements the same comparison in `canonical_lines` and `dataset_hash`. [W3C RDF Dataset Canonicalization](https://www.w3.org/TR/2024/REC-rdf-canon-20240521/)
