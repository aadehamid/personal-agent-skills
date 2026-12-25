# Recorded answers, 2026-12-19: moving a consumer and going back

This entry is copied from the owner's design interview for the ontology skills, which the owner keeps privately with the rest of that design. The agent's questions and recommendations are quoted in full with their list numbers kept. The owner's words are exact, spelling included. Their comments on other subjects in the same two replies are left out, because this decision does not rest on them.

## The agent, 19 December 2026, Round 8

```text
39. Should the actual release be tested through its intended consumer interfaces, including recovery?
Recommendation: Yes. Rebuild from pinned inputs, verify the release package, load it through the supported paths, compare answers and rehearse rollback. Recheck stale inferences, lost qualifiers and compatibility after upgrades.
```

## The owner, 19 December 2026

> Approve Round 8 Q34 to Q42 as recommended and update the architecture and graph. Comments below:

## The agent, 19 December 2026, Round 9

```text
48. Should we distinguish when a change took effect from when we learned or published it?
Recommendation: Yes. Preserve effective time and recorded time separately from release version. Support both as-known-then and corrected historical answers, with explicit time semantics for each question.

49. Should rollout be staged with tested rollback and a forward-repair plan for irreversible effects?
Recommendation: Yes. Compare old and candidate answers, rehearse recovery, define stop conditions and verify deployed versions. Keep pilot activity isolated or explicitly authorized. Correct irreversible downstream actions separately from restoring software.
```

## The owner, 19 December 2026, later

> Approve Round 9 Q43 to Q50 as recommended and update the architecture and graph. Comments below
