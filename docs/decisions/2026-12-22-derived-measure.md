# Calculating a derived measure again

Status: Decided  
Date: 2026-12-22  
Answers: [2026-12-22-derived-measure-answers.md](2026-12-22-derived-measure-answers.md)

## Context

A calculated figure that is stored in a graph does not change when its sources do. In a trial on Neo4j, a credit and a wrong unit each changed the right answer. The stored figure stayed, and every check passed, because each compared the figure with itself.

The owner had approved the agent's recommendations that a measure is linked to its accountable formula, grain, units, filters, joins, source and owner, that results are validated against the approved computation, that derived conclusions are recomputed when their evidence changes while historical answers are kept, and that the time a change took effect is kept apart from the time it was recorded. The answers file quotes them.

## Decision

The design below is the agent's, made under a standing delegation from the owner for this work; the owner can reverse it.

- **A new script, `measure.py`, beside `replay.py`.** It calculates from the source entries and never starts from the stored figure.
- **The ontology is the authority for the formula and the unit.** The measure file quotes both. When they differ, or when the ontology holds two, no figure is given.
- **A cutoff is applied to the sources before any query runs.** Of each record, only the last entry known at the cutoff remains, for joined data such as rates as well.
- **SPARQL joins and filters, and the script does the arithmetic.** The arithmetic is exact. A second, short query names the entries that must count, so a join that multiplies or drops entries is found.
- **Units convert only by declared factors.**
- **Rounding happens once, at the end, by a declared rule with a reason.** The record holds the exact number too.
- **Every run reproduces the approved figures at their own cutoffs.** At least one approved set is required.
- **An earlier calculation is current, superseded or stale.** It is stale when its basis changed at its own cutoff. It is superseded when it was right and later entries change it.
- **A calculation is identified by what it used,** and not by the time or the files. That includes each entry's record and recorded time, and each value with its datatype. A new export that changes none of its entries leaves it current.

## Consequences

- A source must keep corrections as new entries with the time of recording. A source that overwrites its entries cannot be asked what was known earlier.
- Somebody has to write two queries and quote the formula's text.
- The script cannot prove that the arithmetic says what the formula's text says. The approved figures test it.
- The record holds source values. It is readable by its owner only and is refused inside a Git working tree.

## Alternatives considered

- **Let one SPARQL query do the whole calculation.** A join that counts an entry twice, a missing unit and an inexact division would then stay hidden in one number.
- **Mark every figure stale when a source file changes.** Each new export would withdraw figures that nothing had changed.
- **Read the recorded times inside the query.** Each author would have to repeat that logic for every join. A filter on a corrected value would bring back the older entry.
