#!/usr/bin/env python3
"""Build a teaching guide in which every decision is quoted from its source and every result comes from its evidence.

Run: python3 guide.py <command> ...        (Python 3.11 or later, nothing else)

  build <guide.toml> --out <new file.md>   write the guide
  check <guide.toml> <guide.md>            say whether that guide is still what its sources give

The guide file (assets/teaching-guide.toml, contract ontology-guide/1):
  title, summary; audience, one word for who reads it; made, the date
  hidden       optional; a file with one name or phrase on each line that must not appear in the guide
  [[source]]   a decision or another text to quote: id, title, revision, path, sha256, readers
  [[run]]      something that was really done: id, kind ("check", "review", or "demonstration", which is one on
               made-up material), subject, date, by, result, path and sha256 of its evidence, readers
  [[path]]     id, title and question, the business question that it starts from. Its [[path.step]] tables have a
               title, a text, a stage ("work", "evidence", "approval" or "recovery"), and
                 source, under, quote   optional: whole sentences below that heading, word for word
                 run                    optional: the run that shows this step
                 open                   optional, instead of run: why it was not done
               Each path has a step for evidence, one for approval and one for recovery.
  [[model]]    a TLA+ model that TLC checked: id, title, rule (the invariant's name), means (the rule in words),
               spec, config, and optional output and chart (Mermaid), each { path, sha256 }; code, the files that the
               model describes; assumptions and gaps, lists of sentences; readers; and [model.actions], which gives
               each action of a counterexample in words
Every path starts at the guide file's folder. readers lists the audiences that may see the thing. One that does not
list this guide's audience stops the guide: leaving it out unseen would mislead.

What the tool says itself, and the author cannot:
  whether a source is a decision: from its "Status:" line, or what stands below its heading "Status". A superseded,
  withdrawn or rejected one is refused
  whether a step was done, on real or on made-up material, or not at all: from run and open
  what TLC found: from its output. It says one of: the rule breaks, with each step;
  no break in this small model; stopped early; out of date, when the model, its config or the code has changed since;
  not run
The sentences of the author stay apart from the quotes. The tool takes the author's word for four things: that they
explain a quote well, that a run has this kind and that its evidence shows this result, that the TLC output came from
this model with this config, and that a chart shows this model.

Exit 0: built, or still the same. Exit 1: a source or an evidence file changed, a heading or a quote is not there, or
the guide is not what its sources give now. Exit 2: the guide file is not valid, or it would show something hidden from
this audience. After exit 1 or 2 nothing was written.
"""
import argparse
from datetime import date, datetime
import hashlib
import html
from pathlib import Path
import re
import sys
import tomllib
import unicodedata

GUIDE = "ontology-guide/1"
STAGES = ("work", "evidence", "approval", "recovery")
KINDS = {"check": "Checked", "review": "Reviewed", "demonstration": "Shown on made-up material"}
DECIDED, DEAD = ("decided", "approved", "accepted"), ("superseded", "withdrawn", "rejected", "replaced", "deprecated")
FINDINGS = {
    "not run": "**Not run.** Nobody has checked this model, so it shows an idea and no result.",
    "out of date": "**Out of date.** {changed} changed since this result was written down, so the result no longer "
                   "counts, and is left out. A difference between model and code is no bug by itself: find out first "
                   "which of them is wrong.",
    "breaks": "**The rule breaks.** TLC found the steps below. Whether the real code does the same is a separate "
              "question, which only a run of that code answers.",
    "no break": "**No break found in this small model.** TLC looked at every one of its {states} states. This is no "
                "proof for more or larger values than the ones under Bounds.",
    "stopped early": "**Stopped early.** TLC did not look at every state, so it says nothing about the rest. {why}"}


class Stale(Exception):
    pass


class Invalid(Exception):
    pass


def finding(ran, current, broken, finished, left):
    """What may be said of a model, from whether TLC ran, on these files, and what its output says."""
    if not ran:
        return "not run"
    if not current:
        return "out of date"
    if broken:
        return "breaks"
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
              ("hidden", "source", "run", "model"))
        self.title, self.summary = words(data["title"], "title"), words(data["summary"], "summary")
        self.audience, self.made = words(data["audience"], "audience"), day(data["made"], "made")
        self.used = set()
        self.hidden = self.phrases(data["hidden"]) if "hidden" in data else []
        self.sources = self.things(data, "source", ("title", "revision", "path", "sha256"))
        self.runs = self.things(data, "run", ("kind", "subject", "date", "by", "result", "path", "sha256"))
        self.models = self.things(data, "model", ("title", "rule", "means", "spec", "config", "assumptions", "gaps"),
                                  ("output", "chart", "code", "actions"))
        self.paths = self.things(data, "path", ("title", "question", "step"), readers=False)
        for name, run in self.runs.items():
            if run["kind"] not in KINDS:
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
        if words(name, f"{where}: {kind}") not in things:
            raise Invalid(f"{where}: there is no {kind} {name}")
        self.used.add((kind, name))
        return things[name]

    def read(self, entry, where):
        """The bytes of a file, and whether they are the ones that the guide file names."""
        name = words(entry["path"], f"{where}: path")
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
            return self.pinned(entry, where).decode("utf-8")
        except UnicodeDecodeError:
            raise Invalid(f"{where}: {entry['path']} is not a text file in UTF-8") from None


# Quoting.

def flat(text):
    """A text without what a reader does not see: entities, invisible characters, kinds of spaces and capitals."""
    text = unicodedata.normalize("NFKC", html.unescape(text))
    return " ".join("".join(c for c in text if unicodedata.category(c) != "Cf").split()).casefold()


def lines(text):
    """The lines of a Markdown text, each with the level of the heading that it is, 0 for
    other text, or None inside a code block."""
    fence = None
    for line in text.splitlines():
        mark = re.match(r" {0,3}(`{3,}|~{3,})", line)
        if fence:
            fence = None if mark and mark[1][0] == fence[0] and len(mark[1]) >= len(fence) else fence
            yield None, line
            continue
        fence = mark[1] if mark else None
        heading = re.match(r" {0,3}(#{1,6})[ \t]+(.*?)[ \t]*#*[ \t]*$", line)
        yield (len(heading[1]), heading[2]) if heading else (0, line)


def section(text, under):
    """What stands below the one heading with these words, up to the next heading of its level or a higher one."""
    found, level = [], 0
    for depth, line in lines(text):
        if depth and depth <= level:
            level = 0
        if depth and " ".join(line.split()) == " ".join(under.split()):
            found, level = [*found, []], depth
        elif level:
            found[-1].append(line)
    if len(found) != 1:
        raise Stale(f'{"no" if not found else "more than one"} heading "{under}"')
    return "\n".join(found[0])


def holds(text, quote):
    """Whether the words stand there as whole sentences, so that a quote cannot drop the "unless" of its rule."""
    text = re.sub(r"(?m)^[ \t]*(>[ \t]?)+", "", text)
    quote = " ".join(quote.split())
    for block in re.split(r"\n[ \t]*(?=\n)|\n(?=[ \t]*(?:[-*+]|\d+[.)])[ \t])|\n(?=[ \t]*\|)", text):
        block = " ".join(re.sub(r"^\s*(?:[-*+]|\d+[.)])[ \t]+", "", block).split())
        for found in re.finditer(re.escape(quote), block):
            before, after = block[:found.start()], block[found.end():]
            if (not before or re.search(r"[.!?][\"')*_\u201d]* $", before)) and (
                    not after or re.search(r"[.!?][\"')*_\u201d]*$", quote) and after.startswith(" ")):
                return True
    return False


def standing(text):
    """What a source says of itself: in a "Status:" line before its second heading, or below a heading "Status"."""
    said, headings, below = None, 0, False
    for depth, line in lines(text):
        if depth:
            headings, below = headings + 1, line.strip(" :").casefold() == "status"
        elif depth == 0 and said is None and line.strip():
            named = re.match(r"[*_ ]*status[*_ ]*:[*_ ]*(.*?)[*_ ]*$", line, re.I) if headings < 2 else None
            said, below = named[1] if named else line.strip(" *_") if below else None, False
    if said is None:
        return "a source without a status, so no recorded decision"
    first = re.match(r"\w*", said)[0].casefold()
    if set(re.findall(r"\w+", said.casefold())) & set(DEAD):
        raise Stale(f"it may no longer be in force: {said}")
    if first not in DECIDED:
        return f"not decided: {said or 'its status is empty'}"
    return "a decision" if said.casefold() == first else f"a decision: {said}"


# What TLC said.

STATE = re.compile(r"(?m)^State (\d+): <(\w+| *Initial predicate)[^\n]*>\n((?:.+\n?)*)")


def config_text(text):
    return "\n".join(line.rstrip() for line in re.sub(r"\(\*.*?\*\)|\\\*[^\n]*", "", text, flags=re.S).splitlines()
                     if line.strip())


def checked_rules(config):
    """The invariants that a TLC config names."""
    sections = re.split(r"\b(CONSTANTS?|SPECIFICATION|INIT|NEXT|INVARIANTS?|PROPERTY|PROPERTIES|CONSTRAINTS?"
                        r"|ACTION_CONSTRAINTS?|SYMMETRY|VIEW|CHECK_DEADLOCK|ALIAS|POSTCONDITION)\b", config)
    return {name for word, body in zip(sections[1::2], sections[2::2]) if word.startswith("INVARIANT")
            for name in body.split()}


def variables(state):
    """The variables of one state of a trace, each with its value as TLC prints it."""
    return {m[1]: " ".join(m[2].split()) for m in re.finditer(r"(?ms)^(?:/\\ )?(\w+) = (.*?)(?=^/\\ |\Z)", state)}


class Output:
    def __init__(self, text, spec, rule, where):
        if f"Semantic processing of module {spec}\n" not in text:
            raise Invalid(f"{where}: the output is not about the module {spec}")
        if text.count("TLC2 Version") != 1:
            raise Invalid(f"{where}: give the whole output of one run, from its first line")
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
        self.why = errors[0] if errors else f"{left} states were still waiting." if left else ""
        after = text[text.index(f"Error: Invariant {rule} is violated"):] if self.broken else ""
        at_once = re.match(r"[^\n]* is violated by the initial state:\n((?:.+\n?)*)", after)
        self.trace = [("Initial predicate", variables(at_once[1]))] if at_once else []
        for number, action, state in STATE.findall(after):
            if int(number) != len(self.trace) + 1:
                break
            self.trace.append((action.strip(), variables(state)))
        if self.broken and not self.trace:
            raise Invalid(f"{where}: the output names a broken rule without the steps to it")


# Writing.

MARKS = r"([\\`*_\[\]<>|~&$#+=.)-])"


def plain(text):
    """A text as Markdown that shows exactly these words."""
    text = re.sub(r"([\\`*_\[\]<>|~&$])", r"\\\1", " ".join(text.split()))
    return re.sub(r"^(\d+)([.)])", r"\1\\\2", re.sub(r"^([#+=-])", r"\\\1", text))


def fenced(text, kind=""):
    fence = "`" * max(3, 1 + max((len(run) for run in re.findall(r"`+", text)), default=0))
    return f"{fence}{kind}\n{text.strip()}\n{fence}"


def step_text(guide, step, where, earlier):
    table(step, where, ("title", "text", "stage"), ("source", "under", "quote", "run", "open"))
    if step["stage"] not in STAGES:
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
        out += [f"> {plain(quote)}", f"Quoted from *{title}*, below \"{plain(under)}\" ({plain(what)}; {revision}; "
                                     f"sha256 {source['sha256'][:12]})."]
        index = (title, plain(under), plain(what), revision)
    if "run" in step:
        run = guide.cited("run", guide.runs, step["run"], where)
        guide.pinned(run, f"run {run['id']}")
        subject, by, result = (plain(words(run[key], f"run {run['id']}: {key}")) for key in ("subject", "by", "result"))
        if run["id"] in earlier:
            out.append(f"**{KINDS[run['kind']]}**, in the same run as step {earlier[run['id']]}.")
        else:
            out.append(f"**{KINDS[run['kind']]}** on {run['date']} by {by}: {subject}. Result: {result} "
                       f"(evidence: sha256 {run['sha256'][:12]}).")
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
    missing = set(STAGES[1:]) - {step.get("stage") for step in path["step"] if isinstance(step, dict)}
    if missing:
        raise Invalid(f"{where} has no step for {' and '.join(sorted(missing))}")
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
    counted = (f"Of {len(done)} steps, {real} {'was' if real == 1 else 'were'} done on real material, {shown} shown on "
               f"made-up material, {done.count('open')} not done and {done.count(None)} explained only."
               + ("" if reviewed else " No review was carried out on this path."))
    return [f"## {plain(words(path['title'], f'{where}: title'))}",
            f"**The question:** {plain(words(path['question'], f'{where}: question'))}", counted, *parts], index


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
    code = listed(model["code"], f"{where}: code", lambda entry, at: table(entry, at, ("path", "sha256"))) \
        if "code" in model else []
    changed = [name for name, key in (("The model", "spec"), ("The config", "config")) if not files[key][1]]
    changed += ["The code"] if not all(guide.read(entry, f"{where}: code")[1] for entry in code) else []
    for key in ("output", "chart"):
        if key in files and not files[key][1]:
            guide.pinned(model[key], f"{where}: {key}")
    try:
        read = {key: data.decode("utf-8") for key, (data, _) in files.items()}
    except UnicodeDecodeError:
        raise Invalid(f"{where}: a file is not text in UTF-8") from None
    config = config_text(read["config"])
    output = None
    if "output" in read and not changed:
        if rule not in checked_rules(config):
            raise Invalid(f"{where}: the config does not name {rule} as an invariant, so TLC never checked it")
        output = Output(read["output"], Path(model["spec"]["path"]).stem, rule, where)
    found = finding("output" in read, not changed, output and output.broken, output and output.finished,
                    output and output.left)
    said = FINDINGS[found].format(changed=" and ".join(changed).replace(" and The", " and the"),
                                  states=output.states if output else "", why=plain(output.why) if output else "")
    out = [f"## {plain(words(model['title'], f'{where}: title'))}",
           f"**The rule:** {plain(words(model['means'], f'{where}: means'))} In the model it is called {plain(rule)}.",
           said]
    if found == "breaks":
        actions = {key: words(value, f"{where}: actions.{key}") for key, value in model.get("actions", {}).items()}
        rows = ["| Step | What happens | What changes in the model |", "|---|---|---|"]
        for n, (action, values) in enumerate(output.trace):
            if n and action not in actions:
                raise Invalid(f"{where}: actions has no words for {action}")
            before = output.trace[n - 1][1] if n else {}
            rows.append(f"| {n} | {plain(actions[action]) if n else 'The start'} | " + ("; ".join(
                f"{plain(key)} = {plain(value)}" for key, value in values.items() if value != before.get(key))
                or "nothing") + " |")
        out.append("\n".join(rows))
    if "chart" in read and found in ("breaks", "no break"):
        out += ["The chart is a picture and no evidence. The text above says what TLC found without it.",
                fenced(read["chart"], "mermaid")]
    out += ["**Bounds.** The config that the author names for this model:", fenced(config)]
    for key, name in (("assumptions", "What the model takes for granted"), ("gaps", "What it does not cover")):
        out += [f"**{name}:**", "\n".join("- " + plain(item) for item in listed(model[key], f"{where}: {key}"))]
    pins = [("model", model["spec"]), ("config", model["config"]), *([("TLC output", model["output"])]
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
    index = sorted({(what, title, under, revision, f"{plain(entry['title'])}: {step}")
                    for (_, rows), entry in zip(paths, guide.paths.values())
                    for step, title, under, what, revision in rows})
    parts = [f"# {plain(guide.title)}", plain(guide.summary),
             f"Made on {guide.made} for: {plain(guide.audience)}. Text behind a bar is quoted word for word. The other "
             "sentences are the author's explanation, and explain without deciding anything.",
             *(part for body, _ in paths for part in body), *(part for body in models for part in body)]
    if index:
        parts += ["## Where each quoted text stands", "\n".join(
            ["| Text | Below the heading | What it is | Revision | Used in |", "|---|---|---|---|---|",
             *(f"| {title} | {under} | {what} | {revision} | {used} |"
               for what, title, under, revision, used in index)])]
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
