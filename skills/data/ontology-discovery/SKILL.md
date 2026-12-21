---
name: ontology-discovery
description: >-
  Discovery for an ontology from documents and interviews: record each source with its permission, version and
  identity, then trace a proposed claim, its exception and any contrary evidence to the exact passages they
  cite, in a review packet that keeps original wording apart from inference, keeps unreadable material
  unresolved and withholds restricted evidence. Use when new ontology work starts from a document or an expert
  interview; when someone asks what a source actually says about a term or rule; or when a proposed claim needs
  its evidence checked before review. Not for formal modeling, validation or release (the ontology and
  ontology-validation skills); it never approves a claim.
---

# Ontology discovery

You propose; people decide. You read sources the owner permits, propose a claim in your own words, and prove each
word you quote from them. `scripts/trace_claim.py` opens every cited passage and writes the review packet. Its
docstring holds the file formats, the status rules and the exit codes.

## The steps

0. **When you start without the coordinator, check the request first.** Run
   `uv run --no-project python scripts/check_request.py request.toml --authority authority.toml --tools tools.toml`
   with the request, authority roster and tools profile from ontology-engineering's templates. New work allows
   reading, extracting and drafting; any other kind of request goes back to ontology-engineering's `route.py`.
   Done when it exits 0, or you have reported each STOP line to the owner and stopped.
1. **Record each source before you read it for claims.** Copy `templates/sources.toml` beside the evidence. Give
   each file its id, path, sha256, version, title and kind. Write `access = 'permitted'` only for a source whose
   owner has said this audience may see it, and list any withheld lines in `restricted_lines`. A source whose
   access you do not know stays restricted.
   Done when every file you will cite has an entry, and each permitted one names who permitted it in the request
   or the project record.
2. **Draft one claim.** Copy `templates/claim.toml`. Write the statement in your own words. For each passage it
   relies on, give the lines and copy the words exactly. Put what you conclude beyond those words in `inference`.
   Record the exception the source states, if it states one, with its own passages, and each passage that
   contradicts the claim under `contrary` with a note. Cite the original document; cite a compiled copy only when
   you have no original to open.
   Done when every quotation is copied from the lines you cite, and nothing in the claim's own words repeats a
   restricted passage, title or path.
3. **For an interview, offer the companion and record the answer.** When the route offers `grill-with-docs`, ask
   the caller and run it only after an explicit yes; it adds no action. Without it, write the transcript by hand,
   from `templates/interview-record.md` in ontology-engineering. Record the transcript as an `interview` source
   with the speaker, the attribution the speaker agreed to (named or withheld), the date and the scope. Link the
   claim to its glossary entry and decision record.
   Done when the transcript is recorded as a source and the claim names both links.
4. **Trace the claim.**
   `uv run --no-project python scripts/trace_claim.py --sources sources.toml --claim claim.toml --report <new-file>.json`
   Done when it exits 0 or 1 and the report exists. Exit 2 is an input to fix: read its ERROR line, correct the
   record or the claim, and run again with a new report path.
5. **Hand over the packet.** Give the reviewer the report path and, from it: the claim as proposed, each verified
   quotation with its locator, the inference, the exception, each unresolved or rejected passage with its reason,
   the number withheld, and every `to_review` line.
   If the record holds restricted material, say that a person with access must confirm the claim's own wording
   (statement, inference, links and notes) before the packet is shared: the tool screens that wording, but it
   cannot catch a paraphrase.
   Done when every `to_review` line is in your summary, and you have called nothing approved.

## Rules

- **A quotation is the source's words, at the lines you cite.** Copy it character for character; spacing may
  differ. When the check reports a mismatch, fix the quote or the lines from the source. Never edit the source to
  match the quote.
- **Unreadable stays unresolved.** A missing or changed file, lines past the end, or bytes that are not text
  produce no wording. Report them as unresolved, and never reconstruct the words yourself.
- **The original is authoritative.** A compiled copy whose words differ from the original's in any way is
  rejected; cite the original.
- **Restricted means absent.** A withheld passage appears as a count. Its id, title, path, version, locator and
  text stay out of the packet and out of anything you write about it. If the tool refuses a claim for repeating
  restricted material, rewrite the claim; never move the material into another field or into your reply.
  If it refuses because restricted material cannot be checked, record the file's current version or correct
  its `restricted_lines` with the owner; never lift the restriction to get past the refusal.
- **An interview is evidence, never approval.** A claim that rests only on interviews needs an authoritative
  source before anyone accepts it. Keep the speaker's words, your interpretation and contrary evidence apart, and
  leave a disagreement open for its owner.
- **Nothing here approves.** A claim's disposition is open, disputed, accepted-for-review or rejected. Approval
  belongs to the claim's owner, through the ontology skill's change and release steps.
