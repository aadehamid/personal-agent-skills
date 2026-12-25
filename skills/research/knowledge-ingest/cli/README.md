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
  frontmatter, hidden HTML, comments or image alt text). Only real markdown and real
  HTML tags are removed, so `vector<int>` stays text. Fragments match on token
  boundaries, in order, and each needs at least 3 word characters. Changed punctuation
  is DRIFT.
- **`kb quotes` reading a page:** the CommonMark block parser bounds each paragraph and
  each blockquote. A blockquote is one quotation, wherever it starts: in a list item too,
  and with the lines that continue it without `>`. Quote marks pair inside one
  paragraph, heading or list item. Code is literal, in a source and on a page: a code
  span, a code block, and the text that `<pre>` and `<code>` hold. Quote marks in code
  start no quotation, and code inside a quotation stays in it as written. `__init__` in
  code keeps its underscores, so a quotation that drops them is MISSING. Inside `<pre>`
  and `<code>`, a tag is still markup and hidden text is still hidden, so
  `<pre><code>` and highlighted code give their text only.
- **`kb quotes` reading HTML tags:** a tag is read as HTML writes it. A quoted attribute
  value can hold `>` and a line end. A tag name inside a comment or an attribute value
  is text, and `<code-example>` is not `<code>`. `<code>` inside `<code>` is one element.
  A tag after a backslash, `\<code>`, is text. Two backslashes are one backslash, and the
  tag after them is a tag. In a source, a tag without its closing tag still holds code:
  `<pre>` to the end, `<code>` to the next blank line. After such a `<code>`,
  underscores and asterisks are characters, and a link or an image is still one, so its
  target, its title and its alt text are no evidence. On a page such a tag opens
  nothing, so it can hide no quotation.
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
