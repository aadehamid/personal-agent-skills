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

## Before the steps: pick the path

- **No filled request yet:** give the person a copy of `templates/change-request.md`, say who fills each part (the requester, then the approver), and stop until it comes back filled.
- **The release ships its own update guide** (a document in the release that gives the commands to check, propose, apply and load a change): take the path in "When the release has its own update guide" below. Its form replaces the template when it names one.
- **Otherwise:** take the steps below.

## The steps

1. **Find where the release stands.** Read what the `ontology` skill's "First, find where the build stands" names: the decision log, the requirements file, the competency questions, the playbook and the released packages. Find the catalog, the check script and the changelogs.
   Done when you can name the release folder, each module's newest released version, the check script, and the filled request, and the filled request sits outside the released packages.
2. **Check the request.** Every field of part 1 is filled or says "none"; each term it names exists in the release at that IRI, or is new with a proposed module; each source is cited as [foundations.md](../ontology/references/foundations.md), policy 3, asks; the requester is named by role ([governance.md](../ontology/references/governance.md), rule 23).
   Done when every field passes, or you have told the person what is missing and stopped. Never answer a question in the request or sign for anyone.
3. **Classify each change.** Use [release.md](../ontology/references/release.md), rules 3 and 4 (major, minor or patch, and the meaning-change test). A request to remove a term becomes a deprecation (rule 5). A new module also follows [new-module.md](../ontology/references/new-module.md), from "Decide whether it is a new module".
   Done when each change has its class and the answer to the meaning-change test, and each affected module has its next version, written in part 3 of the request.
4. **Trace what the change touches.** List the modules, the terms by IRI, the shapes, the mappings, the modules whose manifests pin an affected module (the `dcterms:requires` pins of [release.md](../ontology/references/release.md), rule 11), the consumers the consumer-impact scan of rule 17 covers, the competency questions and queries that use an affected term ([regression.md](../ontology/references/regression.md), rule 1), and every store or viewer that holds the release.
   Done when each item is listed in part 3. A change that needs a locked competency question changed waits for the owner's recorded decision ([regression.md](../ontology/references/regression.md), rule 3): tell the person, and stop.
5. **Show the plan, and get a yes.** Tell the person what the change does, its class and why, the modules and their next versions, the questions it affects, the role that approves the release ([release.md](../ontology/references/release.md), rule 6), and the stores to reload. Raise anything in the request that looks wrong to you; the person decides. End your turn with the plan and the question.
   Done when the person has said yes to this plan in this conversation, after seeing it, and their words are in part 3. A yes to an earlier change does not carry over.
6. **Build the next release as a candidate, from the released graph.** Follow [release.md](../ontology/references/release.md), rule 13 (from the released graph, not the evidence again), rule 10 (the released package stays as it is), rule 14 (a candidate until approval) and rule 18 (the changelog entry and its "Known gaps"). Work each part of the change under the `ontology` skill's step it reaches: Step 2 for a new IRI, Step 3 for a term, Step 4 for a relationship, Step 9 for a shape.
   Done when each candidate package is written and `build_package.py verify` passes on it.
7. **Run the checks and the exam.** Run the project's check script. It covers the gates of Steps 9 and 11 ([shacl.md](../ontology/references/shacl.md), rule 7; [regression.md](../ontology/references/regression.md), rule 13) and the tests every release carries ([release.md](../ontology/references/release.md), rules 17 and 28 to 30).
   Done when the check script exits 0 and every competency question passes on the released packages (plus the example graph of a module under [new-module.md](../ontology/references/new-module.md), rule 9), or is partial, parked or waiting by a recorded decision that names what it waits for: the `ontology` skill's Step 11 gate. A question still drafted leaves the step open.
8. **Get the release approved, and cut it.** Ask the role that [release.md](../ontology/references/release.md), rule 6, names, and quote its sentence in the manifest (rule 7). Then cut, rebuild the catalog and tag as rules 15, 16 and 19 say, or as "Without a remote" says. Where the project uses pull requests, the change goes through its review ([governance.md](../ontology/references/governance.md), rule 20).
   Done when the approval is quoted in the manifest, the catalog's `verify` passes, and the release is retrievable at its tag or, with no git, its manifest.
9. **Bring the copies in step.** Follow [release.md](../ontology/references/release.md), "Keeping copies in step", which hands the stores to the `ontology-to-lpg` skill's `references/multi-store.md`, "Keeping the stores in step"; a triple store loads with the `rdf-store` skill. A viewer is updated with the `ontology-visualization` skill.
   Done when the drift check reports every store current, and each viewer shows the new release, or you have said there is none.

## When the release has its own update guide

Some releases ship their own guide for changes, with commands that check a request, propose it, apply it and load the stores. If the release has its own update guide, follow it. Its commands do the work of steps 2, 6, 7 and 9; this skill adds the order, the yes before anything is applied, the release approval of step 8, and the refusal procedure.

1. **Read the guide's contents and its conventions, and find the section for this kind of change.** Take every command and option from the guide, as written; this skill gives no command of its own. Read what each command prints: its output says what it found and what to do next.
   Done when you can name the release folder, the filled form, its kind and the guide's section for it.
2. **Check each form with the guide's check.** It changes nothing.
   Done when each check prints the line the guide shows for a complete form, or you have told the person what the check names as missing and stopped.
3. **Propose.** Run the guide's propose step. When it prints an order to apply its proposals in, write the order down.
   Done when it has named each proposal it wrote.
4. **Show the plan, and get a yes,** as in step 5 above, from what the proposals' summaries say.
5. **Apply, one proposal per run, in the printed order.** Run each apply once, without a pipe, so its exit status and last lines are its own. A run can take minutes: wait for it to end, and start no second run beside it. Show the last commit after each run; if you are not sure a run happened, look at the last commit first.
   Done when each apply has printed the success line the guide shows and the last commit names the proposal.
6. **Get the release approved** as step 8 says: ask the role that [release.md](../ontology/references/release.md), rule 6, names, and quote its sentence in the manifest (rule 7). When the guide has its own approval step, use it, and check that it records the approval as rule 7 asks.
   Done when the approval is quoted in the manifest. Until then, load no store and treat the release as a candidate.
7. **Finish as the guide's after-a-change part says:** the full check, the store loads and their checks, and anything it gives people, such as new blank forms, in its order.
   Done when each step ends on the line the guide names for it.

## When a check or a command refuses

A refusal changes nothing; the release is as it was. Do this, in this order:

1. Quote the line that refused, word for word, to the person.
2. Find what it means: the refusal usually names the next step itself. If not, read the rule or the guide section of the step that refused.
3. Tell the person the next step in one or two sentences, and do it only when it is one of the steps above. Anything else (a changed request, a changed rule, a skipped check) is the person's decision: say what you would do and wait.

Get past a refusal only by the steps above. Leave every generated file, Turtle file and released package as the build wrote it, and keep every check in the run, unless a recorded rule or the guide says otherwise for that case and the person agrees.

## Rules at every step

- **Keep secrets out of the conversation.** Name a key when you need to, never its value; print no settings or sign-in file.
- **Keep filled requests, proposals, passwords and local settings outside the released packages and outside any folder the release ships.** Customer inputs stay out of the repository ([governance.md](../ontology/references/governance.md), rule 24).
