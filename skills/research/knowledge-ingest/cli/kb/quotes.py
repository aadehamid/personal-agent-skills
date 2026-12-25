"""`kb quotes`: every quotation on a page must appear verbatim in its sources.

Permitted evidence is the page's own `sources` frontmatter (each `resource:`,
resolved relative to the page), unless --source overrides it. Only the visible
body of each source counts: its frontmatter, HTML tags and attributes, and image
alt text are removed. Each source is searched on its own, never concatenated.

Checked spans: straight "..." and curly “...” quotations in prose, and blockquotes,
each taken whole as CommonMark bounds it (status callouts such as "> Partial." are
skipped). Quote marks pair inside one paragraph, heading or list item. Code is
literal: quote marks in it start no quotation, and markup in it is text.

Results per quotation:
- verified  every fragment found, in order, inside one source, on word boundaries,
            after removing only real markdown syntax (emphasis, links, escapes);
- DRIFT     found only after folding case, apostrophes, quote marks, dashes, or
            trailing punctuation. Quote character for character, or paraphrase;
- MISSING   not in any permitted source.

It fails closed: a paragraph whose quote marks do not pair is a failure, not a
skipped check. What it cannot catch: an invented paraphrase. Unquoted sentences
need the independent review.
"""
from __future__ import annotations

import re
from markdown_it.rules_inline.backticks import backtick
from markdown_it.rules_inline.state_inline import StateInline
from dataclasses import dataclass
from pathlib import Path

from . import vault as V
from .report import Report

STATUS_WORDS = ("partial", "stub", "skeleton", "populated", "note", "editorial",
                "todo", "warning", "recorded", "pending")
# A status callout is the word followed by "." or ":" ("> Partial.", "> **Note:**"),
# or the word in capitals ("> STUB created at bootstrap"). "> Note this is true" is a
# quotation like any other and gets checked.
_STATUS = re.compile(rf"^(?:(?i:{'|'.join(STATUS_WORDS)})\s*[.:]|(?:{'|'.join(w.upper() for w in STATUS_WORDS)})\b)")
_IMAGE = re.compile(r"!\[[^\]]*\]\([^)]*\)")
_LINK = re.compile(r"\[([^\]]*)\]\([^)]*\)")
# Only real HTML tags are markup. `vector<int>` or `List<String>` in a source is text.
_HTML_TAGS = ("a|abbr|article|aside|audio|b|blockquote|br|caption|center|cite|code|col|colgroup|dd|del|"
              "details|dfn|div|dl|dt|em|figcaption|figure|font|footer|h[1-6]|header|hr|i|iframe|img|ins|"
              "kbd|li|main|mark|nav|ol|p|picture|pre|q|s|samp|section|small|source|span|strong|sub|"
              "summary|sup|svg|table|tbody|td|tfoot|th|thead|tr|u|ul|var|video")
_TAG = re.compile(rf"</?(?:{_HTML_TAGS})\b[^<>\n]*/?>", re.I)
_AUTOLINK = re.compile(r"<((?:https?|mailto):[^>\s]+)>")
_PROTECT = "\ue000"  # private-use marker: keeps an escaped character away from emphasis parsing
_ESCAPE = re.compile(r"\\([\\`*_{}\[\]()#+\-.!|~>])")
# \ue000 marks an escaped character (see _PROTECT): it can never open or close emphasis.
# Do not let an unmatched opener pair with the end of a later span.
_STRONG = re.compile(r"(?<!\ue000)(\*{2,3})(?=\S)([^*\n]+?)(?<=[^\s\ue000])\1")
_STRONG_UNDERSCORE = re.compile(r"(?<![\w\ue000])__(?=\S)((?:(?!__).)+?)(?<=[^\s\ue000])__(?!\w)")
_EM = re.compile(r"(?<![\w*\ue000])([*_])(?=\S)((?:(?!\1).)+?)(?<=[^\s\ue000])\1(?![\w*])")
_ELLIPSIS = re.compile(r"\s*(?:\[\.\.\.\]|\[…\]|\.\.\.|…)\s*")
_FOLD = str.maketrans({"’": "'", "‘": "'", "“": '"', "”": '"', "–": "-", "—": "-", "‑": "-"})
# An HTML block of these kinds holds literal text up to its closing tag (CommonMark, HTML blocks, start condition 1).
_LITERAL_HTML = re.compile(r"<(pre|script|style|textarea)\b[^>]*>.*?(?:</\1\s*>|\Z)", re.I | re.S)
# What <pre> and <code> hold is literal text for a reader: no emphasis, link or quote mark in it is markup.
# An unclosed <pre> runs to the end, as its HTML block does. An unclosed <code> is left alone.
_HTML_CODE = re.compile(r"<(pre|code)\b[^>]*>(.*?)</\1\s*>|<pre\b[^>]*>(.*)\Z", re.I | re.S)
MIN_WORD_CHARS = 3  # per fragment: fewer word characters cannot be verified meaningfully
# A token may only open after one of these (or start/whitespace) and close before one of
# these (or end/whitespace), so a quotation can never start or end inside a token.
_OPEN_OK = "([{\"'‘“«—–"
_CLOSE_OK = ".,;:!?)]}\"'’”»—–"


def _inline(line, replace):
    """Use the parser's backtick rule without rewriting surrounding prose. The text can be several
    lines of one paragraph: a code span runs over line ends."""
    if "`" not in line:
        return line
    state = StateInline(line, V.MARKDOWN, {}, [])
    parts = []
    start = 0
    while state.pos < state.posMax:
        pos = state.pos
        if line[pos] == "\\":
            state.pos += 2
        elif line[pos] == "`":
            count = len(state.tokens)
            backtick(state, False)
            if len(state.tokens) > count:
                parts.extend((line[start:pos], replace(state.tokens[-1].content, line[pos:state.pos])))
                start = state.pos
        else:
            state.pos += 1
    return "".join(parts) + line[start:]


def visible(text: str, *, fragment=False) -> str:
    """Markdown/HTML reduced to the text a reader sees. Literal characters are kept.

    Escaped characters are protected before emphasis is parsed, so `\\*danger\\*`
    stays "*danger*". Hidden HTML (comments, script/style, `hidden` elements) is
    dropped with its content; autolinks keep their URL. What `<pre>` and `<code>`
    hold stays as written, like a code span: `__init__` there keeps its underscores.
    """
    # Hide literal code while stripping HTML and emphasis. Use a marker
    # absent from the input so user text cannot stand in for a code span.
    marker = "\ue001"
    while marker in text:
        marker += "\ue001"
    literals, written = [], []
    placeholder = re.compile(marker + r"([0-9]+)" + marker)

    def protect(literal, raw=None):
        literals.append(literal)
        written.append(literal if raw is None else raw)
        return f"{marker}{len(literals) - 1}{marker}"

    def html_code(m):
        # Backticks inside HTML code are characters, so a code span found there goes back as written.
        held = m.group(2) if m.group(3) is None else m.group(3)
        return protect(placeholder.sub(lambda inner: written[int(inner.group(1))], held))

    parts = []
    for kind, line in ([("prose", text)] if fragment else V.markdown_chunks(text)):
        if kind in ("prose", "blockquote"):
            parts.append(_inline(line, protect))
        elif kind != "fence":
            parts.append(protect(line))
    t = _HTML_CODE.sub(html_code, "".join(parts))
    t = _ESCAPE.sub(lambda m: _PROTECT + m.group(1), t)
    t = V.strip_hidden_html(re.sub(r"<!--.*?(?:-->|\Z)", "", t, flags=re.S))
    t = _IMAGE.sub("", t)
    t = _LINK.sub(lambda m: m.group(1), t)
    t = _AUTOLINK.sub(lambda m: m.group(1), t)
    t = _TAG.sub("", t)
    for _ in range(2):  # nested emphasis
        t = _STRONG.sub(r"\2", t)
        t = _STRONG_UNDERSCORE.sub(r"\1", t)
        t = _EM.sub(lambda m: m.group(2), t)
    t = t.replace(_PROTECT, "")
    if literals:
        t = placeholder.sub(lambda m: literals[int(m.group(1))], t)
    return re.sub(r"\s+", " ", t).strip()


def _fold(t: str) -> str:
    return re.sub(r"\s+", " ", t.translate(_FOLD).lower()).strip()


def _bounded(fragment: str) -> re.Pattern:
    """The fragment, starting and ending on token boundaries.

    Before it: start, whitespace, or opening punctuation. After it: end, whitespace,
    or closing punctuation. So `dependent` is not in `dependents`, "uses C+" is not
    in "uses C++", "uses C++" is not in "uses C++17", and "danger" is not in "*danger*".
    """
    before = r"(?:(?<=^)|(?<=\s)|(?<=[" + re.escape(_OPEN_OK) + r"]))"
    after = r"(?=$|\s|[" + re.escape(_CLOSE_OK) + r"])"
    return re.compile(before + re.escape(fragment) + after)


def _in_order(fragments: list[str], hay: str) -> bool:
    pos = 0
    for f in fragments:
        m = _bounded(f).search(hay, pos)
        if not m:
            return False
        pos = m.end()
    return True


def page_sources(page: Path) -> list[Path]:
    """Permitted evidence: the page's `sources` frontmatter, parsed as YAML. Each item
    must be an object with a string `resource` (or, legacy, a string path). Anything
    else raises VaultError rather than being guessed at."""
    data = V.fm_data(V.frontmatter(page)[0])
    items = data.get("sources")
    if items is None:
        return []
    if not isinstance(items, list):
        raise V.VaultError(f"`sources` must be a list, got {type(items).__name__}")
    out = []
    for i, it in enumerate(items):
        if isinstance(it, dict) and isinstance(it.get("resource"), str):
            res = it["resource"]
        elif isinstance(it, str):
            res = it
        else:
            raise V.VaultError(f"`sources[{i}]` needs a string `resource`, got {it!r}")
        p = (page.parent / res.strip()).resolve()
        if p not in out:
            out.append(p)
    return out


@dataclass
class Quote:
    text: str
    line: int
    kind: str  # "inline" | "blockquote"


def _blocks(body: str):
    """(kind, parts) for each top-level blockquote and each other run of inline text.

    A part is (first line from 0, text, is HTML block). The text is what the parser hands to its inline
    rules for one paragraph, heading or HTML block: block markers and indentation are gone, and line k
    of it is line `first + k` of the page body. A blockquote has one part for every such run inside it,
    at any depth, so a list item can open one and a line without ">" can continue it. Every other run is
    a kind "prose" with one part. Fenced and indented code never gets here."""
    depth, parts = 0, []
    for token in V.MARKDOWN.parse(body):
        if token.type == "blockquote_open":
            if not depth:
                parts = []
            depth += 1
        elif token.type == "blockquote_close":
            depth -= 1
            if not depth:
                yield "blockquote", parts
        elif token.type in ("inline", "html_block"):
            part = (token.map[0], token.content, token.type == "html_block")
            if depth:
                parts.append(part)
            else:
                yield "prose", [part]


def extract(body: str, line_offset: int = 0) -> tuple[list[Quote], list[str]]:
    """Quotations in a page body, plus failures for blocks whose quote marks do not pair."""
    # Two private-use markers that the body does not hold. `marker` stands where a code span was. `gone`
    # stands for one line end that removed text held: it counts as a line and is no character of a
    # quotation, so text on both sides of a removed link target or code span stays joined as written.
    marker, gone = "\ue001", "\ue002"
    while marker in body:
        marker += "\ue001"
    while gone in body:
        gone += "\ue002"
    literals = []
    placeholder = re.compile(marker + r"([0-9]+)" + marker)

    def aside(code, raw):
        """Code is set aside while the quote marks are paired and the markup is removed, then put back as
        written: quote marks in code open no quotation, and code inside a quotation stays in it. Code is
        a code span, or `<pre>` or `<code>` with what it holds."""
        literals.append(raw)
        return f"{marker}{len(literals) - 1}{marker}" + gone * (raw.count("\n") + raw.count(gone))

    def text_of(span: str) -> str:
        while placeholder.search(span):  # HTML code can hold a code span that was set aside before it
            span = placeholder.sub(lambda m: literals[int(m.group(1))], span)
        span = span.replace(gone, "")
        return " ".join(line.strip() for line in span.split("\n") if line.strip())

    def lines_kept(pattern, replacement, text):
        """Substitute, and keep count of the line ends that the removed text held."""
        def swap(m):
            new = m.expand(replacement)
            return new + gone * (m.group(0).count("\n") - new.count("\n"))
        return pattern.sub(swap, text)

    def plain(text, html):
        """The text with code set aside and tags removed. In an HTML block, what <pre>, <script>,
        <style> and <textarea> hold is literal, so it goes; text after the closing tag stays."""
        if html:
            text = lines_kept(_LITERAL_HTML, "", text)
        text = _HTML_CODE.sub(lambda m: aside(None, m.group(0)), _inline(text, aside))
        return _TAG.sub("", _AUTOLINK.sub(lambda m: m.group(1), text))

    def lines_before(text, index):
        return text.count("\n", 0, index) + text.count(gone, 0, index)

    quotes, problems = [], []
    for kind, parts in _blocks(body):
        # A code span ends inside its own paragraph, so each part is scanned alone.
        texts = [(first + 1 + line_offset, plain(text, html)) for first, text, html in parts]
        if kind == "blockquote":
            whole = text_of("\n".join(text for _, text in texts))
            if whole and not _STATUS.match(re.sub(r"^[*_\s]+", "", whole)):
                # The line of the first text in the blockquote, which code or an empty line can precede.
                line, text = next((line, text) for line, text in texts if text_of(text))
                shown = re.search(r"\S", text.replace(gone, " " * len(gone)))
                quotes.append(Quote(whole, line + lines_before(text, shown.start()), "blockquote"))
            continue
        line, text = texts[0]
        text = lines_kept(_LINK, r"\1", lines_kept(_IMAGE, "", text))
        found = []
        spans, unpaired = _straight_quotes(text)
        if unpaired:
            problems.append(f"line {line}: straight quote marks in this paragraph do not pair; "
                            f"its quotations could not be checked")
        else:
            found += spans
        spans, bad = _curly_quotes(text)
        if bad:
            problems.append(f"line {line}: curly quote marks in this paragraph are unpaired, "
                            f"reversed or nested; its curly quotations could not be checked")
        else:
            found += spans
        # Straight quotations first, then curly ones, as before; each with the line it opens on.
        quotes += [Quote(text_of(text[a:b]), line + lines_before(text, a), "inline")
                   for a, b in found if text_of(text[a:b])]
    return quotes, problems


def _straight_quotes(text: str) -> tuple[list[tuple[int, int]], bool]:
    """Straight-quoted spans as (start, end) of the text between the marks, scanning with quote state.
    A `"` right after a digit is a measurement mark (5", 30") only when no quotation is open; inside an
    open quotation it closes it, so "version 2" pairs correctly. Returns (spans, unpaired)."""
    spans, start = [], None
    for i, ch in enumerate(text):
        if ch != '"':
            continue
        if start is None:
            if i > 0 and text[i - 1].isdigit():
                continue  # 5" screen
            start = i + 1
        else:
            spans.append((start, i))
            start = None
    return [(a, b) for a, b in spans if text[a:b].strip()], start is not None


def _curly_quotes(text: str) -> tuple[list[tuple[int, int]], bool]:
    """Curly-quoted spans as (start, end): “ must open and ” must close, never nested.
    Returns (spans, bad). A reversed ”x“ or nested “a “b” c” is bad, never skipped."""
    spans, start = [], None
    for i, ch in enumerate(text):
        if ch == "“":
            if start is not None:
                return [], True
            start = i + 1
        elif ch == "”":
            if start is None:
                return [], True
            spans.append((start, i))
            start = None
    return [(a, b) for a, b in spans if text[a:b].strip()], start is not None


def classify(quote: str, sources: list[tuple[str, str]]) -> str:
    """verified | drift | missing | short, against [(visible_text, folded_text)] per source."""
    frags = [f for f in (visible(x, fragment=True) for x in _ELLIPSIS.split(quote)) if f]
    if not frags or any(len(re.findall(r"\w", f)) < MIN_WORD_CHARS for f in frags):
        return "short"
    if any(_in_order(frags, exact) for exact, _ in sources):
        return "verified"
    folded = [_fold(f).strip(" .,;:!?") for f in frags]
    folded = [f for f in folded if f]
    if folded and any(_in_order(folded, fold) for _, fold in sources):
        return "drift"
    return "missing"


def run(page: Path, sources: list[Path] | None, ignore: list[str]) -> Report:
    r = Report("quotes", str(page))
    r.footer = False
    if V.undecodable(page):
        r.fail(f"page is not valid UTF-8: {page}")
        return r
    try:
        srcs = sources if sources else page_sources(page)
    except V.VaultError as e:
        r.fail(f"cannot read the page's sources: {e}")
        return r
    if not srcs:
        r.fail("no permitted sources: the page declares no `sources` resources; pass --source")
        return r
    for s in srcs:
        if not s.exists():
            r.fail(f"declared source does not exist: {s}")
    texts = []
    for s in srcs:
        if s.exists() and V.undecodable(s):
            r.fail(f"permitted source is not valid UTF-8, so it cannot be trusted as evidence: {s}")
            continue
        if s.exists():
            body = visible(V.split_frontmatter(V.read(s))[1])
            texts.append((body, _fold(body)))

    text = V.read(page)
    quotes, problems = extract(V.split_frontmatter(text)[1], V.body_line_offset(text))
    for p in problems:
        r.fail(p)
    counts = {"verified": 0, "drift": 0, "missing": 0, "short": 0, "ignored": 0}
    rows = []
    for q in quotes:
        if any(ig in q.text for ig in ignore):
            counts["ignored"] += 1
            continue
        verdict = classify(q.text, texts)
        counts[verdict] += 1
        rows.append({"line": q.line, "kind": q.kind, "verdict": verdict, "quote": q.text})
        if verdict == "drift":
            r.fail(f"line {q.line}: DRIFT (case/punctuation differs from source): \"{q.text[:140]}\"")
        elif verdict == "missing":
            r.fail(f"line {q.line}: MISSING from permitted sources: \"{q.text[:140]}\"")
        elif verdict == "short":
            r.fail(f"line {q.line}: too short to verify (a fragment under {MIN_WORD_CHARS} word "
                   f"characters): \"{q.text}\". Quote more of the source, or paraphrase.")
    r.ok(f"{len(quotes)} quotation(s) against {len(texts)} source(s): "
         f"{counts['verified']} verified, {counts['drift']} drift, {counts['missing']} missing"
         + (f", {counts['short']} too short" if counts["short"] else "")
         + (f", {counts['ignored']} ignored" if counts["ignored"] else ""))
    r.data.update({"sources": [str(s) for s in srcs], "counts": counts, "quotes": rows})
    return r
