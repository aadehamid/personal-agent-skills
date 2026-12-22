# Finding approved vocabulary terms in a document

Status: Decided  
Date: 2026-12-22  
Answers: [2026-12-22-ontology-terminology-matcher-answers.md](2026-12-22-ontology-terminology-matcher-answers.md)

## Context

Before anyone proposes a new term, it helps to see which approved terms a document already uses. A vocabulary in SKOS holds preferred, alternative and hidden labels, and a project adds abbreviations. The same word can name two concepts, some labels are retired or restricted, and a vocabulary changes over time.

The owner approved spaCy for local extraction, and rdflib is already used by this repository's ontology checks. No other tool is needed.

## Decision

The design below is the agent's, made under a standing delegation from the owner for this work; the owner can reverse it.

- **`ontology-discovery/scripts/terms.py` builds a matcher, then matches with it.** The matcher is a file a person can read. Each entry keeps the concept's IRI, scheme, scope, language and label kind, and the report repeats them for each match. The file carries the digest of the profile and of each vocabulary.
- **Only approved labels enter.** A profile, signed by a person whom the authority roster lets approve, pins each vocabulary by digest. A concept that is deprecated, not yet accepted, or excluded stays out, and so does an excluded label. What stays out is decided from all the files together: a concept that any file marks as deprecated stays out of every vocabulary, an exclusion holds in every scheme, and an abbreviation cannot bring back an excluded label or a hidden one without permission. A refusal compares the words that a match compares, joined and without compatibility forms, so another spelling cannot bring a refused label back. The matcher counts what was left out and does not name it.
- **A hidden label matches only with permission and is never a display name.** The report shows the document's own words and the preferred label.
- **An abbreviation matches only in the case written.** Otherwise "IT" would match every "it".
- **A match is a candidate.** A word that two concepts share gives both, listed for a person to decide. The tool never says that a passage means a concept or that two concepts are the same.
- **Lines with no match are listed.** A matcher can only find terms it knows, so a person samples those lines for new ones.
- **A changed vocabulary needs a new matcher.** Matching stops until someone with authority approves the change in the profile and the matcher is built again.
- **Words do not depend on case or language.** spaCy's own splitting does: with it, "can't pay" does not match "CAN'T PAY". The tool splits text by one simple rule and uses spaCy's phrase matcher to find the labels, with case folding.
- Reading the document follows `extract.py`: the same permissions, the same offsets, and spaCy never reads restricted lines.

## Consequences

- A plural or another inflection is not matched unless the vocabulary lists it as a label.
- A label without a language tag is not matched, and the count shows it.
- The vocabulary files must be in Turtle. A concept with a relative IRI is refused unless the file has an `@base`, because its identifier would depend on where the tool runs.
- A hidden label that one vocabulary permits and another does not stays out.
- The profile's own words, such as a scope, are shown as written, also when they repeat an excluded label.
- After an update of the tool's scripts, each matcher must be built again, even when the update changes no rule. The matcher records their digest, so nobody has to remember to raise a version number. One gap is left: an update of the scripts in the moment the tool starts can give a matcher the wrong version (issue #206). The agent proposed that a problem which needs a later update becomes a follow-up issue, and the owner agreed; the answers file has both.
- The matcher's digest shows an edit. It does not prove who built the file.
- An excluded label is written in the profile, so the profile itself may need restricted access.
- A concept whose only preferred label is blank is left out, because there is no name to show for a match.
- `extract.py` shares its reading code with this tool, so it changes too. It refuses a pattern whose phrase or id is a restricted name in other punctuation or spacing. An invisible byte-order mark at the start of a file no longer joins a first heading to the next line, and `trace_claim.py` leaves the mark out as well. An extraction report made earlier from such a file may give different sentences when it is made again.

## Alternatives considered

- **Match with a trained model.** It would find variants, but it cannot say which approved label it relied on.
- **Compile the vocabulary on every match.** It would need rdflib each time and leave no file for a person to review.
