# Measuring an extraction before anyone relies on it

Status: Decided  
Date: 2026-12-23  
Answers: [2026-12-21-ontology-spend-limits-answers.md](2026-12-21-ontology-spend-limits-answers.md)

## Context

`extract.py` finds candidate terms, claims and exceptions with phrases that a steward approved, and `compare_routes.py` chooses between routes from measurements. Nothing measured an extraction. A person typed the number of missed exceptions into the metering file by hand, so a route could qualify although nobody had looked for what it missed.

The owner had approved comparing routes on held-out tasks from two unrelated domains, with missed exceptions, exact answers, unsupported claims, time, reviewer effort and cost. The answers file quotes this.

## Decision

The design below is the agent's, made under a standing delegation from the owner for this work; the owner can reverse it.

- **A key written by somebody else.** `score.py` compares the candidates with a key that lists every term, claim and exception of one document. It refuses a key whose writer also approved the patterns.
- **An exception counts as covered only when one candidate holds all its words.** A candidate cut short may have lost the limit. Each candidate counts for one answer, so one as long as the document cannot hide what was missed.
- **The candidates are replayed first.** A report whose items are not in the file, or lie in restricted lines, gets no score.
- **Answers in restricted lines are counted apart** and never shown, because extraction may not read them.
- **A missed critical exception rejects the attempt.** Every other bar stays in the routes file, where the owner sets it.

## Consequences

- In a first trial on documents they had not seen, the rules missed exceptions whose wording no pattern listed. The trial's documents and key stay out of this repository, so that nobody fits patterns to them, and so its figures are not given as facts here. The skill now tells the agent to read all permitted text for exceptions, also where nothing was found.
- The patterns were not improved on these documents, because a score on documents that patterns were adjusted to says nothing about new ones. Better patterns need new documents and a new key.
- Trained spaCy models, other local models and hosted models are not measured. They need a tool that writes the same candidates format, and hosted ones the owner's approval for the cost.
