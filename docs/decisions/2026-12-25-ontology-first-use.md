# A new ontology project can try draft questions and search public vocabularies

Status: Decided; how it is carried out is the agent's, Proposed  
Date: 2026-12-25  
Answers: [2026-12-25-ontology-first-use-answers.md](2026-12-25-ontology-first-use-answers.md)

## Context

This is the agent's account. Two agents each started a made-up ontology with the installed skills ([issue 279](https://github.com/aadehamid/personal-agent-skills/issues/279)). One recorded all its searches for existing vocabularies as not run, because the route listed no permission to go online. Both ran their first query with a library of their own, because `run_regression.py` refused a drafted question that lists a query.

## Decision

> A new project should be able to try out draft questions and should not need my permission to search public vocabulary

This changes one rule of [2026-12-21-ontology-request-routing.md](2026-12-21-ontology-request-routing.md): network fetches need their own grant. They still do, except this search in new work.

## How it is carried out

- **Search.** The route of new work prints one `STANDING` permission: search public vocabularies online, and read the definitions and licences they publish. It is no action, so the rules for grants are unchanged, and a route that stops prints none. The agent sends only the general term, never text from a source or a name that a source restricts. An owner who says to stay offline is obeyed, and each search is recorded as not run.
- **Draft questions.** A drafted row of `expected.csv` may list query files. `run_regression.py` runs them and prints up to ten rows of each as `DRAFT`. A draft never passes, never fails and never changes the exit code. A draft that calls another server is refused, like any other query, and a draft runs only when its name is that of a query file in the query folder.

## Limits

The instruction about what to send binds the agent; no program checks the search terms. Searches made for a review, a change or an incident still need a `network` grant.

## Alternatives considered

- **Give new work the `network` action.** Shorter, but it would allow every fetch.
- **A separate script for drafts.** It would repeat the checks that keep a query from calling another server.
