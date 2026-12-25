# Move a consumer to the new release, and back

Serves steps 8 and 10 of `SKILL.md`, for a consumer that the assessment calls broken or unknown, or whose owner asks for a controlled move. `scripts/rollout.py` loads the new release beside the old one, switches the store, and says from what is really there whether the consumer may use what it reads. A person approves each move.

Run it from this skill's folder. The `ontology`, `ontology-validation` and `rdf-store` skills must stand beside it.

```sh
uv run --no-project --python=">=3.11" --with rdflib --with pyoxigraph python scripts/rollout.py plan <rollout.toml>
uv run --no-project --python=">=3.11" --with rdflib --with pyoxigraph python scripts/rollout.py move <rollout.toml> --approval <approval.toml>
uv run --no-project --python=">=3.11" --with rdflib --with pyoxigraph python scripts/rollout.py status <rollout.toml> --report <new.json>
uv run --no-project --python=">=3.11" --with rdflib --with pyoxigraph python scripts/rollout.py back <rollout.toml>
```

It works with a triple store that `deliver.py` of the `rdf-store` skill loads. For a Neo4j copy, use the `ontology-to-lpg` skill's gates and list the copy's export here as a `[[copy]]`, or keep that consumer on the old release.

## Prepare

1. Write a delivery file for each side ([rdf-store](../../rdf-store/SKILL.md), its templates). Both name the same record and the same two slots. The old release stays in its slot, which is the way back.
2. Copy the files of `templates/rollout/` beside the filled request, outside the released packages. Fill `rollout.toml`.
3. **List every copy the consumer reads besides the store:** files on devices, viewers, exports, caches. Ask the consumer's owner. The script can only look at what is listed.
4. **Give a reason for each answer that changes** in `answers_to_change`. `plan` names every answer that differs without one.
5. Run `plan` until it says `READY`.

Done when `plan` prints a digest.

## Rehearse, then ask

1. Rehearse on stores, copies and a record that no real consumer reads, with `environment = "rehearsal"`. The live `plan` refuses a rehearsal that names one of the same addresses or files. It compares them as they are written, so two names for one store are yours to rule out. Go there **and back**. Break it on purpose once: stop the load halfway, and leave one copy old.
2. Keep the last status report. It must say `restored`. The live `rollout.toml` names it as `rehearsal`.
3. Show the person who approves the live move the plan, the answers that change, the copies and who refreshes each one, the stop conditions, and what cannot be switched back. End your turn with that question.
4. Write `approval.toml` from their words, with the digest that they were shown. When a file changes afterwards, `move` refuses. Run `plan` again and ask again.

Done when the approval holds the person's own words about this digest.

## Move, and look

1. The consumer stops, or goes on with the old release, while `status` says so. It must ask `status`, because nothing else stops it.
2. Run `move`. `--clear` empties a slot that a stopped load left half full. `--apart` is the operator's word that the slot is separate; see the `rdf-store` skill before you use it.
3. Each holder refreshes their copy. The script writes to no copy.
4. Fill `consequences.toml` with whoever knows what was done on the strength of the old answers, also when the list is empty.
5. Run `status` until it says `moved`.

| `status` says | Meaning | Do |
|---|---|---|
| `not started` | Nothing was moved, and the consumer is whole on the old release. | Nothing. |
| `under way` | A store or copy is not where it was asked to be, or could not be read. Each line names it. | Follow `waits for` and `why`. After an interruption, run the same step again. |
| `repair open` | Everything is in place, and something that was done is not put right. | Its owner repairs it. See below. |
| `moved`, `restored` | Store, copies and consequences are all as asked. | Keep the report. |

`the consumer: stop` is an order for as long as it stands, whatever the verdict. So is any exit code but 0 and 3, for example when a file cannot be read. A program that asks `status` goes by the exit code. A version number that looks right changes nothing: the script compares contents and asks the questions again.

## Go back

Go back when a stop condition is met, when the consumer's owner asks, or when `under way` lasts longer than the plan allows and nobody can say when it ends. `status` then names the role to tell.

`back` needs no new approval. It needs the old side and `rollout.toml` exactly as they were approved, so leave those files, their names and the journal beside them alone until the rollout is finished. It works also when the new side is damaged or cannot be read. A rollout that was taken back is over: plan a new one to try again.

When the store's own copy of the old release is damaged, `back` cannot load into the slot in use. Load the old delivery into the other slot with `deliver.py`; `status` accepts the old release in either slot.

## Repair what no switch undoes

A payment, a notice or a report that went out stays out after `back`. For each one, a ledger of the `ontology` skill's `conclusions.py` gives two answers for the day that counted: by what was known then, and by all that is recorded now.

The ledger's question names in `expect` the answer that was acted on, and in `known` the day of the action. When the ledger gives another answer for that day, the consequence stays open until its owner says which is right.

- **Same answer:** the action stands.
- **Another answer:** the action needs a repair by its owner, with evidence, dated on or after the day from which the ledger gives the new answer. `status` does not compare the names of the owner and of whoever repaired it. Leave the old entry in the ledger. It shows why the action was right by what was known.
- **No settled answer:** its owner decides, and the ledger gets the entry that settles it.

## What always holds, and what holds only if people act

**Always**, whoever forgets what and wherever a run dies, `status` lets the consumer use only one whole release, the old one or the approved one, and says `restored` only when the old release is in place everywhere and no listed consequence is open.

**In the end** the old release is restored everywhere, after `back`, only under these conditions:

- interruptions end at some point, and the operator runs `back` again after each one;
- every holder puts their copy back, and no old device brings the new one in again;
- every owner of an open consequence repairs it;
- the old side's files are unchanged and the store answers.

Tell the person which of these depend on somebody, by role. The model in `formal/Rollout.tla` shows that leaving out the operator, a holder or an owner lets the recovery stall for ever.

## Limits

- A copy that is not listed is not looked at. A page can be right at its address and old in somebody's browser.
- The script cannot check who wrote an approval, or whether the statement that a list is complete is true.
- One person runs the steps. Two runs at once are refused only when one of them has already written to the journal.
- `status` says what was there when it looked. It looks twice and counts what was the same both times, so it misses only a thing that changed there and back in between. Ask it again before each use that matters.
