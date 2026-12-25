# Recorded answers, 2026-12-19: identity and matching

This entry is copied from the owner's design interview for the ontology skills, which the owner keeps privately with the rest of that design. The agent's questions and recommendations are quoted in full with their list numbers kept. The owner's words are exact. Times are US Central.

## The agent, 19 December 2026, Round 6

```text
20. Should we resolve vocabulary meanings separately from matching individual records?
Recommendation: Yes. A match between definitions does not prove that two records describe the same individual, or vice versa.

21. Should every concept or entity type have an identity rule before automatic matching?
Recommendation: Yes. Record the identifying authority, key scope, validity period, disqualifying evidence and review conditions. Names and similarity scores only suggest candidates.

22. Should roles be separate from the entities that hold them?
Recommendation: Yes. Preserve the entity's identity when its role changes. Record the relationship, context and dates where relevant.

24. Should mappings record the strength and kind of correspondence rather than treating every match as identity?
Recommendation: Yes. Distinguish exact, close, broader, narrower, related, distinct and unresolved. Choose a representation appropriate to concepts, classes, properties or individuals.

25. Should identifier changes follow separate rules for renames, splits, mergers and corrections?
Recommendation: Yes. Retain the identifier on a rename. For a material identity change preserve history, predecessor links, dates and impact on consumers. Never silently reuse an old identifier.

26. Should automatic links require a preapproved deterministic rule, with ambiguous or consequential merges held for review?
Recommendation: Yes. Retain source records. Log evidence and rule version, test false matches and missed matches, and support reversal. No model score alone may merge records.
```

## The owner, 19 December 2026, 15:16

> Approve Q20 to Q26 as recommended with the comments below
>
> Q21: isn't this what ontology URI will do?

A further line of the answer asks for the design documents to be updated. The design answers the question on 21 this way: a URI names a thing; it does not decide which records describe that thing. That explanation is the agent's, not a decision of the owner.
