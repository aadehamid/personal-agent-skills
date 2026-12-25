# Recorded answers, 2026-12-19: impact of a change

This entry is copied from the owner's design interview for the ontology skills, which the owner keeps privately with the rest of that design. The agent's questions and recommendations are quoted in full with their list numbers kept. The owner's words are exact, spelling included. Their comment on a form for collecting requests is left out, because this decision does not rest on it.

## The agent, 19 December 2026, Round 9

```text
43. Should every proposed change describe its intended effects and the behavior that must stay unchanged?
Recommendation: Yes. Record the baseline, reason, evidence, affected identifiers, intended answer changes, protected behavior and owner. Use machine-readable edits where supported, plus a semantic comparison for anything the edit language cannot express.

44. Should the effect on supported consumers determine whether an apparently additive change is breaking?
Recommendation: Yes. Retain existing major-release triggers. Treat a change that invalidates a supported contract as major even if it only adds a constraint or inference. Separate intended data changes from changes in the meaning of a question.

45. Should the release process maintain a register of consumers and show direct and indirect impact before approval?
Recommendation: Yes. Trace sources, terms, shapes, mappings, downstream modules, questions, reports, agents and stores. Record owners, supported versions, criticality and test coverage. Unknown impact requires investigation, not a claim of compatibility.

46. Should conflicting dependency versions require explicit compatibility evidence?
Recommendation: Yes. Preserve exact pins and a reproducible resolved manifest. Treat the highest requested version as a candidate, not proof of compatibility. Test every affected path. If compatibility fails, align dependencies or isolate deployments.
```

## The owner, 19 December 2026

> Approve Round 9 Q43 to Q50 as recommended and update the architecture and graph. Comments below
>
> Q45: How do we keep the consumer registraion ? is this in another relate graph or should this be part of the knowledge graph/instance graph layer
> Q46: Should use toml file format of some sort here

## The agent, in answer to these comments

```text
- Q45B. Consumer registration storage: Maintain one authoritative register, represent its contents as governance instance data, and use a rebuildable dependency graph for impact analysis. Keep conversational memory separate.
- Q46A. TOML configuration: Use TOML for human-maintained declarations and configuration, with generated JSON dependency locks and release manifests containing exact verified versions.
```

## The owner, 19 December 2026, later

> Approve Round 9 implementation choices Q45A, Q45B and Q46A as recommended
