# Assess a change before anyone decides on it

Serves steps 3 to 5 and step 7 of `SKILL.md`. An assessment compares the baseline with a **trial candidate** and says which answers and which consumers break. It applies nothing. Its report is evidence for the plan and approves nothing.

Run the scripts from this skill's folder. The `ontology` and `ontology-validation` skills must stand beside it.

```sh
uv run --no-project --python=">=3.11" --with rdflib --with pyshacl python scripts/impact.py pin <file or package folder>...
uv run --no-project --python=">=3.11" --with rdflib --with pyshacl python scripts/impact.py assess <assessment.toml> --report <new.json>
uv run --no-project --python=">=3.11" --with rdflib --with pyshacl python scripts/impact.py check <assessment.toml> --report <report.json>
```

## Prepare the four inputs

1. **The register and the catalogue.** Use the project's own; there is one of each. If there is none, copy `templates/register/` and `templates/questions.toml` into the project, outside the released packages. The owner of each consumer attests its record. Fill a field from what that owner says, and leave a consumer out only when somebody says that it is retired or was never one.
2. **The trial candidate.** Copy the whole releases folder to a folder outside the project's releases, and build the changed packages there as candidates ([release.md](../../ontology/references/release.md), rules 13 and 14). When a package that requires a changed one is part of the same upgrade, build its next candidate too. For an ontology that somebody else publishes, change a copy of its files.
3. **The answer contracts.** Each question a consumer relies on needs a contract that passes on the baseline (`ontology-validation`, `templates/answer-set-contract.toml`). Take the expected answer from its basis, never from the candidate.
4. **The assessment.** Copy `templates/assessment.toml` beside the filled request. Take the class and the answer to the meaning-change test from step 3, the go-ahead from part 2, and the digests from `pin`.

Done when `assess` runs without an input error.

## Read the result

| Result | What it means | What to do |
|---|---|---|
| `KEEPS` | Every question that has a contract kept its answer, and every consumer that the change reaches was tested and held. | Go on to step 5 with the report. |
| `BREAKS` | An answer changed, or a consumer's records no longer fit. The change is major, also when it only adds something. | Give the candidate the major version, assess again, then plan how each consumer moves over. |
| `UNSETTLED` | Something is not known, so nobody may say that the change is compatible. Each `OPEN` line names it. | Settle the line with the role that owns it, or plan the change as major. |

- **A consumer that is `apart`** uses no module that changes or requires a changed one, and names no changed term and no changed answer. What nothing tests about it is listed under `untested`. It does not hold up this change, and it will hold up the first change that reaches it.
- **A question that waits for something** is listed as `untested`. It holds the result back only when a consumer that the change reaches names it.
- **"No shape that could fail looks at its records"** means that the records test nothing. Give the consumer a question, or records that a shape with a constraint applies to.
- **"None of its questions tests it"** means that a term changes and that no question of the consumer fails when the baseline loses that term. A query that only names the term does not test it. Give the consumer a question whose answer depends on the term.
- **An unknown dependency** is a package, question, term or property that a record names and nobody can find. Ask its owner. Take it out of the record only when the owner says that it is no longer used.
- **Two versions of one module** are never resolved by taking the higher one. Release the package that asks for the older version again, or let the owner of the deployments keep them apart. The report gives such a module no version, and names each package that asks for one.
- **A version that is not the step that the class needs** is open too. It asks for another version number, not for another class.
- **"Who uses this module is unknown"** needs a role that states that the register lists every consumer, in `register.toml`, with its words and the date.
- **The requester's yes does not lower the class.** Only new evidence does, in a new assessment.

A report holds while nothing that it read has changed. Run `check` before the plan is shown, and again before the approval of step 9. A consumer that retires, or a record that gets too old, ends a report as well. When it says `NO LONGER HOLDS`, assess again and show the new report. After an interruption, `check` the last report and go on with the step that its `go_on_with` names.

## Formally checked properties

Use this part when code around the ontology has properties that a model checker, a prover or a symbolic checker confirmed. A model that passed goes on passing after its code has changed, so its green result says nothing about the present code.

1. Keep one map of the properties (`templates/verified.toml`): for each one the approved invariant, the functions that carry it out, the files the check depends on, the folders where code can affect it, the names of the state it protects, and the commit at which it was confirmed. Any checker will do. Keep the scope to folders of source code: a link there, or a file that git ignores, cannot be compared, so it makes the property unknown.
2. Name the properties that a consumer relies on in its record, and the map in the assessment. To look at the map alone:

   ```sh
   uv run --no-project --python=">=3.11" python scripts/assurance.py <verified.toml> --repository <checkout>
   ```

3. For a **stale** property, compare the model with the code that changed, bring the model in line, and run the check again. For an **unknown** one, read the change that it names; if it cannot affect the property, the check still has to be run at the new commit before the map names that commit.
4. Leave the approved invariant as it is. Every change of the file that states it is shown for its owner, because what the text means rests on the definitions around it. When the present code does not meet it, tell the person: the code is wrong, or whoever approved the invariant changes it in a recorded decision.

Done when every property that an affected consumer relies on is `current`, or the plan says that this use has no assurance yet.

Where a project keeps the plan, results and review of its checks with the `way-of-working` skill's `verification_evidence.py`, that checker still decides whether the evidence is complete. This map adds which function, writer or bound changed, and who relies on it.
