# Recorded answers, 2026-12-20: an ontology-validation skill

Copied from the owner's design interview for the ontology skills, which the owner keeps privately with the rest of that design. The agent's questions and recommendations are quoted in full with their list numbers kept. The owner's words are exact. Times are US Central.

## The agent, 20 December 2026

```text
86. Should we preserve the five existing data skills and add four entry points?
Recommendation: Yes. Retain ontology, ontology-change, rdf-store, ontology-to-lpg and ontology-visualization. Add ontology-engineering, ontology-discovery, ontology-validation and ontology-lifecycle. Keep every specialist callable independently. One distribution does not mean every run requires all tools.
```

```text
90. Should ontology-validation be a separately callable companion?
Recommendation: Yes. Reuse existing checks and add typed answer comparisons, named graph and inference profiles where required, consumer replay and a use-specific evidence report. Preserve presence checks for questions that only ask about existence. No independent release authority.
```

The same round asked seven more questions, numbered 87 to 89 and 91 to 94, about the other skills. They are not quoted here because this record does not rely on them.

## The owner, 20 December 2026, 00:45

```text
Approve Round 14 Q86 to Q94 as recommended and update the architecture and graph
```

## The agent, 19 December 2026, Round 8

```text
34. Should each project agree on an acceptance profile before modeling begins?
Recommendation: Yes. Define intended uses, excluded uses, consumers, critical questions, risk, mandatory checks, tolerances and accountable reviewers. Freeze the baseline before evaluation. Changes require review.
```

```text
37. Should discovery and entity resolution be evaluated against unseen, independently reviewed evidence?
Recommendation: Yes. Measure precision and recall by type, false merges, missed matches, missed exceptions and unsupported promotions. Set risk-based thresholds in advance. Investigate each critical failure rather than hiding it in an average.
```

```text
40. Should technical review, domain certification and release authorization be separate decisions?
Recommendation: Yes. Use independent cross-family review for agent-authored technical changes. An authorized domain expert validates meaning and expected answers. The owner or delegate authorizes the exact package and scope. No automated reviewer can substitute for that authority.
```

```text
41. Should readiness be decided per intended use, with hard blockers and tightly controlled exceptions?
Recommendation: Yes. Report blocked, pilot only, ready for authorization or authorized for a named scope. Critical failures, missing mandatory evidence and unresolved material conflicts block the affected use. Only noncritical exceptions may be accepted, with a named owner, mitigation, expiry and retest trigger.
```

The same round asked five more questions, numbered 35, 36, 38, 39 and 42. They are not quoted here because the readiness check does not rely on them.

## The owner, 19 December 2026, 16:16

The first line of the owner's answer. The comments that follow it are about other tools and are left out.

```text
Approve Round 8 Q34 to Q42 as recommended and update the architecture and graph. Comments below:
```

## The owner, 20 December 2026, starting the implementation

Whole sentences from the owner's instruction to begin implementing the first approved ticket. The other sentences name private repositories and records, and are left out.

```text
Begin implementation of my approved ontology engineering skills system.
```

```text
Demonstrate the failing case before implementing the solution. Use the existing upstream tools and preserve backward compatibility. Apply formal verification and CrossHair where relevant.
```
