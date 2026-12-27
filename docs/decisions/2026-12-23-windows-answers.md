# Recorded answers, 2026-12-23: Windows

The owner's words are exact; words about other subjects in the same message are left out, and square brackets mark a changed word.

## While the tools for reading documents were being chosen

> by the way whatever tools we pick must run on Windows.

## Question

Several ontology scripts lock files in a way that Windows does not have, and no test has run there. Shall I open a piece of work to make all ontology scripts run on Windows, with their tests in CI?

> yes, open the [piece of work] for the Windows work

## Answer of 26 December 2026, on reported problems

The agent had reproduced three problems that a project reported in the request intake of ontology-engineering, and had described a fix for each. The third was the different treatment of drive paths. The agent asked:

> Do you approve fixing all three problems in the skills repository through pull requests, including that stop, and merging them once the checks and reviews pass?

"That stop" belongs to another of the three problems and has no part in this one. The owner answered:

> please you have my approval to always fix issues reported. Switch the repo public if needed to ensure CI works
