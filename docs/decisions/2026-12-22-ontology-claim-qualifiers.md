# Keeping what limits a claim

Status: Decided  
Date: 2026-12-22  
Answers: [2026-12-22-ontology-dated-conclusions-answers.md](2026-12-22-ontology-dated-conclusions-answers.md), questions 29, 32 and 48

## Context

Discovery finds sentences that state a claim and checks the words that a draft quotes. Neither step says what limits the claim. A person can quote "a loan needs two approvals" from a sentence that goes on with "unless the board waives it", and every check passes. An expired rule and its successor look equally valid, and "3/4/2026" is read by whoever looks first.

On 19 December the owner approved keeping every qualifier that can change an answer, recording effective dates and exceptions, and keeping effective time apart from recorded time. The answers file quotes the questions and the owner's words.

## Decision

The design below is the agent's, made under a standing delegation from the owner for this work; the owner can reverse it.

- **`ontology-discovery/scripts/qualifiers.py` lists what limits each claim:** its force, negation, conditions, exceptions, amounts and dates, each at its place in the original file.
- **It looks for words that a person approved,** in `templates/cues.toml`. It needs only Python's standard library, so it works without spaCy and without a network.
- **A longer phrase counts instead of a shorter one inside it.** "Must not" is one prohibition, and no obligation beside a "not".
- **It reads the whole sentence around a quotation,** and lists what the claim's own words leave out.
- **A date keeps one of four roles:** effective from, effective until, recorded, or available as evidence. A date with two readings, or without a role, a year or a day, has none until a person gives it.
- **What the words do not settle stays unresolved.** The report says who can settle it. A trained parser could help with what a "not" negates, and with where a clause ends or which statement it limits. The other points need a person.
- **A limit outside the claim's sentence is shown and not attached.** When it stands in the same section or in a heading above, the claim is unresolved until a person decides.
- **Finding no limit is reported as just that,** never as "holds without conditions".
- **Two claims are compared by their limits.** The tool says what differs and whether each claim's own dates cover a day. It never says that two claims mean the same.
- Restricted lines are never read. The report says when withheld text stands next to a claim, because it may hold the exception.

## Consequences

- The result is as good as the approved words. A limit worded in another way is missed, so a person still reads the source.
- Many sentences with a "not" or with several clauses stay unresolved. That is more work for a person, and it is the point where a rule can lose its meaning.
- A condition that a person worded anew counts as present. Whether it says the same is for the reviewer.

## Alternatives considered

- **A trained spaCy pipeline that parses each sentence.** It needs a model download, which the owner has not approved, and its errors look like answers. The report lists the points it could help with, so it can be added later and compared.
- **Let a language model name the qualifiers.** It works on more wordings. It also needs a model call for each document, and the same input can give another answer.
- **More patterns in `extract.py`.** That tool finds whole sentences and needs spaCy. The places inside a sentence, the roles of dates and the comparison would have changed most of it.
