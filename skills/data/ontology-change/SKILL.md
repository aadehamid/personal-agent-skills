---
name: ontology-change
description: >-
  Drives a change to a released ontology, in any domain, from a filled change request to a new, checked release:
  check the request, classify it, trace what it touches, show the plan and get a yes, build the next release from
  the released one, run the checks and the competency questions, get the release approved, and reload the stores.
  Use when someone asks to add, change, move or deprecate a term, a relationship, a shape, a mapping or a module in
  a released ontology; hands you a filled change request; or asks what a refusal from a release's own update
  command means. Not for an ontology's first release (the ontology skill) or a first load into Neo4j or a triple
  store (ontology-to-lpg, rdf-store).
---

# Ontology change

You drive the change; the `ontology` skill's references hold the rules. This skill gives the order, the yes before anything is written, and what to do when a check refuses. Read each rule where it lives, and cite it by file and number when you tell the person why. The links below are relative to this file; the references sit in the `ontology` skill's folder.

The person is often not an ontology builder. Say what each step does in their words, one sentence each, and name a file by its path.

## Before the steps

- **No filled request yet:** give the person a copy of `templates/change-request.md`, say who fills each part (the requester fills part 1, the approver gives the go-ahead in part 2), and stop until both parts come back filled. The go-ahead lets the work start; it does not approve the release (step 9).
- **The release ships its own update guide** (a document in the release that gives commands to check, propose, apply or load a change): use the guide's commands and forms for the matching steps. Every step, gate and order of this skill still applies, including the classification, the yes, the exam, the rehearsal, and the review and approval before the cut. If a guide command would skip or reorder one of them, do not run it; tell the person. When the guide's form replaces parts 1 and 2 of the template, keep a copy of the template beside it and fill part 3.

## The steps

1. **Find where the release stands.** Read what the `ontology` skill's "First, find where the build stands" names: the decision log, the worklog, the requirements file, the competency questions, the playbook and the released packages. Find the catalog, the check script and the changelogs.
   Done when you can name the release folder, each module's newest released version, the check script, and the filled request, and the filled request sits outside the released packages.
2. **Check the request.** Every field of part 1 is filled or says "none"; each term it names exists in the release at that IRI, or is new with a proposed module; each source carries its tier in the evidence order of [foundations.md](../ontology/references/foundations.md), policy 3; the requester is named by role, not by name.
   Done when every field passes, or you have told the person what is missing and stopped. Never answer a question in the request or sign for anyone.
3. **Classify each change.** Use [release.md](../ontology/references/release.md), rules 3 and 4 (major, minor or patch, and the meaning-change test). A request to remove a term becomes a deprecation, which only a major release carries (rule 5). A new module also follows [new-module.md](../ontology/references/new-module.md), from "Decide whether it is a new module".
   Done when each change has its class and the answer to the meaning-change test, and each affected module has its next version, written in part 3 of the request.
4. **Trace what the change touches.** List the terms by IRI, the modules, the shapes and the mappings that name an affected term, and the modules whose manifests list an affected module under `depends_on`. Find the competency questions it affects from the changed terms and predicates, as the paragraph of [regression.md](../ontology/references/regression.md) that starts "For an edit to an existing module" says, and each question's queries (rule 4). List every store or viewer that holds the release.
   Done when each item is listed in part 3. A change that needs a locked competency question changed waits for the owner's recorded decision ([regression.md](../ontology/references/regression.md), rule 3): tell the person, and stop.
5. **Show the plan, and get a yes.** Tell the person what the change does, its class and why, the modules and their next versions, the questions it affects, the role that approves the release ([release.md](../ontology/references/release.md), rule 6), and the stores to reload. Raise anything in the request that looks wrong to you; the person decides. End your turn with the plan and the question.
   Done when the person has said yes to this plan in this conversation, after seeing it, and their words are in part 3. A yes to an earlier change does not carry over.
6. **Build the next release as a candidate, from the released graph.** Follow [release.md](../ontology/references/release.md), rule 13 (from the released graph, not the evidence again), rule 10 (the released package stays as it is), rule 14 (a candidate until approval) and rule 18 (the changelog entry and its "Known gaps"). Work each part of the change under the `ontology` skill's step it reaches: Step 2 for a new IRI, Step 3 for a term, Step 4 for a relationship, Step 9 for a shape, and [external-ontologies.md](../ontology/references/external-ontologies.md), "Record mappings as SSSOM", for a mapping.
   Done when each candidate package is written and `build_package.py verify` passes on it (rule 9).
7. **Run the checks and the exam.** Run the project's check script, and confirm that it runs the Step 9 gate ([shacl.md](../ontology/references/shacl.md), rules 5, 7 and 8), the Step 11 suite ([regression.md](../ontology/references/regression.md), rule 13) and the tests every release carries ([release.md](../ontology/references/release.md), rules 28 to 30). Tell the person about any of them it does not run.
   Done when the check script exits 0, its output shows that the Step 9 gate and the release tests ran and passed, and the **exam gate** holds: every competency question passes on the packages being released (plus the example graph of a module under [new-module.md](../ontology/references/new-module.md), rule 9), or is partial, parked or waiting by a recorded decision that names what it waits for, as the `ontology` skill's Step 11 gate says. A question still drafted keeps the step open, and so does a gate or test the script did not run: tell the person which, and stop.
8. **Rehearse the store loads on the completed candidate.** Follow [release.md](../ontology/references/release.md), "Schedule the store-load rehearsal": rehearse before the cut, and record each store's result as that section says.
   Done when each required store's rehearsal is recorded with a pass, or the owner has authorized issuance without it as that section allows, or the release has no store.
9. **Have the candidate reviewed, meet the release gate, and get the release approved.** Have a reviewer other than the author read the change, and pass nothing on an unresolved finding or a failed check ([governance.md](../ontology/references/governance.md), rule 20). Where the `way-of-working` skill is installed, its review loop is that review; without it, the reviewer is a person or a different model from the author. Work through [release.md](../ontology/references/release.md), rule 17, "Check the gate". Then ask the role that rule 6 names to approve the release, write its sentence in part 3 of the request, and quote it in the manifest (rule 7).
   Done when the reviewer has passed the candidate, every item of rule 17 is met, the approval is in part 3 and quoted in the manifest, and a test reads that sentence from the saved answer (rule 7).
10. **Cut the release, merge it, and tag it.** Cut in one commit after the approval and rebuild the catalog ([release.md](../ontology/references/release.md), rules 15 and 19). Where the change merges, the reviewer of step 9 reads the cut commit before the merge (governance.md, rule 20; with `way-of-working`, its re-review after a new commit); then merge, and tag the merge commit (rule 16). Without a remote or without git, follow "Without a remote"; there, the step 9 reading is the review.
    Done when the catalog's `verify` passes, any merge came after a passed review of the cut commit, and the release is retrievable at its tag or, with no git, by its manifest.
11. **Bring the copies in step.** Follow [release.md](../ontology/references/release.md), "Keeping copies in step", which runs the drift check after the cut and hands the stores to the `ontology-to-lpg` skill's [multi-store.md](../ontology-to-lpg/references/multi-store.md), "Keeping the stores in step"; a triple store loads with the `rdf-store` skill. A viewer is updated with the `ontology-visualization` skill.
    Done when the drift check reports every store current, and each viewer shows the new release, or you have said there is none.

## When a check or a command refuses

A refusal changes nothing; the release is as it was. Do this, in this order:

1. Quote the line that refused, word for word, to the person.
2. Find what it means: the refusal usually names the next step itself. If not, read the rule of the step that refused, or the guide section of the command that refused.
3. Tell the person the next step in one or two sentences, and do it only when it is one of the steps above. Anything else (a changed request, a changed rule, a skipped check) is the person's decision: say what you would do and wait.

Get past a refusal only by the steps above. Leave every generated file, Turtle file and released package as the build wrote it, and keep every check in the run, unless a recorded rule or the guide says otherwise for that case and the person agrees.

## Rules at every step

- **Keep secrets out of the conversation.** Name a key when you need to, never its value; print no settings or sign-in file.
- **Keep filled requests, proposals, passwords and local settings outside the released packages and outside any folder the release ships.** Customer inputs stay out of the repository ([governance.md](../ontology/references/governance.md), rule 24).
