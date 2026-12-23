#!/usr/bin/env python3
"""Ask one ontology alone, with a labelled demonstration, or with a live source, and never mix them up.

Run: uv run --no-project --python=">=3.11" --with rdflib python demo.py <command> ...

  on <session.toml>      install the session's demo pack beside the model and switch it on, if the pack fits the model
                         and gives its own expected answers
  off <session.toml>     switch it off; the installed pack stays, so that it can be switched on again
  remove <session.toml>  delete the installed pack; the pack it came from is not touched
  status <session.toml>  say what a question would be answered from
  ask <session.toml> <question id> [--demo] [--export <new.json>]
                         answer one question, with the mode, the label and the versions it was answered from
  scan <pack folder> --model <file> [--model <file> ...] <path> ...
                         look for traces of the pack in files, folders and ZIP files: a release, an export, a copy of
                         a memory

The session file (templates/demo-session.toml) is TOML, and its paths are relative to it:
  session     "ontology-session/1"
  model       the files of the approved ontology; this tool never writes to them
  state       a folder that this tool makes and marks as its own; a folder without that mark is never touched
  [[question]] id, query (a SELECT in an .rq file) and reads: "model" for what the ontology itself says, "data" for
              what needs records
  [demo]      pack: the folder of a demo pack, or
  [live]      query_url: the SPARQL query address of an approved source, which holds the ontology and the records.
A session has a demo or a live source, never both. A live source that fails is reported as unavailable: there is
nothing fictional in that session that could take its place.

A demo pack is a folder with demo.toml (templates/demo-pack.toml):
  demo        "ontology-demo/1"; id, version and scenario say what is shown
  namespace   the start of the IRI of every record in the pack, used nowhere else
  model_sha256 the digest of the model it was made for, as status prints it
  rules       optional; the wording of rules that are made up, so that scan finds a copy of them
  [[file]]    path and sha256 of each data file (Turtle, N-Triples)
  [[query]]   path and sha256 of each query that the expected answers use
  [[expect]]  path and sha256 of an answer contract of check_answer.py; its question is a question of the session, and
              its query is a file of the pack with the same content as the session's
Every record is about an IRI in the namespace, and none defines a class, a property, a concept or a shape.

What is answered from what:
  a "model" question reads the model only, in every session
  a "data" question reads the live source when the session has one; the model with the demo records when they are on
  and --demo asks for them; and otherwise nothing: "No operational data connected", which is not the answer zero
A live answer names its source and no model digest: which version that store holds is for its own delivery to say.
So whoever starts again without --demo gets no fictional record. An export is a new file with the mode and the label in
it. No answer is kept anywhere else, so off leaves nothing behind; an export that was made stays where it is.

scan looks for the namespace, the label ("Synthetic demonstration: " and the pack's id), the made-up rules, and every
text of six characters or more that the pack holds and the model does not, whatever the case, spacing, escaping or
percent-encoding. It reads RDF files as triples too. It cannot find a paraphrase, a number on its own, or a text that
was encoded (base64). A file it cannot read as text, such as a database, a picture or an archive that is no ZIP, is
named, and the result is then not clean: scan an export of it as text.

Exit 0: done, answered, or no trace. Exit 1: not answered (switched off, unavailable, no data), the pack does not fit
or does not give its answers, or a trace or an unread file was found. Exit 2: an input is wrong; nothing was changed.
"""
import argparse
import hashlib
import html
import io
import json
import os
import re
import shutil
import sys
import tempfile
import tomllib
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path, PurePosixPath

from rdflib import Literal, URIRef
from rdflib.namespace import OWL, RDF, RDFS, SH, SKOS
from rdflib.query import Result

import check_answer as ca
from check_answer import Invalid

SESSION, PACK, STATE, ANSWER = "ontology-session/1", "ontology-demo/1", "ontology-demo-state/1", "ontology-answer/1"
LABEL = "Synthetic demonstration"
NO_DATA = "No operational data connected. This is not the answer zero."
DEFINING = tuple(str(n) for n in (OWL, RDFS, SKOS, SH))
LIMIT = 256 << 20
TIMEOUT = 10
NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}")
PACKED = (b"\x1f\x8b", b"BZh", b"\xfd7zXZ\0", b"7z\xbc\xaf\x27\x1c", b"\x28\xb5\x2f\xfd", b"%PDF")
SUFFIXES = {".ttl": "turtle", ".nt": "nt", ".nq": "nquads", ".trig": "trig", ".rdf": "xml", ".owl": "xml"}


class Refused(Exception):
    """The question is not answered, or the switch stays where it is: exit 1."""


def answered_from(reads_data, live, reached, on, asked):
    """What one question is answered from. test_demo.source_rule states this rule for CrossHair."""
    if not reads_data:
        return "model"
    if live:
        return "live" if reached else "unavailable"
    if asked:
        return "demo" if on else "off"
    return "nothing"


# Reading the session and the pack.

def table(data, where, needed, optional=()):
    if not isinstance(data, dict):
        raise Invalid(f"{where} must be a table")
    missing, unknown = set(needed) - set(data), set(data) - set(needed) - set(optional)
    if missing or unknown:
        raise Invalid(f"{where}: " + "; ".join([f"missing {', '.join(sorted(missing))}"] * bool(missing)
                                               + [f"unknown {', '.join(sorted(unknown))}"] * bool(unknown)))
    return data


def words(value, where):
    if not isinstance(value, str) or not value.strip():
        raise Invalid(f"{where} must be a text")
    return value


def rows(value, where):
    if not isinstance(value, list) or not value:
        raise Invalid(f"{where} must be a list with at least one entry")
    return value


def read(path, what):
    try:
        data = Path(path).read_bytes()
    except (OSError, ValueError) as exc:
        raise Invalid(f"cannot read the {what}: {type(exc).__name__}") from None
    return data


def read_toml(path, what):
    try:
        return tomllib.loads(read(path, what).decode("utf-8"))
    except (UnicodeDecodeError, tomllib.TOMLDecodeError) as exc:
        raise Invalid(f"the {what} is not valid TOML: {exc}") from None


def digest(data):
    return hashlib.sha256(data).hexdigest()


def model_digest(paths):
    """One digest for the model's files, whatever their order or folder."""
    return digest("\n".join(sorted(digest(read(p, "model")) for p in paths)).encode())


class Session:
    def __init__(self, path):
        self.dir = Path(path).resolve().parent
        data = table(read_toml(path, "session"), "the session", ("session", "model", "state", "question"),
                     ("demo", "live"))
        if data["session"] != SESSION:
            raise Invalid(f'the session must say session = "{SESSION}"')
        self.model = [self.dir / words(p, "model") for p in rows(data["model"], "model")]
        ca.refuse_repeated_candidates([str(p) for p in self.model])
        self.state = self.dir / words(data["state"], "state")
        self.questions = {}
        for n, q in enumerate(rows(data["question"], "question"), 1):
            table(q, f"question {n}", ("id", "query", "reads"))
            if not isinstance(q["id"], str) or not NAME.fullmatch(q["id"]) or q["id"] in self.questions:
                raise Invalid(f"question {n}: the id must be a short name, used once")
            if q["reads"] not in ("model", "data"):
                raise Invalid(f'question {n}: reads must be "model" or "data"')
            self.questions[q["id"]] = (self.dir / words(q["query"], f"question {n}: query"), q["reads"] == "data")
        if "demo" in data and "live" in data:
            raise Invalid("a session has a demo or a live source, not both: give the demonstration its own session "
                          "file")
        self.pack = self.live = None
        if "demo" in data:
            self.pack = self.dir / words(table(data["demo"], "demo", ("pack",))["pack"], "demo: pack")
        if "live" in data:
            self.live = live_url(table(data["live"], "live", ("query_url",))["query_url"])
        self.installed, self.switch, self.mark = (self.state / n for n in ("pack", "mode.json", "made-by-demo"))
        inputs = [p.resolve() for p in (*self.model, *([self.pack] if self.pack else []))]
        inside = [p for p in inputs if p.is_relative_to(self.state) or self.state.is_relative_to(p)]
        if inside:
            raise Invalid("the state folder must be a folder of its own, apart from the model and the pack")

    def own(self):
        """Whether the state folder is there. One that this tool did not make stops everything."""
        if not self.state.exists() and not self.state.is_symlink():
            return False
        if self.state.is_symlink() or not self.mark.is_file():
            raise Invalid("the state folder was not made by this tool: name a folder that does not exist yet")
        return True

    def on(self):
        """The pack that is switched on, or None. Whatever is wrong with the switch or the installed pack means off."""
        if self.pack is None or not self.own() or not self.switch.is_file():
            return None
        try:
            state = json.loads(self.switch.read_bytes())
            pack = Pack(self.installed)
        except (OSError, ValueError, Invalid):
            raise Refused("the switch or the installed pack is damaged: run off, then remove, then on") from None
        if state != {"state": STATE, "pack_sha256": pack.sha256, "model_sha256": model_digest(self.model)}:
            raise Refused("the model or the pack changed since the demonstration was switched on: run off, then on")
        return pack


def live_url(url):
    words(url, "live: query_url")
    try:
        parts = urllib.parse.urlsplit(url)
        local = parts.hostname in ("localhost", "127.0.0.1", "::1")
    except ValueError:
        parts, local = None, False
    if (not parts or not parts.hostname or parts.username is not None or parts.password is not None or parts.fragment
            or not (parts.scheme == "https" or (parts.scheme == "http" and local))):
        raise Invalid("live: query_url must be an https address, or http on this computer, without a password in it")
    return url


class Pack:
    def __init__(self, folder):
        self.dir = Path(folder)
        raw = read(self.dir / "demo.toml", "demo pack's demo.toml")
        try:
            data = tomllib.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, tomllib.TOMLDecodeError) as exc:
            raise Invalid(f"demo.toml is not valid TOML: {exc}") from None
        table(data, "demo.toml", ("demo", "id", "version", "scenario", "namespace", "model_sha256", "file", "query",
                                  "expect"), ("rules",))
        if data["demo"] != PACK:
            raise Invalid(f'demo.toml must say demo = "{PACK}"')
        for key in ("id", "version"):
            if not isinstance(data[key], str) or not NAME.fullmatch(data[key]):
                raise Invalid(f"demo.toml: {key} must be a short name")
        self.id, self.version, self.model_sha256 = data["id"], data["version"], data["model_sha256"]
        self.label = f"{LABEL}: {self.id}"
        self.scenario = words(data["scenario"], "scenario")
        self.namespace = words(data["namespace"], "namespace")
        if not re.fullmatch(r"[a-z][a-z0-9+.-]*:[^\s<>\"{}|\\^`]{8,}[/#:]", self.namespace):
            raise Invalid("demo.toml: namespace must be the start of an IRI and end in /, # or :")
        self.rules = [words(r, "rules") for r in rows(data["rules"], "rules")] if "rules" in data else []
        seen = {"demo.toml": raw}
        for kind in ("file", "query", "expect"):
            for n, f in enumerate(rows(data[kind], kind), 1):
                table(f, f"{kind} {n}", ("path", "sha256"))
                self.add(f, f"{kind} {n}", seen)
        self.data = [self.dir / f["path"] for f in data["file"]]
        self.expect = [self.dir / f["path"] for f in data["expect"]]
        self.contents = seen
        self.sha256 = digest("\n".join(f"{digest(v)} {k}" for k, v in sorted(seen.items())).encode())

    def add(self, entry, where, seen):
        name = words(entry["path"], f"{where}: path")
        path = PurePosixPath(name)
        if path.is_absolute() or ".." in path.parts or "\\" in name or str(path) != name or name in seen:
            raise Invalid(f"{where}: path must be a file inside the pack, named once")
        if (self.dir / name).is_symlink():
            raise Invalid(f"{where} is a link")
        seen[name] = read(self.dir / name, where)
        if digest(seen[name]) != entry["sha256"]:
            raise Invalid(f"{where} is not the file that demo.toml names (sha256)")

    def records(self):
        """The pack's triples, each about a record of its own."""
        graph, named, _ = ca.load([str(p) for p in self.data])
        if named:
            raise Invalid("the pack's data must not name a graph")
        found = list(graph.triples((None, None, None)))
        for s, p, o in found:
            if not isinstance(s, URIRef) or not str(s).startswith(self.namespace):
                raise Invalid("a record of the pack is not about an IRI in its namespace")
            if p == RDF.type and (str(o).startswith(DEFINING) or o == RDF.Property):
                raise Invalid("the pack defines a term; a demonstration holds records only")
            if str(p).startswith((str(OWL), str(SH))) or p in (RDFS.subClassOf, RDFS.subPropertyOf, RDFS.domain,
                                                               RDFS.range):
                raise Invalid("the pack states a rule about terms; a demonstration holds records only")
        if not found:
            raise Invalid("the pack holds no record")
        return found


# The switch.

def replace(path, data):
    handle = tempfile.NamedTemporaryFile("wb", dir=path.parent, prefix=f".{path.name}.", delete=False)
    try:
        with handle:
            handle.write(data)
        os.replace(handle.name, path)
    except BaseException:
        Path(handle.name).unlink(missing_ok=True)
        raise


def switch_on(session):
    if session.pack is None:
        raise Invalid("this session names no demo pack")
    pack, model = Pack(session.pack), model_digest(session.model)
    if pack.model_sha256 != model:
        raise Refused(f"the pack was made for another version of the model; this model is {model}")
    pack.records()
    traces = [t for p in session.model for t in traces_in(p.name, read(p, "model"), [("the namespace", pack.namespace),
                                                                                     ("the label", pack.label)])]
    if traces:
        raise Refused("the model itself holds something of the pack: " + "; ".join(traces))
    if session.own():
        session.switch.unlink(missing_ok=True)
    else:
        session.state.mkdir(parents=True)
        session.mark.touch()
    fresh = Path(tempfile.mkdtemp(prefix=".pack.", dir=session.state))
    try:
        for name, data in pack.contents.items():
            (fresh / name).parent.mkdir(parents=True, exist_ok=True)
            (fresh / name).write_bytes(data)
        if session.installed.exists():
            shutil.rmtree(session.installed)
        os.replace(fresh, session.installed)
    finally:
        shutil.rmtree(fresh, ignore_errors=True)
    installed = Pack(session.installed)
    failed = expected_answers(session, installed)
    if failed:
        raise Refused("the pack does not give its expected answers: " + "; ".join(failed))
    state = {"state": STATE, "pack_sha256": installed.sha256, "model_sha256": model}
    replace(session.switch, json.dumps(state).encode())
    return installed


def expected_answers(session, pack):
    graph, named, _ = ca.load([str(p) for p in (*session.model, *pack.data)])
    failed, own = [], {(pack.dir / name).resolve() for name in pack.contents}
    for path in pack.expect:
        contract = ca.read_contract(path)
        question = contract[0]["question"]
        if question not in session.questions:
            raise Invalid(f"the pack expects an answer to {question}, which is no question of this session")
        if (path.parent / contract[0]["query"]).resolve() not in own:
            raise Invalid(f"the expected answer to {question} uses a query that the pack does not name")
        result = ca.evaluate(path, *contract, graph, named)
        if result["query_sha256"] != digest(read(session.questions[question][0], "query")):
            raise Refused(f"the pack was made for another query of {question}")
        if result["status"] != "pass":
            failed.append(f"{question} ({result['diagnostic']})")
    return failed


# Asking.

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def ask_live(url, text):
    """The rows of the live source, or None when it does not answer. Nothing else is tried."""
    request = urllib.request.Request(url, data=urllib.parse.urlencode({"query": text}).encode(), headers={
        "Accept": "application/sparql-results+json", "Content-Type": "application/x-www-form-urlencoded"})
    try:
        with urllib.request.build_opener(NoRedirect).open(request, timeout=TIMEOUT) as reply:
            data = reply.read(LIMIT + 1)
        if len(data) > LIMIT:
            return None
        result = Result.parse(io.BytesIO(data), format="json")
        return list(map(str, result.vars)), result.bindings
    except Exception:   # a refused connection, an error page, a cut or wrong answer: each means no answer
        return None


def ask(session, name, demo):
    if name not in session.questions:
        raise Invalid("the session has no such question")
    path, reads_data = session.questions[name]
    query, uses, query_sha256 = ca.read_query(path, [])
    if uses["service"] or uses["dataset"]:
        raise Invalid("the query names a graph or another service; a question reads what the session gives it")
    if demo and session.pack is None:
        raise Invalid("this session has no demonstration")
    pack = session.on() if demo and reads_data else None
    live = ask_live(session.live, query.text) if session.live and reads_data else None
    source = answered_from(reads_data, session.live is not None, live is not None, pack is not None, demo)
    out = {"answer": ANSWER, "question": name,
           "mode": {"demo": "demonstration", "live": "connected"}.get(source, "model-only"),
           "label": pack.label if source == "demo" else None, "query_sha256": query_sha256}
    if source in ("off", "nothing", "unavailable"):
        raise Refused({"off": f"the demonstration is switched off. {NO_DATA}", "nothing": NO_DATA,
                       "unavailable": "the live source did not answer: unavailable. No other data was used"}[source])
    if source == "live":
        out["source"], (variables, found) = session.live, live
    else:
        out["model_sha256"] = model_digest(session.model)
        if source == "demo":
            out["demo"] = {"id": pack.id, "version": pack.version, "scenario": pack.scenario,
                           "pack_sha256": pack.sha256}
        graph, named, _ = ca.load([str(p) for p in (*session.model, *(pack.data if pack else []))])
        if named:
            raise Invalid("the model names a graph, which these questions do not read")
        result = graph.query(query)
        variables, found = [str(v) for v in result.vars], result.bindings
    shown = [{str(k): v.n3() for k, v in row.items()} for row in found]
    out.update(variables=variables, rows=[[row.get(v) for v in variables] for row in shown])
    return out


# Looking for traces.

def plain(text):
    """The text without the differences that a copy may have: escapes, percent-encoding, case and spacing."""
    text = re.sub(r"\\u([0-9a-fA-F]{4})", lambda m: chr(int(m[1], 16)), text).replace("\\/", "/")
    text = re.sub(r"\\[nrt]", " ", text)
    return " ".join(unicodedata.normalize("NFKC", html.unescape(urllib.parse.unquote(text))).casefold().split())


def markers(pack, model):
    """(what it is, text) for everything that shows where a copy came from."""
    known = plain("\n".join(read(p, "model").decode("utf-8", "replace") for p in model))
    texts = {str(o) for _, _, o in pack.records() if isinstance(o, Literal) and re.search(r"[^\W\d_]", str(o))}
    return [("the namespace", pack.namespace), ("the label", pack.label), *(("a made-up rule", r) for r in pack.rules),
            *(("a text of the pack", t) for t in sorted(texts) if len(plain(t)) >= 6 and plain(t) not in known)]


def traces_in(name, data, marks):
    texts = [data.decode("utf-8", "replace")]
    unread, kind = [], SUFFIXES.get(Path(name).suffix.lower())
    if b"\0" in data:
        texts += [data.decode(c, "replace") for c in ("utf-16-le", "utf-16-be")]
        if data[:2] not in (b"\xff\xfe", b"\xfe\xff"):
            unread = [f"{name}: UNREAD, not a text file"]
    if kind:
        try:
            graph = ca.Dataset()
            graph.parse(data=data, format=kind)
            texts += [str(term) for quad in graph.quads() for term in quad if term is not None]
        except Exception:
            unread.append(f"{name}: UNREAD, it is not valid RDF")
    return named(name, "\n".join(texts), marks) + unread


def named(name, text, marks):
    joined = plain(text)
    return [f"{name}: {what}" for what in dict.fromkeys(w for w, mark in marks if plain(mark) in joined)]


def scan_data(name, data, marks, depth=0):
    if data[:4] == b"PK\x03\x04":
        if depth == 3:
            return [f"{name}: UNREAD, a ZIP too deep inside others"]
        out = []
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                if sum(i.file_size for i in z.infolist()) > LIMIT:
                    return [f"{name}: UNREAD, too large"]
                for i in z.infolist():
                    out += named(f"{name}!{i.filename}", i.filename, marks)
                    out += [] if i.is_dir() else scan_data(f"{name}!{i.filename}", z.read(i), marks, depth + 1)
        except Exception:
            return [*out, f"{name}: UNREAD, a damaged or locked ZIP"]
        return out
    if data.startswith(PACKED):
        return [f"{name}: UNREAD, compressed; unpack it or export it as text first"]
    return traces_in(name, data, marks)


def scan(paths, marks):
    """The traces, and how many files were read."""
    out, count = [], 0
    for top in map(Path, paths):
        if not top.exists():
            raise Invalid("a path to scan does not exist")
        found = [top]
        if top.is_dir():   # os.walk lists a link to a folder among the folders and does not follow it
            found = [Path(d) / n for d, folders, files in os.walk(top)
                     for n in (*files, *(f for f in folders if (Path(d) / f).is_symlink()))]
        for path in sorted(found):
            name = str(path.relative_to(top)) if path != top else path.name
            count += 1
            out += named(name, name, marks)
            if path != top and path.is_symlink():
                out.append(f"{name}: UNREAD, a link")
                continue
            try:
                if not path.is_file() or path.stat().st_size > LIMIT:
                    raise OSError
                data = path.read_bytes()
            except OSError:
                out.append(f"{name}: UNREAD, not a readable file of at most {LIMIT} bytes")
                continue
            out += scan_data(name, data, marks)
    return out, count


# The command line.

def run(args):
    if args.command == "scan":
        pack = Pack(args.pack)
        found, count = scan(args.paths, markers(pack, args.model))
        print("\n".join([*(f"TRACE {t}" for t in dict.fromkeys(found)),
                         f"{'NOT CLEAN' if found else 'NO TRACE'} of {pack.id} {pack.version} in {count} files"]))
        return 1 if found or not count else 0
    session = Session(args.session)
    if args.command == "on":
        pack = switch_on(session)
        print(f"ON {pack.label} {pack.version}, {pack.scenario}\nmodel_sha256 {model_digest(session.model)}, unchanged")
    elif args.command in ("off", "remove"):
        made = session.own()
        if made:
            session.switch.unlink(missing_ok=True)
        if made and args.command == "remove":
            shutil.rmtree(session.state)
        print(f"OFF, model only{'; the installed pack was removed' if args.command == 'remove' else ''}\n"
              f"model_sha256 {model_digest(session.model)}")
    elif args.command == "status":
        pack = session.on()
        mode = f"model only; with --demo, {pack.label} {pack.version}" if pack else "model only"
        mode = f"connected to {session.live}" if session.live else mode
        print(f"{mode}\nmodel_sha256 {model_digest(session.model)}")
    else:
        out = ask(session, args.question, args.demo)
        text = json.dumps(out, indent=2, ensure_ascii=False) + "\n"
        if args.export is not None:
            try:
                with open(args.export, "x", encoding="utf-8") as f:
                    f.write(text)
            except OSError as exc:
                raise Invalid(f"cannot write the export: {type(exc).__name__}; it must be a new file") from None
        print(text, end="")
    return 0


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = p.add_subparsers(dest="command", required=True)
    for name in ("on", "off", "remove", "status", "ask"):
        c = sub.add_parser(name)
        c.add_argument("session")
        if name == "ask":
            c.add_argument("question")
            c.add_argument("--demo", action="store_true")
            c.add_argument("--export")
    c = sub.add_parser("scan")
    c.add_argument("pack")
    c.add_argument("--model", action="append", required=True)
    c.add_argument("paths", nargs="+")
    args = p.parse_args(argv)
    try:
        return run(args)
    except Refused as exc:
        print(f"NOT DONE {exc}" if args.command in ("on", "status") else f"NO ANSWER {exc}", file=sys.stderr)
        return 1
    except Invalid as exc:
        print(f"ERROR {exc}", file=sys.stderr)
        return 2
    except OSError as exc:
        print(f"ERROR the state folder cannot be changed: {type(exc).__name__}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
