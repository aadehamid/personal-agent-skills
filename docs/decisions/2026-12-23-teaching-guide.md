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
- **A quote is a whole paragraph or list item** below a named heading, word for word. A part of one is refused, because it can drop the "unless" of a rule. Decision records often put the decision itself in a quotation right below its heading. That one can be used when nothing else is quoted there, and the guide says that it stood in a quotation.
- **Only the tool writes in bold inside the text.** An author could otherwise write a count or a result that looks like the tool's own.
- **A run says whether it was completed.** A review that stopped after one file is not a finished review.
- **Every path has evidence, approval and recovery.** Each path says how many steps were done on real material, shown on made-up material, not done, or only explained. It says when none of them is a finished review.
- **The tool accepts only a form that it can check completely, and refuses the rest.** Earlier versions tried to find where a sentence ends and which wording means "replaced". Each review found new wordings, because ordinary text has no end of them. Now a quote is a whole paragraph or list item, and a source names one plain status, with nothing at its top but lines such as "Date: 1 May". The decision records of this repository that state a status already have that form. A second mention of a status, or a word such as "replaced" there or in a heading, stops the guide.
- **A parser reads the sources.** The first version read Markdown with rules of its own, and a review found a commented-out status, a heading in another style and a quote from the wrong section that got through. markdown-it-py, pinned, replaced those rules. Quotes and hidden phrases are compared with the words that a reader sees, so words in a comment or in the title of a link are no quote.
- **Six things can be said of a model:** the rule breaks, no break in this small model, no result because of another problem, stopped early, out of date, and not run. The bounds, what is taken for granted and what is not covered always stand beside them.
- **The guide explains its own words.** It opens with what each label means and that a changed file is not yet a bug. The first reader, an agent that had seen nothing else, could not tell these apart without it.
- **A chart is a picture and no evidence.** The steps of a counterexample are in a table, so that a reader who cannot see the chart loses nothing.
- **What is not for the audience stops the guide.** Leaving it out silently would mislead the reader about what is there.
- **It belongs to ontology-visualization,** beside the view in which readers review rules.

## Consequences

- The tool needs one small library, which the command fetches or a prepared environment holds.
- Some sources that are in force cannot be quoted, because they name their status in an unusual way or twice, or have other text above their first section. The author then corrects the source or explains the step without a quote.
- Any change of a source stops the guide, also a corrected spelling. Somebody has to read it again.
- The author is still trusted: that an explanation is right, that a run was of the named kind and shows the stated result, and that TLC's output came from the named model and config.
- A difference between a model and its code is reported as out of date. Which of them is wrong is for a person to find out.
- A good guide still needs a reader. The skill asks for one person who uses exactly this guide without help, and for a note when nobody has.

## Alternatives considered

- **A page written by hand, with links to the decisions.** A link still works when the decision behind it was replaced.
- **A guide written anew by a language model each time.** Two readers would get two explanations, and nobody could check either once.
- **An interactive page.** It would need a program to keep up to date, and the text already works in every viewer of Markdown.
- **Quoting single sentences.** Shorter, but no simple rule finds the end of a sentence with short forms, brackets, quotation marks and struck out words. A paragraph also shows the reader what stands beside the rule.
- **Taking the result from the chart.** A chart can be drawn from any run, or from none.
