---
name: ontology-change
description: >-
  Drives a change to a released ontology, in any domain, from a filled change request to a new, checked release:
  check the request, classify it, test a trial candidate to see which answers and consumers break, show the plan and
  get a yes, build the next release from the released one, run the checks and the competency questions, get the release approved, reload the stores, and move each affected consumer over with a way back.
  Use when someone asks to add, change, move or deprecate a term, a relationship, a shape or a mapping in a
  released ontology; hands you a filled change request; asks who or what a proposed change would break; wants to move a consumer to a new release, roll it back, or know whether it may use what it reads; or asks what a refusal from a release's own update
  command means. Not for an ontology's first release or a new module's first release (the ontology skill) or a first load into Neo4j or a triple
  store (ontology-to-lpg, rdf-store).
---

# Ontology change

You drive the change; the `ontology` skill's references hold the rules. This skill gives the order, the yes before anything is written, and what to do when a check refuses. Read each rule where it lives, and cite it by file and number when you tell the person why. The links below are relative to this file; the references sit in the `ontology` skill's folder.

The person is often not an ontology builder. Say what each step does in their words, one sentence each, and name a file by its path.

## Before the steps

- **No filled request yet:** give the person a copy of `templates/change-request.md`, say who fills each part (the requester fills part 1, the role that may let the work start gives the go-ahead in part 2), and stop until both parts come back filled. The go-ahead lets the work start; the release is approved at step 9.
- **The release ships its own update guide** (a document in the release that gives commands to check, propose, apply or load a change): use the guide's commands and forms for the matching steps. Every step, gate and order of this skill still applies, including the classification, the assessment, the yes, the exam, the rehearsal, and the review and approval before the cut. If a guide command would skip or reorder one of them, do not run it; tell the person. When the guide's form replaces parts 1 and 2 of the template, keep a copy of the template beside it and fill part 3.

## The steps

1. **Find where the release stands.** Read what the `ontology` skill's "First, find where the build stands" names: the decision log, the worklog, the requirements file, the competency questions, the playbook and the released packages. Find the catalog, the check script and the changelogs.
   Done when you can name the release folder, each module's newest released version, the check script, and the filled request, and the filled request sits outside the released packages.
2. **Check the request.** Every field of part 1 is filled or says "none"; each term it names exists in the release at that IRI, or is new with a proposed module; each source carries its tier in the evidence order of [foundations.md](../ontology/references/foundations.md), policy 3; the requester is named by role, not by name.
   Done when every field passes, or you have told the person what is missing and stopped. Never answer a question in the request or sign for anyone.
3. **Classify each change.** Use [release.md](../ontology/references/release.md), rules 3 and 4 (major, minor or patch, and the meaning-change test). A request to remove a term becomes a deprecation, which only a major release carries (rule 5). When the request adds a module, answer "Decide whether it is a new module" of [new-module.md](../ontology/references/new-module.md). The `ontology` skill's `new-module.md` owns a new module's first release through its closing "Done when".
   Done when each change has its class and the answer to the meaning-change test, and each affected module has its next version, written in part 3 of the request. For a module the request adds: if no competency question needs it that the existing modules cannot answer, tell the person and stop; if a module already owns the domain, extend that module in its next release ([new-module.md](../ontology/references/new-module.md), rule 2) as a change of this request, through steps 4 to 10; if it is a new module, write "handed to the ontology skill" and the date in part 3, and hand only that module to the ontology skill. Keep every other change in the request on steps 4 to 10.
4. **Trace what the change touches.** List the terms by IRI, the modules, the shapes and the mappings that name an affected term, and the modules whose manifests list an affected module under `depends_on`. Find the competency questions it affects, as the first sentence of the paragraph of [regression.md](../ontology/references/regression.md) that starts "For an edit to an existing module" says, and list the `.rq` names in that question's `regression/expected.csv` row, as rule 10 says, or the names in the project runner's registry, as the paragraph that starts "Use `regression/expected.csv`" says. They run at step 7. List every store or viewer that holds the release.
   Then **assess a trial candidate**: build the change in a copy of the releases folder and run `scripts/impact.py`, as [references/impact.md](references/impact.md) says. It compares every question's answer and every registered consumer on both sides, and leaves the release as it is. When the report asks for a higher class than step 3 gave, go back to step 3.
   Done when each item is listed in part 3, with the path of a report that `impact.py check` says holds, and each `OPEN` line of it is settled or stated in the plan with the change planned as major. A change that needs a locked competency question changed waits for the owner's recorded decision ([regression.md](../ontology/references/regression.md), rule 3): tell the person, and stop.
5. **Show the plan, and get a yes.** Tell the person what the change does, its class and why, the modules and their next versions, the questions it affects, the consumers that break or are unknown in the report of step 4 and how each one moves over, the role that approves the release ([release.md](../ontology/references/release.md), rule 6), and the stores to reload. Raise anything in the request that looks wrong to you; the person decides. End your turn with the plan and the question.
   Done when the person has said yes to this plan in this conversation, after seeing it, and their words are in part 3. A yes to an earlier change does not carry over.
6. **Build the next release as a candidate, from the released graph.** Follow [release.md](../ontology/references/release.md), rules 13, 10 and 14. Write the changelog entry of rule 18 with what, why and the classification, and its "Known gaps" section; "who approved" waits for step 9. Work each part of the change under the `ontology` skill's step it reaches: Step 2 for a new IRI, Step 3 for a term, Step 4 for a relationship, Step 9 for a shape, and [external-ontologies.md](../ontology/references/external-ontologies.md), "Record mappings as SSSOM", for a mapping.
   Done when rules 13, 10 and 14 are met as they say, the changelog entry holds what, why, the classification and "Known gaps", and `build_package.py verify` passes on each candidate package (rule 9).
7. **Run the checks and the exam on the candidate.** Run the project's check script on the candidate. It must run what the `ontology` skill's Step 9 and Step 11 gates and [release.md](../ontology/references/release.md), rules 28 to 30, require; run the query files step 4 listed on the candidate. Assess the candidate itself as step 4 did the trial one, because the plan was accepted on the trial. The Step 11 gate itself is met after the cut, at step 9.
   Done when the check script exits 0 on the candidate, its output shows the Step 9 gate and rules 28 to 30 ran and passed, and every competency question's queries pass on the candidate (plus the example graph of a module under new-module.md, rule 9), or the question is partial, parked or waiting by a recorded decision, and the new report shows no broken answer, broken consumer or open point that the accepted plan does not hold. When one of them did not run, tell the person which, and stop.
8. **Rehearse the store loads on the completed candidate.** Follow [release.md](../ontology/references/release.md), "Schedule the store-load rehearsal".
   For each consumer that the plan moves over, also rehearse its move and its way back, as [references/rollout.md](references/rollout.md) says.
   Done when that section is met as it says, including its conditions for reusing a run and its record for each store, or the release has no store; and each such rehearsal ended with `restored`.
9. **Approve, cut and tag the release** as the `ontology` skill's Step 10 and [release.md](../ontology/references/release.md), rules 6, 7 and 15 to 19, say, with rules 15 and 16 applied as "Without a remote" says for the project's setup. With git, tag the commit `build_package.py tag` selects, as that section says, and tick the checklist's "Tagged" only for that commit, never for a later edit of the package folder; with no git, the manifest is the release's identity. The checklist's "Tagged" wording disagrees with that section; issue #171 in this skill's source repository tracks it. Fill the `ontology` skill's `templates/release-checklist.md` ([governance.md](../ontology/references/governance.md), rule 22). A reviewer other than the author reads every change before any merge ([governance.md](../ontology/references/governance.md), rule 20). This skill adds one thing: save the approver's sentence in the project's answers file ([governance.md](../ontology/references/governance.md), rule 5), and write it in part 3 with the approver's role and where it is saved.
   Done when the Step 10 gate and each rule named above are met as they say they apply, the Step 11 gate is met on the released packages, every item of the checklist up to and including "Tagged" is ticked with its evidence, and part 3 records the approver's role, sentence and the answers file.
10. **Bring the copies in step.** Follow [release.md](../ontology/references/release.md), "Keeping copies in step", and the `ontology-to-lpg` skill's [multi-store.md](../ontology-to-lpg/references/multi-store.md), "Keeping the stores in step"; a triple store loads with the `rdf-store` skill. A viewer is updated with the `ontology-visualization` skill. Move each consumer that the plan moves over with `scripts/rollout.py`, as [references/rollout.md](references/rollout.md) says, after a yes to that move.
   Done when the drift check reports every store current and each viewer shows the new release, `rollout.py status` says `moved` for each such consumer (or `restored`, and the person knows that it stays on the old release), or you have said there is no store or viewer to bring in step, and every checklist item after "Tagged" is ticked with its evidence.

## When a check or a command refuses

A refusal changes nothing; the release is as it was. Do this, in this order:

1. Quote the line that refused, word for word, to the person.
2. Find what it means: the refusal usually names the next step itself. If not, read the rule of the step that refused, or the guide section of the command that refused.
3. Tell the person the next step in one or two sentences, and do it only when it is one of the steps above. Anything else (a changed request, a changed rule, a skipped check) is the person's decision: say what you would do and wait.

Get past a refusal only by the steps above. Leave every generated file, Turtle file and released package as the build wrote it, and keep every check in the run, unless a recorded rule or the guide says otherwise for that case and the person agrees.

## Rules at every step

- **Keep secrets out of the conversation.** Name a key when you need to, never its value; print no settings or sign-in file.
- **Keep filled requests, proposals, passwords and local settings outside the released packages and outside any folder the release ships.** Customer inputs stay out of the repository ([governance.md](../ontology/references/governance.md), rule 24).
