<!-- Copy at Step 2, beside templates/identity-table.csv, which holds the rows of the identity map. Rules: references/identity-taxonomy.md, "Step 2", and references/domain-model.md, rule 1 (the kind). A slug, once minted, never changes when the label does; a rename fills the columns prior_label and rename_record. Delete every comment. -->

# Identity table

Base IRI: `<https://id.example.org/library/>` (policy 4; <record, or "ASSUMED, not yet answered (Q<n>)">).

The nodes are in `identity-table.csv`, one row for each node.

## Source strings mapped to code values

<!-- One row per string as the source spells it (identity-taxonomy.md, Step 3, rule 14). -->

| Source string | Code value | Merge reason (case, plural, punctuation, "&"/"and") or open question |
|---|---|---|
| `overdue` | `lib:overdue` | |
| `Overdue` | `lib:overdue` | case only |
| `overdue/hold pending` | <open> | Two dimensions in one string; asked the owner (Q<n>). |
