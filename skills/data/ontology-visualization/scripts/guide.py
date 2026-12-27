#!/usr/bin/env python3
"""Build a teaching guide in which every decision is quoted from its source and every result comes from its evidence.

Run: uv run --no-project --python=">=3.11" --with markdown-it-py==4.4.0 python guide.py <command> ...

  build <guide.toml> --out <new file.md>   write the guide
  check <guide.toml> <guide.md>            say whether that guide is still what its sources give

The guide file (assets/teaching-guide.toml, contract ontology-guide/1):
  title, summary; audience, one word for who reads it; made, the date
  terms        optional; a table of words that this audience may not know, each with its meaning
  hidden       optional; a file with one name or phrase on each line that must not appear in the guide
  [[source]]   a decision or another text to quote: id, title, revision, path, sha256, readers
  [[run]]      something that was really done: id, kind ("check", "review", or "demonstration", which is one on
               made-up material), complete (false when it stopped before its end), subject, date, by, result, path and
               sha256 of its evidence, readers
  [[path]]     id, title and question, the business question that it starts from. Its [[path.step]] tables have a
               title, a text, a stage ("work", "evidence", "approval" or "recovery"), and
                 source, under, quote   optional: a whole paragraph or list item below that heading, word for word
                 run                    optional: the run that shows this step
                 open                   optional, instead of run: why it was not done
               Each path has a step for evidence, one for approval and one for recovery.
  [[model]]    a TLA+ model that TLC checked: id, title, rule (the invariant's name), means (the rule in words),
               spec, config, and optional output and chart (Mermaid), each { path, sha256 }; lists of such files:
               modules, the project's other modules that TLC read, and code, the programs that the model describes;
               assumptions and gaps, lists of sentences; readers; and [model.actions], which gives each action of a
               counterexample in words
Every path starts at the guide file's folder. readers lists the audiences that may see the thing. One that does not
list this guide's audience stops the guide: leaving it out unseen would mislead.

What the tool says itself, and the author cannot:
  whether a source is a decision: from one plain status at its top (YAML, or before the second heading) or below a
  heading "Status". It must say decided, approved or accepted, or that this is still open, with at most a date. That
  top holds nothing else than lines such as "Date: 1 May". Any other status, a second one, other text at the top, or a
  word such as "replaced" there or in a heading stops the guide
  whether a step was done, on real or on made-up material, or not at all: from run, complete and open
  what TLC found: from its output. It says one of: the rule breaks, with each step; no break in this small model; no
  result, because of another problem; stopped early; out of date, when the model, a module, the config or the code has
  changed since; not run
A quote is never a part of a paragraph. A paragraph after a colon, in a table, a footnote or HTML cannot be quoted. One
in a quotation can when that is all of it and the first thing below its heading; the guide then says so. The tool does
not see that another paragraph takes something back.
The sentences of the author stay apart from the quotes. The tool takes the author's word for four things: that they
explain a quote well, that a run has this kind, was completed and has this result, that the TLC output came from
this model with this config, and that a chart shows this model.

Exit 0: built, or still the same. Exit 1: a source or an evidence file changed, a heading or a quote is not there, or
the guide is not what its sources give now. Exit 2: the guide file is not valid, or it would show something hidden from
this audience. After exit 1 or 2 nothing was written.
"""
import argparse
from collections import Counter
from dataclasses import dataclass
from datetime import date, datetime
import hashlib
import html
import os
from pathlib import Path
import re
import sys
import tomllib
import unicodedata

try:
    from markdown_it import MarkdownIt
except ImportError:
    print("ERROR guide.py needs markdown-it-py: run it as its first lines show", file=sys.stderr)
    sys.exit(2)

GUIDE = "ontology-guide/1"
STAGES = ("work", "evidence", "approval", "recovery")
KINDS = {"check": "Checked", "review": "Reviewed", "demonstration": "Shown on made-up material"}
DEAD = set("""superseded withdrawn rejected replaced deprecated obsolete retired revoked rescinded repealed annulled
              overturned reversed suspended lapsed declined cancelled canceled void expired inactive abandoned archived
              historical outdated""".split())
PENDING = "draft|proposed|pending|open|undecided|not decided|not yet decided|in review|under review"
MONTHS = ("jan(uary)?|feb(ruary)?|mar(ch)?|apr(il)?|may|june?|july?|aug(ust)?|sept?(ember)?|oct(ober)?|nov(ember)?"
          "|dec(ember)?")
FINDINGS = {
    "not run": "**Not run.** Nobody has checked this model, so it shows an idea and no result.",
    "out of date": "**Out of date.** {changed} changed since this result was written down, so the result no longer "
                   "counts, and is left out. A difference between model and code is no bug by itself: find out first "
                   "which of them is wrong.",
    "breaks": "**The rule breaks in this model.** TLC found the steps below. {program}",
    "no break": "**No break found in this small model.** {looked} This is no proof for more or larger values "
                "than the ones under Bounds.",
    "another problem": "**No result for this rule.** There is another problem: {why} Until that is settled, this "
                       "run says nothing about the rule.",
    "stopped early": "**Stopped early.** TLC did not look at every state, so it says nothing about the rest. {why}"}


READING = {
    "bold": "**Bold words inside the text** are the tool's. The author cannot write in bold, so a count or a result "
            "without a bold word before it is only the author's sentence.",
    "quote": "A line with a bar at its left is quoted word for word from the text named below it.",
    "check": "**Checked** and **Reviewed**: somebody did this on real material. The text names who, and the result.",
    "demonstration": "**Shown on made-up material**: it was tried with invented examples. It shows that the way of "
                     "working can work, and says nothing about real data.",
    "open": "**Not done**: nobody has done this yet, and nobody knows the result.",
    "begun": "**Begun, not finished**: somebody started this and stopped, so it settles nothing yet.",
    None: "**Explained only**: the text says how it works, and names no occasion on which it was done.",
    "sha256": "**sha256** and the characters after it are the fingerprint of a file. When the file changes, the "
              "fingerprint changes, and this guide has to be built again.",
    "model": "**Model**: a small description of a program, with few workers and small numbers. **TLC** is a tool that "
             "tries every order of events in it. It looks at the model and never at the program.",
    "drift": "When the model, its config or the program changes later, the result of TLC no longer counts. That alone "
             "is no bug. A bug is shown only when the program itself does the wrong thing."}


class Stale(Exception):
    pass


class Invalid(Exception):
    pass


def finding(ran, current, broken, failed, finished, left):
    """What may be said of a model, from whether TLC ran, on these files, and what its output says."""
    if not ran:
        return "not run"
    if not current:
        return "out of date"
    if broken:
        return "breaks"
    if failed:
        return "another problem"
    return "no break" if finished and left == 0 else "stopped early"


# Reading the guide file.

def trimmed(value):
    """A value of the guide file without spaces around its texts, so that every later use sees the same text."""
    if isinstance(value, dict):
        return {key: trimmed(item) for key, item in value.items()}
    if isinstance(value, list):
        return [trimmed(item) for item in value]
    return value.strip() if isinstance(value, str) else value


def table(value, where, needed, optional=()):
    if not isinstance(value, dict):
        raise Invalid(f"{where} must be a table")
    wrong = [f"{key} is missing" for key in needed if key not in value]
    wrong += [f"{key} is not known" for key in value if key not in (*needed, *optional)]
    if wrong:
        raise Invalid(f"{where}: " + "; ".join(wrong))
    return value


def words(value, where):
    if not isinstance(value, str) or not value.strip() or not value.isprintable():
        raise Invalid(f"{where} must be a line of text")
    return value


def listed(value, where, each=words):
    if not isinstance(value, list) or not value:
        raise Invalid(f"{where} must be a list with something in it")
    return [each(item, f"{where} {n}") for n, item in enumerate(value, 1)]


def day(value, where):
    if not isinstance(value, date) or isinstance(value, datetime):
        raise Invalid(f"{where} must be a date")
    return value


def as_text(data):
    return data.decode("utf-8-sig").replace("\r\n", "\n")


def digest(data):
    return hashlib.sha256(data).hexdigest()


class Guide:
    def __init__(self, path):
        self.dir = Path(path).resolve().parent
        try:
            data = trimmed(tomllib.loads(Path(path).read_text("utf-8")))
        except (OSError, ValueError) as exc:
            raise Invalid(f"cannot read {Path(path).name}: {exc}") from None
        if data.get("guide") != GUIDE:
            raise Invalid(f'guide must be "{GUIDE}"')
        table(data, "the guide", ("guide", "title", "summary", "audience", "made", "path"),
              ("terms", "hidden", "source", "run", "model"))
        self.title, self.summary = words(data["title"], "title"), words(data["summary"], "summary")
        self.audience, self.made = words(data["audience"], "audience"), day(data["made"], "made")
        terms = table(data.get("terms", {}), "terms", (), data.get("terms", {}))
        self.terms = [(words(key, "terms"), words(value, f"terms: {key}")) for key, value in terms.items()]
        own = {flat(label.strip(".")) for text in (*READING.values(), *FINDINGS.values())
               for label in re.findall(r"\*\*(.+?)\*\*", text)}
        if taken := [key for key, _ in self.terms if flat(key) in own]:
            raise Invalid(f"terms: {taken[0]} is a word of the tool, which the guide explains itself")
        self.used = set()
        self.hidden = self.phrases(data["hidden"]) if "hidden" in data else []
        self.sources = self.things(data, "source", ("title", "revision", "path", "sha256"))
        self.runs = self.things(data, "run", ("kind", "complete", "subject", "date", "by", "result", "path", "sha256"))
        self.models = self.things(data, "model", ("title", "rule", "means", "spec", "config", "assumptions", "gaps"),
                                  ("modules", "output", "chart", "code", "actions"))
        self.paths = self.things(data, "path", ("title", "question", "step"), readers=False)
        for name, run in self.runs.items():
            if words(run["kind"], f"run {name}: kind") not in KINDS:
                raise Invalid(f"run {name}: kind must be one of {', '.join(KINDS)}")
            if not isinstance(run["complete"], bool):
                raise Invalid(f"run {name}: complete must be true or false")
            if day(run["date"], f"run {name}: date") > self.made:
                raise Invalid(f"run {name} has a later date than the guide")

    def phrases(self, name):
        try:
            found = (self.dir / words(name, "hidden")).read_text("utf-8").splitlines()
        except (OSError, ValueError) as exc:
            raise Invalid(f"cannot read the hidden phrases: {type(exc).__name__}") from None
        found = [flat(line) for line in found if line.strip()]
        if not found:
            raise Invalid("the file of hidden phrases is empty")
        return found

    def things(self, data, kind, needed, optional=(), readers=True):
        found = {}
        entries = data.get(kind, [])
        if not isinstance(entries, list):
            raise Invalid(f"{kind} must be written as [[{kind}]]")
        for n, entry in enumerate(entries, 1):
            table(entry, f"{kind} {n}", ("id", *needed, *(("readers",) if readers else ())), optional)
            name = words(entry["id"], f"{kind} {n}: id")
            if name in found:
                raise Invalid(f"{kind} {name} is there twice")
            if readers and self.audience not in listed(entry["readers"], f"{kind} {name}: readers"):
                raise Invalid(f"{kind} {name} is not for the audience {self.audience}")
            found[name] = entry
        return found

    def cited(self, kind, things, name, where):
        name = words(name, f"{where}: {kind}")
        if name not in things:
            raise Invalid(f"{where}: there is no {kind} {name}")
        self.used.add((kind, name))
        return things[name]

    def read(self, entry, where):
        """The bytes of a file, and whether they are the ones that the guide file names."""
        name = words(entry["path"], f"{where}: path")
        if name.startswith("/") or "\\" in name or ":" in name.split("/")[0]:   # a drive on Windows; the same on every host
            raise Invalid(f"{where}: path must start at the guide file's folder, with '/' and no colon in its first part")
        if not re.fullmatch(r"[0-9a-f]{64}", words(entry["sha256"], f"{where}: sha256")):
            raise Invalid(f"{where}: sha256 must be 64 hexadecimal digits")
        try:
            data = (self.dir / name).read_bytes()
        except OSError as exc:
            raise Stale(f"{where}: cannot read {name}: {type(exc).__name__}") from None
        return data, digest(data) == entry["sha256"]

    def pinned(self, entry, where):
        data, same = self.read(entry, where)
        if not same:
            raise Stale(f"{where}: {entry['path']} changed; read it again, then correct the guide and the sha256")
        return data

    def quoted(self, entry, where):
        try:
            return as_text(self.pinned(entry, where))
        except UnicodeDecodeError:
            raise Invalid(f"{where}: {entry['path']} is not a text file in UTF-8") from None


# Quoting.

def flat(text):
    """A text without what a reader does not see: invisible characters, kinds of spaces and capitals."""
    text = unicodedata.normalize("NFKC", text)
    return " ".join("".join(c for c in text if unicodedata.category(c) != "Cf").split()).casefold()


CODE = "\ue000", "\ue001"      # stand around the words of a `code span`
UNSEEN = "\ufffc"             # stands for a picture or a piece of HTML, which no quote may contain


COMMENT = re.compile(r"(?s)\s*<!--(?:(?!-->).)*-->\s*")
TAG = re.compile(r"""<(/?)([a-zA-Z][\w-]*)(?:"[^"]*"|'[^']*'|[^'"<>])*>""")


def tags(markup):
    """How often each kind of HTML element is opened more than closed in a piece of HTML."""
    markup, count = COMMENT.sub("", markup), Counter()
    for close, name in TAG.findall(markup):
        if name.lower() not in ("br", "hr", "img"):      # a browser reads <div/> as <div>
            count[name.lower()] += -1 if close else 1
    count["?"] += len(re.findall(r"<[a-zA-Z/!?]", TAG.sub("", markup)))      # a tag that does not end here
    return count


def parsed(text):
    return MarkdownIt("commonmark").enable("table").parse(text)


def seen(children):
    """What a reader sees of a paragraph: its words without marks, link targets and comments."""
    out = []
    for part in children:
        content = re.sub("[\ue000\ue001\ufffc]", "\ufffd", part.content)
        if part.type == "code_inline":
            out.append(CODE[0] + content + CODE[1])
        elif part.type in ("softbreak", "hardbreak"):
            out.append("\n")
        elif part.type in ("html_inline", "image"):
            out.append(UNSEEN)
        else:
            out.append(content)
    return "".join(out)


def pieces(text):
    """The parts of a text from seen(), each with whether it was code."""
    for n, part in enumerate(re.split("[\ue000\ue001]", text)):
        yield n % 2 == 1, part


def squash(text):
    """A text with one space for each gap, except inside code, where a second space can matter."""
    return "".join(CODE[0] + part + CODE[1] if code else re.sub(r"\s+", " ", unicodedata.normalize("NFC", part))
                   for code, part in pieces(text)).strip()


def inline(text):
    """A line that the author wrote, read as the sources are."""
    return squash(seen(MarkdownIt("commonmark").parseInline(text)[0].children))


@dataclass
class Block:
    """One heading, paragraph or list item of a Markdown text, or another part, which cannot be quoted."""
    text: str              # what a reader sees, from seen()
    line: int = 0          # where it starts
    depth: int = 0         # the level of a heading
    plain: bool = False    # a paragraph, or all of a list item, that no line with a colon at its end leads to
    whole: bool = False    # it can be quoted alone
    cited: bool = False    # the source itself quotes it, as the first thing below a heading


def blocks(text):
    """The headings, paragraphs and other parts of a text in order. A paragraph can be quoted alone when it stands on
    its own, is all of an item of a list, or is all of a quotation right below a heading. No line that ends with a colon
    may lead to it, it stands in no HTML element, and it holds no struck out words, HTML, picture or note."""
    found, around, lead, above, opened = [], [], "", "", Counter()
    tokens = parsed(text)
    kinds = ["", "", "", *(token.type for token in tokens), "", ""]      # so that every token has neighbours
    for n, token in enumerate(tokens, 3):
        if token.type == "inline":
            shown, line, markup = seen(token.children), token.map[0] if token.map else 0, any(opened.values())
            opened.update(tags("".join(part.content for part in token.children if part.type == "html_inline")))
            if kinds[n - 1] == "heading_open" and not around:
                depth = int(tokens[n - 4].tag[1:])
                lead = "" if depth <= max([0, *(block.depth for block in found if block.depth)][-1:]) else lead
                found.append(Block(shown, line, depth=depth))
                continue
            led = any(one.rstrip().endswith(":") for one in (lead, above))
            ended = re.search(r"[.!?][\"')\u201d]*$", shown) and not re.search(rf"\[\^|~[^~]+~|{UNSEEN}", shown)
            full = kinds[n - 2:n + 3:4]      # what opens before this paragraph and closes after it
            item = len(around) == 2 and full == ["list_item_open", "list_item_close"]
            cited = len(around) == 1 and kinds[n - 3] == "heading_close" and full[1] == "blockquote_close"
            plain = (item or not around) and not led
            whole = bool(ended) and not (led or markup) and (plain or cited)
            found.append(Block(shown, line, plain=plain, whole=whole, cited=cited))
            lead = shown
        elif token.nesting == 1 and token.type not in ("paragraph_open", "heading_open"):
            above = above if around else lead
            around.append(token.type)
        elif token.nesting == -1 and token.type not in ("paragraph_close", "heading_close"):
            around.pop()
            above = above if around else ""
        elif token.type in ("fence", "code_block", "html_block") and not COMMENT.fullmatch(token.content):
            opened.update(tags(token.content) if token.type == "html_block" else {})
            found.append(Block(UNSEEN, token.map[0]))
    return found


def bare_lines(text):
    return re.sub("[\ue000\ue001]", "", text)


def bare(text):
    return " ".join(bare_lines(text).split())


def section(text, under):
    """What stands below the one heading with these words, up to the next heading of its level or a higher one."""
    found, level = [], 0
    for block in blocks(front(text)[1]):
        if block.depth and block.depth <= level:
            level = 0
        if block.depth and bare(squash(block.text)) == bare(inline(under)):
            found, level = [*found, []], block.depth
        elif level and not block.depth:
            found[-1].append(block)
    if len(found) != 1:
        raise Stale(f'{"no" if not found else "more than one"} heading "{under}"')
    return found[0]


def holds(found, quote):
    """The paragraph or list item that has exactly these words, so that a quote cannot drop the "unless" of its rule."""
    held = [block for block in found if block.whole and squash(block.text) == quote]
    if not held:
        part = any(quote in squash(block.text) for block in found)
        raise Stale("the quote is not there" if not part else "the quote is not a whole paragraph or list item, or it "
                    "means nothing without what stands around it")
    return held[0]


# Whether a source is in force.

def front(text):
    """The lines of YAML at the top of a file, if it has them, and the text after them."""
    top = re.match(r"---[ \t]*\n(.*?\n)?---[ \t]*(?:\n|\Z)", text, re.S)
    return (top[1] or "", text[top.end():]) if top else ("", text)


FIELD = r"(?im)^{}\s*:[ \t]*(.*)$"      # a named value on one line


def standing(text):
    """What a source says of its own status. The tool reads the top of a source, which is its YAML and all before the
    second heading, and what stands below a heading "Status". Where a status is named, that top may hold nothing but
    lines such as "Date: 1 May", and one plain status. A second mention of a status, a word like "replaced" there or in
    a heading, and a status that the tool does not know are all refused."""
    top, body = front(text)
    found, lines = blocks(body), body.split("\n")
    heads = [block for block in found if block.depth]
    own = [head for head in heads if re.match(r"(decision )?status\s*(:|$)", bare(head.text), re.I)]
    end = heads[1].line if len(heads) > 1 else len(lines)
    parts = [(0, end)] + [(head.line, next((later.line for later in heads if later.line > head.line
                                            and later.depth <= head.depth), len(lines))) for head in own]
    read = "\n".join([top, *(line for n, line in enumerate(lines) if any(a <= n < b for a, b in parts))])
    shown = " ".join(bare(block.text) for block in found if any(a <= block.line < b for a, b in parts))
    gone = set(re.findall(r"[^\W_]+", f"{read} {shown}".casefold())) & DEAD
    gone |= set(re.findall(r"no longer|not in force|out of force", " ".join(f"{read} {shown}".split()).casefold()))
    gone |= {bare(head.text) for head in heads if DEAD - {"rejected"} & set(re.findall(r"\w+", head.text.casefold()))
             or re.search(r"\brejected by\b", head.text, re.I)}
    if gone:
        raise Stale(f"it may no longer be in force: its top, its status or a heading says {', '.join(sorted(gone))}")
    named = len(re.findall("status", read, re.I))
    if not named:
        return "a source without a status, so no recorded decision"
    above = [block for block in found if not block.depth and block.line < min(end, own[0].line if own else end)]
    fields = [line for block in above for line in bare_lines(block.text).split("\n")]
    said = [value.strip().strip("\"'") for value in re.findall(FIELD.format("status"), top)]
    said += [bare(value) for line in fields for value in re.findall(FIELD.format("(?:decision )?status"), line)]
    said += [bare(block.text) if block.plain else "" for block in found
             if own and parts[1][0] < block.line < parts[1][1]]
    if (named > 1 or len(said) != 1 or not all(block.plain for block in above)
            or not all(re.match(r"\w[\w -]*:", line) for line in fields)):
        raise Stale('cannot tell whether it is in force: its top must name its status once, in a plain line, and hold '
                    'nothing else than lines such as "Date: 1 May"')
    date_ = rf"(?:[\s.,;:()/-]+(?:\d+(?:st|nd|rd|th)?|on|in|since|{MONTHS})\b)*[\s.,;:()/-]*"
    said = said[0].strip()
    if re.fullmatch(rf"(?:{PENDING}){date_}", said, re.I):
        return f"not decided yet: {said}"
    if not re.fullmatch(rf"(?:decided|approved|accepted){date_}", said, re.I):
        raise Stale(f"cannot tell from its status whether it is in force: {said or 'it is empty'}")
    return "a decision" if said.isalpha() else f"a decision: {said}"


# What TLC said.

STRING = r'"(?:[^"\\\n]|\\.)*"'
PLACE = r"line \d+, col \d+ to line \d+, col \d+ of module \w+"
STATE = re.compile(rf"(?m)^State (\d+): <(?:Initial predicate|(.+?) {PLACE})>\n((?:.+\n?)*)")
STANDARD = set("""Naturals Integers Reals ProtoReals Sequences FiniteSets Bags TLC TLCExt Randomization RealTime Toolbox
                  """.split())
DONE = "Model checking completed. No error has been found."


def config_text(text, where):
    """A TLC config without its comments; what looks like a comment inside a string stays."""
    text = re.sub(rf"(?s)({STRING})|\(\*.*?\*\)|\\\*[^\n]*", lambda m: m[1] or " ", text)
    if re.search(r"\(\*|\*\)", re.sub(STRING, '""', text)):
        raise Invalid(f"{where}: the config has a comment inside a comment; take it out and run TLC again")
    return "\n".join(line.rstrip() for line in text.splitlines() if line.strip())


def config_parts(config):
    """What a TLC config names, as pairs of a keyword and the names after it."""
    parts = re.split(r"\b(CONSTANTS?|SPECIFICATION|INIT|NEXT|INVARIANTS?|PROPERTY|PROPERTIES|CONSTRAINTS?"
                     r"|ACTION_CONSTRAINTS?|SYMMETRY|VIEW|CHECK_DEADLOCK|ALIAS|POSTCONDITION)\b",
                     re.sub(STRING, '""', config))
    return [(word, body.split()) for word, body in zip(parts[1::2], parts[2::2])]


def variables(state):
    """The variables of one state of a trace, each with its value as TLC prints it, on one line."""
    return {m[1]: re.sub(rf"({STRING})|\s+", lambda gap: gap[1] or " ", m[2]).strip()
            for m in re.finditer(r"(?ms)^(?:/\\ )?(\w+) = (.*?)(?=^/\\ |\Z)", state)}


class Output:
    def __init__(self, text, spec, modules, rule, where):
        if text.count("TLC2 Version") != 1 or "@!@!@" in text:
            raise Invalid(f"{where}: give the whole output of one run, from its first line, made without -tool")
        used = re.findall(r"(?m)^Semantic processing of module (\w+)$", text)
        if used[-1:] != [spec.stem]:
            raise Invalid(f"{where}: the output is not about the module {spec.stem}")
        folders = {name: folder for folder, name in re.findall(r"(?m)^Parsing file (.*?)([^/\\\s]+)\.tla\b", text)}
        if spec.stem not in folders:
            raise Invalid(f"{where}: the output does not say which files TLC read")
        others = {name for name in used[:-1] if name not in STANDARD or folders.get(name) == folders[spec.stem]}
        if others != {path.stem for path in modules}:
            raise Invalid(f"{where}: modules must name exactly the other files that TLC read: "
                          + (", ".join(sorted(others)) or "none"))
        beside = {path.stem for path in modules if folders.get(path.stem) == folders[spec.stem]}
        if any(path.parent != spec.parent for path in modules if path.stem in beside):
            raise Invalid(f"{where}: TLC read {', '.join(sorted(beside))} beside the model, so name the files there")
        self.broken = rule in re.findall(r"(?m)^Error: Invariant (\w+) is violated", text)
        self.finished = DONE in text
        counts = re.search(r"(?m)^\d[\d,]* states generated.*?, (\d[\d,]*) distinct states found, "
                           r"(\d[\d,]*) states? left on queue\.$", text)
        self.states, left = counts.groups() if counts else ("?", None)
        self.left = None if left is None else int(left.replace(",", ""))
        errors = [e for e in re.findall(r"(?m)^Error: (.*)$", text) if not e.startswith(f"Invariant {rule} ")]
        if not errors and not self.broken:
            errors += [line.strip() for line in text.replace(DONE, "").split("\n")
                       if re.search(r"\b(error|exception|violat\w*)\b", line, re.I) and line[:12] != "Parsing file"]
        if self.states == "0":
            errors.append("the model has no possible start, so there was nothing to look at.")
        self.failed = bool(errors)
        self.why = errors[0] if errors else f"{left} states were still waiting." if left else ""
        self.why += "." if self.why and not self.why.endswith(".") else ""
        self.trace = self.steps(text, rule, where) if self.broken else []

    @staticmethod
    def steps(text, rule, where):
        told = text[text.index(f"Error: Invariant {rule} is violated"):]
        told = re.split(r"(?m)^Error: (?!The .*behavior)", told)[1]
        at_once = re.match(r"[^\n]* is violated by the initial state:\n((?:.+\n?)*)", told)
        trace = [("", variables(at_once[1]))] if at_once else \
            [(action, variables(state)) for _, action, state in STATE.findall(told)]
        numbers = re.findall(r"(?m)^State (\d+):", told)
        whole = at_once or numbers == [str(n) for n in range(1, len(trace) + 1)]
        if not trace or not whole or not all(values for _, values in trace):
            raise Invalid(f"{where}: cannot read every step to the broken rule in the output")
        return trace


# Writing.

def plain(text):
    """A text as Markdown that shows exactly these words, with the code in a text from seen() as code."""
    text = text if CODE[0] in text else " ".join(text.split())
    text = "".join(code_span(part) if code else re.sub(r"([\\`*_\[\]<>|~&$])", r"\\\1", part)
                   for code, part in pieces(text))
    return re.sub(r"^(\d+)([.)])", r"\1\\\2", re.sub(r"^([#+=-])", r"\\\1", text))


def code_span(text, cell=False):
    """A text in code type. In a cell of a table, a bar needs a mark before it."""
    text = text.replace("\n", " ")
    marks = "`" * (1 + max((len(run) for run in re.findall(r"`+", text)), default=0))
    space = " " if "`" in (text[:1], text[-1:]) or text.strip() and text[:1] == text[-1:] == " " else ""
    text = marks + space + text + space + marks
    return text.replace("|", "\\|") if cell else text


def fenced(text, kind=""):
    fence = "`" * max(3, 1 + max((len(run) for run in re.findall(r"`+", text)), default=0))
    return f"{fence}{kind}\n{text.strip()}\n{fence}"


def step_text(guide, step, where, earlier):
    table(step, where, ("title", "text", "stage"), ("source", "under", "quote", "run", "open"))
    if words(step["stage"], f"{where}: stage") not in STAGES:
        raise Invalid(f"{where}: stage must be one of {', '.join(STAGES)}")
    if len({"source", "under", "quote"} & set(step)) not in (0, 3):
        raise Invalid(f"{where}: source, under and quote belong together")
    if "run" in step and "open" in step:
        raise Invalid(f"{where}: a step was done or it was not: give run or open")
    out, index = [plain(words(step["text"], f"{where}: text"))], None
    if "source" in step:
        source = guide.cited("source", guide.sources, step["source"], where)
        under, quote = words(step["under"], f"{where}: under"), inline(words(step["quote"], f"{where}: quote"))
        text = guide.quoted(source, f"source {source['id']}")
        try:
            what = standing(text)
            place = ", in a quotation there" if holds(section(text, under), quote).cited else ""
        except Stale as exc:
            raise Stale(f"{where}: source {source['id']}: {exc}") from None
        title, revision = (plain(words(source[key], f"source {source['id']}: {key}")) for key in ("title", "revision"))
        out += [f"> {plain(quote)}",
                f"**Quoted** from *{title}*, below \"{plain(under)}\"{place} ({plain(what)}; {revision}; "
                f"sha256 {source['sha256'][:12]})."]
        index = (title, plain(under), plain(what), revision, code_span(source["path"], cell=True))
    if "run" in step:
        run = guide.cited("run", guide.runs, step["run"], where)
        guide.pinned(run, f"run {run['id']}")
        subject, by, result = (plain(words(run[key], f"run {run['id']}: {key}")) for key in ("subject", "by", "result"))
        label = KINDS[run["kind"]] if run["complete"] else READING["begun"].split("**")[1]
        if run["id"] in earlier:
            out.append(f"**{label}**, in the same run as step {earlier[run['id']]}.")
        else:
            out.append(f"**{label}** on {run['date']} by {by}: {subject}. Result, in the author's words: {result} "
                       f"(evidence: {code_span(run['path'])}, sha256 {run['sha256'][:12]}).")
        done = run["kind"] if run["complete"] else "begun"
    elif "open" in step:
        out.append(f"**Not done.** {plain(words(step['open'], f'{where}: open'))} Nothing here says how it would end.")
        done = "open"
    else:
        out.append("**Explained only.** This step has no result of its own.")
        done = None
    return out, index, done


def path_text(guide, path):
    where = f"path {path['id']}"
    if not isinstance(path["step"], list):
        raise Invalid(f"{where}: step must be written as [[path.step]]")
    given = [step.get("stage") for step in path["step"] if isinstance(step, dict)]
    missing = [stage for stage in STAGES[1:] if stage not in given]
    if missing:
        raise Invalid(f"{where} has no step for {' and '.join(missing)}")
    parts, index, done, earlier = [], [], [], {}
    for n, step in enumerate(path["step"], 1):
        body, quoted, how = step_text(guide, step, f"{where}, step {n}", earlier)
        if "run" in step:
            earlier.setdefault(step["run"], n)
        title = plain(words(step["title"], f"{where}, step {n}: title"))
        parts += [f"### {n}. {title}", *body]
        done.append(how)
        if quoted:
            index.append((title, *quoted))
    real, shown = sum(how in ("check", "review") for how in done), done.count("demonstration")
    reviewed = "review" in done
    begun = f", {done.count('begun')} begun and not finished" if "begun" in done else ""
    counted = (f"**Counted by the tool:** Of {len(done)} steps, {real} {'was' if real == 1 else 'were'} done on real "
               f"material, {shown} shown on made-up material{begun}, {done.count('open')} not done "
               f"and {done.count(None)} explained only."
               + ("" if reviewed else " None of them is a finished review."))
    return [f"## {plain(words(path['title'], f'{where}: title'))}",
            f"**The question:** {plain(words(path['question'], f'{where}: question'))}", counted, *parts], index, done


def model_text(guide, model):
    where = f"model {model['id']}"
    rule = words(model["rule"], f"{where}: rule")
    files = {}
    for key in ("spec", "config", "output", "chart"):
        if key in model:
            table(model[key], f"{where}: {key}", ("path", "sha256"))
            files[key] = guide.read(model[key], f"{where}: {key}")
    if "chart" in model and "output" not in model:
        raise Invalid(f"{where}: a chart of a model that was not run would look like a result")
    code, modules = (listed(model[key], f"{where}: {key}", lambda entry, at: table(entry, at, ("path", "sha256")))
                     if key in model else [] for key in ("code", "modules"))
    actions = {key: words(value, f"{where}: actions.{key}") for key, value in
               table(model.get("actions", {}), f"{where}: actions", (), model.get("actions", {})).items()}
    changed = [name for name, key in (("The model", "spec"), ("The config", "config")) if not files[key][1]]
    for name, entries in (("A module", modules), ("The code", code)):
        changed += [name] if not all([guide.read(entry, where)[1] for entry in entries]) else []
    for key in ("output", "chart"):
        if key in files and not files[key][1]:
            guide.pinned(model[key], f"{where}: {key}")
    try:
        read = {key: as_text(data) for key, (data, _) in files.items()}
    except UnicodeDecodeError:
        raise Invalid(f"{where}: a file is not text in UTF-8") from None
    config = read["config"] if changed else config_text(read["config"], where)
    output = None
    if "output" in read and not changed:
        if rule not in {name for word, names in config_parts(config) if word.startswith("INVARIANT") for name in names}:
            raise Invalid(f"{where}: the config does not name {rule} as an invariant, so TLC never checked it")
        if re.search(rf"(?<!\w){re.escape(rule)}\s*<-", config):
            raise Invalid(f"{where}: the config puts something else in the place of {rule}")
        output = Output(read["output"], Path(os.path.normpath(model["spec"]["path"])),
                        [Path(os.path.normpath(entry["path"])) for entry in modules], rule, where)
    found = finding("output" in read, not changed, *((output.broken, output.failed, output.finished, output.left)
                                                     if output else (False, False, False, None)))
    grouped = [word for word, _ in config_parts(config) if word in ("VIEW", "SYMMETRY")]
    states = output.states if output else ""
    looked = (f"The config has a {grouped[0]}, which makes TLC treat different states as the same one. It looked at "
              f"{states} groups of states, and only at one state of each. A break in another state of a group can go "
              "unseen." if grouped else f"TLC looked at every one of the {states} states that its config allows.")
    said = FINDINGS[found].format(looked=looked,
                                  changed=" and ".join([*changed[:1], *(name.lower() for name in changed[1:])]),
                                  why=plain(output.why) if output else "",
                                  program="Whether the program does the same is a separate question, which only a run "
                                  "of the program answers." if code else "No program is named here, so this is no bug "
                                  "in any program: it shows what would go wrong in one that worked this way.")
    out = [f"## {plain(words(model['title'], f'{where}: title'))}",
           f"**The rule:** {plain(words(model['means'], f'{where}: means'))} In the model it is called {plain(rule)}.",
           said]
    if found == "breaks":
        rows = ["| Step | What happens | What changes in the model |", "|---|---|---|"]
        for n, (action, values) in enumerate(output.trace):
            if n and action not in actions:
                raise Invalid(f"{where}: actions has no words for {action}")
            before = output.trace[n - 1][1] if n else {}
            rows.append(f"| {n} | {plain(actions[action]) if n else 'The start'} | " + ("; ".join(
                code_span(f"{key} = {value}", cell=True) for key, value in values.items() if value != before.get(key))
                or "nothing") + " |")
        out.append("\n".join(rows))
    if "chart" in read and found in ("breaks", "no break"):
        out += ["**The chart** is a picture of the steps and no evidence. Whoever cannot see it finds the same in the "
                "text above. The word \"bug\" in this chart means that the model breaks the rule.",
                fenced(read["chart"], "mermaid")]
    out += ["**Bounds.** The config that the author names for this model:", fenced(config)]
    for key, name in (("assumptions", "What the model takes for granted"), ("gaps", "What it does not cover")):
        out += [f"**{name}:**", "\n".join("- " + plain(item) for item in listed(model[key], f"{where}: {key}"))]
    pins = [("model", model["spec"]), ("config", model["config"]), *(("module", entry) for entry in modules),
            *([("TLC output", model["output"])]
            if "output" in model else []), *(("code", entry) for entry in code)]
    out.append("**Files:** " + ", ".join(f"{name} sha256 {entry['sha256'][:12]}" for name, entry in pins)
               + ("." if code else ". No program is named."))
    return out


def visible(text):
    """Every word that a reader of a Markdown text sees, also when only a part of a word is code, bold or a link."""
    return " ".join(bare(seen(token.children)) if token.type == "inline" else token.content
                    for token in parsed(text) if token.content)


def build(path):
    guide = Guide(path)
    paths = [path_text(guide, entry) for entry in guide.paths.values()]
    if not paths:
        raise Invalid("the guide has no path")
    models = [model_text(guide, model) for model in guide.models.values()]
    unused = [f"{kind} {name}" for kind, things in (("source", guide.sources), ("run", guide.runs)) for name in things
              if (kind, name) not in guide.used]
    if unused:
        raise Invalid(f"nothing in the guide uses {', '.join(unused)}")
    index = sorted({(what, title, under, revision, file, f"{plain(entry['title'])}: {step}")
                    for (_, rows, _), entry in zip(paths, guide.paths.values())
                    for step, title, under, what, revision, file in rows})
    said = {"bold", "sha256", *(["quote"] if index else []), *(["model", "drift"] if models else []),
            *(how for _, _, done in paths for how in done)}
    said = {"check" if key == "review" else key for key in said}
    parts = [f"# {plain(guide.title)}", plain(guide.summary),
             f"Made on {guide.made} for: {plain(guide.audience)}. The author's own sentences explain, and "
             "decide nothing. A tool wrote the labels, the counts and the results of models, from the files it names.",
             "## How to read this guide", "\n".join(
                 "- " + READING[key] for key in READING if key in said),
             *(["**Words used here:**", "\n".join(f"- {plain(term)}: {plain(means)}"
                                                  for term, means in guide.terms)] if guide.terms else []),
             *(part for body, _, _ in paths for part in body), *(part for body in models for part in body)]
    if index:
        parts += ["## Where to find each quoted text", "\n".join(
            ["| Text | Below the heading | What it is | Revision | File | Used in |", "|---|---|---|---|---|---|",
             *(f"| {title} | {under} | {what} | {revision} | {file} | {used} |"
               for what, title, under, revision, file, used in index)]),
                  "Each file is named as seen from the folder in which this guide was made."]
    text = "\n\n".join(parts) + "\n"
    shown = flat(text) + "\n" + flat(visible(text))
    leaks = [n for n, phrase in enumerate(guide.hidden, 1) if phrase in shown]
    drawn = [re.sub(r"(?<!&)#(\d+|[a-z]\w*);", lambda m: f"&{'#' * m[1].isdigit()}{m[1]};", token.content)
             for token in parsed(text) if token.type == "fence"]      # Mermaid also writes &#35; as #35;
    charts = ["".join(c for c in flat(re.sub(r"<[^>]*>", "", html.unescape(one))) if c.isalnum()) for one in drawn]
    leaks += [n for n, phrase in enumerate(guide.hidden, 1) for chart in charts
              if n not in leaks and "".join(c for c in phrase if c.isalnum()) in chart]
    if leaks:
        raise Invalid(f"the guide would show hidden phrase {', '.join(map(str, sorted(set(leaks))))}")
    if any(str(place).casefold() in shown for place in (Path.home(), guide.dir) if len(str(place)) > 3):
        raise Invalid("the guide would show a folder of this computer")
    return text


def run(args):
    text = build(args.guide)
    if args.command == "build":
        made = False
        try:
            with open(args.out, "x", encoding="utf-8", newline="\n") as f:
                made = True
                f.write(text)
        except OSError as exc:
            if made:
                Path(args.out).unlink(missing_ok=True)      # half a guide would look like a whole one
            raise Invalid(f"cannot write {args.out}: {type(exc).__name__}; the guide goes into a new file") from None
        print(f"BUILT {args.out}\nsha256 {digest(text.encode())}")
        return 0
    try:
        same = Path(args.built).read_bytes() == text.encode()
    except OSError as exc:
        raise Invalid(f"cannot read {args.built}: {type(exc).__name__}") from None
    if not same:
        raise Stale("the guide is not what its sources give now; build it again into a new file")
    print("CURRENT")
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)
    one = commands.add_parser("build")
    one.add_argument("guide")
    one.add_argument("--out", required=True)
    two = commands.add_parser("check")
    two.add_argument("guide")
    two.add_argument("built")
    try:
        return run(parser.parse_args(argv))
    except Stale as exc:
        print(f"STALE {exc}", file=sys.stderr)
        return 1
    except Invalid as exc:
        print(f"ERROR {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):   # the same bytes on every computer
        stream.reconfigure(encoding="utf-8", errors=stream.errors)
    sys.exit(main())
