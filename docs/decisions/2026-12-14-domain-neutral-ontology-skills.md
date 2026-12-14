# The ontology skills serve any domain

Status: Decided (the owner, 2026-12-14)  
Date: 2026-12-14  
Answers: [2026-12-14-domain-neutral-ontology-skills-answers.md](2026-12-14-domain-neutral-ontology-skills-answers.md)

## Context

An audit of the ontology skills against this goal found that `ontology-change` was written for one project's
release and could change no other, and that the `ontology` skill's Steps 5 to 7 assume a business-process
ontology. It found smaller leaks too: a private repository's name, a project ruling, and wording that assumes
processes and KPIs.

## Decision

The owner asked to "update anybifbthe relevant intology skills as well with the same goal of having a skill that
can be used to build and majntain ontology in any domain." Earlier the same day, the owner said: "i will follow
your recommendations in all as long as we will have a complete and thoroughly l validated compnay agnostic
downstream oil and gas."

## Alternatives considered

- **Keep `ontology-change` for one release and add a second, general skill.** Two skills would then describe one
  workflow, and the general one would have no rehearsed history. The agent recommends one skill with a branch
  for a release that ships its own update guide.

## Evidence

- The owner's words, in the answers file.
- The audit's findings, summarised under Context.

## Implementation choices

These are the agent's choices, not the owner's words.

- Scope: the `ontology`, `ontology-change`, `ontology-to-lpg` and `rdf-store` skills and their references serve
  any domain, with no rule that depends on one project, company or industry.
- First step: the pull request that rewrites `ontology-change` as a domain-neutral change workflow over the
  `ontology` skill's release rules, with a change-request template and a branch for a release with its own
  update guide.
- The plan after it, in order: make the process-specific steps (5 to 7) conditional on a recorded scope;
  remove project names and rulings from the skills; extend the neutrality guard to project names; run the
  smoke test in a domain unrelated to the worked examples; fill the thin lifecycle steps (adopting a
  predecessor, instance data); make the commands portable; tighten the skill descriptions; and complete the
  README file tables and test hygiene.
- This record amends nothing in the decision of 2026-11-22 on `ontology-change`; it widens the skill's scope
  from one release to any released ontology.
