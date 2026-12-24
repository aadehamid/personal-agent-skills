# Ontology visualization

This skill helps an agent build and maintain an ontology viewer in any domain.
It focuses on whether readers can understand terms, distinguish layers and
follow connections within and between modules. It covers both new viewers and
updates after ontology releases.

Ask the agent to use `ontology-visualization` with your source release and the
questions readers need to answer. The skill helps it choose views, preserve RDF
meaning, test the interface and prepare a delivery artifact. It supports offline
and hosted viewers without prescribing one renderer.

The method keeps ontology changes separate from presentation changes. A guide
or layout update can use the same ontology release without changing packages or
reloading stores. Publication follows the consuming project's authorization and
review requirements.

A viewer built from a release is an optional part of stage 6, the knowledge graph, in the
`ontology` skill's `references/stages.md`. It reads the release and never
changes it.

It also carries a small viewer for reviewing rules, `scripts/claim_view.py`. A
reader finds a rule and its exceptions, compares two revisions, and comments on
one rule in Plannotator. A steward's answer then appears on that rule, with the
revision it is about. See "Reader review" below.

For colleagues who were not there, `scripts/guide.py` builds a teaching guide
from the decisions and the evidence themselves. See "Teaching guide" below.

## Files

| Path | Reader | Purpose |
|---|---|---|
| `SKILL.md` | Agent | Entry point and routing for a new viewer or an update. |
| `references/playbook.md` | Agent and person | The method from reader tasks through construction, validation, delivery and later releases. |
| `assets/visualization-brief.md` | Agent and person | A project brief to record scope, source and acceptance evidence. |
| `assets/claims-view.toml` | Agent and person | The view file of `claim_view.py` to copy: which rules, which revision, which questions. |
| `assets/claim-answer.toml` | Steward | A steward's answer to one comment, to copy. |
| `scripts/claim_view.py` | Agent and person | Shows rules with their exceptions and evidence, sends a comment on one claim, writes the steward's answer and says which approvals count. Needs rdflib and owlrl, and the ontology-engineering and ontology-discovery skills beside this one. |
| `scripts/test_claim_view.py` | Maintainer | Its tests, with a stand-in for Plannotator and an optional run of the real one. |
| `assets/teaching-guide.toml` | Agent and person | The guide file of `guide.py` to copy: sources, runs, paths and models. |
| `scripts/guide.py` | Agent and person | Builds a teaching guide and says whether it is still current. Needs markdown-it-py. |
| `scripts/test_guide.py` | Maintainer | Its tests, with output in the form that TLC 1.7.4 gives. |
| `agents/openai.yaml` | Skill host | Display metadata and a suggested invocation. |
| `SOURCES.md` | Person and maintainer | Sources, provenance, limitations and update instructions. |
| `evals/README.md` | Evaluator | Behavioral tasks and assessment criteria. |
| `evals/evidence-2026-11-07.json` | Maintainer | Local evaluation reports, inputs, artifact paths and hashes. |
| `evals/results-2026-11-07.md` | Person and maintainer | Observed results, corrections and coverage limits. |
| `evals/evidence-2026-11-08.json` | Maintainer | Guided-path trial artifacts and hashes. |
| `evals/results-2026-11-08.md` | Person and maintainer | Guided-path trial results, fixture correction and limits. |
| `evals/fixtures/v1/catalog.ttl` | Evaluator and test tools | Catalog classes, a taxonomy, multilingual definitions and a constraint. |
| `evals/fixtures/v1/lending.ttl` | Evaluator and test tools | Lending terms, a cross-module range, a second constraint and a lexical literal. |
| `evals/fixtures/v1/workflow.ttl` | Evaluator and test tools | Guided paths, stage order, shared parents and a cyclic hierarchy. |
| `README.md` | Person | This overview and current status. |

## Reader review

`claim_view.py` runs inside `reader.py`, the reading service of the
ontology-engineering skill. Both use one access file, so a view shows only what
that caller may query and quote.

**What a comment is tied to.** The claim, a digest of its words, exceptions and
evidence, the revision's name, and the digest of each graph. An approval counts
only while all of that is what the reader would see now. A new revision needs new
approvals, also for rules whose words did not change. An approval that came with
words waits for the steward.

**When a withdrawal takes effect.** When `reader.py apply` returns, no page that
it closed leaves a view. A page is made of several answers, so the view looks at
every permission again, under the same lock, just before the page leaves. The
same holds when a rule goes to Plannotator and when a comment goes to the intake
folder. A comment is sent only while the same reader may still read everything
they saw and it still says the same. If it is not sent, the tool prints the reader's
words back.

**What Plannotator gets.** One rule on one page, in a temporary folder that is
removed afterwards. Its sharing, history, update checks and daily usage message
are off for that run. Version 0.29.19 is accepted, because its answers were tried;
another version is refused until somebody runs the test below with it and adds it
to `TESTED`.

```bash
cd scripts
REAL_PLANNOTATOR="$(command -v plannotator)" uv run --no-project --python=">=3.11" --with rdflib --with owlrl \
  python -m unittest test_claim_view
```

**What it does not do:**

- A page on the screen stays there until the reader leaves it. The browser's
  history keeps its address, which names the claim, and its title.
- With scripts switched off, a browser may show a kept page when the reader goes
  back. The pages work without scripts otherwise.
- Plannotator's own window keeps the rule on the screen until it is closed, and it
  has features that send text away, such as asking an AI.
- Whoever has the printed address and works on the same computer reads as that
  caller.
- The comparison is of words and of the answers to the view's questions, in any
  order. It does not judge what other words mean, or what follows when an
  exception is no longer there.
- A steward's answer keeps the digest of each source that the comment rested on.
  Whoever may query the answer's graph can read that digest.
- The words of a comment go into the answer as they are. The steward checks that
  they quote nothing that readers of the answer may not see.
- Comments and answers belong to the exact content of their graphs. When a graph
  gets other content under the same IRI, the view and `standing` no longer show
  them. Give each revision its own IRIs. `reader.py` knows a graph's premises by IRI
  alone, so it still serves such an answer to a direct query until its table is
  taken out of the access file.
- `standing` says nothing of comments on graphs that its caller may not read, not
  even that there are any.
- An approval says who agreed, not that they still have the role.

## Teaching guide

A guide that somebody writes by hand slowly becomes wrong: a decision is
replaced, a planned review reads like a finished one, a picture of a model looks
like a proof. `guide.py` keeps the author's explanation apart from what a file
shows. It stops when a source or the evidence of a run changed. When a model, its
config or its code changed, it leaves out the result and says so.

| The guide says | Because |
|---|---|
| "a decision", or "not decided yet" | The source names one plain status that says decided, approved or accepted, or that this is still open, with at most a date. Any other status stops the guide. A source without one is called "no recorded decision". |
| Checked, Reviewed, or Shown on made-up material | The author names a run of that kind, and its evidence is unchanged. Its result is marked as the author's words. |
| Begun, not finished | The author says that the run stopped before its end. A review like that does not count as a finished one. |
| Not done | The author gives the reason. Each path counts these steps, and says when none of them is a finished review. |
| The rule breaks in this model | TLC's output names that rule, and its steps are in the table. Without a named program, the guide adds that this is no bug in any. |
| No break found in this small model | TLC finished with no state left and no other problem. The config stands beside it. When the config joins states with VIEW or SYMMETRY, the guide says that a break can go unseen. |
| No result for this rule | TLC reported something else, such as a deadlock or another broken rule, or the model has no possible start. |
| Stopped early, Out of date, or Not run | TLC did not finish; the model, its config or its code changed; there is no output. |

Only the tool writes in bold inside the text, and the guide says so at its start. A
sentence of the author that looks like a count or a result therefore stands without the
bold word.

A thing that is not for the guide's audience stops the guide, and so does a phrase
from the list of hidden ones. The message names the phrase by its number only.

**What it does not do:**

- It takes the author's word that an explanation is right, that a run was a check, a
  review or a demonstration, that it was completed, that its evidence shows the stated
  result, and that TLC's output came from this model and config.
- It quotes a whole paragraph or list item and never a part of one. It refuses a
  paragraph after a colon, in a table, a nested list or an HTML element, with a note or struck
  out words, or without a full stop at its end. A list item must hold nothing else. One that
  the source itself quotes must be all that is quoted there and the first thing below its
  heading, and the guide says so. It cannot see that another paragraph takes something
  back.
- It reads a status only at the top of a source and below a heading "Status". A source
  with a status may have only lines such as "Date: 1 May" at its top, between its title
  and the next heading. Below that, a source that says it was replaced is noticed only
  when a heading has such a word.
- It refuses more than it must. A second mention of a status, or a word such as
  "replaced" at the top or in a heading, stops the guide also when it is about something
  else.
- It reads TLC's plain output, not the form that `-tool` gives. It does not notice a
  module that replaces one of TLC's own from another folder than the model's. For a
  module that TLC read from such a folder, it takes the author's word that the named file
  is the same one.
- It finds hidden phrases as they are written, not a paraphrase.
- It says that a source changed, and not whether the change matters.
- The chart is Mermaid, which the reader's program draws. The table says the same
  without it.

## On Windows

On each change, CI runs the tests of these scripts on Windows Server 2025 with Python 3.11, in an account without administrator rights. It also starts the scripts in Windows PowerShell, by the commands that this skill prints. Neither WSL nor Docker is used. Windows 10 and 11 have not been tried.

- `claim_view.py` refuses to start Plannotator through a batch file (`.cmd`, `.bat`), because Windows gives the arguments of such a file to its command interpreter. Name the program itself. The tests use a stand-in: neither Plannotator nor a browser has been tried there.

## Status

The teaching guide was added on 2026-12-23 and decided in
`docs/decisions/2026-12-23-teaching-guide.md`. No person outside the work has tried a
guide built with it yet.

Reader review was added on 2026-12-22 and decided in
`docs/decisions/2026-12-22-reader-review.md`. In Chrome, a rule and its exception
were found and a comment was written and sent in Plannotator with the keyboard
alone, and the accessibility tree held every heading, label and link. Nobody who
uses a screen reader has tried it yet. The same trial found that Chrome's Back
button brought back a page after the permission was withdrawn; the pages now empty
themselves when the reader leaves.


The three initial behavioral tasks passed on neutral Catalog and Lending fixtures on
2026-11-07: a first build, an ontology release update and an additive
documentation update. The trials checked source fidelity, existing links,
phone reading paths and the extracted offline artifacts. Browser coverage was
Chrome only; these small fixtures do not establish large-graph usability.
A focused follow-up corrected clipboard and audit-report defects in the
evaluation output, and a release-delta check that accepted invented entries.
Independent review then found anonymous-node identity and method-version
coverage gaps. A further release-update trial passed after the playbook changed;
it checks complete deltas and historical anonymous links when a new constraint
changes canonical IDs. A second successive update checks historical destinations
across three releases. Further focused checks cover correspondence metadata and
a review that applies only to the previous candidate.
See the evaluation results for method hashes and coverage, and the pull request for repository
checks and review. No renderer or hosting service is installed by the skill.

A guided-path trial passed on 2026-11-08 using Catalog and Workflow fixtures.
It exercised stage order, shared parents, cycles, saved paths and cross-module
connections in an extracted offline candidate. A review follow-up strengthened
the path assertions and added UI mutation controls. The results record the
fixture correction, Chrome-only coverage and other limits.
