# Recorded answers, 2026-12-19 and 2026-12-20: changes that nobody reported

This entry is copied from the owner's design interview for the ontology skills, which the owner keeps privately with the rest of that design. The agent's questions and recommendations are quoted in full with their list numbers kept. The owner's words are exact.

## The agent, 19 December 2026, Round 9

```text
50. Should detected drift trigger an impact assessment rather than an automatic rewrite?
Recommendation: Yes. Compare approved baselines with sources, deployed packages and observed behavior. Identify affected consumers, contain material failures, route changes through review and retain evidence of resolution.
```

## The owner, 19 December 2026

> Approve Round 9 Q43 to Q50 as recommended and update the architecture and graph. Comments below

The comments that follow are about other subjects and are left out.

## The agent, 20 December 2026, Round 13

```text
77. Who remains accountable after release?
Recommendation: Give every supported module a named steward, deputy, evidence owner and escalation path. Pair each supported use with an accountable consumer owner. Record review intervals and response deadlines by risk. Escalate gaps in ownership rather than silently extending support.

78. How should the system detect missed changes?
Recommendation: Register authoritative sources, versions, owners and expected update patterns. Combine change notifications with scheduled reconciliation and manual reports. Track last successful verification separately from the last detected change. A failed check is not evidence that nothing changed.

79. When should a signal become a maintenance case?
Recommendation: Group related signals in one traceable case. Preserve each source and timestamp. Triage by authority, evidence, effective date, affected decisions and severity. Assign a deadline and decide whether to dismiss with reasons, investigate, contain or open a governed change. Do not edit approved knowledge on detection.

80. When should an affected use be restricted?
Recommendation: Trace evidence through definitions, rules, mappings and derived answers to consumers. Apply preapproved containment rules to the smallest demonstrably safe scope. If the affected boundary is uncertain, widen investigation and protection. Preserve historical access where permitted. Require evidence and accountable approval before restoring use.
```

## The owner, 20 December 2026

> Approve Round 13 Q77 to Q85 as recommended and update the architecture and graph

## The agent, 20 December 2026, Round 14

```text
91. Should lifecycle and change management remain separate?
Recommendation: Yes. Lifecycle owns monitoring, cases, containment, retirement and proof of recovery. Only an authorized change goes to ontology-change, which owns candidate construction from a release, migration and rollout. Return deployment evidence for case closure.
```

## The owner, 20 December 2026, later

> Approve Round 14 Q86 to Q94 as recommended and update the architecture and graph
