# ontology-lifecycle

An agent skill that notices when something a released ontology rests on has changed, even when nobody said so. A library lends books for 21 days and its ontology says 21. The policy upstream changes to 14, and the message about it is lost. Every check inside the project still passes, because each compares the ontology with itself. This skill compares the policy with the version the ontology was built from, opens one case, suspends the letters that ask for late books, and names the person who has to answer by when.

It changes no ontology. A false alarm ends here, with the owner's words and evidence. A real change goes to the `ontology-change` skill. Its case closes after the repair was found at everything the letters are printed from, stayed there for the agreed days, and was accepted by the owner of the letters. If a letter with the old rule turns up later, the same case opens again.

This README is for people. Agents read `SKILL.md`.

## Files

| Path | Who reads it | What it does |
|---|---|---|
| `SKILL.md` | the agent | How to handle an incident and how to set up what is watched. |
| `scripts/portable.py` | `watch.py` | A byte-identical copy of ontology-engineering's `portable.py`: locks and replacing a file on Linux, macOS and Windows. The repository's `scripts/test_shared_request.py` keeps it equal to the master. |
| `scripts/watch.py` | the agent | Looks at every watched item, keeps the ledger of cases, and gives each use a state. Its docstring holds the file format and the exit codes. |
| `templates/watch.toml` | the project | What is watched, for which uses, who acts, and what stops on its own. |
| `scripts/retire.py` | the agent | Says whether a term or a release may be deprecated, lose support or be retired today, and what is missing. |
| `templates/retirement.toml` | the project | The plan of a retirement: why, what to use instead, who was told, who accepted a risk, and which questions the old release must still answer. |
| `formal/MissedChange.tla`, `formal/MissedChange.cfg`, `formal/MissedChangeFound.cfg` | a maintainer | The model of lost messages, failed looks and dismissals: what always holds, and when a change is found in the end. |
| `formal/CaseClosure.tla`, `formal/CaseClosure.cfg`, `formal/CaseClosureAtOnce.cfg` | a maintainer | The model of closing and reopening one case, with receipts that are late or delivered again. |
| `scripts/test_closing.py` | the check script | The tests of closing and reopening, in a library and in a bakery with a real store. They also run the second model. |
| `scripts/test_retire.py` | the check script | The tests of the retirement check, on real packages and a real register. |
| `scripts/test_rehearsal.py` | the check script | The whole life of a module in a bakery and in a clinic: a missed change, a repair, stale output, a false alarm, an exception and a retirement. |
| `scripts/test_watch.py` | the check script | The tests. They also run the model, and `terms.py` itself with spaCy and rdflib. |
| `scripts/check_request.py` | the agent | Checks a request when an incident starts without the coordinator. |
| `scripts/request.py` | `check_request.py` | A byte-identical copy of ontology-engineering's `request.py`. The repository's `scripts/test_shared_request.py` keeps it equal to the master. |
| `README.md` | you | This page. |
| `SOURCES.md` | you | Where the skill comes from, and when to check it again. |

## What it watches

| Kind | What a scan compares |
|---|---|
| `source` | A file with the SHA-256 of the version the ontology was built from. |
| `property` | Checked code with the commit its check was confirmed at, using `assurance.py` of `ontology-change`. It then runs the check, and a witness that tries the property on the code itself. |
| `exception` | Today with the exception's last day. |
| `checker` | Whether a program is there and is the version expected. |
| `terms` | The approved labels, the passages that mention each concept, and every readable line in order, with an approved baseline. New, changed, moved and removed lines count. It reads the report of `ontology-discovery`'s `terms.py`; the scan itself needs no spaCy. |
| `rollout` | What a consumer's store and all its copies hold now, as `ontology-change`'s `rollout.py` finds it, with the release they have to hold. |
| `receipt` | What the holder of a copy elsewhere wrote that it holds. It counts from the moment they looked. |

A property ends in one of four ways. It is *in sync*. It was *updated*: the model was brought in line and confirmed again. It is a *bug*: the witness fails on the real code. Or it is *blocked*: a run is missing, did not finish, or the model is behind the code.

## What it guarantees, and how that was checked

**Property.** A use counts as supported only when everything it rests on was really compared within the agreed number of days, and no open case reaches it. **Harm if it breaks:** letters, payments or reports go out on a rule that no longer holds.

- TLC checks this on the model for one item, two harmful and one harmless content, three changes and three failures, over 2,393,559 states. A second configuration shows that a harmful change that stays is found in the end, if scans go on and the source comes back. Each of the five guards is removed in turn, and each time the model fails.
- CrossHair confirms the four pure rules over all their paths: the state of a use, the disposition, who gets the case, and when it may be dismissed.
- The tests run the script on real files, real git commits and real `terms.py` reports, with eight scans at once.

**Property.** A case closes only when every use it reaches was found with the repair after the last trouble, for the agreed days, and its owner accepted that repair. **Harm if it breaks:** everybody believes that the letters were corrected, and they still go out with the old rule.

- TLC checks this on a model of one case and one consumer over six days, with up to two closings, over 280,329 states. A second configuration without observation has 466,153. Each of the seven guards is removed in turn, and each time somebody accepts or closes a case wrongly.
- CrossHair confirms the three pure rules: whether a look carries on an unbroken run of good looks, whether that run proves the repair, and when a case may be closed.
- The tests deliver an old success after the reopening, and move a real store and its copies there and back. The model has no watch file, and a look takes no time in it. So only the tests show what happens when a pin, a use or an item is changed, taken out or put back, and when a look takes long. Two tests change the rollout file and the watch file before each single read that a command makes, and put it back before each later one.

**Property.** A term or a release counts as retired only while no registered consumer relies on it unless its owner accepted exactly that, no newest release names it unless the approver let exactly that stay, and its history still answers. **Harm if it breaks:** something that is still used is switched off, or old records come to mean something else.

- `retire.py` keeps no state between runs, so it has no TLA+ model. CrossHair confirms its four pure rules: what counts as a ground (for up to three grounds), when a consumer stands in the way, whether a notice came in time, and when a consumer has left.
- The tests break each condition in turn and see the retirement refused.

The model assumes that a receipt is true. The models are kept in step with the script by hand.

## On Windows

On each change, CI runs the tests of these scripts on Windows Server 2025 with Python 3.11, in an account without administrator rights. It also starts the scripts in Windows PowerShell, by the commands that this skill prints. Neither WSL nor Docker is used. Windows 10 and 11 have not been tried.

- Skipped there: a folder that its mode closes, and a link in place of the lock file, since many Windows accounts cannot make a link. The TLA+ models and the CrossHair conditions are checked on Linux.

## What it does not do

- It stops no program. Each consumer has to ask `watch.py status watch.toml --use <id>` before it reads, and go on only on exit 0.
- A change is unseen until the next scan. `status` reports the last looks and makes none.
- It knows only what the watch file lists. Somebody states what is left out, and the script cannot check that statement or any other person's words.
- It cannot tell whether a receipt or an acceptance is true. For an acceptance it checks the role, the day and what it is about. For a receipt it checks the date and the item, and it repeats the name in `by` as written.
- Every command except `status` and `baseline` notes what the watch file says. What was changed and put back between two runs leaves no trace.
- A command judges by one version of the watch file and of the files that its pins name. When one of them changes before the command writes, the command starts again, three times at most, and then refuses. An edit that comes after its last look counts for the next command.
- A store and its copies have no common moment at which a program could read them all. A look reads each of them twice. It misses only what goes wrong and right again between its reads.
- It cannot find a consumer that no use names. A use without `served_by` keeps its cases open.
- It does not find a consumer that nobody registered, before a retirement or after it. It judges a consumer by the terms, the releases and the questions in its record, and by the packages that these lead to. What the record leaves out stays unseen.
- It finds a term in statements, datatypes, and the queries of shapes and questions. It does not judge whether a statement that names the term does harm: a person decides that for each one, and says whether it passes a use on. It does not see through a query that puts an IRI together while it runs, and it does not look into the code or the data of a consumer.
- It compares what a release says about a term itself. A new statement about another term, an equivalent or a broader one, can still change what a reasoner concludes about it. The review of that other change has to see this.
- It judges the answers of the past and of a consumer with `check_answer.py`, as every contract is judged. That takes `001` and `1` for the same number. Whether a later release keeps a statement is compared as it is written.
- For the retirement of a whole release it reads what each consumer runs, and none of their questions.
- It reads the RDF files of a package by their suffix, and no table, query file or changelog. It takes `<module>.jsonld` for the copy that `build_package.py` makes, and any other JSON-LD stops the check. Questions run on each package's Turtle and shapes.
- It takes the terms out of a question one by one, and then all together. It does not try every group of three or more terms, so it misses a question that fails without two of them and passes again without all.
- It takes the end of a consumer as a fact of the past. A retired record needs no newer attestation; the statement that the register is complete has to cover a consumer that came back.
- It deletes and archives nothing. The retention rule is recorded, and nothing checks that somebody follows it.
- It calls a source changed when any byte differs, a new layout included. A person dismisses that once for each version.
- For `terms`, it says that a line holds no known term. It cannot say that the line holds a missing one. It trusts that `terms.py` wrote the report, and checks that the report is about the present files.
- It cannot compare lines of a document that may not be read here. It counts them, and sends each new version of such a document to a person.
- A report about something that nobody watches can be dismissed on evidence alone, because there is nothing to look at. To close such a case, every use still has to show the repair and its owner has to accept it.
- It runs the check, the witness and the checker commands that the watch file names. It cannot stop such a command from writing files, and it does not notice when the program behind a checker command becomes another one.
- The ledger holds no text of a document. For a changed property it names the file, and `assurance.py` shows the lines. The words that a person gives to `report` or `dismiss` are kept as given.
- The ledger shows an edited or missing line in the middle, not lines cut from the end. Keep it under version control or in a backup.
- It needs a file system whose locks work. Some network drives do not have them.
