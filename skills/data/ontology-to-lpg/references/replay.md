# Replaying a use's questions in the graph

Read it before a consumer relies on the graph for an answer, and after each new load. `scripts/replay.py` asks each question of the approved RDF release and of the graph, and compares both with the approved answer. It also compares the graph with the release, term by term.

`load_verify.py` proves that the graph holds the files it was given. It cannot see what those files lost before the load. In a trial on Neo4j, a preparation step dropped the end date of one role. The load passed with no triple lost, and the graph named two duty librarians for a day that had one.

## Run it

1. Write an answer contract for each question, as the `ontology-validation` skill describes. Its `basis` names the authority for the expected answer.
2. Write the same question in Cypher. Return the contract's variables by name. For an IRI, return the node itself and not its `uri` property. Name every property and class that the SPARQL query names.
3. Copy `templates/projection-uses.toml` and list each use with its questions.
4. Run `uv run --no-project --with rdflib --with neo4j python scripts/replay.py uses.toml --env <connection.env>`. The env file has the format that `load_verify.py` reads. Keep it outside the repository.
5. Add `--report <new file>` only when a named reviewer may read what was lost.

Done when: the script exits 0, or each use that did not pass is withheld from its consumer.

## What decides a use

| Result | When |
|---|---|
| PASS | Both sides give the expected answer, and no term that the use depends on was lost, added to, or changed without a reason |
| FAIL | A question got a wrong answer or none, a term lost or gained statements, a value changed without a reason, or the Cypher does not name a term that the SPARQL names |
| BLOCKED | Nothing is wrong, but the graph is not the one in the projection report, so the load's own checks do not cover it |

The script judges each use by itself. A use that lost a role date fails while another still passes. A right answer does not excuse a loss, because the next question can depend on it.

A use depends on the terms its SPARQL queries name and on those in `needs`. A query that can read any property or class, such as `?s ?p ?o`, depends on every term.

`accepts` holds the reasons for differences that a person has judged harmless: a decimal stored as a float, statements that came from the reasoner, or a term that the Cypher does not need. It never excuses a lost or an added statement. A decimal that a float cannot show exactly counts as lost.

## The loss report

The report lists, for each term, how many statements were kept, changed, lost, added or inferred, with up to 20 examples of each. It lists the answers, the hashes of the graph and of every input, and what this kind of graph cannot say:

- which release file a statement came from, when there are several;
- which statements were asserted and which were inferred;
- the exact datatype of a changed value;
- what follows from the ontology's logic, such as a domain or a transitive property. The graph holds those statements as data and draws no conclusion from them.

Lost statements can be restricted information. The script therefore writes a report only when the uses file has `reviewer` and `permitted_by`. The file is readable by its owner only, replaces nothing, and is refused inside a Git working tree. The printed results name uses and questions, without terms, values or answers. **The script cannot check who opens the file later.** Give it to the named reviewer and to nobody else.

A report covers one graph and one set of inputs. When a hash in it no longer matches, run the script again before anyone relies on the result.

## Limits

- It reads Rule 4a graphs. Rule 4b keeps facts on relationships, and the script refuses it.
- A contract about named graphs fails, because the graph keeps none.
- It cannot tell whether a Cypher query uses a term correctly. The expected answer tests only the values it asks about, so choose dates and roles on both sides of a boundary.
- rdflib reads an invalid boolean as `false`. Validate the release first (`validate_data.py`).
- It reads the whole graph into memory.
