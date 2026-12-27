# Recorded answers, 2026-12-19: relationships, rules and history

This entry is copied from the owner's design interview for the ontology skills, which the owner keeps privately with the rest of that design. The agent's questions and recommendations are quoted in full with their list numbers kept. The owner's words are exact. Times are US Central.

## The agent, 19 December 2026, Round 7

```text
27. Should we record how a claim was obtained separately from whether it was approved?
Recommendation: Yes. Distinguish source statements, observed data patterns, model suggestions and formal derivations. Record the extraction method separately. Preserve the existing APPROVE, STAND and HOLD verdicts.

28. Should each relationship have a testable definition before we accept instances of it?
Recommendation: Yes. Specify direction, permitted endpoint types, scope, required evidence, examples and counterexamples. Do not infer causality from sequence or obligation from frequency.

29. Should a relationship retain every qualifier that can change an answer?
Recommendation: Yes. Preserve time, role, location, units, limits and conditions where relevant. Use a simple link only when it preserves meaning. Give events or agreements their own identity when they have an independent lifecycle.

30. Should the system separate definitions, data checks, policy rules and observed events?
Recommendation: Yes. Keep formal meaning, data validation, operational decisions and evidence of actual events distinct. Link them to the same requirement where appropriate.

31. Should missing evidence remain unknown unless a specific completeness rule permits a negative conclusion?
Recommendation: Yes. Define completeness per source, scope and time window. A missing required field can fail validation without proving that an event did not occur.

32. Should exceptions and rule conflicts be resolved by explicit scope, authority and precedence?
Recommendation: Yes. Record effective dates, priority and exceptions. Require evidence that an exception applies. Escalate an unresolved conflict rather than silently choosing the latest rule.

33. Should derived conclusions be reproducible and withdrawn when their last valid support disappears?
Recommendation: Yes. Retain premises, rule or axiom version, scope and derivation settings. Recompute affected conclusions after changes. Preserve independent support and historical answers. Test reversal and counterexamples.
```

## The owner, 19 December 2026, 15:41

> Approve Round 7 Q27 to Q33 as recommended and update the architecture and graph

## The agent, 19 December 2026, Round 9

```text
48. Should we distinguish when a change took effect from when we learned or published it?
Recommendation: Yes. Preserve effective time and recorded time separately from release version. Support both as-known-then and corrected historical answers, with explicit time semantics for each question.
```

## The owner, 19 December 2026, 16:42

> Approve Round 9 Q43 to Q50 as recommended and update the architecture and graph. Comments below

The comments concern other questions of that round, on change intake and on the register of consumers. They are not copied here.

## The owner, 26 December 2026, on reported problems

The agent had asked for approval to fix three problems that a project reported in the request intake of ontology-engineering. The owner answered:

> please you have my approval to always fix issues reported. Switch the repo public if needed to ensure CI works

The report on words that nobody has approved came later the same day. The agent acts on it under "always fix issues reported".
