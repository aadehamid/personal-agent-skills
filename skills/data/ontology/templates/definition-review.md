<!-- Copy at Step 3 for each batch of definitions. Rules: references/quality.md, "Definition quality bar". Mark each cell P (passes), F (fails, with the fix in Notes) or n/a only where quality.md says the point does not apply to that kind. Run scripts/check_taxonomy.py first; this sheet covers what a script cannot judge. Use the definition evidence file named below to decide point 7. Mark F if supporting wording remains unverified. In an industry reference, judge point 7 term by term (references/industry-reference.md, rule 3, "Term by term") against the definition evidence file named below. At stage 4 (references/stages.md), say in Notes, for each concept with an alternative label, that its labels were checked against references/identity-taxonomy.md, Step 3, rule 8. Delete every comment. -->

# Definition review: <batch name>, <YYYY-MM-DD>

Reviewer: <role, never a personal name>. Check script result: <"all checks pass" line and commit>.

Definition evidence file: <path with source locators and how each supporting passage was read>.

| Term | Kind | 1 Form for its kind | 2 Distinguishing | 3 Parent test | 4 Bounded | 5 Stable terms | 6 Park | 7 Evidence | 8 Provenance | Notes |
|---|---|---|---|---|---|---|---|---|---|---|
| `lib:renewal` | activity | P | P | P | P | P | P | P | F | No `dcterms:dateAccepted` yet; awaits the owner's approval. |
| `lib:circulation` | activity | P | P | P | P | P | P | P | F | Top concept: parent test run from above only. Lending carries putting copies into members' hands and setting the time; renewal carries extending it. Judgement call: "getting them back" is carried by no narrower concept yet; it passes because the scope note names returning as parked (parked list, P-3). No `dcterms:dateAccepted` yet; awaits the owner's approval. |
| `lib:overdue` | code value | P | P | P | n/a (candidate) | F | P | P | F | "due date" used but not defined: define `lib:dueDate` first. |
| `lib:Loan` | thing | P | P | n/a (no parent) | P | P | P | P | F | |
| <term> | <activity / thing / code value / property> | | | | | | | | | |

Open questions raised: <IDs, each attributed to whom it waits on (governance.md, rule 14)>.
