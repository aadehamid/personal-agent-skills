"""`kb quotes`: every quotation on a page must appear verbatim in its sources.

Permitted evidence is the page's own `sources` frontmatter (each `resource:`,
resolved relative to the page), unless --source overrides it. Only the visible
body of each source counts: its frontmatter, HTML tags and attributes, and image
alt text are removed. Each source is searched on its own, never concatenated.

Checked spans: straight "..." and curly “...” quotations in prose, and blockquotes
(up to three leading spaces; status callouts such as "> Partial." are skipped).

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
_BLOCKQUOTE = re.compile(r"^ {0,3}>")
MIN_WORD_CHARS = 3  # per fragment: fewer word characters cannot be verified meaningfully
# A token may only open after one of these (or start/whitespace) and close before one of
# these (or end/whitespace), so a quotation can never start or end inside a token.
_OPEN_OK = "([{\"'‘“«—–"
_CLOSE_OK = ".,;:!?)]}\"'’”»—–"


def _inline(line, replace):
    """Use the parser's backtick rule without rewriting surrounding prose."""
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
    dropped with its content; autolinks keep their URL.
    """
    # Hide literal code while stripping HTML and emphasis. Use a marker
    # absent from the input so user text cannot stand in for a code span.
    marker = "\ue001"
    while marker in text:
        marker += "\ue001"
    literals = []

    def protect(literal):
        literals.append(literal)
        return f"{marker}{len(literals) - 1}{marker}"

    parts = []
    for kind, line in ([("prose", text)] if fragment else V.markdown_lines(text)):
        if kind in ("prose", "blockquote"):
            parts.append(_inline(line, lambda code, raw: protect(code)))
        elif kind != "fence":
            parts.append(protect(line))
    t = "".join(parts)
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
        t = re.sub(marker + r"([0-9]+)" + marker, lambda m: literals[int(m.group(1))], t)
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


def extract(body: str, line_offset: int = 0) -> tuple[list[Quote], list[str]]:
    """Quotations in a page body, plus failures for paragraphs whose quote marks do not pair."""
    clean = []
    for kind, line in V.markdown_lines(body):
        if kind == "blockquote":
            line = line.lstrip()
        elif kind != "prose":
            clean.append("")
            continue
        # Quote marks in code examples are not quotations.
        ln = _inline(line.rstrip("\r\n"), lambda code, raw: "" if re.search(r'["“”]', code) else raw)
        ln = _AUTOLINK.sub(lambda m: m.group(1), ln)
        clean.append(_TAG.sub("", ln))

    quotes, problems, prose = [], [], []
    i = 0
    while i < len(clean):  # blockquotes are checked whole, then removed from prose
        if _BLOCKQUOTE.match(clean[i]):
            start, buf = i, []
            while i < len(clean) and _BLOCKQUOTE.match(clean[i]):
                buf.append(re.sub(r"^ {0,3}(?:>\s?)+", "", clean[i]).strip())
                prose.append("")
                i += 1
            text = " ".join(b for b in buf if b)
            head = re.sub(r"^[*_\s]+", "", text)
            if text and not _STATUS.match(head):
                quotes.append(Quote(text, start + 1 + line_offset, "blockquote"))
            continue
        prose.append(clean[i])
        i += 1

    para, para_start = [], 0
    for n, ln in enumerate(prose + [""]):
        if ln.strip():
            if not para:
                para_start = n
            para.append(ln)
            continue
        if para:
            plain = [_IMAGE.sub("", _LINK.sub(lambda m: m.group(1), x)) for x in para]
            flat = " ".join(plain)
            first = para_start + 1 + line_offset

            def where(q: str) -> int:
                head = " ".join(q.split()[:4])
                for k, x in enumerate(plain):
                    if head in " ".join(x.split()):
                        return first + k
                return first

            spans, unpaired = _straight_quotes(flat)
            if unpaired:
                problems.append(f"line {first}: straight quote marks in this paragraph do not pair; "
                                f"its quotations could not be checked")
            else:
                quotes += [Quote(q, where(q), "inline") for q in spans]
            cspans, cbad = _curly_quotes(flat)
            if cbad:
                problems.append(f"line {first}: curly quote marks in this paragraph are unpaired, "
                                f"reversed or nested; its curly quotations could not be checked")
            else:
                quotes += [Quote(q, where(q), "inline") for q in cspans]
            para = []
    return quotes, problems


def _straight_quotes(text: str) -> tuple[list[str], bool]:
    """Straight-quoted spans, scanning with quote state. A `"` right after a digit is a
    measurement mark (5", 30") only when no quotation is open; inside an open
    quotation it closes it, so "version 2" pairs correctly. Returns (spans, unpaired)."""
    spans, start = [], None
    for i, ch in enumerate(text):
        if ch != '"':
            continue
        if start is None:
            if i > 0 and text[i - 1].isdigit():
                continue  # 5" screen
            start = i + 1
        else:
            spans.append(text[start:i])
            start = None
    return [s for s in spans if s.strip()], start is not None


def _curly_quotes(text: str) -> tuple[list[str], bool]:
    """Curly-quoted spans with state: “ must open and ” must close, never nested.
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
            spans.append(text[start:i])
            start = None
    return [s for s in spans if s.strip()], start is not None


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

    fm, body = V.split_frontmatter(V.read(page))
    offset = (len(fm.splitlines()) + 2) if fm is not None else 0
    quotes, problems = extract(body, offset)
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
