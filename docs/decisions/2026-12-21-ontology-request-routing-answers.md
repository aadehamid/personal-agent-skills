# Recorded answers, 2026-12-21: routing an ontology request

Copied from the owner's design interview for the ontology skills, which the owner keeps privately with the rest of that design. The agent's questions and recommendations are quoted in full with their list numbers kept. The owner's words are exact. Times are US Central.

## The agent, 19 December 2026, Round 2

```text
2. Should a dedicated coordinator guide the workflow while each specialist skill remains directly callable?
Recommendation: Yes. The coordinator reads project status, identifies the next unmet requirement and routes work. Specialists own their methods and checks.
```

```text
5. Should agents proceed through reversible work but stop for owner decisions about meaning and release?
Recommendation: Yes. Allow extraction, drafting and testing within the authorized scope. Require owner approval for scope, disputed meanings, rule changes and release unless explicitly delegated.
```

The same round asked two more questions, numbered 3 and 4, about the project record and discovery. They are not quoted here because this record does not rely on them.

## The owner, 19 December 2026, 14:14

```text
Yes, agree with all four recommendations (Q2 through Q5)
```

The answer went on with comments on Q3, Q4 and Q5, which this record does not rely on.

## The agent, 20 December 2026, Round 12

```text
69. Should the system use deterministic tools before asking a model?
Recommendation: Yes. Use parsers, queries, reasoners and validators for work with explicit rules. Use models for interpretation and proposals. A model cannot waive a failed check or approve its own proposal.
```

```text
70. Should routing depend on the task and data policy rather than a fixed model for each skill?
Recommendation: Yes. First exclude destinations that lack permission, locality, capability or validation. Then choose the least costly route that meets the task’s quality and latency requirements. Pin the actual tool, model and policy versions. Stop if no route qualifies.
```

The same round asked seven more questions, numbered 68 and 71 to 76, about planning, escalation, concurrency, reuse, paid work, failures and benchmarks. They are not quoted here because this record does not rely on them.

## The owner, 20 December 2026, 00:12

```text
Approve Round 12 Q68 to Q76 as recommended and update the architecture and graph
```

## The agent, 20 December 2026, Round 14

```text
86. Should we preserve the five existing data skills and add four entry points?
Recommendation: Yes. Retain ontology, ontology-change, rdf-store, ontology-to-lpg and ontology-visualization. Add ontology-engineering, ontology-discovery, ontology-validation and ontology-lifecycle. Keep every specialist callable independently. One distribution does not mean every run requires all tools.
```

```text
87. Should the coordinator and specialists share one versioned project record?
Recommendation: Yes. Give ontology-engineering responsibility for planning, routing, limits, prerequisites and resume. Let specialists own their checks. Use versioned files, not chat or Relate alone, for authoritative state. Keep the consumer register separate from conversational memory.
```

```text
90. Should ontology-validation be a separately callable companion?
Recommendation: Yes. Reuse existing checks and add typed answer comparisons, named graph and inference profiles where required, consumer replay and a use-specific evidence report. Preserve presence checks for questions that only ask about existence. No independent release authority.
```

The same round asked six more questions, numbered 88, 89 and 91 to 94, about the other skills. They are not quoted here because this record does not rely on them.

## The owner, 20 December 2026, 00:45

```text
Approve Round 14 Q86 to Q94 as recommended and update the architecture and graph
```

## The agent, 26 December 2026

The agent had reproduced three problems that a project reported in the request intake, and had described a fix for each. This record is about two of them: a request with no grants yet, and grants that name no source. The third is about drive names in paths. The agent wrote, about the second:

```text
The fix for 002 would stop any request with several sources unless its grants name the sources they cover. Existing requests like that would need updating.

Do you approve fixing all three problems in the skills repository through pull requests, including that stop, and merging them once the checks and reviews pass?
```

## The owner, 26 December 2026

```text
please you have my approval to always fix issues reported. Switch the repo public if needed to ensure CI works
```
