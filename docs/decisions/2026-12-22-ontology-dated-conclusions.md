# Explaining a conclusion as of a date

Status: Decided  
Date: 2026-12-22  
Answers: [2026-12-22-ontology-dated-conclusions-answers.md](2026-12-22-ontology-dated-conclusions-answers.md)

## Context

The ontology skill records a verdict for each relationship. It had no way to show what a conclusion rests on. With one triple for each claim, two sources that say the same leave one triple, so withdrawing one of them removes a claim that the other still supports. Nothing says what was known before the withdrawal, and a statement written backwards is accepted like any other.

On 19 December the owner approved the agent's recommendations on relationships, rules and history. The answers file quotes them.

## Decision

The design below is the agent's, made under a standing delegation from the owner for this work; the owner can reverse it.

- **`ontology/scripts/conclusions.py` answers questions from one ledger.** It holds sources, predicates, statements, rules, completeness entries and withdrawals. Entries are only added. No conclusion is stored: each run works it out again.
- **Each question names two days:** the day it asks about, and the day of the knowledge used. The tool answers with what was known then and with everything recorded now.
- **There are five answers:** supported, contradicted, absent, unresolved and unknown. Missing evidence gives unknown. Only a completeness entry, with a source, a predicate and a period, turns it into absent, and only when no statement that waits for a verdict could change that.
- **Statements and rules stay apart in the explanation.** Each step says whether a source states it, somebody observed it, or a rule infers it, and from what. It also shows what settled each premise and exception, and what did not count.
- **A predicate is defined first,** with its direction, the kinds at its ends, the evidence it accepts, an example and a counterexample. A statement, rule or question written backwards is refused when the kinds or the counterexample show it. A rule that would conclude the counterexample concludes nothing there, and the report lists it.
- **A rule names its exceptions or says who looked for them.** A new version must name each exception of any earlier version that it leaves out. Repeating the name costs a line, and each version then shows all that it leaves out. An exception blocks its rule only with evidence. When nobody has ruled it out, the rule counts and the report says so.
- **Two rules that disagree stay unresolved** unless one names the other in a list of rules it goes before. While the one that goes before waits, the other waits too. A later date gives no precedence, and no rule goes before evidence.
- **An obligation supports no fact and no cause, and facts alone support no cause.** An observed pattern is no evidence for an obligation or a cause. It may support a fact that an approved rule rests on, because a person approved that rule. The report then lists the pattern with the conclusion for review.
- **Each part of a rule is judged by itself.** Two unresolved parts that could never hold together still leave the answer unresolved. Trying every way to settle every disagreement would take time that grows exponentially, and the simpler rule only ever claims less.
- **The rules may not form a circle on any day,** also on a day that no question asks about. This keeps each answer finite and easy to explain. A reasoner covers transitive meaning.
- **A later run is compared with an earlier report.** The tool refuses a ledger in which an earlier entry changed or disappeared, or a new one is dated before the last day that report knew. The report's digest shows an accidental edit. It does not stop somebody who rewrites the report and its digest, so earlier reports belong in version control.
- The rule for an answer is a pure function, confirmed with CrossHair and tested on every combination of its inputs.

## Consequences

- An answer depends on what is in the ledger. The tool cannot tell whether a source is right, or whether an exception is missing that nobody wrote down.
- A backwards statement between two things of one kind is caught only by the counterexample, by a source that states the right direction, or by the answer agreed before.
- Amounts and units are not compared. A size class carries them.
- The ledger repeats what its sources say. It is project evidence and no part of a release.

## Alternatives considered

- **Store each conclusion with its sources and delete it when they go.** The stored copy and the evidence can drift apart, and the earlier answer is lost.
- **Named graphs, one for each source, with a SPARQL query.** This keeps the sources apart. The dates, exceptions, precedence and history would still need the same rules, spread over queries that are harder to test.
- **Let the newest rule win.** It applies a rule to days before it started and hides a conflict that a person should settle.
- **Block a rule until each exception is ruled out.** Most conclusions would then be unknown for want of evidence that nobody collects. Listing the open exception keeps the answer and shows the gap.
