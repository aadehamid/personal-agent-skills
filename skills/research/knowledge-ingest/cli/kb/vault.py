"""Reading bundles: frontmatter, pages, Raw sources, links, and exact citation matching."""
from __future__ import annotations

import os
import re
import urllib.parse
from pathlib import Path

import yaml
from markdown_it import MarkdownIt

# Exact vault-relative paths that mention files without citing them: the catalog,
# the log, and the generated lint report. Matched by full path, not basename, so a
# nested `Wiki/topics/index.md` is still an ordinary page.
RESERVED_PATHS = {"Wiki/index.md", "Wiki/log.md", "Wiki/lint-report.md"}


class VaultError(ValueError):
    """A file kb cannot read faithfully: invalid UTF-8 or invalid YAML frontmatter."""


class RefsError(VaultError):
    """wiki_refs is present but not a list of strings."""


def is_reserved(rel: str) -> bool:
    return rel in RESERVED_PATHS


def read(path: Path) -> str:
    """File text. Undecodable bytes become U+FFFD; `undecodable()` reports such files."""
    return path.read_text(encoding="utf-8", errors="replace")


def undecodable(path: Path) -> bool:
    try:
        path.read_bytes().decode("utf-8")
        return False
    except UnicodeDecodeError:
        return True


def _frontmatter_end(lines: list[str]) -> int | None:
    """Index of the line that closes the frontmatter block, or None when the file has no such block."""
    if not lines or lines[0].strip() != "---":
        return None
    return next((i for i in range(1, len(lines)) if lines[i].strip() == "---"), None)


def split_frontmatter(text: str) -> tuple[str | None, str]:
    """(frontmatter, body), or (None, text) when the file has no frontmatter block."""
    lines = text.splitlines()
    end = _frontmatter_end(lines)
    if end is None:
        return None, text
    return "\n".join(lines[1:end]), "\n".join(lines[end + 1:])


def body_line_offset(text: str) -> int:
    """The number of lines before the body that `split_frontmatter` returns: line 1 of the body is this + 1."""
    end = _frontmatter_end(text.splitlines())
    return 0 if end is None else end + 1


def frontmatter(path: Path) -> tuple[str | None, str]:
    return split_frontmatter(read(path))


class _StampLoader(yaml.SafeLoader):
    """Validate dates as usual but preserve timestamp spelling for the UTC format check."""


def _timestamp_text(loader, node):
    loader.construct_yaml_timestamp(node)
    return node.value


_StampLoader.add_constructor("tag:yaml.org,2002:timestamp", _timestamp_text)


def fm_data(fm: str | None, *, timestamp_text: bool = False) -> dict:
    """Frontmatter parsed as YAML. Invalid YAML raises VaultError; never a silent guess."""
    if not fm:
        return {}
    try:
        data = yaml.load(fm, Loader=_StampLoader) if timestamp_text else yaml.safe_load(fm)
    except (yaml.YAMLError, ValueError, OverflowError, AttributeError, KeyError, IndexError) as e:
        raise VaultError(f"frontmatter is not valid YAML: {str(e).splitlines()[0]}") from e
    if data is None:
        return {}
    if not isinstance(data, dict):
        raise VaultError("frontmatter is not a YAML mapping")
    return data


def fm_value(fm: str | None, key: str) -> str:
    """A top-level string value from frontmatter ("" if absent). Non-strings raise VaultError."""
    v = fm_data(fm).get(key)
    if v is None:
        return ""
    if not isinstance(v, str):
        raise VaultError(f"frontmatter `{key}` must be a string, got {type(v).__name__}")
    return v.strip()


def norm_url(url: str) -> str:
    """Exact identity: trailing slash and http/https differences only.

    Deliberately conservative. A same-URL match under this rule is a duplicate;
    looser matches (tracking params, host moves) are reported separately.
    """
    u = url.strip().rstrip("/")
    if u.lower().startswith("http://"):
        u = "https://" + u[len("http://"):]
    return u


def wiki_refs(fm: str | None) -> list[str]:
    """The `wiki_refs` list, parsed as YAML. Absent or null is []; anything other
    than a list of strings raises RefsError."""
    data = fm_data(fm)
    if "wiki_refs" not in data or data["wiki_refs"] is None:
        return []
    refs = data["wiki_refs"]
    if not isinstance(refs, list):
        raise RefsError(f"wiki_refs must be a list, got {type(refs).__name__}: {refs!r}")
    bad = [r for r in refs if not isinstance(r, str)]
    if bad:
        raise RefsError(f"wiki_refs items must be strings, got {bad!r}")
    return [r.strip() for r in refs if r.strip()]


def raw_files(vault: Path) -> list[Path]:
    d = vault / "Raw"
    if not d.is_dir():
        return []
    return sorted(p for p in d.iterdir() if p.is_file() and p.suffix.lower() == ".md")


def pages(vault: Path, *, include_reserved: bool = False) -> list[Path]:
    """Wiki and Learning Path pages. Reserved paths are excluded unless asked."""
    out = []
    for sub in ("Wiki", "Learning Path"):
        d = vault / sub
        if d.is_dir():
            out.extend(sorted(p for p in d.rglob("*") if p.is_file() and p.suffix.lower() == ".md"))
    if not include_reserved:
        out = [p for p in out if not is_reserved(p.relative_to(vault).as_posix())]
    return out


def bundle_problems(vault: Path) -> list[str]:
    """Reasons a bundle cannot be checked at all. A missing folder must never read as clean."""
    if not vault.is_dir():
        return [f"bundle path does not exist: {vault}"]
    if not (vault / "Raw").is_dir():
        return [f"bundle has no Raw/ folder: {vault}"]
    return []


# ---------------------------------------------------------------- markdown text

_COMMENT = re.compile(r"<!--.*?(?:-->|\Z)", re.S)
_STRIKE = re.compile(r"~~(?=\S)((?:(?!~~).)+?)(?<=\S)~~", re.S)
# One attribute as HTML writes it: a name, or a name with a value. A quoted value can hold ">".
_VALUE = r"""\s*=\s*(?:"[^"]*"|'[^']*'|[^\s"'=<>`]+)"""
_ATTRIBUTE = rf"""\s+[^\s"'<>/=]+(?:{_VALUE})?"""
_HIDING_STYLE = r"(?:display\s*:\s*none|visibility\s*:\s*hidden)"
# The attributes that hide an element: `hidden`, `aria-hidden` set to true, a style that hides, and a
# class with the word "hidden". A value counts with double quotes, single quotes or none.
_BARE = r"""[^\s"'=<>`]"""  # a character of a value written without quotes
# "hidden" as a word in a class name: `hidden`, `is-hidden`, `sm:hidden`, `hidden_note`. Not `unhidden`.
_WORD_HIDDEN = r"(?<![a-zA-Z])hidden(?![a-zA-Z])"
_STARTS_HIDDEN = r"(?<![a-zA-Z])hidden"  # the wider reading for a tag that is not written well
_HIDING = (rf"""hidden(?:{_VALUE})?(?=[\s/>])|aria-hidden\s*=\s*(?:"\s*true\s*"|'\s*true\s*'|true)(?=[\s/>])"""
           rf"""|style\s*=\s*(?:"[^"]*?{_HIDING_STYLE}[^"]*"|'[^']*?{_HIDING_STYLE}[^']*'|{_BARE}*?{_HIDING_STYLE}{_BARE}*)"""
           rf"""|class\s*=\s*(?:"[^"]*{_WORD_HIDDEN}[^"]*"|'[^']*{_WORD_HIDDEN}[^']*'|{_BARE}*{_WORD_HIDDEN}{_BARE}*)""")
_HIDDEN_OPEN = re.compile(
    r"<(script|style|template|noscript)\b[^>]*>"
    # A tag that is written well: one of its own attributes hides it. So `title="x > y" hidden` hides,
    # and `title="hidden example"` and `aria-hidden="false"` do not.
    rf"|<([a-zA-Z][a-zA-Z0-9-]*)(?:{_ATTRIBUTE})*?\s+(?:{_HIDING})(?:{_ATTRIBUTE})*\s*/?>"
    # A tag that is not written well, such as one with a quote left open: the wider reading, so that
    # its text stays hidden. The word "hidden" or a hiding style anywhere in it hides it, with quotes,
    # without them, or with a quote left open.
    # "visibility:hidden" has the word "hidden", so one look for the word and one for "display:none" do.
    # Two separate looks run faster than one with a choice in it, on a text with thousands of open tags.
    rf"|<(?![a-zA-Z][a-zA-Z0-9-]*(?:{_ATTRIBUTE})*\s*/?>)([a-zA-Z][a-zA-Z0-9-]*)\b"
    rf"(?:(?=[^>]*{_STARTS_HIDDEN})|(?=[^>]*display\s*:\s*none))[^>]*>", re.I)


MARKDOWN = MarkdownIt("commonmark").disable("inline")


def _layout(text: str):
    """(kinds, lines, paragraphs): each line with its own ending and the kind of block that CommonMark puts
    it in, and the (first, past-the-last) lines of each paragraph, heading or other run of inline text."""
    # The parser ends a line at "\n", "\r\n" or a lone "\r". Split the same way and keep each ending.
    lines = re.split(r"(?<=\n)|(?<=\r)(?!\n)", text)
    if not lines[-1]:
        lines.pop()
    kinds = ["prose"] * len(lines)
    paragraphs = []
    for token in MARKDOWN.parse(text):
        if not token.map:
            continue
        start, end = token.map
        if token.type == "blockquote_open":
            kinds[start:end] = ["blockquote"] * (end - start)
        elif token.type == "code_block":
            kinds[start:end] = ["indented"] * (end - start)
        elif token.type == "fence":
            kinds[start:end] = ["fence"] * (end - start)
            content_lines = token.content.removesuffix("\n").split("\n") if token.content else []
            for i, content in enumerate(content_lines, start + 1):
                kinds[i] = "code"
                lines[i] = content + lines[i][len(lines[i].rstrip("\r\n")):]
        elif token.type == "inline":
            paragraphs.append((start, end))
    return kinds, lines, paragraphs


def markdown_lines(text: str):
    """Classify lines by CommonMark block ranges, keeping citation offsets and each line's own ending."""
    kinds, lines, _ = _layout(text)
    yield from zip(kinds, lines)


def markdown_chunks(text: str):
    """Like `markdown_lines`, with the lines of one paragraph joined: a code span can run over several
    lines of a paragraph, and never past its end. The lines keep their block markers, such as "> " or "- "."""
    kinds, lines, paragraphs = _layout(text)
    ends = dict(paragraphs)
    i = 0
    while i < len(lines):
        end = ends.get(i, i + 1)
        yield kinds[i], "".join(lines[i:end])
        i = end


def strip_fences(text: str) -> str:
    """Omit fenced blocks without changing the handling of indented citations."""
    return "".join(line for kind, line in markdown_lines(text) if kind not in ("code", "fence"))


def strip_hidden_html(text: str) -> str:
    """Remove hidden HTML subtrees (script/style/template/noscript, `hidden`,
    aria-hidden, display:none, visibility:hidden), counting nested same-name tags so
    text after an inner close tag is not leaked. An unclosed one runs to the end."""
    while True:
        m = _HIDDEN_OPEN.search(text)
        if not m:
            return text
        tag = (m.group(1) or m.group(2) or m.group(3)).lower()
        depth, pos = 1, m.end()
        tok = re.compile(rf"<(/?){re.escape(tag)}\b[^>]*?(/?)>", re.I)
        end = len(text)
        for t in tok.finditer(text, pos):
            if t.group(1):
                depth -= 1
            elif not t.group(2):
                depth += 1
            if depth == 0:
                end = t.end()
                break
        text = text[:m.start()] + text[end:]


def citable_text(text: str) -> str:
    """Text where a citation can appear: HTML comments, fenced code (indented and
    unclosed fences too), hidden HTML and strikethrough removed. An example or a
    struck-out reference never counts as citing anything."""
    t = _COMMENT.sub("", text)
    t = strip_fences(t)
    t = strip_hidden_html(t)
    return _STRIKE.sub("", t)


_SCHEME = re.compile(r"^[a-zA-Z][a-zA-Z0-9+.-]*:")
_DEST = r"(?:<([^<>\n]+)>|((?:[^\s()\\]|\\.|\((?:[^\s()\\]|\\.)*\))+))"
_TITLE = r"""(?:\s+(?:"[^"\n]*"|'[^'\n]*'|\([^()\n]*\)))?"""
_INLINE_LINK = re.compile(r"(?<!\\)!?\[(?:[^\[\]\\]|\\.)*\]\(\s*" + _DEST + _TITLE + r"\s*\)")
_REF_DEF = re.compile(r"^ {0,3}\[(?:[^\[\]\\]|\\.)+\]:\s*" + _DEST + _TITLE + r"\s*$", re.M)


def md_link_targets(text: str) -> list[str]:
    """Local link destinations (inline and reference definitions), decoded, with
    any #fragment or ?query removed. Code (fenced and inline), HTML comments and
    escaped brackets are skipped; any URL scheme (http, HTTPS, mailto, ...) is external."""
    t = citable_text(text)
    t = re.sub(r"`[^`\n]*`", "", t)  # links inside inline code are examples
    out = []
    for rx in (_INLINE_LINK, _REF_DEF):
        for m in rx.finditer(t):
            dest = m.group(1) or m.group(2) or ""
            dest = re.sub(r"\\(.)", r"\1", dest)
            if not dest or dest.startswith("#") or _SCHEME.match(dest):
                continue
            dest = re.split(r"[#?]", dest, maxsplit=1)[0]
            if dest:
                out.append(urllib.parse.unquote(dest))
    return out


# ---------------------------------------------------------------- citations

def _names(filename: str) -> str:
    names = {filename, urllib.parse.quote(filename)}
    return "|".join(re.escape(n) for n in sorted(names))


def mention_regex(filename: str) -> re.Pattern:
    """Any mention of exactly this filename, citation or not (for `kb citers`).

    Exact, not substring: `foo.md` is a substring of `x-foo.md` and of the hashed
    duplicate `foo-0041df.md`. A sentence-ending period is fine; `foo.md.bak` is not.
    """
    return re.compile(rf"(?<![\w-])(?:{_names(filename)})(?![\w-]|\.\w)")


def cite_regex(filename: str) -> re.Pattern:
    """Line-level hint used only to label lines in `kb citers` output. Whether a page
    cites a file is decided by `cited_raw_files()`, which resolves targets."""
    n = _names(filename)
    return re.compile(
        rf"(?:resource:[ \t]*[\"']?(?:[^\s\"']*/)?Raw/(?:{n})[\"']?[ \t]*$"
        rf"|\]\(<?(?:[^)>\n]*/)?Raw/(?:{n})(?:[#?][^)>\n]*)?>?(?:\s+[\"'(][^\n)]*)?\)"
        rf"|\[source:[ \t]*(?:{n})\])", re.M)


_SOURCE_MARKER = re.compile(r"\[source:[ \t]*([^\]\n]+?\.md)[ \t]*\]", re.I)


def cited_raw_files(vault: Path, page: Path, text: str | None = None) -> set[str]:
    """Names of this vault's Raw files that a page cites.

    A citation is a target that resolves, from the page's own folder, to a file
    directly in THIS vault's Raw/: a frontmatter `sources[].resource` (parsed as YAML)
    or a markdown link in live text. The `[source: <file>.md]` marker also counts,
    including inside inline code, which is how catalog pages write it. Nothing inside
    comments, fenced code, hidden HTML or strikethrough counts, nor does a bare mention
    or a link into another vault. Measured on the live corpus (2026-10-04): identical
    results to the earlier pattern-based rule, with the false positives removed.
    """
    text = read(page) if text is None else text
    raw_dir = (vault / "Raw").resolve()
    fm, body = split_frontmatter(text)
    targets = []
    try:
        for s in fm_data(fm).get("sources") or []:
            if isinstance(s, dict) and isinstance(s.get("resource"), str):
                targets.append(s["resource"])
            elif isinstance(s, str):
                targets.append(s)
    except VaultError:
        pass  # check_readable reports it
    targets += md_link_targets(body)
    out = set()
    for t in targets:
        q = Path(os.path.normpath(page.parent / urllib.parse.unquote(t)))
        if q.parent.resolve() == raw_dir:
            out.add(q.name)
    out |= {m.strip() for m in _SOURCE_MARKER.findall(citable_text(body))}
    return out


def citing_lines(filename: str, page_list: list[Path], vault: Path) -> list[tuple[str, int, str, bool]]:
    """(page, line number, text, is_citation) for every line that mentions the file.
    A line counts as a citation only if its page truly cites the file
    (`cited_raw_files`) and the line carries a citation form."""
    hint, mention = cite_regex(filename), mention_regex(filename)
    hits = []
    for p in page_list:
        text = read(p)
        page_cites = filename in cited_raw_files(vault, p, text)
        for i, line in enumerate(text.splitlines(), 1):
            if mention.search(line):
                hits.append((p.relative_to(vault).as_posix(), i, line.strip(),
                             page_cites and bool(hint.search(line))))
    return hits


def word_count(path: Path) -> int:
    return len(split_frontmatter(read(path))[1].split())
