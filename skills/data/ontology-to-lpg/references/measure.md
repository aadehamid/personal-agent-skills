# Calculating a derived measure again

Read it before a consumer relies on a calculated figure, such as a cost per kilogram, that is stored in a graph or a report. Read it again when a source, a unit or a formula changes. `scripts/measure.py` calculates the figure from the source entries, shows what it rests on, and says whether a stored figure or an earlier calculation still holds.

`replay.py` compares a stored figure with the same figure in the release. In a trial on Neo4j, a supplier's credit reduced a cost from 1.23 to 1.03 euros per kilogram. The release and the graph both still said 1.23, so every check passed.

## Run it

1. Have the ontology hold the measure's formula and its unit, one of each. The ontology stays the authority. The measure file only quotes them, and a difference stops the calculation.
2. Keep each correction as a new entry of the same record, with the time when it was recorded. A withdrawn record gets a last entry that says so, and both queries leave that entry out.
3. Write the query for the lines. It returns one row for each entry that counts, with its joins and filters and without arithmetic. When it joins another entry, such as a price, have it return that entry too, and name it in `joined`. Put the period in the grain, for example a month, or in a filter.
4. Write the query for the entries that must count. Keep it as short as you can and free of the joins.
5. Copy `templates/derived-measure.toml` and fill it in. Ask the measure's owner for at least one set of approved figures that somebody calculated in another way. `rows = []` approves that a cutoff has no figure.
6. Run `uv run --no-project --python=">=3.11" --with rdflib python scripts/measure.py measure.toml --cutoff 2026-04-01T00:00:00Z --record <new file>`. Keep the record outside the repository: it holds the source values.
7. To check a graph, add `--with neo4j` before `python`, and `--env <connection.env>` at the end. The Cypher query returns the grain, `value` and `unit`. Store the record's `calculation` beside each figure and return it too, so that a figure that is right by chance is found.

Done when: the script exits 0, or the figures that it does not confirm are withheld from their consumer.

## What a cutoff means

The script answers as somebody could have answered at the cutoff. Of each record it takes the last entry recorded at or before that time. It takes all other entries out of the sources before a query runs. A join or a filter therefore cannot bring back a price that had been corrected, or use one that was not known yet.

An old close stays what it was. A credit recorded on 10 April changes the figures of March at a cutoff in May, and not at the cutoff of 1 April. Every run also calculates each approved set again at its own cutoff. When somebody writes a correction over the original entry, that approved figure no longer comes out, and the run fails.

## What stops a calculation

No figure is given when one of these is true:

- The ontology has no formula or unit for the measure, has two, or has another one than the measure file.
- An entry has no record or no valid recorded time, or the last two entries of a record have the same time.
- A line has no value for a variable, or a number that is not finite or not valid for its datatype.
- An entry is on two lines. A join that finds two matches counts the entry twice.
- An entry that must count has no line. A join that finds no match drops the entry.
- A unit has no declared conversion.
- The formula divides by zero.

## Rounding

The arithmetic is exact. A figure is rounded once, at the end, and only when the measure file has `rounding` with its reason. The record holds the exact number, the rounded one and the difference between them. A graph's figure that is off by at most one in the last place is reported as `rounded-differently`. Look for a figure that was rounded in the middle or by another rule.

## An earlier calculation

Pass an earlier record with `--previous`. The result is one of three:

| Result | When | What to do |
|---|---|---|
| current | Nothing that it used has changed | Keep the figure |
| superseded | It is right for its own cutoff, and entries recorded since then change it | Keep it as the answer of that day, and use the new one from now on |
| stale | At its own cutoff, its formula, unit, query, conversion, rounding or source entries are no longer those it used | Withdraw it. The output names what changed |

The new record lists each figure that changed, before and after, and the entries that came, went or changed. An entry can change without changing a rounded figure. Have the owner approve the corrected figures, and add them to the measure file as a further `approved` set.

A changed source file does not make a calculation stale by itself. What counts is whether an entry that the calculation used has changed.

## Limits

- It cannot tell whether `computes` says what the approved text says. The approved figures test that.
- It does not derive the measure's unit from the units of its inputs. An input without `unit_from` has the unit that you state, and nothing checks it.
- It cannot see an entry that a query joins and does not return. A new version of such an entry with the same value leaves an earlier calculation current.
- An entry that was edited in place is noticed only when it changes an approved figure or a calculation passed with `--previous`.
- An entry, its record and what a figure is about cannot be blank nodes, because a later run could not recognize them. All recorded times must be of one kind: dates without a zone, or times with one. In the grain, two spellings of one value are one thing, such as `24:00:00` and the start of the next day. A time written with another zone offset is another thing. Years run from 0001 to 9999.
- It reads the sources as one graph, without named graphs or inference, and it holds them in memory.
- A record holds a digest of itself, which shows an accidental edit. The digest is no signature.
- A graph has fewer datatypes than RDF. A date and a text stay apart, but a month of type `xsd:gYearMonth` is a text there.
- What is printed names your files. Give a file a name that tells nothing about the data.
