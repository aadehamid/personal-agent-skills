# The catalog names procure-to-pay-ontology, with its name and URL only

Status: Decided  
Date: 2026-12-25  
Answers: [2026-12-25-procure-to-pay-catalog-entry-answers.md](2026-12-25-procure-to-pay-catalog-entry-answers.md)

## Context

This is the agent's account. The Home Repo is public. Its catalog in `AGENTS.md` and its workspace file `home-repo.code-workspace` list the repositories an agent can reach from here.

`procure-to-pay-ontology` is a private repository. On 25 December 2026, `gh repo view aadehamid/procure-to-pay-ontology --json visibility` answered `PRIVATE`. Until this decision, only the ignored `AGENTS.local.md` on the owner's machine pointed to it.

On 20 December 2026 an agent drafted a catalog entry for it and did not publish the draft. A private note of that date, which is not in this repository, says: "The private repository catalog entry remains local. Publication requires separate consent."

On 25 December 2026 the owner asked for the repository to be included among the sibling repositories. The agent found the note and asked whether that request was the consent.

The Decision section below holds three quotes: the agent's question, the option the owner chose on 25 December 2026, and a later message from the owner. The option is its label in bold, a period, then its description. One place in it is marked `[withheld]`, for the reason the answers file gives.

## Decision

The agent asked:

> procure-to-pay-ontology is a private GitHub repo, and the Home Repo catalog (AGENTS.md and home-repo.code-workspace) is public. A private note from 20 December says its catalog entry stays local and "Publication requires separate consent." Do you consent to publishing its name and URL in the public catalog?

The owner chose:

> **Publish, name and URL only.** Add it to the public AGENTS.md catalog and the workspace file through a pull request. The entry says only "procure-to-pay ontology (private)" plus the URL. It leaves out the [withheld] detail from the repo's private description. enterprise-performance-model, also private, is already listed this way.

The owner also said:

> and add to the gitignored agents local md

## Consequences

These are the agent's reading, not the owner's words.

- The catalog entry and the workspace folder carry the repository's name and URL. Its description and its contents stay out of this repository.
- The entry does not say "Read its `AGENTS.md` first". The option the owner chose gives the entry its name, the word "private" and its URL.
- The catalog section "Formal verification across catalog repos" in `AGENTS.md` covers every writable catalog repository, so it now covers this one. This change starts nothing in that repository.
- A private repository returns "not found" to a clone without access. The word "private" in the entry tells an agent why.

## Alternatives considered

- **Publish with the repository's own description.** The owner did not choose it. It would put a detail of a private repository into public Git, where it stays.
- **Keep the entry local only.** The owner did not choose it. A fresh clone or a cloud agent would not see the repository.
