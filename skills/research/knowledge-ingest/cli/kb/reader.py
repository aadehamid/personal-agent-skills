"""What a reader sees of a Markdown text, read by parsers.

markdown-it-py (CommonMark) finds the blocks, code spans, links, emphasis and HTML tags. Python's
`html.parser` reads the attributes of a tag, and the tags inside an HTML block. The one
place that looks for a tag with a pattern of its own is the last item below.

`blocks()` gives the pieces of each block, in order. A piece is a run of text with three things: what a
reader sees (`seen`), how it is written (`written`, with links, images and tags removed), and its place.
`visible()` joins what is seen in a source.

Where this differs from a rendered page, on purpose:

- `<pre>` and `<code>` hold text as written: `<code>__init__</code>` keeps its underscores, where
  CommonMark shows a bold "init" (the owner, 2026-12-25). A link or an image in a closed one is
  characters too, with its address and title. Tags and character references inside them are still HTML. In a source, a `<code>` that nothing closes holds text as written up to the next blank line.
- A tag with a name that HTML does not have, like the `<int>` in `vector<int>`, is text.
- What a closed `<details>` holds counts, because a reader can open it.
- The marker of a heading, a list item, a block quote or a line across the page stays in a source, so
  that no quotation runs over it from the text before.
- In a source, two things that CommonMark shows as text are hidden, because other renderers hide what
  they hold: a tag that is not written well and names a hiding attribute (`_BAD_HIDING_TAG`), and a
  comment that its paragraph does not close (`<!--`). Such a comment ends at the next `-->`.
"""
from __future__ import annotations

import html
import re
from bisect import bisect_right
from dataclasses import dataclass
from html.parser import HTMLParser

from markdown_it import MarkdownIt
from markdown_it.common.html_re import HTML_TAG_RE

_BLOCK_TAGS = frozenset("""address article aside blockquote body caption center col colgroup dd details dialog dir
    div dl dt fieldset figcaption figure footer form frameset h1 h2 h3 h4 h5 h6 head header hr html legend li
    main menu nav ol optgroup option p pre search section summary table tbody td tfoot th thead title tr ul""".split())
_INLINE_TAGS = frozenset("""a abbr acronym audio b bdi bdo big br button canvas cite code data datalist del dfn em
    embed font i iframe img input ins kbd label map mark meter noembed noframes noscript object output picture
    progress q rp rt ruby s samp script select slot small source span strike strong style sub sup svg template
    textarea time track tt u var video wbr area base link meta param math""".split())
_KNOWN_TAGS = _BLOCK_TAGS | _INLINE_TAGS
_VOID_TAGS = frozenset("area base br col embed hr img input link meta param source track wbr".split())
_UNSEEN_TAGS = frozenset("script style template noscript title iframe noembed noframes datalist".split())
_CODE_TAGS = ("pre", "code")
# On a page, what these hold in an HTML block is no prose: quote marks in it start no quotation.
_LITERAL_TAGS = ("pre", "script", "style", "textarea")

_HIDING_STYLE = re.compile(r"display\s*:\s*none|visibility\s*:\s*hidden", re.I)
# "hidden" as a word of a class name: `hidden`, `is-hidden`, `sm:hidden`, `hidden_note`. Not `unhidden`.
_HIDDEN_WORD = re.compile(r"(?<![a-zA-Z])hidden(?![a-zA-Z])", re.I)
_BAD_HIDING_TAG = re.compile(r"<([a-zA-Z][a-zA-Z0-9-]*)")
_BAD_HIDING = re.compile(r"(?<![a-zA-Z])hidden|display\s*:\s*none", re.I)
_TAG_AT = re.compile(HTML_TAG_RE.pattern.lstrip("^"), HTML_TAG_RE.flags)
_BACKTICKS = re.compile(r"`+")
MAX_NESTING = 100


class TooDeep(ValueError):
    """Blocks nested so deep that the parser skips what they hold."""


@dataclass
class Piece:
    """`line` counts from 0 in the whole text. `kind` is "text" (one character, or a line end), "code" (literal: no quote mark or "..." in it means
    anything) or "markup" (removed, or emphasis marks, which a page's own words can show)."""
    seen: str
    written: str
    line: int
    kind: str = "text"
    hidden: bool = False  # on a page only: a source gives no hidden text


# ---------------------------------------------------------------- HTML


@dataclass
class _Html:
    """One piece of an HTML text: kind is "open", "close", "text", "gone" (a comment, a declaration) or
    "rest" (what follows the start of a tag, a comment or a script that has no end)."""
    kind: str
    raw: str
    at: int
    name: str = ""
    hides: bool = False


def _hides(name: str, attrs) -> bool:
    """Whether the browser shows nothing of an element, going by its name and its own attributes."""
    if name in _UNSEEN_TAGS:
        return True
    seen = set()
    for key, value in attrs:
        if key in seen:  # HTML keeps the first of two attributes with one name
            continue
        seen.add(key)
        if (key == "hidden" or (key == "aria-hidden" and value.strip().lower() == "true")
                or (key == "style" and _HIDING_STYLE.search(value))
                or (key == "class" and _HIDDEN_WORD.search(value))):
            return True
    return False


_AND = "\ue000"  # stands for "&" while the parser reads, see _HtmlReader


class _HtmlReader(HTMLParser):
    """The tags, comments and text of `text`, in order and with their places.

    The parser does not get to see "&": before Python 3.13 it stops reading at a "&#" without a number.
    The text and the attribute values are decoded here instead."""

    def __init__(self, text: str):
        super().__init__(convert_charrefs=False)
        self.found: list[_Html] = []
        self.starts = _line_starts(text)
        self.feed(text.replace("&", _AND))
        # No close(): what the parser still holds is a tag, a comment or a script that has no end.
        end = len(text) - len(self.rawdata)
        self.found.append(_Html("rest", "", end))
        for piece, following in zip(self.found, self.found[1:]):
            piece.raw = text[piece.at:following.at]
        rest = self.found.pop()
        if self.rawdata:
            rest.raw = text[end:]
            bad = _BAD_HIDING_TAG.match(rest.raw)
            if bad and _BAD_HIDING.search(rest.raw):
                rest = _Html("open", rest.raw, end, bad.group(1).lower(), True)
            self.found.append(rest)

    def _add(self, kind, name="", hides=False):
        line, column = self.getpos()
        self.found.append(_Html(kind, "", self.starts[line - 1] + column, name, hides))

    def handle_starttag(self, tag, attrs):
        self._add("open", tag, _hides(tag, [(key, html.unescape((value or "").replace(_AND, "&"))) for key, value in attrs]))

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)  # HTML ignores the "/" of `<span hidden/>`

    def handle_endtag(self, tag):
        self._add("close", tag)

    def handle_data(self, data):
        self._add("text")

    def _gone(self, _):
        self._add("gone")

    handle_comment = handle_decl = handle_pi = unknown_decl = _gone


def _line_starts(text: str) -> list[int]:
    return [0] + [m.end() for m in re.finditer("\n", text)]


def _html(text: str) -> list[_Html]:
    return _HtmlReader(text).found


def _is_markup(tag: _Html) -> bool:
    """Whether a tag is HTML and not text such as `<int>`. A name with "-" is a custom element."""
    return tag.name in _KNOWN_TAGS or "-" in tag.name or tag.hides


def _gap(tag: _Html) -> str:
    """What a reader sees where a tag stands: a new line or block sets the words apart."""
    return " " if tag.name in _BLOCK_TAGS or tag.name == "br" else ""


def _pairs(tags) -> dict[int, int]:
    """For [(index, tag)] in order: opening index -> closing index, for `<pre>` and `<code>`. Tags pair as
    HTML pairs them, so `<code>a <code>b</code> c</code>` is one element with one inside it."""
    waiting, pairs = {name: [] for name in _CODE_TAGS}, {}
    for index, tag in tags:
        if tag.name in waiting:
            if tag.kind == "open":
                waiting[tag.name].append(index)
            elif tag.kind == "close" and waiting[tag.name]:
                pairs[waiting[tag.name].pop()] = index
    return pairs


# ---------------------------------------------------------------- inline Markdown

# These rules run inside the CommonMark parser. Each token gets `meta["span"]`, where it is in the text.


def _literal_parts(text: str) -> tuple[list[_Html], dict[int, int]]:
    """The text read with only what holds inside HTML code: a backslash before a punctuation mark, a code
    span and a tag. Gives the pieces, and for each closed `<pre>` or `<code>` its first and last piece."""
    ticks: dict[int, list[int]] = {}
    for run in _BACKTICKS.finditer(text):
        ticks.setdefault(len(run.group()), []).append(run.start())
    parts, pos, start = [], 0, 0

    def plain(end):
        if end > start:
            parts.append(_Html("text", text[start:end], start))

    stops = re.compile(r"[\\`<]")
    while stop := stops.search(text, pos):
        pos = stop.start()
        if stop.group() == "\\":
            pos += 2
        elif stop.group() == "`":
            size = len(_BACKTICKS.match(text, pos).group())
            closers = ticks.get(size, [])  # none, when a backslash took the first mark of the run
            later = bisect_right(closers, pos)
            pos = closers[later] + size if later < len(closers) else pos + size
        elif tag := _TAG_AT.match(text, pos):
            plain(pos)
            piece = _html(tag.group())[0]
            parts.append(_Html(piece.kind, tag.group(), pos, piece.name, piece.hides))
            pos = start = tag.end()
        else:
            pos += 1
    plain(len(text))
    return parts, _pairs(enumerate(parts))


def _html_code(state, silent: bool) -> bool:
    """`<pre>` or `<code>` with its closing tag, in one paragraph: what it holds is text as written."""
    if not state.src.startswith("<", state.pos):
        return False
    known = state.env.setdefault("literal parts", {})
    if state.src not in known:
        parts, pairs = _literal_parts(state.src) if re.search(r"</(?:pre|code)", state.src, re.I) else ([], {})
        known[state.src] = {parts[first].at: parts[first:last + 1] for first, last in _outermost(pairs)}
    parts = known[state.src].get(state.pos)
    if not parts or parts[-1].at + len(parts[-1].raw) > state.posMax:
        return False
    if not silent:
        state.push("html_code", "", 0).meta = {"parts": parts}
    state.pos = parts[-1].at + len(parts[-1].raw)
    return True


def _outermost(pairs: dict[int, int]):
    end = -1
    for first, last in sorted(pairs.items()):
        if first > end:
            yield first, last
            end = last


def _bad_html(state, silent: bool) -> bool:
    """In a source: a tag that CommonMark does not take for one, and that names a hiding attribute; and a
    comment that this paragraph does not close."""
    if not state.env.get("source") or not state.src.startswith("<", state.pos):
        return False
    comment, end = state.src.startswith("<!--", state.pos), state.pos + 4
    if not comment:
        tag, end = _BAD_HIDING_TAG.match(state.src, state.pos), state.src.find(">", state.pos, state.posMax) + 1
        known = state.env.setdefault("hiding words", {})
        if state.src not in known:  # looked up once for each paragraph, which can hold thousands of tags
            known[state.src] = [m.start() for m in _BAD_HIDING.finditer(state.src)]
        words = known[state.src]
        word = bisect_right(words, state.pos)
        if not tag or not end or word == len(words) or words[word] >= end:
            return False
    if not silent:
        token = state.push("bad_html", "", 0)
        token.info = "" if comment else tag.group(1).lower()
    state.pos = end
    return True


def _placed(name: str, rule):
    def run(state, silent):
        first, start = len(state.tokens), state.pos
        if not rule(state, silent):
            return False
        if silent:
            return True
        end, new = state.pos, state.tokens[first:]
        if name == "emphasis":  # one token for each mark, after any text that was waiting
            for offset, token in enumerate(new[-(end - start):]):
                token.meta["span"] = (start + offset, start + offset + 1)
        elif name == "link":
            opener = next(t for t in new if t.type == "link_open" and "span" not in t.meta)
            opener.meta["span"] = (start, start + 1)
            # The label ends where the last piece inside it does. Without one it is empty.
            new[-1].meta["span"] = (None, end)
        else:
            # Text that comes first was waiting before this rule ran, so the rule did not place it.
            for index, token in enumerate(new):
                if index or token.type != "text":
                    token.meta.setdefault("span", (start, end))
        return True
    return run


def _parser() -> MarkdownIt:
    md = MarkdownIt("commonmark", {"maxNesting": MAX_NESTING})
    md.inline.ruler.before("html_inline", "html_code", _html_code)
    md.inline.ruler.after("html_inline", "bad_html", _bad_html)
    for rule in md.inline.ruler.__rules__:
        if rule.name != "text":
            rule.fn = _placed(rule.name, rule.fn)
    md.inline.ruler.__compile__()
    # These two join tokens, and a joined token has no one place.
    md.inline.ruler2.disable("fragments_join")
    md.core.ruler.disable("text_join")
    return md


_MARKDOWN = _parser()


# ---------------------------------------------------------------- blocks


@dataclass
class Block:
    """`kind`: "prose", "blockquote" (each outermost one is one block, on a page only) or "marker"."""
    kind: str
    pieces: list[Piece]
    line: int


class _Reader:
    def __init__(self, text: str, source: bool):
        self.source = source
        self.open: list[tuple[str, bool]] = []  # the HTML elements that are open: (name, hides)
        self.hiding = 0  # how many of them hide
        self.in_comment = False
        self.code_open: list[str] = []  # in a source: `<pre>` and `<code>` that their paragraph does not close
        self.tokens = _MARKDOWN.parse(text, {"source": source})
        if any(token.level >= MAX_NESTING - 1 for token in self.tokens):
            raise TooDeep("block quotes or lists are nested too deep to read all of the text")
        self.lines = re.split(r"\r\n|\n|\r", text)
        self.closers_left = self._closers()

    def _closers(self) -> dict[str, int]:
        """How many closing tags `</pre>` and `</code>` the text has outside a closed element."""
        left = dict.fromkeys(_CODE_TAGS, 0)
        for token in self.tokens:
            for part in (_html(token.content) if token.type == "html_block" else
                         [p for t in token.children or () if t.type == "html_inline" for p in _html(t.content)]):
                if part.kind == "close" and part.name in left:
                    left[part.name] += 1
        return left

    # --- the state that HTML tags change, which runs on from block to block

    def _tag(self, tag: _Html):
        if tag.kind == "open":
            if tag.name not in _VOID_TAGS:
                self.open.append((tag.name, tag.hides))
                self.hiding += tag.hides
        elif tag.kind == "close":
            for index in range(len(self.open) - 1, -1, -1):
                name = self.open[index][0]
                if name == tag.name:
                    self.hiding -= sum(hides for _, hides in self.open[index:])
                    del self.open[index:]
                    break
                if name in _BLOCK_TAGS and tag.name not in _BLOCK_TAGS:
                    break  # HTML ignores `</span>` when a <div> was opened after the <span>

    @property
    def hidden(self) -> bool:
        """In a source, hidden text is no evidence. On a page it is checked like any other."""
        return self.source and (self.in_comment or self.hiding > 0)

    def _markup(self, tag: _Html, line: int) -> Piece:
        if self.in_comment:  # a tag in a comment is no tag
            self.in_comment = "-->" not in tag.raw
            return Piece("", "", line, "markup")
        if tag.kind in ("open", "close") and not _is_markup(tag) and (tag.name, True) not in self.open:
            return self._text(tag.raw, tag.raw, line, "code")
        self._tag(tag)
        return Piece("" if self.hidden else _gap(tag), "", line, "markup")

    def _text(self, seen: str, written: str, line: int, kind="text") -> Piece:
        if self.in_comment and kind == "text" and "-->" in seen:  # in code, "-->" ends no comment
            self.in_comment = False
            seen = seen.split("-->", 1)[1]
        return Piece("" if self.hidden else seen, written, line, kind)

    # --- HTML blocks

    def html_block(self, text: str, line: int) -> list[Piece]:
        if self.in_comment:
            if "-->" not in text:
                return []
            self.in_comment = False
            before, text = text.split("-->", 1)
            line += before.count("\n")
        parts, starts = _html(text), _line_starts(text)
        if self.source:
            pieces = [self._html_piece(part, line + bisect_right(starts, part.at) - 1) for part in parts]
            # CommonMark ends this block at a blank line. A browser reads on to the end of the comment.
            self.in_comment = bool(parts) and parts[-1].kind == "rest" and parts[-1].raw.startswith("<!--")
            return pieces
        pieces, skip = [], -1
        elements = dict(_outermost({a: b for a, b in _pairs(enumerate(parts)).items() if parts[a].name == "code"}))
        literals, closer = {}, {}  # only with a closing tag: one without it can hide no quotation
        for index in range(len(parts) - 1, -1, -1):
            if parts[index].kind == "close":
                closer[parts[index].name] = index
            elif parts[index].kind == "open" and parts[index].name in _LITERAL_TAGS and parts[index].name in closer:
                literals[index] = closer[parts[index].name]
        for index, part in enumerate(parts):
            if index <= skip:
                continue
            at, before = line + bisect_right(starts, part.at) - 1, len(pieces)
            if index in literals:
                skip = literals[index]
            elif index in elements:
                skip = elements[index]
                pieces.append(self._element(parts[index:skip + 1], at))
            elif part.kind == "text" or (part.kind == "rest" and not part.raw.startswith("<!--")):
                pieces += _decoded(part.raw, at)  # a tag without an end can hide no quotation
            else:
                pieces.append(self._markup(part, at))
            self._mark_hidden(pieces[before:])
        return pieces

    def _mark_hidden(self, pieces: list[Piece]):
        for piece in pieces:
            piece.hidden = self.hiding > 0

    def _html_piece(self, part: _Html, line: int) -> Piece:
        if part.kind == "text":
            return self._text(html.unescape(part.raw), part.raw, line)
        return self._markup(part, line)

    def _element(self, parts: list[_Html], line: int) -> Piece:
        """A closed `<pre>` or `<code>` on a page: one piece, as written, on the line of its first text.
        `seen` leaves out what is hidden inside it."""
        written, seen, first, outside = "", "", None, self.hiding
        for part in parts:
            if part.kind == "text" or (part.kind != "gone" and not _is_markup(part)):
                if first is None and part.raw.strip():
                    first = written.count("\n") + part.raw[:len(part.raw) - len(part.raw.lstrip())].count("\n")
                seen += html.unescape(part.raw) if self.hiding == outside else ""
            else:
                self._tag(part)
                seen += _gap(part) if self.hiding == outside else ""
            written += part.raw
        return Piece(seen, written, line + (first or 0), "code") if first is not None else Piece("", "", line, "markup")

    # --- a paragraph, or a heading

    def inline(self, token, line: int) -> list[Piece]:
        text, children, starts = token.content, token.children or [], _line_starts(token.content)
        spans = [child.meta.get("span") for child in children]
        pieces, pos, autolink = [], 0, False
        for index, child in enumerate(children):
            if child.markup == "autolink":  # three tokens with one place: the address is the one that shows
                autolink = child.type == "link_open"
                continue
            if spans[index]:
                start, end = spans[index]
                start = pos if start is None else start
            else:  # Text that was waiting: it starts where the piece before it ends, and shows itself.
                start, end = pos, pos + len(child.content)
            at = line + bisect_right(starts, start) - 1
            before = len(pieces)
            if autolink:
                pieces.append(self._text(child.content, child.content, at, "code"))
            else:
                pieces += self._inline_piece(child, text[start:end], at)
            self._mark_hidden(pieces[before:])
            pos = end
        return pieces

    def _inline_piece(self, token, raw: str, line: int) -> list[Piece]:
        kind, literal = token.type, bool(self.code_open)
        if kind in ("softbreak", "hardbreak"):
            return [Piece("" if self.hidden else "\n", "\n", line)]
        if kind == "html_code":
            if self.source:
                return [self._html_piece(part, line) for part in token.meta["parts"]]
            return [self._element(token.meta["parts"], line)]
        if kind == "html_inline":
            tag = _html(raw)[0]
            tag = _Html(tag.kind, raw, 0, tag.name, tag.hides)
            if self.source and tag.name in _CODE_TAGS:
                self._code_tag(tag)
            return [self._markup(tag, line)]
        if kind == "bad_html":
            if token.info:
                self._tag(_Html("open", raw, 0, token.info, True))
            else:
                self.in_comment = True
            return []
        if kind == "code_inline":
            return [self._text(raw if literal else token.content, raw, line, "code")]
        if kind in ("link_open", "link_close", "image"):
            return [Piece("", "", line, "markup")]
        if kind == "text_special":
            entity = token.info == "entity"
            return [self._text(token.content if entity or not literal else raw, raw, line)]
        if kind == "text" and token.content:
            return [self._text(token.content, token.content, line)] if self.source else _characters(raw, line)
        # An emphasis mark. In a <code> that is still open it is a character.
        return [self._text(raw if literal else "", raw, line, "text" if literal else "markup")]

    def _code_tag(self, tag: _Html):
        if tag.kind == "open":
            self.code_open.append(tag.name)
        else:
            self.closers_left[tag.name] -= 1
            if tag.name in self.code_open:
                self.code_open.remove(tag.name)

    def _between(self, line: int):
        """At a blank line, a `<code>` that nothing closes later holds no more text."""
        if self.code_open and line and not self.lines[line - 1].strip(" \t>"):
            self.code_open = [name for name in self.code_open if name == "pre" or self.closers_left[name] > 0]

    # --- the whole text

    def blocks(self):
        depth, quoted, first = 0, [], 0
        for token in self.tokens:
            line = token.map[0] if token.map else first
            if token.type in ("inline", "html_block", "fence", "code_block"):
                self._between(line)
            if token.type == "blockquote_open":
                if self.source:
                    yield self._marker(">", line)
                elif not depth:
                    quoted, first = [], line
                depth += 1
            elif token.type == "blockquote_close":
                depth -= 1
                if not depth and not self.source:
                    yield Block("blockquote", quoted, first)
            elif token.type in ("inline", "html_block"):
                if token.type == "inline":
                    pieces = self.inline(token, line)
                else:
                    pieces = self.html_block(token.content, line)
                    if self.source:
                        self._html_block_code(token.content)
                if depth and not self.source:
                    quoted += [*pieces, Piece("\n", "\n", line)]
                else:
                    yield Block("prose", pieces, line)
            elif self.source and token.type in ("fence", "code_block"):
                yield Block("prose", [self._text(token.content, token.content, line, "code")], line)
            elif self.source and token.type == "hr":
                yield self._marker("---", line)
            elif self.source and token.type == "list_item_open":
                yield self._marker(token.info + token.markup, line)
            elif self.source and token.type == "heading_open" and token.markup.startswith("#"):
                yield self._marker(token.markup, line)

    def _html_block_code(self, text: str):
        parts = _html(text)
        pairs = _pairs(enumerate(parts))
        closed = {*pairs, *pairs.values()}
        for index, part in enumerate(parts):
            if part.name in _CODE_TAGS and part.kind == "close":
                self.closers_left[part.name] -= 1
            if part.name in _CODE_TAGS and index not in closed:
                if part.kind == "open":
                    self.code_open.append(part.name)
                elif part.name in self.code_open:
                    self.code_open.remove(part.name)

    def _marker(self, marker: str, line: int) -> Block:
        return Block("marker", [Piece("" if self.hidden else marker, marker, line, "code")], line)


_REFERENCE = re.compile(r"&[^\s<&;]{1,32};?")


def _decoded(text: str, line: int) -> list[Piece]:
    """HTML text, with one piece for each character that a reader sees."""
    pieces, pos = [], 0
    for reference in _REFERENCE.finditer(text):
        seen = html.unescape(reference.group())
        if seen != reference.group():
            before = text[pos:reference.start()]
            pieces += _characters(before, line)
            line += before.count("\n")
            raw, tail = reference.group(), seen[1:]
            if not raw.endswith(tail):
                tail = ""
            pieces.append(Piece(seen[:len(seen) - len(tail)], raw[:len(raw) - len(tail)], line))
            pieces += _characters(tail, line)  # `&quotalpha` is a quote mark and then "alpha"
            pos = reference.end()
    return pieces + _characters(text[pos:], line)


def _characters(text: str, line: int) -> list[Piece]:
    """One piece for each character, so that a quotation can start and end at any of them."""
    pieces = []
    for character in text:
        pieces.append(Piece(character, character, line))
        line += character == "\n"
    return pieces


def blocks(text: str, *, source: bool) -> list[Block]:
    return list(_Reader(text, source).blocks())


def visible(text: str) -> str:
    """What a reader sees of a source, with each run of white space as one space."""
    return " ".join(" ".join("".join(piece.seen for piece in block.pieces) for block in blocks(text, source=True)).split())
