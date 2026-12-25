# Conclusions as of a date

Serves Steps 4 and 6. Read it when someone asks why a claim holds, whether it still holds after a source was withdrawn, or what was known on an earlier day.

Keep the evidence in one ledger, `templates/conclusions.toml`, and let `scripts/conclusions.py` answer from it. The script's docstring explains each field and each answer. The ledger approves nothing: a relationship enters the ontology by its verdict (`promotion.md`), and a rule by its owner's decision.

## Four things to keep apart

| It is | Record it as | It never shows |
| --- | --- | --- |
| What a source says | a statement, origin `source statement` | that the thing happened |
| What was seen | a statement, origin `observed event` or `observed pattern` | that it had to happen |
| What somebody requires or infers | a rule, with its approval | that anyone followed it |
| What follows from the rest | nothing: the tool works it out on each run | anything once its support is gone |

A model's suggestion is a statement too, with origin `model suggestion`. Few predicates should accept that origin as evidence.

## Rules

1. **Define a predicate before its first statement.** Give its direction, the kinds at each end, the evidence it accepts, an example and a counterexample. When both ends are of one kind, choose a counterexample that is the example turned round. *Why:* between two people, only a known pair shows that a statement is backwards.
2. **Give each source its own statement or rule,** also when two sources say the same. Mark a document that repeats another one with `copy_of`. *Why:* a conclusion must survive the loss of one source, and only when the other one is independent.
3. **Keep how a claim was obtained apart from its review.** `origin` and `method` say how; `verdict` says whether it was accepted. Only APPROVE and STAND count.
4. **Keep the time it holds apart from the day the ledger learned it.** `from` and `until` are the first; `recorded` is the second. When a source gives no start, write `from = 'unknown'` and ask; do not use the date of the document.
5. **Record a condition; do not drop it.** A condition goes in the rule's `if`, an exception in `[[rule.exception]]`, and a role, place or branch in `context`. When you looked for exceptions and found none, say who looked and where in `no_exceptions`. *Why:* a rule that lost its condition applies to everything.
6. **An exception applies only with evidence.** Without any, the rule counts and the report lists the exception as open. Look for the evidence, or cover it with a completeness entry.
7. **No evidence means unknown.** It means no only where a completeness entry says that a named source would show it, for a predicate, a period and, where needed, one subject.
8. **Never let the later rule win by its date.** Two rules that disagree leave the answer unresolved until the person who may decide names the earlier rule in `overrides`. A new version of the same rule does replace the old one. It names in `drops` each exception of any earlier version that it leaves out, also one that a version between them dropped. Add new rules at the end: their order says which one is the later.
9. **An obligation is no evidence of a fact.** That a loan needs two approvals does not show that it had them, and neither does the lack of an obligation. How often something happens shows no obligation, and one event after another shows no cause. The tool refuses these. An observed pattern may still support a fact that an approved rule rests on. The tool then lists the pattern with the obligation or cause, also when the pattern stands behind a no or an exception, so that a person checks where the rules came from.
10. **Only add.** Take an entry back with a withdrawal and its reason. *Why:* the answer that people acted on in February must still be there in March.

## Working order

1. Copy the template. Write the predicates with the owner, then the sources, statements and rules, each with the place where it was read.
2. Write each competency question as a `question`, with the answer the owner expects in `expect`. Add one whose answer must not be `supported`: a case that the exception covers, or a loan that the rule leaves out.
3. Run the tool. Take each line of `to_review` to the person who can settle it.
4. Before you withdraw a source, look at `needs` in the report. It names the sources without which the answer would change, also for an unresolved or unknown answer. An empty list means that no single source decides it.
5. After each change run again with `--previous` and keep the accepted report. The lines that say an answer changed are the conclusions to take back or correct where they were used.

**Done when:** each question has the answer its owner expects, `to_review` is empty or each line has an owner and a trigger, and the accepted report is kept for the next comparison.

The ledger is project evidence and no part of a release (`foundations.md`, policy 2). It repeats what restricted sources say, so keep it and its reports where those sources may be read.

## What the tool cannot tell

- It does not know whether a source is right or whether its passage says what the statement claims. `ontology-discovery` can check a quotation.
- It finds no exception that nobody wrote down. It refuses a rule that says nothing about exceptions, and a new version that drops one without saying so.
- It refuses a statement written backwards when the ends are of different kinds or the pair is the counterexample. Another backwards pair of one kind passes, unless a source also states the right direction.
- It says unknown, not absent, when a statement that waits for a verdict might change the answer. In rare cases a closer look would show that it can not.
- It looks at each part of a rule by itself. When two unresolved parts could never hold together, the answer stays unresolved, and a person settles the disagreement first.
- When a rule fails on a `?name` that the question does not fix, `needs` can name a source that no step shows.
- It compares no amounts or units. Give a thing its size class first, by a statement with the amount in `where`.
- Rules may not form a circle. For a transitive relationship use a reasoner (`quality.md`, "Reasoner and datatype checks").
- `known` covers what the ledger had recorded by that day, which can be later than the day a person knew it.
