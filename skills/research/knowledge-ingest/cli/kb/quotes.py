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
from dataclasses import dataclass
from pathlib import Path

from . import vault as V
from .reader import Piece, TooDeep, blocks, visible
from .report import Report

STATUS_WORDS = ("partial", "stub", "skeleton", "populated", "note", "editorial",
                "todo", "warning", "recorded", "pending")
# A status callout is the word followed by "." or ":" ("> Partial.", "> **Note:**"),
# or the word in capitals ("> STUB created at bootstrap"). "> Note this is true" is a
# quotation like any other and gets checked.
_STATUS = re.compile(rf"^(?:(?i:{'|'.join(STATUS_WORDS)})\s*[.:]|(?:{'|'.join(w.upper() for w in STATUS_WORDS)})\b)")
_ELLIPSIS = re.compile(r"\s*(?:\[\.\.\.\]|\[…\]|\.\.\.|…)\s*")
_FOLD = str.maketrans({"’": "'", "‘": "'", "“": '"', "”": '"', "–": "-", "—": "-", "‑": "-"})
MIN_WORD_CHARS = 3  # per fragment: fewer word characters cannot be verified meaningfully
# A token may only open after one of these (or start/whitespace) and close before one of
# these (or end/whitespace), so a quotation can never start or end inside a token.
_OPEN_OK = "([{\"'‘“«—–"
_CLOSE_OK = ".,;:!?)]}\"'’”»—–"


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
    text: str  # as written, without links, images and tags
    line: int
    kind: str  # "inline" | "blockquote"
    fragments: list[str]  # what a reader sees of it, split at each "..."


# In the texts that the quote marks and "..." are looked for in, this stands for one piece of code, whose
# own characters mean nothing. It is no quote mark, digit, period, bracket or white space.
_CODE = "\ufffc"


def _signs(pieces: list[Piece]) -> tuple[str, list[int]]:
    """The seen text with one character for each piece of code, and the piece that each character is of."""
    text, owner = [], []
    for index, piece in enumerate(pieces):
        shown = _CODE if piece.kind == "code" and piece.seen else piece.seen
        text.append(shown)
        owner += [index] * len(shown)
    return "".join(text), owner


def _quote(pieces: list[Piece], line: int, kind: str) -> Quote | None:
    written = "".join(piece.written for piece in pieces)
    written = " ".join(part.strip() for part in written.split("\n") if part.strip())
    return Quote(written, line, kind, _fragments(pieces)) if written else None


def _fragments(pieces: list[Piece]) -> list[str]:
    """The seen text between one "..." and the next. A "..." in code is code, and splits nothing.
    A hidden word is no part of it. A quotation that is hidden as a whole is still checked."""
    if any(piece.seen.strip() and not piece.hidden for piece in pieces):
        pieces = [piece for piece in pieces if not piece.hidden]
    text, owner = _signs(pieces)
    fragments, start = [], 0
    for end, following in [m.span() for m in _ELLIPSIS.finditer(text)] + [(len(text), len(text))]:
        shown = "".join(pieces[owner[i]].seen if text[i] == _CODE and pieces[owner[i]].kind == "code" else text[i]
                        for i in range(start, end))
        fragments.append(" ".join(shown.split()))
        start = following
    return [fragment for fragment in fragments if fragment]


def extract(body: str, line_offset: int = 0) -> tuple[list[Quote], list[str]]:
    """Quotations in a page body, plus failures for blocks whose quote marks do not pair."""
    quotes, problems = [], []
    for block in blocks(body, source=False):
        pieces, line = block.pieces, block.line + 1 + line_offset
        if block.kind == "blockquote":
            first = next((piece for piece in pieces if piece.written.strip()), None)
            quote = first and _quote(pieces, first.line + 1 + line_offset, "blockquote")
            if quote and not _STATUS.match(re.sub(r"^[*_\s]+", "", quote.text)):
                quotes.append(quote)
            continue
        text, owner = _signs(pieces)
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
        for a, b in found:
            opening = owner[a - 1]
            quote = _quote(pieces[opening + 1:owner[b]], pieces[opening].line + 1 + line_offset, "inline")
            if quote:
                quotes.append(quote)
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


def classify(quote: Quote | str, sources: list[tuple[str, str]]) -> str:
    """verified | drift | missing | short, against [(visible_text, folded_text)] per source."""
    if isinstance(quote, str):
        quote = Quote(quote, 0, "inline", _fragments([p for b in blocks(quote, source=False) for p in b.pieces]))
    frags = quote.fragments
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
            try:
                body = visible(V.split_frontmatter(V.read(s))[1])
            except TooDeep as e:
                r.fail(f"permitted source cannot be read: {s}: {e}")
                continue
            texts.append((body, _fold(body)))

    text = V.read(page)
    try:
        quotes, problems = extract(V.split_frontmatter(text)[1], V.body_line_offset(text))
    except TooDeep as e:
        quotes, problems = [], [f"page cannot be read: {e}"]
    for p in problems:
        r.fail(p)
    counts = {"verified": 0, "drift": 0, "missing": 0, "short": 0, "ignored": 0}
    rows = []
    for q in quotes:
        if any(ig in q.text for ig in ignore):
            counts["ignored"] += 1
            continue
        verdict = classify(q, texts)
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
