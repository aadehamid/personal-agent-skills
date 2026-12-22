# Delivering a release to a consumer

`scripts/deliver.py` ties one consumer to one release: the files, the questions it relies on, how long a copy counts as fresh, what to do when it is not current, and where the copy is. Its docstring describes each field, command, check and state.

## Choose the channel

A consumer that can read files needs no store. Give it the release package, and run `deliver.py ask` to show that the files give the expected answers. Add a store only when the consumer needs one, for example to query over the network. The release files stay the master copy either way.

## Two slots

A slot is one dataset that nothing else writes to. A store-based delivery has two. A new release goes into the slot that is not in use, so a load that fails cannot touch what the consumer reads.

- Two datasets of one server, or one dataset on each of two servers, both work. For a rehearsal, start the recipe in `docker/` twice, with two project names and two ports.
- The consumer reads the slot's address from the record at each start, or whenever its operator switches it. The tool changes the record and nothing in the consumer.
- The slot that is not in use still holds the release before, or a rejected load. `load` refuses it unless it holds exactly the release you are loading, or you pass `--clear`. `--clear` empties the whole dataset, so look at what it holds first (`rdfstore.py export`).
- Two addresses can lead to one dataset. `load` therefore writes only to a slot that was shown to be another dataset than the one in use: both answered at one time and held different data. The first load into an empty second slot shows it, and the record remembers it from then on. When nothing shows it, for example because the copy in use was lost or does not answer before a second slot was ever used, the tool refuses. `--apart` is your word that they are two datasets. Check the addresses and the server first, because the tool then writes, and with `--clear` it empties the slot.
- When you point an address at another dataset, start a new record. The old one remembers what was shown before.

## What the four checks separate

| Check | A failure means |
|---|---|
| graphs | A named graph was lost, or the dataset holds one that the release does not have |
| datatypes | A value changed its datatype or language, or a value was lost or added; the report names the graph and predicate |
| triples | Anything differs, blank nodes included, or two graphs share a blank node. Read the diff as in `no-loss.md` |
| answers | The store gives another answer than the contract expects, or none |

The store answers the questions itself, over exactly the graphs that the contract allows. When triples pass and answers fail, the data arrived and the store's query service is wrong: check for a query view, an inference setting or a cache.

## Go back to an earlier release

Run `load` with the delivery file of the earlier release and the slot that holds it. The tool finds the release there, checks it, and switches without writing. When that slot was emptied since then, the same command loads the release again from its files. Keep the delivery file and the files of a release for as long as you may go back to it.

## What each state asks for

| State | Do |
|---|---|
| current | Nothing |
| stale | Load what the delivery file names now: a newer release, or the same release with other files, questions or terms. When nothing changed but the days passed, load the same release into the other slot, which starts its days again |
| damaged | Something wrote to the dataset, or the store changed an answer. Load the release into the other slot, then find the writer |
| unavailable | Follow `if_not_current` until the store answers again, or load into a slot that answers |

Run `status` on a schedule that fits `fresh_days`, and before any use where a wrong answer is costly. It exports the whole copy each time.

## Limits

- `status` speaks for the moment it ran.
- Two loads at once are not supported. The second is stopped when the first has changed the record, but both may have written to one slot.
- The store must accept the graphs of a question as SPARQL Protocol parameters. The protocol lets a store refuse them, and then every load is rejected.
- A release file without a statement is refused, because a store keeps no empty graph.
- The tool sends no credentials. Use a trusted connection.
- Databricks is not a slot, because it has no SPARQL. `rdfstore.py roundtrip` already keeps its earlier table when a load fails.
