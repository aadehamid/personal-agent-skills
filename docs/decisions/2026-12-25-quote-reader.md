# The quote checker reads text with a Markdown parser and an HTML parser

Status: Decided, with the agent's details.  
Date: 2026-12-25  
Answers: [2026-12-25-quote-reader-answers.md](2026-12-25-quote-reader-answers.md), and item e of [2026-12-25-open-items-answers.md](2026-12-25-open-items-answers.md) for the details

## Context

This is the agent's account. `kb quotes` checks that every quotation on a page is in its sources. For that it must know what a reader sees of each text. The code did this with its own patterns for links, tags and code. [Pull request 188](https://github.com/aadehamid/personal-agent-skills/pull/188) corrected many of them, and each review round found new ones. It merged with seven groups of wrong results listed as not fixed.

## Decision

The agent asked:

> **Quote reader.** Do you want a separate pull request that takes the visible text from the CommonMark parser and an HTML parser? I recommend yes, because three reviewers found new cases in every round of patching. One rule is yours first: does `<code>` hold text as written, or what CommonMark renders? I recommend text as written, which is today's rule.

The owner answered on 25 December 2026:

> yes to 1-3

So:

1. The visible text comes from the CommonMark parser (markdown-it-py) and an HTML parser.
2. `<code>` holds text as written.

### The agent's details

The owner accepted these on 25 December 2026: "e. accepted".

- The HTML parser is Python's own `html.parser`. It adds no dependency.
- `<pre>` follows the same rule as `<code>`.
- `&quot;` on a page is a quote mark, because a reader sees one.
- An asterisk inside a word is emphasis where CommonMark says so: `x*y*z` reads as "xyz".
- On a page, a `<pre>` without its closing tag exempts no quotation. Before, it exempted the rest of the page.
- A quotation inside an HTML comment or a tag's attribute on a page is not checked, because a reader does not see it. Before, some were. A comment inside an HTML element that runs over a blank line is still checked, because a forgotten `-->` would exempt the rest of the page.
- What a closed `<details>` holds counts as evidence, because a reader can open it.
- A page or a source nested too deep for the parser is a failure that names the file.

## Consequences

- The seven groups are fixed, and each has a test.
- On 1,523 Markdown files from the owner's repositories, the reader and the rendered page show the same text in 1,496. The 27 others hold a tag name that HTML does not have, such as `<name>`, which the reader keeps as text.
- A test compares the reader with the page that CommonMark renders, on 4,000 texts put together at random.
- A page that passed before can now fail, for example one that wrote an unchecked quotation with `&quot;`.
- The commands that read citations (`kb check`, `kb coverage`, `kb citers`) still use the patterns in `vault.py`. This decision does not cover them.
