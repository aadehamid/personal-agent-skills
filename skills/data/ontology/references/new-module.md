# Building a module for its first release

Read this before the first release of any module, including a module in the first release of the ontology. Follow the gates in `SKILL.md`.

For a logical data model exported from a modelling tool, read `logical-model.md` too.

Set the ontology-wide policies and namespace at foundations for the first build. Later modules inherit them. Scope the module's questions, evidence and checks to the domain it owns and run the integration and release checks across the selected modules.

## Decide whether it is a new module

1. **Name the competency question the existing modules cannot answer.** With no such question, do not add the module. *Why:* a module with no question to answer adds terms nobody asked for, and the regression cannot test it.
2. **Check that no module already owns the domain (`foundations.md`, policy 8).** If one does, extend that module in its next release. *Why:* two owners give two definitions.
3. **Record the decision, and name the module's owner.** Until the ontology owner names one, they own it (`release.md`, rule 6). *Why:* every later approval needs a named approver.

## What each step covers

| Step | For a new module |
|---|---|
| Intake | Add the module's purpose, questions, inputs and scope to the requirements file, and sort its inputs into the six kinds (`governance.md`, rule 1). If the module needs a feature that `scope.features` calls `out`, or is the second module while `integration` is out, put the call back to the owner (`governance.md`, "Steps 5 to 7: which apply", the last rule) |
| 0, reference framework | Survey the module's domain only: frameworks, public ontologies and code lists |
| 8, scope review | Review the candidate areas of this domain, with a boundary note on each out call |
| 1, foundations | Set the shared policies for the first build. Reuse them for each later module. A policy change needs its own decision and applies across modules. Lock the new competency questions with the owner. If policy 10 says the ontology will be projected, or this module is why projection starts, record that and the Rule 4 option, and read `ontology-to-lpg`'s design rules |
| 2, identity | Mint IRIs under the project URI policy. Record their owners and check the proposed declarations against other modules before building |
| 3, terms | Classes, properties, concepts and definitions, each with its kind, to the quality bar |
| 4, relationships | Promote provisional data through the evidence gate |
| 5, organizations | RACI, the role register, party roles and reference instances |
| 6, plans and runs | The definition-to-run pattern. A module that defines the terms of records kept outside the ontology, such as a technical graph of what was built, ships an example graph of such records as test data (rule 9) |
| 7, integration | Link it to the other modules by IRI, in one direction, with no cycle. Record the approved cross-module links and any remaining gaps in the integration ledger |
| 9, SHACL | The module's own shapes and negative tests. Add the module to the project's lists first (rule 6), then run the whole-graph gate with its data and shapes included |
| 10, release | The first release, then the combined catalog (below) |
| 11, regression | The new questions, plus the full suite (`regression.md`, rule 13) |
| 12, projection | Design rules are already met from Step 1. Add the module to the projection's inputs, and rerun it |

This table says what each step covers, and `SKILL.md` holds its gate. A step can have little to do for a module, but no step is skipped: each gate is met, or, for Steps 5 to 7, the step is not applicable under `governance.md`, "Steps 5 to 7: which apply". Step 12 applies when policy 10 says the ontology will be projected. Meet each gate as `SKILL.md` and the reference it names state it, and record why a step holds little.

## Establish the baseline

For a module created from scratch, record that it has no predecessor in its module scope decision (use `templates/decision-record.md`). Apply the new-term evidence, identity and definition checks to every authored term. Run the shapes, reasoning and competency checks on the candidate and its required supplier graphs. A migration comparison applies only when a predecessor exists. If the module starts from an earlier ontology, follow [Adopting a predecessor ontology](#adopting-a-predecessor-ontology).

## Adopting a predecessor ontology

Apply this section when the module starts from an ontology built elsewhere: a legacy OWL file, a spreadsheet thesaurus, or any other vocabulary not built with this method, as well as one organization's release made neutral. The predecessor is the baseline of `generalization.md`, and the rule numbers below are that file's.

- **Name the predecessor at intake and in the module scope decision.** Record it as an input (`governance.md`, rule 1). In the decision, name the files it consists of and the columns or annotation properties that hold its definitions and scope notes.
- **Freeze it before the first change (rule 1).** Freeze a spreadsheet as the file you received, before any cleaning or export.
- **Account for every term it declares in the migration map, and mint neutral IDs (rules 2 and 3).** Key each row by the predecessor's own identifier: its IRI in an OWL file; in a spreadsheet, the row's code, or its label where it has no code, with the row number where a label repeats. A thesaurus's non-preferred entry (a "use" row, or a "see" row that names a preferred term) gets a merged row pointing at its preferred term's candidate IRI; whether its label becomes an alias is `identity-taxonomy.md`, Step 3, rule 8. A "see also" row or a related-term column gives reciprocal `skos:related` links for Step 3's link part (`stages.md`, stage 4) only between two concepts that are neither siblings nor on one parent path; any other such link is a fact not carried over (below). Resolve a target that a row names by label under `identity-taxonomy.md`, Step 2, rule 8, before you write the merged row, the parent or the related link; a merged row whose target is deferred has no candidate IRI until it resolves (rule 2). A public ontology the predecessor imports or reuses goes to Step 0's survey (`external-ontologies.md`), not into the map. List each spreadsheet row that holds no term and parents no row, such as a note, in the module scope decision, so every row is accounted for. A heading that parents rows is a grouping concept (`identity-taxonomy.md`, Step 3, rule 12).
- **Bring its content through the steps like any input.** A carried term meets each step's gate as an authored term does, and its old definition is a draft for the definition review (`templates/definition-review.md`); a change to its wording, or a definition or scope note it lacked, goes through rule 10's annotation table. Its hierarchy enters at Step 3. Where a spreadsheet shows a term's parent only through its code, derive each parent once from the frozen file, record it as a parent link and review it; from then on every script follows the links (rule 11). Its other relationships, such as an OWL file's property assertions or a spreadsheet's other relationship columns, are provisional data for Step 4 (`promotion.md`).
- **Give each relationship fact you do not carry over its own map row, status excluded, with the decision behind it (rules 2 and 10).** Rule 12's dispositions are for an organization's release made neutral.
- **Substitute in the checks what the predecessor lacks.** Rule 2's check keys rows by the identifier this section names in place of a baseline IRI. Rule 10's test and annotation table take the definition and scope-note values from the columns or properties the scope decision names. For [Migrating a module](#migrating-a-module), the predecessor graph is the OWL file itself, or the reviewed tabular build of the frozen spreadsheet (`promotion.md`, "From a spreadsheet to triples"). That build keeps this section's row keys as its identifiers and the named cells as its literals; rule 3's neutral IDs enter only through the IRI map at the comparison.
- **For an organization's release made neutral, also apply rules 4 to 9 and 12 to 18.**

Then follow [Migrating a module](#migrating-a-module) for the package checks.

Done when: before Step 2 starts, the baseline is frozen and a check fails when any of its files changes; by the end of Step 3, every term the predecessor declares has its row in the migration map, every spreadsheet row that holds no term is listed, and the migration check of rule 2 passes; at Step 11, the identity migration test of rule 10 passes from the project's check script.

## Check term identity across modules

Before parallel module builds mint IRIs, reconcile the proposed declarations against the existing term owners and the other candidates. Compare complete IRIs after applying the project's URI policy. Record one owner per term. When two modules need the same meaning, reuse the owner's IRI and declare the dependency. When the meanings differ, choose a distinct path for the proposed term under the URI policy. Keep released IRIs stable. Use the major-release and replacement rules when an exception is approved (`release.md`, rules 3, 5 and 6).

Extract owned declarations from each selected module graph using the project's documented declaration pattern. Compare that set with the ownership inventory before taking the union. A foreign citation or annotation leaves the declaration with its owner. Fail if a declaration has no inventory entry, has more than one owning graph or is missing from its recorded owner. Name the IRI and affected modules. Test a declaration omitted from a stale inventory, a duplicate that would collapse in a union, a missing owner declaration, and a valid consumer reference.

When a migration changes the path layout, enumerate the predecessor declarations from all affected module graphs before calculating successors. Reconcile the declarations to the migration map. Record each collision, its affected declarations and their approved successors. Check that each carried reference resolves through its supplier's map. Fail on an unmapped declaration, two distinct meanings assigned one successor, or a reference to an old or wrong target. Test predecessor IRIs that differ by a module segment the target layout removes, an omitted predecessor declaration and a carried reference pointed at the wrong surviving term.

## Migrating a module

Apply this section to any module that carries terms or statements forward from a frozen baseline. This includes a new module that takes on part of an earlier module. Freeze the predecessor and its supplier versions under `generalization.md`. Resolve the migration maps for supplying modules before rebuilding the module that cites their terms. Repoint its statements through those maps and verify each statement in the module that publishes it.

- Pin the expected disposition for each predecessor term and statement to the reviewed evidence and decisions. List approved departures explicitly. Compare the exact mapping statuses and excluded rows with that independent record. Record the count of excluded predecessor term rows in the module's manifest and compare it with the migration map. Verify statement dispositions separately against the reviewed evidence and decisions.
- Compare the module's own graph with the predecessor after applying the approved IRI map and exact statement changes. Verify retained labels and order values as well as relationships. Check that the missing and added statements match the approved changes. Read each module's own graph, since a supplier or a combined graph can hide a missing statement.
- Run the [migration fault checks](quality.md#testing-a-module-migration) against the module's build and validation. Include that validation in the project's whole check suite (rule 7).

## Releasing it beside the others

4. **Release the module at `1.0.0`, with the ontology owner's approval, not only the module owner's (`release.md`, rule 6).** Build it as a candidate until then. Adding a module is a minor change to the release as a whole (`release.md`, rule 3). *Why:* a first release is the promise every consumer will rely on, and it adds to the whole without breaking it.
5. **Pin the versions the module requires with `dcterms:requires` and a manifest entry, importing no module (`release.md`, rule 11), and leave every released package as it is (`release.md`, rule 10).** A module that should link back to the new one does so in its own next release. *Why:* a released package never changes, and a change to one module must not force a release of the others.
   When a required supplier exists only as working files, pin its owning module, exact source files and their checksums in the local validation configuration. Have the local check verify those checksums before loading the files. Before packaging an indexed preview, build the supplier's versioned candidate and verify that the dependent's manifest and header both name that version. Issue the approved supplier before the dependent, then update both pins to the issued version. Rerun the dependent checks over the closure resolved from the issued manifests under `release.md`, rules 11 and 12.

   When another module already describes a cited source, reuse its IRI. Keep all bibliographic fields for that IRI in one owning module and pin its version directly under rule 5. Assign new records to a module that can supply them without a cycle. If depending on a released record would create a cycle, use other verified evidence or record the citation as a release blocker.

   In the Step 7 ledger, account for every approved cross-module link from the requirements and decisions. Record the publishing module, subject, relation, target, owning supplier, disposition and verifying check. A release row must end as `linked` or `parked` (`integration.md`, rule 4). Reject empty, unknown or unresolved dispositions. For each parked link, record its parking decision, the scope decision that makes it optional, and its revival trigger. When the target is unknown, record what evidence will identify it. Keep the unresolved triple out of the package and leave the target declaration with its supplier. A temporary association needs its own evidence. Keep it out of answers for the intended link.

   At Step 10, verify each required citation against the approved evidence inventory in its chosen RDF or versioned-ledger representation (`shacl.md`, rule 3). Find the complete bibliographic record in the owning module's own selected graph, including when the citing and owning module are the same. Confirm that the record is present in the citing package's pinned closure. A bare reference to the source IRI cannot fulfill either check. Test a missing required RDF citation, an RDF citation to an undeclared source and to a bare source reference, a missing or unresolved external-ledger citation, and a supplier graph removed from the check. Require a diagnostic naming the cited source IRI and the affected term or fact.

   Check one bibliographic owner per source IRI across the release's selected packages, including modules the citing package does not pin. Inspect each graph before union. Keep every bibliographic field with the owner. An integration graph may attach an evidence tier or other authority assertion under `integration.md`, rule 26. That assertion adds no bibliographic field and does not make the integration graph a bibliographic owner. Test a citing package that copies the source record locally and leaves its recorded owner out of the citing package's closure, a record split across modules, and an evidence tier that annotates a source owned elsewhere.

   When your RDF profile uses `dcterms:source` for bibliographic citations, run `check_packages.py --releases releases --expect packages.txt --bibliography-selection selected.txt`. Run this check on the assembled release directory with one version of every module that ships, including modules that share a bibliography without depending on one another. Use the release's pinned module list for `selected.txt`. The selection must match the packages in the assembled directory. Use the ordinary package check on a repository that keeps multiple released versions. The option checks asserted RDF declarations, Dublin Core source metadata and the two direct pins. Projects using another source predicate or a ledger verify the same conditions in their profile checks. Check bibliographic field completeness through your shapes or evidence register.

   For each linked cross-module triple or citation with a source record in another module, verify that the publishing package names the same directly pinned owning supplier version in `dcterms:requires` and its manifest. Apply this pin check to citations recorded in RDF or in a ledger. Check the target declaration or bibliographic record in the owning supplier's own graph and in the version that `release.md`, rule 12, selects for the closure. Reject local target stubs. Check exact required triples and competency answers against the integration ledger. Test an omitted required link, a missing or mismatched direct pin, a stale pin masked by a newer transitive dependency, a same-type target with the wrong identity, a linked triple whose pinned supplier graph is present but lacks the target declaration, a local target stub, and each kind of invalid disposition.

   A parked link can stay out of a release when a currently decided parking record names that link and a currently decided scope record makes it optional for that release (`governance.md`, rules 6 and 7). Verify the revival trigger and require a fresh disposition when it fires. Check that the package omits the unresolved triple and the local target stub, and that the competency answer omits any temporary stand-in. Test missing or proposed records, superseded decisions, a parking decision alone, approval for another link or release, a missing or fired trigger, and each forbidden triple, stub or answer. A failure names the affected link and the rule it breaks. Run the tests and checks from the project's release check.

6. **Find every place the project lists its modules, and add the new one, before you run Step 9's gate.** Search for an existing module's name across the build, check, projection and regression scripts and the documents. Common places are the release builder, the check script, the projection's inputs and prefixes, the store configuration, the regression's data files and any stated count of modules. *Why:* a list that misses the new module often fails silently: the gate passes without its data, its checks do not run, or the projection leaves it out.

   Start from a clean, identified source tree. The registration approval lists every path the installation may add,
   replace or remove, including shared registration files. Record the expected contents or absence for each path
   and the approver with authority over that change (rule 3 and `governance.md`, rule 6). Compare all actual changes,
   including new untracked paths, against that list immediately after installation. Fail if a change is missing or
   falls outside the approved list.

   After guide rendering or shared-file edits, reconcile every change against the same record and any subsequent
   approvals. Verify that each later approval comes from the authorized owner and identifies the precise change.
   Verify paths that have a later approval against that approval's expected contents or absence. Use the original
   expectations for the other paths.

   Record permitted generated paths and their owners, the exact generator version and command, its configuration,
   inputs and release selection. Regenerate from those inputs in a clean directory. Require the exact output paths
   and bytes to match the fresh build (`release.md`, rule 9). When a separate regression compares RDF content across
   serializations or blank-node labels, follow [Compare RDF content](regression.md#compare-rdf-content).
   Test an unapproved path, an approved addition, replacement or removal left out of the installation, drift before
   rendering, approval from the wrong owner, and an incorrect replacement or removal. Test a missing or unexpected
   generated file, stale output from a wrong generator or configuration, and changed package bytes that preserve
   the RDF content. Run the whole-release checks on the resulting selection.

7. **Run the whole check suite, not only the module's tests (`regression.md`, rule 14).** Register the module's runnable queries and check coverage against the approved question list and selected packages (`regression.md`, rule 13). Review any changed answers from earlier modules under the same rule. *Why:* a new module can break a query or a shape elsewhere.
8. **If the release lives in several stores, reload them and prove nothing was lost (`ontology-to-lpg`, `references/multi-store.md`).** *Why:* a store that holds the old release set answers without the new module, and nothing in the answer shows it.
9. **When the module's questions are asked of records the ontology must not hold, test them on the package plus a conforming example graph.** A vocabulary for records kept elsewhere (a technical graph, a run log, a register of what was built) cannot answer its questions alone, and its records stay out of the ontology ("define, don't record"). Ship a small example graph beside the module as test data, never in the package: built from real records where they exist, regenerated by a script with a check that fails when it is stale, and conforming to the module's shapes with the releases it links to loaded. Run the shape check on the joined release and example graphs from the same project check script that runs the competency queries. Use the same release selection for both. Write the queries so they run unchanged on the live records. The example is an illustration in the sense of `provenance.md`, rule 6: it never joins a package or a store. Policy 1's exception for such questions is in `foundations.md`. Give each shape a negative test on the example. *Why:* a constraint can apply only after the example graph joins the release graphs. Running queries with those records proves the vocabulary can answer them. Packaging the records would turn the ontology into a store of operational data.

Done when the module's question passes on its released package (or, under rule 9, on the package plus its conforming example graph), its entries exist everywhere the project lists modules, each step's gate in `SKILL.md` is met (Step 0's also by the owner's decision for this release, `external-ontologies.md`, "Offline"), the whole-graph gate and the full regression pass with the module included, the catalog lists the release, Step 12's gates are met if the ontology will be projected, and every store in a multi-store plan holds the new release with nothing lost.
