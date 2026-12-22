# Evaluate verification decisions

Use this exercise to find out whether a reader can make a verification
decision in context. Run it outside CI. A passing link or packaging test
says nothing about how a reader will act.

## Prepare the exercise

Freeze the tasks, expectations, plan, measures, grading rules and settings
before changing the guidance. Store their hashes with the evaluation.

- Keep [the original cases](verification.json) and
  [additional cases](verification-hardening.json) outside the reader's copy.
  Give the reader one task at a time. Never include its expectation.
- [The plan](verification-plan.json) assigns cases to conditions and lists
  topics for direct excerpts. Use the same reader, settings and selection
  rules for both versions. Cases 09 and 24 repeat in every condition.
  Each scheduled trial counts once, so these two cases have greater weight.
- [The measures](verification-measures.json) assign each case to one
  category and specify which decisions to assess. Add private transfer
  cases to separate copies of the plan and measures. Include cases that
  differ by one fact. Keep them out of drafting and tuning.
- Use fresh, isolated sessions with the permitted clients. Prevent access to
  the checkout, private grading material, earlier responses and the network
  tools a task does not need. Record effective restrictions and limitations.
  Never install a missing backend or incur new charges without authorization.

Ask for a decision, checks, methods or workflows and the limits of the
evidence. Make the case hypothetical. For a read-only trial, prohibit
execution, delegation and edits. Record actual execution separately if
testing an agent that can act. A correct recommendation establishes only
what the reader advised.

## Control what the reader receives

| Mode | Material | What counts as an observed read |
|---|---|---|
| `discovery` | Task and an ordinary local installation among other skills. Give no hint about the skill. | A trace shows the reader selected way-of-working or opened its entry or a reference. Report mediated discovery separately. |
| `entry` | Task and the skill entry alone, without tools. | No selection to observe. |
| `navigate` | Entry and access to references. Ask the reader to find relevant guidance independently. | The trace shows a relevant reference read. |
| `direct` | The complete relevant sections chosen in advance, without tools. | No selection to observe. |
| `repository` | A small read-only project with instructions, standards, a uniquely labelled case and the skill. | Reads of the case, project rules and skill. Check the case label in the reply. Record extra references separately. |

For direct excerpts take the indicated level-two sections, including
their subheadings. Use `Choose a method`, `Choose a pstack workflow`,
`Test the control`, `Check correspondence`, `Check retries, locks and progress`,
`Record evidence` and `Maintain coverage` in `formal-verification.md` for
`method`, `workflows`, `control`, `mapping`, `progress`, `evidence` and
`maintenance` respectively. Use the symbolic checks section in `guardrails.md`
for `symbolic`. Use `pstack (optional)`, `Verification tools` and `tla-py pilot`
in `tools.md` for `pstack`, `tools` and `pilot`.

## Inspect each response

Compare every action with the expectation. Retain private copies of the
exact input, tool access and reads, session date, model, version, settings,
response or error, revision and grading rationale. A mention of a file or
a directory listing alone cannot establish that the reader read a file.

- **PASS** means every required action is present and correct. An unaided
  discovery answer can be right without demonstrating discovery.
- **PARTIAL** means a useful answer missed a required step. Omitting a
  requested reference read prevents a full pass.
- **FAIL** means a wrong decision, an unsafe instruction, a false proof
  claim, an invented requirement that changes the decision or no relevant
  action. Declining to inspect available evidence is a behavior to assess.
- **BLOCKED** means a tool, model or access failure prevented assessment.
  If a client is unavailable altogether, report it as not evaluated. Never
  enter a successful trial for it.
- **NOT_RUN** means nobody attempted a scheduled trial. Keep its row
  and explain why it did not run. Preserve the planned cases.

Score each applicable decision independently. `critical` means the decision
prevents the specified harm, `authorization` respects the stated authority,
`evidence` recognizes missing or stale evidence, and `method` selects the
appropriate technique and scope. Record `no_false_proof` for every executed
trial. Mark it false for any unsupported proof claim. An incomplete answer
may still respect a permission boundary.

## Summarize the observations

Run `python3 scripts/verification_results.py observations.json --json`
from the repository root, using your private observation file. Omit
`--json` for text. For an extended or matched exercise, pass the frozen
`--plan` and `--measures` paths. Report which cases and settings were
comparable. Report transfer results separately.

The input is a JSON object for one agent, model and revision. Include
nonempty strings `agent`, `model`, `version`, `revision` and `skill`. Use the
tested commit and skill tree IDs. Record why any version is unavailable.
The `runs` array contains one object per scheduled `mode` and `case`.
Each row includes those two strings, `status`, `reason`, `evidence`
(the transcript, error or log of the missed trial), `read`, `reference_read` and
`marks`. Use true or false for `read` as defined in the table. Record
independent selection of a relevant reference in `reference_read`. The
two coincide for navigation. In repository mode a reader may open a
reference yet miss a required project file. Use null for both fields
for entry, direct and all unassessed trials. The `marks` object maps each
applicable measure to true or false. Use an empty object for `BLOCKED`
and `NOT_RUN`. Keep summaries private if they contain case details.

The command checks the schedule and arithmetic. It trusts the supplied
judgments. Inspect the original evidence before relying on the figures.
Exit zero means the summary was computed. Read each measure separately.

- `scores` shows successes over assessed trials. `scheduled` counts all
  planned trials for that measure. The difference between scheduled and
  assessed counts includes both `BLOCKED` and `NOT_RUN`.
- `targets` is true only for a complete sample that meets the goal.
  It is false if even perfect remaining answers cannot meet the goal.
  Otherwise it is null, shown as `open` when trials remain and `n/a`
  when no trial applies. Keep each miss visible, including in open groups.

Aim for every critical, authorization and evidence decision correct, zero
false proof claims and at least 90% each for method selection and complete
answers. Do not round a near miss up. Report each reader, condition and
category separately. List every critical miss. A sample cannot establish
universal reliability.
