# Identity over time

Serves Step 2. Read it before you match records of real things (people, sites, equipment), and when an identifier must survive a rename, a new role, a merge or a split. The IRI and slug rules are in `identity-taxonomy.md`, Step 2; this file says how a match is decided, recorded and taken back.

Keep the decisions in one ledger, `templates/identities.toml`, and let `scripts/identities.py` replay it. The script's docstring explains each field.

## Two questions, two records

| Question | Record it in | Never |
| --- | --- | --- |
| Do these two terms mean the same? | A mapping with its strength: exact, close, broader, narrower or related (`external-ontologies.md`; `scripts/check_sssom.py`) | join records because their types are mapped |
| Do these two records describe the same thing? | The ledger: a merge, a decision that they are apart, or an open proposal | change a definition or a mapping because two records matched |

An IRI names a thing. It does not say which records describe that thing: two systems can hold one person under two keys, and one system can give a key to a second person. The policy below settles that.

## Rules

1. **Write the policy for a kind before you match anything of that kind.** It names who issues the identifying key, where the key is unique, how long it holds, whether it can pass to something else, which keys show that two things differ, and when to review the policy. *Why:* without it, a match rests on whatever the matcher happened to compare.
2. **A name or a score proposes; it never links.** Record the pair with `propose`. *Why:* two people share a name, and a high score is still a guess.
3. **Only a rule approved in advance, or a person's decision, may merge.** A rule compares keys, has a version and an approval, and carries examples of both sorts: records that are the same, and records that look the same and are not. Take the examples from real cases. The tool runs them and reports false and missed matches. A rule with a false match links nothing, nor does one that gets no example of each sort right. No rule links anything in an event dated before its approval. *Why:* a rule without a failing case has not been tested.
4. **A person decides when a match is ambiguous or has consequences.** The tool holds a merge by rule when a second thing fits, when the joined thing would hold two records that an example of the rule keeps apart, when the pair already waits for a person, or when a consumer is affected. *Why:* an automatic link must not change somebody's report unseen.
5. **A key that tells things apart outweighs a decision.** When the merged thing would hold two birth dates, the merge is held. If one date is wrong, have it corrected at its source, record that as a `correct` event, then merge again. Otherwise record the two as `apart`. *Why:* a merge would hide which fact is wrong.
6. **A role is a relationship with a context and dates, never a part of the identity.** A promotion adds a `role` event. *Why:* a person who changes jobs is still one person.
7. **A rename keeps the identifier.** When the meaning changes, and not only the label, mint a new term (`release.md` on deprecation).
8. **Merge and split retire identifiers; they delete nothing.** Every retired identifier leads to its successors, every source record is kept, and no identifier is given out twice. State what each affected consumer must do.
9. **Record a correction or a new policy as an event; leave the tables as first written.** It counts from that event on, and no earlier outcome changes. When it, or a later rule's example, takes away what an earlier merge rested on, the tool lists the merge: undo it, or decide again. *Why:* an edited record would silently rewrite what was decided on it.
10. **Take a wrong event back with `undo`.** Never edit or remove one. An undo gives what the ledger would say without that event, so a merged pair separates again with its own records and roles. When a later event rests on it, undo that one first. An undo itself cannot be undone: to bring an event back, record it again, and it is judged afresh. What was recorded in between stays where it was recorded; the tool lists it for review.
11. **Compare each run with the last accepted report** (`--previous`). The tool refuses a ledger in which an earlier event, record, kind or rule was changed or removed.

## Working order

1. Copy the template. Fill the policies with the owner; for terms use a kind with `names = 'terms'`.
2. Add each source record as its source gives it, and one `name` event for each. Two records of one person start as two identifiers.
3. Run the tool. Take each line of `to_review` to the person the policy names: held merges, open proposals, equal labels, missed examples, merges that lost their support.
4. Record each answer as an event with its decision, run again with `--previous`, and keep the accepted report.
5. Answer "why is this one person?" with `--show <identifier or record>`: it prints what it is now, and each event about that thing and all that went into it, with its reason, author, rule or decision.

A label change of a term also goes in the identity table (`identity-taxonomy.md`, Step 2, rule 9), and a retired term is deprecated in the release (`release.md`). Individual records stay in the consumers' systems (`foundations.md`, policy 2): the ledger is project evidence, not part of a release. It can hold personal data, so keep the ledger, its reports and the output of `--show` where the source records may be read.

**Done when:** each kind that is matched has a policy, `to_review` is empty or each line has an owner and a trigger, and the accepted report is kept for the next comparison.

## What the tool cannot tell

It checks the ledger against itself. It does not know whether a source record is true, whether the person named in an event had the authority to decide, whether a policy names the right key, or whether a merge leaves out a consumer that it affects. It sees only the records in the ledger: a second match that nobody loaded is not found.
