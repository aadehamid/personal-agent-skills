# Recorded answers, 2026-12-19 and 2026-12-20: approval and release

This entry is copied from the owner's design interview for the ontology skills, which the owner keeps privately with the rest of that design. The agent's questions and recommendations are quoted in full with their list numbers kept. The owner's words are exact. Times are US Central.

## The agent, 19 December 2026, Round 8

```text
40. Should technical review, domain certification and release authorization be separate decisions?
Recommendation: Yes. Use independent cross-family review for agent-authored technical changes. An authorized domain expert validates meaning and expected answers. The owner or delegate authorizes the exact package and scope. No automated reviewer can substitute for that authority.

41. Should readiness be decided per intended use, with hard blockers and tightly controlled exceptions?
Recommendation: Yes. Report blocked, pilot only, ready for authorization or authorized for a named scope. Critical failures, missing mandatory evidence and unresolved material conflicts block the affected use. Only noncritical exceptions may be accepted, with a named owner, mitigation, expiry and retest trigger.

42. Should certification be rechecked when a material dependency changes?
Recommendation: Yes. Keep a versioned evidence bundle with artifact identity, inputs, test results, limitations, approvals and recovery evidence. Invalidate affected claims on material changes and rerun dependent checks. Use the full suite when the impact cannot be bounded.
```

## The owner, 19 December 2026, 16:16

> Approve Round 8 Q34 to Q42 as recommended and update the architecture and graph. Comments below:

The comments that follow are about other tools and are left out.

## The agent, 20 December 2026, Round 14

```text
89. Should ontology remain responsible for construction and first release?
Recommendation: Yes. Extend its existing templates and gates instead of creating separate identity, taxonomy, mapping or publishing skills. Keep existing projects readable. Support new records with explicit versioning and tested migration, not silent conversion.
```

## The owner, 20 December 2026, 00:45

> Approve Round 14 Q86 to Q94 as recommended and update the architecture and graph
