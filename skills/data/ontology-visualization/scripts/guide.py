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
               made-up material), subject, date, by, result, path and sha256 of its evidence, readers
  [[path]]     id, title and question, the business question that it starts from. Its [[path.step]] tables have a
               title, a text, a stage ("work", "evidence", "approval" or "recovery"), and
                 source, under, quote   optional: whole sentences below that heading, as written there, with their marks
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
  whether a source is a decision: only when each status it gives, at its top or below a heading "Status", says decided,
  approved or accepted, with nothing but a date after it. A superseded, withdrawn or rejected one is refused
  whether a step was done, on real or on made-up material, or not at all: from run and open
  what TLC found: from its output. It says one of: the rule breaks, with each step; no break in this small model; no
  result, because of another problem; stopped early; out of date, when the model, a module, the config or the code has
  changed since; not run
A sentence after a colon, and a cell of a table, cannot be quoted on their own.
The sentences of the author stay apart from the quotes. The tool takes the author's word for four things: that they
explain a quote well, that a run has this kind and that its evidence shows this result, that the TLC output came from
this model with this config, and that a chart shows this model.

Exit 0: built, or still the same. Exit 1: a source or an evidence file changed, a heading or a quote is not there, or
the guide is not what its sources give now. Exit 2: the guide file is not valid, or it would show something hidden from
this audience. After exit 1 or 2 nothing was written.
"""
import argparse
from dataclasses import dataclass
from datetime import date, datetime
import hashlib
import html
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
DEAD = set("""superseded withdrawn rejected replaced deprecated obsolete retired revoked cancelled canceled void expired
              inactive abandoned archived historical""".split())
MONTHS = ("jan(uary)?|feb(ruary)?|mar(ch)?|apr(il)?|may|june?|july?|aug(ust)?|sept?(ember)?|oct(ober)?|nov(ember)?"
          "|dec(ember)?")
FINDINGS = {
    "not run": "**Not run.** Nobody has checked this model, so it shows an idea and no result.",
    "out of date": "**Out of date.** {changed} changed since this result was written down, so the result no longer "
                   "counts, and is left out. A difference between model and code is no bug by itself: find out first "
                   "which of them is wrong.",
    "breaks": "**The rule breaks.** TLC found the steps below. Whether the real code does the same is a separate "
              "question, which only a run of that code answers.",
    "no break": "**No break found in this small model.** TLC looked at every one of the {states} states that its "
                "config allows. This is no proof for more or larger values than the ones under Bounds.",
    "another problem": "**No result for this rule.** TLC reported another problem: {why} Until that is settled, this "
                       "run says nothing about the rule.",
    "stopped early": "**Stopped early.** TLC did not look at every state, so it says nothing about the rest. {why}"}


READING = {
    "quote": "A line with a bar at its left is quoted word for word from the text named below it.",
    "check": "**Checked** and **Reviewed**: somebody did this on real material. The text names who, and the result.",
    "demonstration": "**Shown on made-up material**: it was tried with invented examples. It shows that the way of "
                     "working can work, and says nothing about real data.",
    "open": "**Not done**: nobody has done this yet, and nobody knows the result.",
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
    return value.strip()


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
            data = tomllib.loads(Path(path).read_text("utf-8"))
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
        self.used = set()
        self.hidden = self.phrases(data["hidden"]) if "hidden" in data else []
        self.sources = self.things(data, "source", ("title", "revision", "path", "sha256"))
        self.runs = self.things(data, "run", ("kind", "subject", "date", "by", "result", "path", "sha256"))
        self.models = self.things(data, "model", ("title", "rule", "means", "spec", "config", "assumptions", "gaps"),
                                  ("modules", "output", "chart", "code", "actions"))
        self.paths = self.things(data, "path", ("title", "question", "step"), readers=False)
        for name, run in self.runs.items():
            if words(run["kind"], f"run {name}: kind") not in KINDS:
                raise Invalid(f"run {name}: kind must be one of {', '.join(KINDS)}")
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
        if Path(name).is_absolute():
            raise Invalid(f"{where}: path must start at the guide file's folder")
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
    """A text without what a reader does not see: entities, invisible characters, kinds of spaces and capitals."""
    text = unicodedata.normalize("NFKC", html.unescape(text))
    return " ".join("".join(c for c in text if unicodedata.category(c) != "Cf").split()).casefold()


def pieces(text):
    """The parts of a Markdown paragraph, each with whether it is `code`."""
    at = 0
    for m in re.finditer(r"(?s)(?<!`)(`+)(?!`).*?(?<!`)\1(?!`)", text):
        yield from ((False, text[at:m.start()]), (True, m[0]))
        at = m.end()
    yield False, text[at:]


def squash(text):
    """A text with one space for each gap, except inside `code`, where a second space can matter."""
    return "".join(part.replace("\n", " ") if code else re.sub(r"\s+", " ", part)
                   for code, part in pieces(unicodedata.normalize("NFC", text))).strip()


@dataclass
class Block:
    """One heading, paragraph or table cell of a Markdown text."""
    text: str            # as it was written, with its marks
    depth: int = 0       # the level of a heading
    words: str = ""      # the words of a heading, without marks
    led: bool = False    # what stands before it ends with a colon, so it means nothing without that
    cell: tuple = ()     # table, row and column


def blocks(text):
    found, lead, leads, table_no, row, column = [], "", [], 0, 0, 0
    tokens = MarkdownIt("commonmark").enable("table").parse(text)
    for before, token in zip([None, *tokens], tokens):
        if token.type in ("bullet_list_open", "ordered_list_open"):
            leads.append(lead)
        elif token.type in ("bullet_list_close", "ordered_list_close"):
            leads.pop()
        elif token.type == "table_open":
            table_no, row = table_no + 1, 0
        elif token.type == "tr_open":
            row, column = row + 1, 0
        elif token.type in ("fence", "code_block", "html_block", "hr"):
            lead = ""
        elif token.type == "inline" and before.type in ("th_open", "td_open"):
            column, lead = column + 1, ""
            found.append(Block(token.content, cell=(table_no, row, column)))
        elif token.type == "inline" and before.type == "heading_open":
            shown = "".join(part.content or " " for part in token.children if part.type in
                            ("text", "code_inline", "softbreak", "hardbreak", "text_special"))
            found.append(Block(token.content, depth=int(before.tag[1:]), words=squash(shown)))
            lead = ""
        elif token.type == "inline":
            ends = [one.rstrip(" *_").endswith(":") for one in (lead, *leads)]
            found.append(Block(token.content, led=any(ends)))
            lead = token.content
    return found


def section(text, under):
    """What stands below the one heading with these words, up to the next heading of its level or a higher one."""
    found, level = [], 0
    for block in blocks(front(text)[1]):
        if block.depth and block.depth <= level:
            level = 0
        if block.depth and block.words == squash(under):
            found, level = [*found, []], block.depth
        elif level and not block.depth:
            found[-1].append(block)
    if len(found) != 1:
        raise Stale(f'{"no" if not found else "more than one"} heading "{under}"')
    return found[0]


SHORT = set("""al approx art ca cf co corp dept dr ed eq etc excl fig figs inc incl jr ltd max min mr mrs ms no nos para
               pp prof resp sec sr st vol vs jan feb mar apr jun jul aug sep sept oct nov dec""".split())


def edges(text):
    """Where the sentences of a paragraph start and end. A full stop that may belong to a short form ends nothing."""
    starts, ends = {0}, {len(text)} if re.search(r"[.!?][\"')*_\u201d]*$", text) else set()
    for mark in re.finditer(r"([.!?])([\"')*_\u201d]*) (?=[\"'(*_\u201c]*(\w))", text):
        word = re.search(r"((?:\w\.)*\w*)$", text[:mark.start()])[1]
        short = mark[1] == "." and (len(word) == 1 and word.isalpha() or "." in word or word.casefold() in SHORT)
        if mark[3].isupper() and not short:
            ends.add(mark.end() - 1)
            starts.add(mark.end())
    return starts, ends


def holds(found, quote):
    """Whether the words stand there as whole sentences, so that a quote cannot drop the "unless" of its rule."""
    quote = squash(quote)
    for block in found:
        text = squash(block.text)
        starts, ends = edges(text)
        if not block.led and not block.cell and any(m.start() in starts and m.start() + len(quote) in ends for m in
                                                    re.finditer(f"(?={re.escape(quote)})", text)):
            return True
    return False


def front(text):
    """The lines of YAML at the top of a file, if it has them, and the text after them."""
    top = re.match(r"---[ \t]*\n(.*?\n)?---[ \t]*(?:\n|\Z)", text, re.S)
    return (top[1] or "", text[top.end():]) if top else ("", text)


def stated(text, always=False):
    """What each "Status:" in some lines says, with the lines that it goes on in. With always, the text is a status."""
    said, going = [], always
    if always:
        said.append("")
    for line in text.split("\n"):
        named = re.match(r"[*_ \t]*(?:\w+ )?status[*_ ]*:(.*)$", line, re.I)
        if named:
            said.append(named[1])
            going = True
        elif re.match(r"[*_ \t]*\w[\w ]{0,30}[*_ ]*:", line):
            going = False
        elif going:
            said[-1] += " " + line
    return [" ".join(one.split()).strip(" *_`\"'") for one in said]


def standing(text):
    """What a source says of its own status: at its top, before a second heading, or below a heading "Status"."""
    top, body = front(text)
    said, headings, below, table = stated(top), 0, False, {}
    for block in blocks(body):
        if block.depth:
            headings, below = headings + 1, block.words.strip(" :").casefold() == "status"
            said += stated(block.words)
        elif block.cell:
            table[block.cell] = block.text
        else:
            first = re.match(r"\W*(\w*)", block.text)[1].casefold()
            if below or headings < 2:
                said += stated(block.text, below or first in DEAD)
    for (number, row, column), text in table.items():
        if text.strip(" *_:").casefold() == "status":
            said += ["in a table: " + table.get(place, "") for place in
                     ((number, row, column + 1), (number, row + 1, column))]
    if not said:
        return "a source without a status, so no recorded decision"
    for one in said:
        if set(re.findall(r"\w+", one.casefold())) & DEAD or "no longer" in one.casefold():
            raise Stale(f"it may no longer be in force: {one}")
    dated = rf"(decided|approved|accepted)(\W+(\d+(st|nd|rd|th)?|on|in|since|{MONTHS})\b)*\W*"
    for one in said:
        if not re.fullmatch(dated, one, re.I):
            return f"not clearly decided: {one or 'its status is empty'}"
    return "a decision" if said[0].isalpha() else f"a decision: {said[0]}"


# What TLC said.

STRING = r'"(?:[^"\\\n]|\\.)*"'
PLACE = r"line \d+, col \d+ to line \d+, col \d+ of module \w+"
STATE = re.compile(rf"(?m)^State (\d+): <(?:Initial predicate|(.+?) {PLACE})>\n((?:.+\n?)*)")
STANDARD = set("""Naturals Integers Reals ProtoReals Sequences FiniteSets Bags TLC TLCExt Randomization RealTime Toolbox
                  """.split())


def config_text(text, where):
    """A TLC config without its comments; what looks like a comment inside a string stays."""
    text = re.sub(rf"(?s)({STRING})|\(\*.*?\*\)|\\\*[^\n]*", lambda m: m[1] or "", text)
    if re.search(r"\(\*|\*\)", re.sub(STRING, '""', text)):
        raise Invalid(f"{where}: the config has a comment inside a comment; take it out and run TLC again")
    return "\n".join(line.rstrip() for line in text.splitlines() if line.strip())


def checked_rules(config):
    """The invariants that a TLC config names."""
    sections = re.split(r"\b(CONSTANTS?|SPECIFICATION|INIT|NEXT|INVARIANTS?|PROPERTY|PROPERTIES|CONSTRAINTS?"
                        r"|ACTION_CONSTRAINTS?|SYMMETRY|VIEW|CHECK_DEADLOCK|ALIAS|POSTCONDITION)\b",
                        re.sub(STRING, '""', config))
    return {name for word, body in zip(sections[1::2], sections[2::2]) if word.startswith("INVARIANT")
            for name in body.split()}


def variables(state):
    """The variables of one state of a trace, each with its value as TLC prints it, on one line."""
    return {m[1]: re.sub(rf"({STRING})|\s+", lambda gap: gap[1] or " ", m[2]).strip()
            for m in re.finditer(r"(?ms)^(?:/\\ )?(\w+) = (.*?)(?=^/\\ |\Z)", state)}


class Output:
    def __init__(self, text, spec, modules, rule, where):
        if text.count("TLC2 Version") != 1:
            raise Invalid(f"{where}: give the whole output of one run, from its first line")
        used = re.findall(r"(?m)^Semantic processing of module (\w+)$", text)
        if used[-1:] != [spec]:
            raise Invalid(f"{where}: the output is not about the module {spec}")
        others = set(used[:-1]) - STANDARD
        if others != set(modules):
            raise Invalid(f"{where}: modules must name exactly the other files that TLC read: "
                          + (", ".join(sorted(others)) or "none"))
        broken = re.findall(r"(?m)^Error: Invariant (\w+) is violated", text)
        if broken and rule not in broken:
            raise Invalid(f"{where}: the output is about the rule {broken[0]}, not {rule}")
        self.broken = bool(broken)
        self.finished = "Model checking completed. No error has been found." in text
        counts = re.search(r"(?m)^\d[\d,]* states generated.*?, (\d[\d,]*) distinct states found, "
                           r"(\d[\d,]*) states? left on queue\.$", text)
        self.states, left = counts.groups() if counts else ("?", None)
        self.left = None if left is None else int(left.replace(",", ""))
        errors = [e for e in re.findall(r"(?m)^Error: (.*)$", text) if not e.startswith("Invariant ")]
        self.failed = bool(errors)
        self.why = errors[0] if errors else f"{left} states were still waiting." if left else ""
        self.trace = self.steps(text, rule, where) if self.broken else []

    @staticmethod
    def steps(text, rule, where):
        told = text[text.index(f"Error: Invariant {rule} is violated"):]
        told = re.split(r"(?m)^Error: (?!The .*behavior)", told)[1]
        at_once = re.match(r"[^\n]* is violated by the initial state:\n((?:.+\n?)*)", told)
        trace = [("", variables(at_once[1]))] if at_once else \
            [(action, variables(state)) for _, action, state in STATE.findall(told)]
        numbers = re.findall(r"(?m)^State (\d+):", told)
        if not trace or not at_once and numbers != [str(n) for n in range(1, len(trace) + 1)]:
            raise Invalid(f"{where}: cannot read every step to the broken rule in the output")
        return trace


# Writing.

MARKS = r"([\\`*_\[\]<>|~&$#+=.)-])"


def plain(text, keep_code=False):
    """A text as Markdown that shows exactly these words."""
    parts = pieces(squash(text)) if keep_code else [(False, " ".join(text.split()))]
    text = "".join(part if code else re.sub(r"([\\`*_\[\]<>|~&$])", r"\\\1", part) for code, part in parts)
    return re.sub(r"^(\d+)([.)])", r"\1\\\2", re.sub(r"^([#+=-])", r"\\\1", text))


def code_span(text):
    """A text in code type, also inside a table."""
    text = text.replace("\n", " ")
    marks = "`" * (1 + max((len(run) for run in re.findall(r"`+", text)), default=0))
    space = " " if text[:1] == "`" or text[-1:] == "`" else ""
    return (marks + space + text + space + marks).replace("|", "\\|")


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
        under, quote = words(step["under"], f"{where}: under"), words(step["quote"], f"{where}: quote")
        text = guide.quoted(source, f"source {source['id']}")
        try:
            what = standing(text)
            if not holds(section(text, under), quote):
                raise Stale(f'the quote does not stand below "{under}" as whole sentences')
        except Stale as exc:
            raise Stale(f"{where}: source {source['id']}: {exc}") from None
        title, revision = (plain(words(source[key], f"source {source['id']}: {key}")) for key in ("title", "revision"))
        out += [f"> {plain(quote, keep_code=True)}",
                f"Quoted from *{title}*, below \"{plain(under)}\" ({plain(what)}; {revision}; "
                f"sha256 {source['sha256'][:12]})."]
        index = (title, plain(under), plain(what), revision, code_span(source["path"]))
    if "run" in step:
        run = guide.cited("run", guide.runs, step["run"], where)
        guide.pinned(run, f"run {run['id']}")
        subject, by, result = (plain(words(run[key], f"run {run['id']}: {key}")) for key in ("subject", "by", "result"))
        if run["id"] in earlier:
            out.append(f"**{KINDS[run['kind']]}**, in the same run as step {earlier[run['id']]}.")
        else:
            out.append(f"**{KINDS[run['kind']]}** on {run['date']} by {by}: {subject}. Result: {result} "
                       f"(evidence: {code_span(run['path'])}, sha256 {run['sha256'][:12]}).")
        done = run["kind"]
    elif "open" in step:
        out.append(f"**Not done.** {plain(words(step['open'], f'{where}: open'))} Nothing here says how it would end.")
        done = "open"
    else:
        out.append("*Explained only: this step has no result of its own.*")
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
            earlier.setdefault(step["run"].strip(), n)
        title = plain(words(step["title"], f"{where}, step {n}: title"))
        parts += [f"### {n}. {title}", *body]
        done.append(how)
        if quoted:
            index.append((title, *quoted))
    real, shown = sum(how in ("check", "review") for how in done), done.count("demonstration")
    reviewed = "review" in done
    counted = (f"Of {len(done)} steps, {real} {'was' if real == 1 else 'were'} done on real material, {shown} shown on "
               f"made-up material, {done.count('open')} not done and {done.count(None)} explained only."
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
    config = config_text(read["config"], where)
    output = None
    if "output" in read and not changed:
        if rule not in checked_rules(config):
            raise Invalid(f"{where}: the config does not name {rule} as an invariant, so TLC never checked it")
        if re.search(rf"(?<!\w){re.escape(rule)}\s*<-", config):
            raise Invalid(f"{where}: the config puts something else in the place of {rule}")
        output = Output(read["output"], Path(model["spec"]["path"]).stem,
                        [Path(entry["path"]).stem for entry in modules], rule, where)
    found = finding("output" in read, not changed, *((output.broken, output.failed, output.finished, output.left)
                                                     if output else (False, False, False, None)))
    said = FINDINGS[found].format(changed=" and ".join([*changed[:1], *(name.lower() for name in changed[1:])]),
                                  states=output.states if output else "", why=plain(output.why) if output else "")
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
                code_span(f"{key} = {value}") for key, value in values.items() if value != before.get(key))
                or "nothing") + " |")
        out.append("\n".join(rows))
    if "chart" in read and found in ("breaks", "no break"):
        out += ["The chart is a picture of the steps and no evidence. Whoever cannot see it finds the same in the text "
                "above. The word \"bug\" in a chart means that the model breaks the rule.",
                fenced(read["chart"], "mermaid")]
    out += ["**Bounds.** The config that the author names for this model:", fenced(config)]
    for key, name in (("assumptions", "What the model takes for granted"), ("gaps", "What it does not cover")):
        out += [f"**{name}:**", "\n".join("- " + plain(item) for item in listed(model[key], f"{where}: {key}"))]
    pins = [("model", model["spec"]), ("config", model["config"]), *(("module", entry) for entry in modules),
            *([("TLC output", model["output"])]
            if "output" in model else []), *(("code", entry) for entry in code)]
    out.append("Files: " + ", ".join(f"{name} sha256 {entry['sha256'][:12]}" for name, entry in pins)
               + ("." if code else ". No code is named, so nothing says that a program does the same."))
    return out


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
    said = {"sha256", *(["quote"] if index else []), *(["model", "drift"] if models else []),
            *(how for _, _, done in paths for how in done)}
    said = {"check" if key == "review" else key for key in said}
    parts = [f"# {plain(guide.title)}", plain(guide.summary),
             f"Made on {guide.made} for: {plain(guide.audience)}. The author's own sentences explain, and "
             "decide nothing. A tool wrote the labels, the counts and the results of models, from the files it names.",
             "## How to read this guide", "\n".join(
                 "- " + READING[key] for key in READING if key in said),
             *(["**Words used here:**", "\n".join(f"- **{plain(term)}**: {plain(means)}"
                                                  for term, means in guide.terms)] if guide.terms else []),
             *(part for body, _, _ in paths for part in body), *(part for body in models for part in body)]
    if index:
        parts += ["## Where to find each quoted text", "\n".join(
            ["| Text | Below the heading | What it is | Revision | File | Used in |", "|---|---|---|---|---|---|",
             *(f"| {title} | {under} | {what} | {revision} | {file} | {used} |"
               for what, title, under, revision, file, used in index)]),
                  "Each file is named as seen from the folder in which this guide was made."]
    text = "\n\n".join(parts) + "\n"
    shown = flat(text) + "\n" + flat(re.sub(MARKS.replace("(", r"\\(", 1), r"\1", text))   # as written, and as read
    leaks = [n for n, phrase in enumerate(guide.hidden, 1) if phrase in shown]
    if leaks:
        raise Invalid(f"the guide would show hidden phrase {', '.join(map(str, leaks))}")
    if any(str(place).casefold() in shown for place in (Path.home(), guide.dir) if len(str(place)) > 3):
        raise Invalid("the guide would show a folder of this computer")
    return text


def run(args):
    text = build(args.guide)
    if args.command == "build":
        try:
            with open(args.out, "x", encoding="utf-8", newline="\n") as f:
                f.write(text)
        except OSError as exc:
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
    sys.exit(main())
