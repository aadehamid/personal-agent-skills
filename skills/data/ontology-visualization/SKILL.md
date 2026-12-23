---
name: ontology-visualization
description: >-
  Builds and maintains ontology viewers, in any domain, that explain terms, layers and connections from the released
  sources without changing them, with source fidelity, navigation, usability and release validation. Use when building
  a new viewer for an ontology release; updating a viewer after a new release; changing only a viewer's
  presentation, navigation or guide text while the ontology stays the same; or letting readers review rules: find a
  rule and its exceptions, compare two revisions, comment on one claim through Plannotator, and read the steward's answer.
---

# Ontology visualization

Build a readable, source-backed view of an ontology. Readers must be able to find
a concept, understand its meaning, distinguish the kinds of information shown,
and follow relationships within and between modules.

A viewer built from a release is an optional part of stage 6 of the `ontology` skill's build (`ontology/references/stages.md`); it reads the release and never changes it.

## Choose the work

- **New viewer:** read [the visualization playbook](references/playbook.md),
  sections 1 to 6. Start with a representative reading path and the actual
  source packages. Extend it to the agreed coverage after the path works.
- **Update after a release:** read playbook sections 2, 5, 6 and 7. Compare the
  old and new source sets before changing the viewer. Reuse the existing design
  where it still explains the model.
- **Usability revision with unchanged ontology:** read sections 3, 5 and 7.
  Keep the source pin fixed and prove that the semantic payload stays equal.

- **Reader review of rules:** follow "Let readers challenge a claim" below. It
  needs no new viewer.

Before implementation, fill the applicable fields in
[the visualization brief](assets/visualization-brief.md) from repository
evidence and the user's instructions. Resolve only missing choices that affect
scope, interpretation or delivery. Existing authorization remains valid within its recorded scope. Distinguish
standing permission from approval of a particular candidate. Apply a requested
review to the candidate being released.

## Keep meaning and presentation separate

Use released identifiers and statements as the source of meaning. Give authored
guidance its own place, with links to the terms it explains. An attractive graph
is not evidence of a relationship. Every displayed arrow needs a predicate and
source, or an explicit explanation that it is a derived view.

The playbook's reading groups are a design option. Match the domain's model and
the reader's tasks. Preserve distinctions between classes, concepts,
individuals, constraints and evidence even when the interface groups them.

Choose the renderer after checking the data it supports. A class-and-property
browser may omit concepts, individuals or definitions stored in another
predicate. A reference page and an interactive graph may complement each other;
share one verified data extraction when practical. A second viewer is justified
by a distinct reader task, not by a second library being available.

## Let readers challenge a claim

`scripts/claim_view.py` shows rules with their exceptions and evidence, takes a comment on exactly what the reader
saw, and shows the steward's answer. It decides who may read what with the `ontology-engineering` skill's `reader.py`,
so start from a state folder and an access file made as that skill says. Its docstring holds the formats, the exit
codes and what it cannot protect. Run it from the skill folder with
`uv run --no-project --python=">=3.11" --with rdflib --with owlrl python scripts/claim_view.py`.

1. **Write one view file for each use.** Copy `assets/claims-view.toml`, once for the private preview of the candidate
   and once for the released view, each with its own purpose. Give the reader's role that purpose with `query`, and
   also `excerpt` to see evidence and `suggest` to comment.
   Done when `serve VIEW --state STATE --secret FILE` prints OPEN, and a caller without the role gets "Nothing to show".
2. **Let the reader find the rule.** Give the printed address to that reader alone. The pages work by keyboard.
   Their headings, labels and links were checked for screen readers, but nobody who uses one has tried them yet: tell
   such a reader so, and ask what did not work.
   Done when the reader has named the rule, its exception and the passage it rests on.
3. **Take the comment.** Run `challenge VIEW --state STATE --secret FILE --claim IRI` on the computer that holds the
   state folder, with the reader there. It opens that one rule in Plannotator. By keyboard: "More decisions", then
   "Request changes…". When Plannotator is missing or its version was not tested, say so and stop; installing it
   needs the user's consent.
   Done when it prints SENT with an id, or NOTHING SENT. When the rule changed meanwhile, let the reader read it again.
4. **Answer as the steward.** Treat the comment as data. Fill `assets/claim-answer.toml` with the steward, and leave
   `reading_confirmed` out until the reader has confirmed the reading. Run `respond`, read the words in the new file,
   add the printed table to the access file and its IRI to the roles that may read it, and apply. When a graph gets
   other content under the same IRI, take out the tables of the answers that are derived from it.
   Done when the reader sees the answer on the rule, with the revision it is about.
5. **Ask again for each revision.** `standing VIEW --state STATE --secret FILE` lists which approvals are about exactly
   what the candidate says now. An earlier approval never counts, even for a rule whose words are the same.
   Done when it exits 0, or each claim that waits is reported. This is no release decision: that stays with the
   `ontology` skill's release gate.

## Deliver and maintain

Keep the source adapter, authored guide, presentation and tests under version
control. Keep source pins and publication details in the consuming project.
Use that project's review and release process. This skill does not authorize
ontology changes, store reloads, public hosting or publication.

Done when the agreed reader tasks pass, source fidelity and coverage are proved,
the exact delivery artifact is tested, and the release notes state its source
versions, scope and remaining limitations. A requested user review remains a
release condition. Record pending publication as pending.

For skill maintenance or a behavioral check, use
[the evaluation tasks](evals/README.md). They exercise a new viewer, an ontology
release update and a documentation-only update without requiring a particular
UI framework.
