# Teaching how an ontology was made, from its own decisions and evidence

Status: Decided  
Date: 2026-12-23  
Answers: [2026-12-23-teaching-guide-answers.md](2026-12-23-teaching-guide-answers.md)

## Context

Colleagues who join later have to learn how a rule was decided, checked, released and taken back. A guide written by hand explains that well on its first day. Later a decision is replaced, a planned review reads like a finished one, or a picture of a checked model is taken for a proof. Nothing in the text shows it.

The harm is a colleague who takes something for decided, reviewed or proved that is not, or who sees something that was not meant for them.

## Decision

The design below is the agent's, made under a standing delegation from the owner for this work; the owner can reverse it.

- **The guide is built from a small file and never edited.** `guide.py` reads the author's explanations, the sources and the evidence, and writes one Markdown file. A second command says whether that file is still what its sources give.
- **The tool writes the words that carry weight.** Whether a source is a decision comes from the source's own status. Whether a step was done comes from a named run with its evidence. What a model shows comes from TLC's output.
- **A quote is one or more whole sentences** below a named heading, word for word. Part of a sentence is refused, because it can drop the "unless" of a rule.
- **Only the tool writes in bold inside the text.** An author could otherwise write a count or a result that looks like the tool's own.
- **A run says whether it was completed.** A review that stopped after one file is not a finished review.
- **Every path has evidence, approval and recovery.** Each path says how many steps were done on real material, shown on made-up material, not done, or only explained. It says when none of them is a finished review.
- **When the tool is not sure, it refuses.** A decision needs a status that says so and nothing more than a date, and a status that the tool does not know is refused. A list of words for "replaced" would always miss one. A sentence after a colon, or one whose end is unclear, cannot be quoted.
- **A parser reads the sources.** The first version read Markdown with rules of its own, and a review found a commented-out status, a heading in another style and a quote from the wrong section that got through. markdown-it-py, pinned, replaced those rules. Quotes and hidden phrases are compared with the words that a reader sees, so a sentence in a comment, in code or in the title of a link is no quote.
- **Six things can be said of a model:** the rule breaks, no break in this small model, no result because of another problem, stopped early, out of date, and not run. The bounds, what is taken for granted and what is not covered always stand beside them.
- **The guide explains its own words.** It opens with what each label means and that a changed file is not yet a bug. The first reader, an agent that had seen nothing else, could not tell these apart without it.
- **A chart is a picture and no evidence.** The steps of a counterexample are in a table, so that a reader who cannot see the chart loses nothing.
- **What is not for the audience stops the guide.** Leaving it out silently would mislead the reader about what is there.
- **It belongs to ontology-visualization,** beside the view in which readers review rules.

## Consequences

- The tool needs one small library, which the command fetches or a prepared environment holds.
- Any change of a source stops the guide, also a corrected spelling. Somebody has to read it again.
- The author is still trusted: that an explanation is right, that a run was of the named kind and shows the stated result, and that TLC's output came from the named model and config.
- A difference between a model and its code is reported as out of date. Which of them is wrong is for a person to find out.
- A good guide still needs a reader. The skill asks for one person who uses exactly this guide without help, and for a note when nobody has.

## Alternatives considered

- **A page written by hand, with links to the decisions.** A link still works when the decision behind it was replaced.
- **A guide written anew by a language model each time.** Two readers would get two explanations, and nobody could check either once.
- **An interactive page.** It would need a program to keep up to date, and the text already works in every viewer of Markdown.
- **Taking the result from the chart.** A chart can be drawn from any run, or from none.
