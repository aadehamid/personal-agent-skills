# Delivering a release beside the copy in use

Status: Decided  
Date: 2026-12-22  
Answers: [2026-12-22-rdf-delivery-answers.md](2026-12-22-rdf-delivery-answers.md)

## Context

`rdfstore.py roundtrip` proves that a store holds a release without loss. It asks no question of the store, records no version or load time, and refuses a dataset that already holds data, so a second release has no way in. In a trial on Fuseki, a loader lost one of two named graphs. The one question asked still got the right answer, and nothing showed the loss.

The owner had approved the agent's recommendations on testing the real consumer path with recovery, on choosing channels for each use, on a contract for each consumer, on explicit unavailable or stale states, and on one contract for every delivery skill. The answers file quotes them.

## Decision

The design below is the agent's, made under a standing delegation from the owner for this work; the owner can reverse it.

- **A new script, `deliver.py`, on top of `rdfstore.py`.** The round trip stays as it is, for people who need only that.
- **Two slots and a record.** A release is loaded into the dataset that is not in use. A small file names the current copy, and changes only after every check passes. A failed load therefore needs no repair: the earlier copy was never touched, and it is checked again.
- **Four checks, each by itself:** graph names, datatypes, triples and answers. One that passes never covers for one that fails.
- **The store answers the questions.** The question files are those of the `ontology-validation` skill, and its checker judges the answers. `check_answer.py` got one optional argument for this: where the rows come from.
- **The release files must give the expected answers first.** Otherwise no store is written to.
- **Four states for a consumer:** current, stale, damaged and unavailable. The delivery file says whether a consumer stops or reads the files when the copy is not current. `status` needs only the record.
- **Files alone are a full channel.** `ask` runs the same questions with no store.
- **Writing to a slot needs proof that it is not the dataset in use:** both answered at one time and held different data. The record keeps that proof as soon as it is found, so that a failed load or two slots with one release do not block the next one. Without proof, an operator can say so with `--apart`. Emptying a slot also needs `--clear`.
- **A copy is stale when the delivery file changes,** also when only a file, a question or a term did. The copy was not checked for the new ones.

## Consequences

- A delivery needs room for two copies.
- A slot must have a SPARQL query, update and data address. Databricks keeps its own staging table.
- `status` exports the whole copy, so it takes as long as an export.
- A consumer has to read the slot's address from the record. The tool does not redirect traffic.
- Two loads at once are not supported.

## Alternatives considered

- **Replace the data in place and restore it on failure.** Consumers would read a partial copy until the restore finished, and the restore could fail too.
- **Keep both releases in one dataset under other graph names.** The graph names are part of what is promised.
- **Ask the questions of the exported copy.** This would test the export and leave the store's own query service untested.
