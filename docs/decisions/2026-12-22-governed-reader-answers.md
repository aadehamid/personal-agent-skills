# Recorded answers, 2026-12-19: agents, access and derived answers

This entry is copied from the owner's design interview for the ontology skills, which the owner keeps privately with the rest of that design. The agent's questions and recommendations are quoted in full with their list numbers kept. The owner's words are exact.

## The agent, 19 December 2026, Round 10

```text
55. Should AI assistants and MCP clients use governed, read-only capabilities by default?
Recommendation: Yes. Scope each request to the caller and approved use. Return evidence, version and uncertainty. Route proposed edits through change intake. Do not grant an agent release authority or let it bypass the underlying data controls.

57. Should access control apply to derived answers and evidence as well as source data?
Recommendation: Yes. Enforce permissions at every interface, including caches, exports, search, reasoning and source excerpts. Default to denial when authority is unknown. Test indirect disclosure and permission changes.
```

## The owner, 19 December 2026

> Approve Q51 to Q58 as recommended and update the architecture and graph
