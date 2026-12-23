# Letting a reader challenge a rule

Status: Decided  
Date: 2026-12-22  
Answers: [2026-12-22-reader-review-answers.md](2026-12-22-reader-review-answers.md)

## Context

A reader should be able to find a rule and its exception, say what is wrong with it, and see what came of it. Plannotator takes such comments well, but its answer names neither the claim nor the revision. In a trial it returned `{"decision": "approved"}` for the first revision of a page. Beside the second revision, whose exception had lost a condition, that reads as an approval of the second.

The owner had approved the agent's recommendations that feedback is tied to the claim, its revision and its evidence, that a steward answers it, that previews and published views are separate, and that existing review tools are used before a new one is built. The answers file quotes them.

## Decision

The design below is the agent's, made under a standing delegation from the owner for this work; the owner can reverse it.

- **The view decides nothing about access itself.** It runs inside `reader.py` and makes each page from what that caller may query and quote.
- **A page leaves only after one more look at every permission it rests on,** under the lock that a withdrawal takes. A page empties itself when the reader leaves it, because a browser otherwise keeps it for its Back button.
- **The preview of a candidate and the released view are two view files with two purposes.** Every page of a candidate says that it is a private preview.
- **Plannotator shows one claim at a time.** Its answer then cannot belong to another claim.
- **A comment is tied to the claim, a digest of its words, exceptions and evidence, the revision and the digest of each graph.**
- **An approval counts only while all of that is unchanged, and only without words.** It is one person's agreement with one claim, and no release decision.
- **A comment goes to the intake folder** and changes nothing.
- **A steward's answer is a graph that is derived from the revision it is about.** The rule for conclusions then closes it to whoever may not read that revision. It is shown only while those graphs have the content that the comment was about.
- **Only Plannotator versions whose answers were tried are accepted.** Its sharing, history, update checks and usage message are off for the run.

## Consequences

- Each new revision needs new approvals, also for rules that did not change.
- A steward's answer becomes visible with the next access file, not at once.
- Each view serves one caller, on that caller's computer.
- Other content under the same graph IRI takes the comments and answers on the old content out of the view, so each revision needs its own IRIs.
- `standing` cannot tell its caller that comments exist on graphs they may not read.
- A new Plannotator version stops comments until somebody has run the test with it.
- A page or a Plannotator window that is open when a permission is withdrawn stays on the screen until the reader leaves it.

## Alternatives considered

- **Collect comments on the latest page.** A later edit moves a comment to words that its writer never saw.
- **Carry an approval over when the rule's own words are the same.** Another rule in the same revision can change what it means.
- **Write the preview to a file.** A file goes on showing what was closed later.
- **Keep comments and answers in a store with its own permissions.** That would be a second place to decide who may read what.
- **Build a comment form into the view.** Plannotator already does this, and the owner asked for existing tools first.
