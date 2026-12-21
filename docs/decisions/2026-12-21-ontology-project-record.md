# A portable ontology project record

Status: Decided  
Date: 2026-12-21  
Answers: [2026-12-21-ontology-project-record-answers.md](2026-12-21-ontology-project-record-answers.md)

## Context

Ontology work stops and starts: a session ends, an agent changes, a project moves to another machine. Until now the state of a project lived in the conversation that produced it and, where a project used one, in a memory store such as the relate-project-memory skill's graph. Neither can be checked against the files: a memory note that says the next action is ready stays in the store after a source changes under it, and a new agent has no way to tell.

The owner's design interview for the ontology skills settled how a project keeps its state, on 19 December 2026. The answers file quotes the questions and the owner's words. The 2026-12-20 ontology-validation decision quotes the approval of an ontology-engineering entry point, Q86.

## Decision

The owner approved Round 2, which holds question 3, as recommended:

> Yes, agree with all four recommendations (Q2 through Q5)

3. Should each project keep a versioned record that any agent can read without the original conversation?

> Yes. Record completed checks, open questions, decisions, artifact locations and the next action. Link to authoritative files rather than copying their contents.

The owner approved Round 3, which holds questions 6 and 9, as recommended:

> I agree with all of your recommendations.

6. Should project memory, document evidence, approved definitions and operational facts have separate authority even when they share storage?

> Yes. Keep four logical roles, not four mandatory databases. Memory points to decisions and cannot override them.

9. Should Relate be the default memory option but not a prerequisite for resuming a project?

> Yes. The versioned project record must suffice when the graph is unavailable.

Asked "Would you prefer Option A or Option B?", with Option B "Keep the graph in the Home Repo, logically separated" and the recommendation "I would choose Option B for developing the reusable ontology skills, and separate graphs for each consuming ontology project", the owner answered:

> option B

## Alternatives considered

These are the agent's summary, not the owner's words.

- **Resume from the memory store.** Richer recall, but question 9 rules out requiring it, and nothing in a store says whether the files it describes have changed since.
- **Copy each decision and result into the record.** One file to read, but question 3 says to link rather than copy, and a copy drifts from its source without any check noticing.
- **Trust the record without hashing.** Simpler, but a record written before a source changed would still report its checks as current.

## Evidence

- The answers file holds the questions, the recommendations and the owner's words. Comments in the 14:14 answer on questions 4 and 5 are about other work; the answers file leaves them out.
- How the skill carries this out is the agent's design, made under a standing delegation from the owner for this work; the owner can reverse it. The ontology-engineering skill keeps a project record, `project.toml`, and `scripts/resume.py` reads it on any host with the Python standard library alone. Each file is listed once, by relative path and sha256, in one of the four roles of question 6: evidence, definitions, instances or memory. A memory entry is a locator only, so the record never relies on it: it cannot be a check input, an approval subject or a decision's evidence. A check records the digest of each input it ran on and the run of each check it ran after, so a changed or missing file, or an upstream check run again with other inputs or another result, makes it and everything downstream stale. An accepted decision records the digest of each piece of evidence it was made on, and is flagged for its decider's review when one changes. An approval records the digest approved and one intended use. A memory summary can be checked against the records; the report lists each disagreement and the records' value wins.
