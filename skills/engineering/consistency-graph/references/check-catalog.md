# Kinds of finding

Each kind below is a check a consistency graph can run, with the real case that showed it, from one of two projects: a set of decision records, or a plant model. Pick the kinds your sources can raise; each needs a test that fails when the check is removed.

| Kind | What it catches | Real example |
|---|---|---|
| Two-sided link disagreement | Two sources state one link from each end, with different meanings | Decision records: one record's index row says it *amends* an earlier record; the earlier record's status says *clarified by* it |
| Link stated on one side only | One source states a link the other end never mentions | Decision records: one record amends an earlier one, but the earlier record's status does not say so |
| Field that means something else | One field used for a wider meaning than its name | Decision records: several ADRs list *clarifies* and *stages* targets under frontmatter `amends:` |
| Link to nothing | A link whose end no source defines | Decision records, check: an index link to an ADR number no record holds |
| Element with a required link missing | An element every rule says must connect, and does not | Plant model: KT-201 is on a drawing and in the equipment list but in no isolation envelope |
| One element, two places that conflict | An element a rule says belongs to one group, stated in two | Plant model: P-201A/B appear in two envelopes (suction and discharge); settled as a property of the link, not a clash |
| Name stated two ways | Two sources name or describe one element differently | Plant model: `FL-201A, FL-201B` in one section and `FL-201A/B` in another; R-202 "Main reactor" in the spec and "HYDROTREATING REACTOR" in the drawing script |
| Two taxonomies that never meet | Two classifications of the same population with no mapping | Plant model: 12 discipline categories and 9 matching classes, each summing to 200 work requests |
| Rule with no decision behind it | A rule or requirement that cites no decision | Plant model: most rules in `docs/verification.md` cite no decision ID |
| Count that does not add up | A document's promised count differs from what the sources define | Plant model: 112 boundary valves and 200 work requests promised, not yet named; reported as pending until the data exists |
| Unreadable source form | A row, verb or file the parser cannot read | Decision records: a link clause naming a record with a letter suffix, such as "Amends ADR-0002a", or a row with an extra column, reported instead of dropped |

Findings that need a ruling go to the owner with a recommendation; the check does not settle them by choosing a source.
