# Recorded answers, 2026-12-21: holding ontology work within spending limits

Copied from the owner's design interview for the ontology skills, which the owner keeps privately with the rest of that design. The agent's questions and recommendations are quoted in full with their list numbers kept. The owner's words are exact. Times are US Central.

## The agent, 20 December 2026, Round 12

```text
69. Should the system use deterministic tools before asking a model?
Recommendation: Yes. Use parsers, queries, reasoners and validators for work with explicit rules. Use models for interpretation and proposals. A model cannot waive a failed check or approve its own proposal.
```

```text
70. Should routing depend on the task and data policy rather than a fixed model for each skill?
Recommendation: Yes. First exclude destinations that lack permission, locality, capability or validation. Then choose the least costly route that meets the task’s quality and latency requirements. Pin the actual tool, model and policy versions. Stop if no route qualifies.
```

```text
72. Should the coordinator run independent work concurrently?
Recommendation: Yes, within explicit limits on workers, rate and spend. Isolate outputs, reconcile conflicts before integration and serialize authoritative writes. Calling a skill does not itself authorize spawning another agent.
```

```text
74. How should the system control paid work?
Recommendation: Require explicit authorization and a ceiling per run and stage. Reserve funds before parallel calls, count retries and cap time and calls. Pause before exceeding a limit or when cost cannot be bounded. Save progress and ask before increasing the ceiling.
```

```text
75. What should happen when a tool or provider fails?
Recommendation: Retry only transient failures within a fixed limit. Check whether a side effect already occurred before retrying. Use only an authorized, tested alternative that meets the same restrictions. Otherwise stop the affected branch and explain how to resume.
```

```text
76. How should we decide whether a routing policy is better?
Recommendation: Compare with a baseline on held-out tasks in two unrelated domains. Measure missed exceptions, exact answers, unsupported claims, elapsed time, reviewer effort and cost per accepted result. Include rejected work and retries. Reject savings that compromise required quality, privacy or approval controls.
```

The same round asked three more questions, numbered 68, 71 and 73, about planning, escalation and reuse. They are not quoted here because this record does not rely on them.

## The owner, 20 December 2026, 00:12

```text
Approve Round 12 Q68 to Q76 as recommended and update the architecture and graph
```
