# kb

Read-only validation for knowledge-ingest bundles, so agents stop writing their own
checks. `kb --help` lists the commands; the skill's SKILL.md says when to run them.

## Install / run

```bash
uv tool install --editable <skill>/cli   # puts `kb` on PATH; code edits apply immediately
uv run --project <skill>/cli kb --help   # or run without installing
```

Config is the project's `knowledge-ingest.config.json`, found via `--config`, `$KB_CONFIG`,
the current directory or a parent, or `~/.config/kb/config.json` (usually a symlink to the
project's file). The CLI reads `vault_root`, `validator`, `sync_simulator` and
each bundle's `name`, `path`, `shape`, `sources` and `uncited_ok` (`{file: reason}`).

## Rules for changes

- **Read-only.** No command edits or deletes. Fixes stay with the agent, so any agent can
  run any command safely.
- **Every check earns its place.** Add one when a real ingest or review hit the failure, and
  add a test that reproduces it in `tests/test_kb.py`. Name the test after the bug.
- **Fail closed.** Anything that could not be checked is a failure, never a pass: a
  missing validator, unpaired quote marks, malformed simulator output, an unresolvable
  reference. A clean result must mean "checked and fine".
- **Exit codes:** 0 clean (warnings allowed), 1 failures, 2 usage/config error. With
  `--json`, stdout is always `{"status": "clean"|"fail"|"error", "reports": [...]}`,
  errors included.
- **`kb quotes` matching:** each source is searched on its own, visible body only (no
  frontmatter, hidden HTML, comments or image alt text). Fragments match on token
  boundaries, in order, and each needs at least 3 word characters. Changed punctuation
  is DRIFT.
- **`kb quotes` reading:** markdown-it-py (CommonMark) finds the blocks, code spans, links,
  emphasis and tags. Python's `html.parser` reads the tags. So a page and a source read
  as a browser shows them: `x*y*z` is "xyz", and `&quot;` is a quote mark. `reader.py`
  lists where it differs from a browser on purpose:
  - `<code>` and `<pre>` hold **text as written**
    ([decision](../../../../docs/decisions/2026-12-25-quote-reader.md)): `__init__` keeps
    its underscores, so a quotation that drops them is MISSING. A tag in them is still a
    tag, and hidden text is still hidden.
  - In a source, a `<code>` without its closing tag holds text as written to the next blank
    line, and a `<pre>` to the end. Links and images after it are still links and images.
    On a page such a tag opens nothing, so it can exempt no quotation.
  - A link in a closed `<code>` is text as written too, with its address and title.
  - What a closed `<details>` holds counts, because a reader can open it.
  - A name that HTML does not have is text: `vector<int>`.
- **`kb quotes` pairing quote marks:** they pair inside one paragraph, heading or list item.
  A blockquote is one quotation, wherever it starts, with the lines that continue it
  without `>`. Quote marks and `...` in code mean nothing, and code inside a quotation
  stays in it as written.
- **`kb quotes` and what a page hides:** a hidden word inside a quotation is no part of it. A
  quotation that is hidden as a whole is still checked. A quotation in a comment or in a
  tag's attribute is not, with one exception: a comment inside an HTML element that runs
  over a blank line is checked, because a forgotten `-->` would exempt the rest of the page.
- **`kb quotes` on text nested too deep:** the CommonMark parser drops what is nested deeper
  than about 50 lists or 100 blockquotes. The command then fails and names the file.
- **Hidden HTML:** an element is hidden by its own attribute: `hidden`, `aria-hidden="true"`,
  a style with `display:none` or `visibility:hidden`, or a class with the word `hidden`
  (`hidden`, `is-hidden`, `hidden_note`; not `unhidden`).
  A value counts with or without quotes. `title="hidden example"` and
  `aria-hidden="false"` hide nothing. A tag with a quote left open keeps the wider
  reading, where the word `hidden` or a hiding style anywhere in it hides it.
  Citations and source markers inside a hidden element do not count either: they use
  the same rule.
- **Parsing:** frontmatter is parsed with PyYAML. Invalid YAML or invalid UTF-8 is a
  failure. Relative bundle paths use the vault root when configured. See
  [Config reference](../README.md#config-reference) for path precedence.
- **Recurring low-severity patterns** are reported once per bundle with the full list in
  `--json` `details`, so they do not bury real failures.
- **Project-specific logic stays in the project.** Sync behaviour is reached through the
  config's `sync_simulator` command, not reimplemented here.

## Layout

| Module | Command |
|---|---|
| `checks.py` | `kb check`: structural Gate A |
| `quotes.py` | `kb quotes`: quotations verbatim in the page's sources |
| `reader.py` | What a reader sees of a page or a source, for `kb quotes` |
| `coverage.py` | `kb coverage`: Raw files no page cites |
| `dupes.py` | `kb dupes`: same-URL Raw files |
| `urls.py` | URL identity (`norm()`), shared with `../scripts/url_identity.py` |
| `citers.py` | `kb citers`: exact citing lines for one Raw file |
| `syncsim.py` | `kb sync-sim`: runs the project's simulator |
| `vault.py` | frontmatter, pages, exact citation matching |

## Tests

```bash
cd <skill>/cli && uv run --group dev pytest -q
```
