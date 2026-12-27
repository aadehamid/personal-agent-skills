#!/usr/bin/env python3
"""Ask one ontology alone, with a labelled demonstration, or with a live source, and never mix them up.

Run: uv run --no-project --python=">=3.11" --with rdflib python demo.py <command> ...

  on <session.toml>      switch the session's demo pack on, if the pack fits the model and gives its expected answers
  off <session.toml>     switch it off
  status <session.toml>  say what a question would be answered from
  ask <session.toml> <question id> [--demo] [--export <new.json>]
                         answer one question, with the mode, the label and the versions it was answered from
  scan <pack folder> --model <file> [--model <file> ...] <path> ...
                         look for traces of the pack in files, folders and ZIP files: a release, an export, a copy of
                         a memory

The switch is one small file beside the session file, <session.toml>.demo-on. on writes it and off deletes it; the
model and the pack are only read. To remove a demonstration, switch it off and delete the pack's folder.

The session file (templates/demo-setup.toml) is TOML, and its paths are relative to it:
  session     "ontology-session/1"
  model       the files of the approved ontology, with every IRI written in full
  [[question]] id, query (a SELECT in an .rq file) and reads: "model" for what the ontology itself says, "data" for
              what needs records
  [demo]      pack: the folder of a demo pack, or
  [live]      query_url: the SPARQL query address of an approved source, which holds the ontology and the records.
A session has a demo or a live source, never both. The live source is asked at its own address, without a proxy. One
that fails, or gives an answer that the question cannot have (other variables, a value that is none of its type, a
count without a number), is reported as unavailable: there is nothing fictional in that session that could take its
place.

A demo pack is a folder with demo.toml (templates/demo-pack.toml):
  demo        "ontology-demo/1"; id, version and scenario say what is shown
  namespace   the start of the IRI of every record in the pack, used nowhere else
  model_sha256 the digest of the model it was made for, as status prints it
  rules       optional; the wording of rules that are made up, so that scan finds a copy of them
  [[file]]    path and sha256 of each data file (Turtle, N-Triples)
  [[query]]   path and sha256 of each query that the expected answers use
  [[expect]]  path and sha256 of an answer contract of check_answer.py; its question is a "data" question of the
              session, and its query is a file of the pack with the same content as the session's
Every record is about an IRI in the namespace. None defines a class, a property, a concept or a shape, says how terms
hang together, or uses a class or property of the pack's own.

What is answered from what:
  a "model" question reads the model only, in every session
  a "data" question reads the live source when the session has one; the model with the demo records when they are on
  and --demo asks for them; and otherwise nothing: "No operational data connected", which is not the answer zero
Before each demonstration answer the pack is read and checked again as on does it, so there is no answer from a
changed pack or model, or while a query with an expected answer differs from the pack's. A question that the pack
expects no answer to is asked as its query is now. A live answer names its source and no model digest: which version
that store holds is for its own delivery to say. Whoever starts again without --demo gets no fictional record. An
export is a new file with the mode and the label in it, and stays when the demonstration is switched off. Rows are
sorted unless the query orders them, and blank nodes are numbered.

scan needs the model that the pack was made for. It looks for the namespace, the label ("Synthetic demonstration: "
and the pack's id), the scenario, the made-up rules, and every text of six characters or more that the pack holds and
the model does not, whatever the case, spacing, escaping, percent-encoding or markup. It reads RDF files as triples
too, and looks at the names of files and folders. It cannot find a paraphrase, a number on its own, a text that was
encoded (base64), or a shortened IRI in a file that is not RDF. What it cannot read as text (a database, a picture,
another encoding, an archive that is no ZIP, a folder it may not open, JSON-LD with a context elsewhere) is named, and
the result is then not clean: scan an export of it as text.

Exit 0: done, answered, or no trace. Exit 1: not answered (switched off, unavailable, no data), the pack does not fit
or does not give its answers, or a trace or an unread file was found. Exit 2: an input is wrong. After exit 1 or 2
nothing was changed.
"""
import argparse
import contextlib
import hashlib
import html
import io
import json
import os
import re
import sys
import tomllib
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path, PurePosixPath

from rdflib import BNode, Dataset, Graph, Literal, URIRef
from rdflib.namespace import OWL, RDF, RDFS, SH, SKOS, XSD
from rdflib.plugins.shared.jsonld import context as jsonld
from rdflib.query import Result
from rdflib.util import guess_format

import check_answer as ca
from check_answer import Invalid

SESSION, PACK, STATE, ANSWER = "ontology-session/1", "ontology-demo/1", "ontology-demo-state/1", "ontology-answer/1"
LABEL = "Synthetic demonstration"
NO_DATA = "No operational data connected. This is not the answer zero."
DEFINING = tuple(str(n) for n in (OWL, RDFS, SKOS, SH))
BASE = "http://relative.invalid/"   # where an IRI ends up that a file does not write in full
LIMIT = 256 << 20
TIMEOUT = 10
NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}")
PACKED = (b"\x1f\x8b", b"BZh", b"\xfd7zXZ\0", b"7z\xbc\xaf\x27\x1c", b"\x28\xb5\x2f\xfd", b"%PDF")
ZIPS = (".zip", ".xlsx", ".docx", ".pptx", ".odt", ".ods", ".epub", ".jar", ".whl")
SUFFIXES = {".ttl": "turtle", ".turtle": "turtle", ".n3": "n3", ".nt": "nt", ".nq": "nquads", ".nquads": "nquads",
            ".trig": "trig", ".trix": "trix", ".rdf": "xml", ".owl": "xml", ".jsonld": "json-ld", ".json-ld": "json-ld"}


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


def triples(name, data, what):
    """The triples of one RDF file, which mean the same wherever the file lies."""
    kind = guess_format(name) or "turtle"
    if kind == "json-ld":   # rdflib would fetch a context that the file names
        raise Invalid(f"the {what} must not be JSON-LD: use Turtle or N-Triples")
    graph = Dataset()
    try:
        graph.parse(data=data, format=kind, publicID=BASE)
    except Exception as exc:
        raise Invalid(f"cannot read the {what} as RDF: {type(exc).__name__}") from None
    quads = list(graph.quads())
    if any(g is not None and g != ca.DATASET_DEFAULT_GRAPH_ID for *_, g in quads):
        raise Invalid(f"the {what} must not name a graph")
    if any(str(term).startswith(BASE) for *spo, _ in quads for term in spo):
        raise Invalid(f"the {what} holds an IRI that is not written in full, so it depends on the file's place")
    return [t for p in sorted({p for _, p, _, _ in quads}) for t in graph.triples((None, p, None))]   # in file order


class Model:
    """The ontology as it is now: each file is read once. Its digest does not depend on the files' names or order."""
    def __init__(self, paths):
        self.files = [(Path(p).name, read(p, "model")) for p in paths]
        self.sha256 = digest("\n".join(sorted(digest(data) for _, data in self.files)).encode())

    def triples(self):
        return [t for name, data in self.files for t in triples(name, data, "model")]

    def text(self):
        """Everything the model says, as written and with each term in full."""
        return "\n".join([*(data.decode("utf-8", "replace") for _, data in self.files),
                          *(str(term) for t in self.triples() for term in t)])


def dataset(*parts):
    """One graph of all triples. This store keeps the order in which they are put in, so the rows of a query come in
    the same order each time, also after ORDER BY or LIMIT."""
    graph = Graph(store="SimpleMemory")
    for part in parts:
        for triple in part:
            graph.add(triple)
    return graph


class Session:
    def __init__(self, path):
        path = Path(path)
        self.dir, self.switch = path.parent, path.with_name(path.name + ".demo-on")
        data = table(read_toml(path, "session"), "the session", ("session", "model", "question"),
                     ("demo", "live"))
        if data["session"] != SESSION:
            raise Invalid(f'the session must say session = "{SESSION}"')
        self.model = [self.dir / words(p, "model") for p in rows(data["model"], "model")]
        ca.refuse_repeated_candidates([str(p) for p in self.model])
        self.questions, self.queries = {}, {}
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

    def query(self, question):
        """The parsed query of a question, what it uses, and its digest: read once, so what is checked is what runs."""
        if question not in self.queries:
            self.queries[question] = ca.read_query(self.questions[question][0], [])
        return self.queries[question]

    def state(self):
        """What the switch file says, or None without one. A file that on did not write is never touched. An empty one
        is what an interrupted on leaves: a switch that switches nothing on."""
        if not self.switch.exists() and not self.switch.is_symlink():
            return None
        try:
            data = None if self.switch.is_symlink() else self.switch.read_bytes()
            state = {"state": STATE} if data == b"" else json.loads(data or "null")
        except (OSError, ValueError, RecursionError):
            state = None
        if not isinstance(state, dict) or state.get("state") != STATE:
            raise Invalid(f"{self.switch.name} is not a switch that this tool wrote; move it away")
        return state

    def on(self):
        """The model and the pack that is switched on, checked as they are now, or None when it is off."""
        state = self.state() if self.pack else None
        if state is None:
            return None
        try:
            model, pack = Model(self.model), Pack(self.pack)
            if state != switched_on(model, pack):
                raise Refused("this is not the model or the pack that was switched on: run on again")
            return model, pack, check(self, model, pack)
        except (Invalid, Refused) as exc:
            raise Refused(f"the demonstration cannot be used. {exc}") from None


def switched_on(model, pack):
    return {"state": STATE, "pack_sha256": pack.sha256, "model_sha256": model.sha256}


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
        self.data = [f["path"] for f in data["file"]]
        self.expect = [f["path"] for f in data["expect"]]
        self.contents = seen
        self.sha256 = digest("\n".join(f"{digest(v)} {k}" for k, v in sorted(seen.items())).encode())

    def add(self, entry, where, seen):
        name = words(entry["path"], f"{where}: path")
        path = PurePosixPath(name)
        if name.startswith("/") or ":" in name.split("/")[0] or ".." in path.parts or "\\" in name or str(path) != name or name in seen:
            raise Invalid(f"{where}: path must be a file inside the pack, named once")
        if (self.dir / name).resolve() != self.dir.resolve() / name:
            raise Invalid(f"{where} is a link, or lies behind one")
        seen[name] = read(self.dir / name, where)
        if digest(seen[name]) != entry["sha256"]:
            raise Invalid(f"{where} is not the file that demo.toml names (sha256)")

    def records(self):
        """The pack's triples, each about a record of its own."""
        found = [t for name in self.data for t in triples(name, self.contents[name], "pack's data")]
        for s, p, o in found:
            if not isinstance(s, URIRef) or not str(s).startswith(self.namespace):
                raise Invalid("a record of the pack is not about an IRI in its namespace")
            if p == RDF.type and (str(o).startswith((*DEFINING, self.namespace)) or o == RDF.Property):
                raise Invalid("the pack defines a term or uses a class of its own; a demonstration holds records only")
            if str(p).startswith((*DEFINING, self.namespace)) and p not in (RDFS.label, RDFS.comment):
                raise Invalid("the pack says something about terms or uses a property of its own; a demonstration "
                              "holds records only")
        if not found:
            raise Invalid("the pack holds no record")
        return found


# The switch.

def switch_on(session):
    if session.pack is None:
        raise Invalid("this session names no demo pack")
    model, pack = Model(session.model), Pack(session.pack)
    check(session, model, pack)
    if session.state() is not None:
        session.switch.unlink()
    try:
        with open(session.switch, "xb", buffering=0) as f:   # never over a file that appeared meanwhile
            f.write(json.dumps(switched_on(model, pack)).encode())
    except FileExistsError:
        raise Invalid(f"{session.switch.name} was written by somebody else meanwhile; nothing was changed") from None
    return model, pack


def check(session, model, pack):
    """The model with the pack's records, after everything that a pack must be for this session."""
    if pack.model_sha256 != model.sha256:
        raise Refused(f"the pack was made for another version of the model; this model is {model.sha256}")
    marks = [("the namespace", pack.namespace), ("the label", pack.label)]
    traces = named("the model", model.text(), marks)
    if traces:
        raise Refused("the model itself holds something of the pack: " + "; ".join(traces))
    graph, failed = dataset(model.triples(), pack.records()), []
    for name in pack.expect:
        contract = ca.read_contract(pack.dir / name)
        question, query = contract[0]["question"], PurePosixPath(name).parent / contract[0]["query"]
        if not session.questions.get(question, (None, False))[1]:
            raise Invalid(f'the pack expects an answer to {question}, which is no "data" question of this session')
        if str(query) not in pack.contents:
            raise Invalid(f"the expected answer to {question} uses a query that the pack does not name")
        result = ca.evaluate(pack.dir / name, *contract, graph, False)
        own = digest(pack.contents[str(query)])
        if (contract[2], result["query_sha256"]) != (digest(pack.contents[name]), own):
            raise Refused("the pack changed while it was read")
        if own != session.query(question)[2]:
            raise Refused(f"the pack was made for another query of {question}")
        if result["status"] != "pass":
            failed.append(f"{question} ({result['diagnostic']})")
    if failed:
        raise Refused("the pack does not give its expected answers: " + "; ".join(failed))
    return graph


# Asking.

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def possible(query, rows):
    """Whether the rows can be the answer: a query that only counts or adds up has one row, and a count is a number."""
    part, given = query.algebra["p"], {}
    while part.name in ("Project", "Distinct", "Reduced", "ToMultiSet", "OrderBy", "Extend"):
        if part.name == "Extend":
            given[str(part["expr"])] = str(part["var"])
        part = part["p"]
    if part.name != "AggregateJoin" or part["p"]["expr"]:   # an expression here is a GROUP BY
        return True
    counts = {given.get(str(a["res"])) for a in part["A"] if a.name == "Aggregate_Count"}
    return len(rows) == 1 and all(getattr(rows[0].get(v), "datatype", None) == XSD.integer
                                  for v in query.algebra["PV"] if str(v) in counts)


def ask_live(url, query):
    """The rows of the live source, or None when it gives no usable answer. Nothing else is tried."""
    request = urllib.request.Request(url, data=urllib.parse.urlencode({"query": query.text}).encode(), headers={
        "Accept": "application/sparql-results+json", "Content-Type": "application/x-www-form-urlencoded"})
    try:
        direct = urllib.request.build_opener(NoRedirect, urllib.request.ProxyHandler({}))
        with direct.open(request, timeout=TIMEOUT) as reply:
            data = reply.read(LIMIT + 1)
        result = Result.parse(io.BytesIO(data), format="json")
        rows, wanted = result.bindings, {str(v) for v in query.algebra["PV"]}
        usable = len(data) <= LIMIT and sorted(map(str, result.vars)) == sorted(wanted) and not any(
            str(k) not in wanted or getattr(v, "ill_typed", False) for row in rows for k, v in row.items())
        return rows if usable and possible(query, rows) else None
    except Exception:   # a refused connection, an error page, a cut or wrong answer: each means no answer
        return None


def ask(session, name, demo):
    if name not in session.questions:
        raise Invalid("the session has no such question")
    reads_data = session.questions[name][1]
    query, uses, query_sha256 = session.query(name)
    if uses["service"] or uses["dataset"]:
        raise Invalid("the query names a graph or another service; a question reads what the session gives it")
    if demo and session.pack is None:
        raise Invalid("this session has no demonstration")
    on = session.on() if demo and reads_data else None
    live = ask_live(session.live, query) if session.live and reads_data else None
    source = answered_from(reads_data, session.live is not None, live is not None, on is not None, demo)
    if source in ("off", "nothing", "unavailable"):
        raise Refused({"off": f"the demonstration is switched off. {NO_DATA}", "nothing": NO_DATA,
                       "unavailable": "the live source gave no usable answer: unavailable. No other data was used"
                       }[source])
    out = {"answer": ANSWER, "question": name,
           "mode": {"demo": "demonstration", "live": "connected"}.get(source, "model-only"), "label": None,
           "query_sha256": query_sha256}
    if source == "live":
        out["source"], found = session.live, live
    else:
        if source == "demo":
            model, pack, graph = on
            out["label"] = pack.label
            out["demo"] = {"id": pack.id, "version": pack.version, "scenario": pack.scenario,
                           "pack_sha256": pack.sha256}
        else:
            model = Model(session.model)
            graph = dataset(model.triples())
        out["model_sha256"], found = model.sha256, graph.query(query).bindings
    variables = [str(v) for v in query.algebra["PV"]]
    variables = sorted(variables) if uses["star"] else variables
    rows = [[row.get(ca.Variable(v)) for v in variables] for row in found]
    if not uses["ordered"]:
        rows.sort(key=lambda row: ["" if v is None else "_:" if isinstance(v, BNode) else v.n3() for v in row])
    blank = {}   # a blank node has another name each time a file is read
    out.update(variables=variables, rows=[[None if v is None else f"_:b{blank.setdefault(v, len(blank) + 1)}"
                                           if isinstance(v, BNode) else v.n3() for v in row] for row in rows])
    return out


# Looking for traces.

def plain(text):
    """The text without the differences that a copy may have: escapes, percent-encoding, case and spacing."""
    text = re.sub(r"\\u([0-9a-fA-F]{4})|\\U(000[0-9a-fA-F]{5}|0010[0-9a-fA-F]{4})",
                  lambda m: chr(int(m[1] or m[2], 16)), text)
    text = re.sub(r"\\[nrt]", " ", text.replace("\\/", "/"))
    return " ".join(unicodedata.normalize("NFKC", html.unescape(urllib.parse.unquote(text))).casefold().split())


def markers(pack, model):
    """(what it is, text) for everything that shows where a copy came from."""
    known = plain(model.text())
    texts = {str(o) for _, _, o in pack.records() if isinstance(o, Literal) and o.datatype in (None, XSD.string, RDF.langString)
             and re.search(r"[^\W\d_]", str(o))}
    return [("the namespace", pack.namespace), ("the label", pack.label), ("the scenario", pack.scenario),
            *(("a made-up rule", r) for r in pack.rules),
            *(("a text of the pack", t) for t in sorted(texts) if len(plain(t)) >= 6 and plain(t) not in known)]


class Elsewhere(Exception):
    """A context that JSON-LD names but does not hold."""


@contextlib.contextmanager
def nothing_from_elsewhere():
    """While this holds, rdflib loads no JSON-LD context by its address. rdflib has no setting for it, so this takes
    the place of the one function through which it loads a context. test_demo.py shows that it does."""
    read = jsonld.source_to_json

    def refuse(*_, **__):
        raise Elsewhere
    jsonld.source_to_json = refuse
    try:
        yield
    finally:
        jsonld.source_to_json = read


def rdf_terms(name, data, kind):
    """Every term of an RDF file in full, or why it cannot be read."""
    try:
        graph = Dataset()
        with nothing_from_elsewhere():
            graph.parse(data=data, format=kind, publicID=BASE)
        return [str(term) for quad in graph.quads() for term in quad if term is not None], []
    except Elsewhere:
        return [], [f"{name}: UNREAD, JSON-LD with a context that lies elsewhere"]
    except Exception:
        return [], [f"{name}: UNREAD, it is not valid RDF"]


def traces_in(name, data, marks):
    texts, unread = [data.decode("utf-8", "replace")], []
    if data[:2] in (b"\xff\xfe", b"\xfe\xff"):
        texts.append(data.decode("utf-16", "replace"))
    elif b"\0" in data or "\ufffd" in texts[0]:
        texts += [data.decode(c, "replace") for c in ("cp1252", "utf-16-le", "utf-16-be")]
        unread = [f"{name}: UNREAD, not a text file in UTF-8"]
    texts += [re.sub(r"<[^<>]*>", gap, t) for t in texts[:] for gap in ("", " ")]   # a text with markup inside it
    suffix = Path(name).suffix.lower()
    kind = SUFFIXES.get(suffix)
    if (suffix, True) in ((".json", any('"@context"' in re.sub(r"\\u(00[0-9a-fA-F]{2})", lambda m: chr(int(m[1], 16)), t) for t in texts)), (".xml", str(RDF) in texts[0])):
        kind = {".json": "json-ld", ".xml": "xml"}[suffix]
    if kind:
        terms, wrong = rdf_terms(name, data, kind)
        texts, unread = texts + terms, unread + wrong
    return named(name, "\n".join(texts), marks) + unread


def named(name, text, marks):
    joined = plain(text)
    return [f"{name}: {what}" for what in dict.fromkeys(w for w, mark in marks if plain(mark) in joined)]


def scan_data(name, data, marks, depth=0):
    if data[:4] in (b"PK\x03\x04", b"PK\x05\x06", b"PK\x07\x08") or name.lower().endswith(ZIPS):
        if depth == 3:
            return [f"{name}: UNREAD, a ZIP too deep inside others"]
        out = []
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                if sum(i.file_size for i in z.infolist()) > LIMIT:
                    return [f"{name}: UNREAD, too large"]
                out += named(f"{name}!comment", z.comment.decode("utf-8", "replace"), marks)
                for i in z.infolist():
                    out += named(f"{name}!{i.filename}", i.comment.decode("utf-8", "replace"), marks)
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
        for name in dict.fromkeys((top.name, top.resolve().name)):
            out += named(name, name, marks)
        found, closed = [top], []
        if top.is_dir():   # os.walk lists a link to a folder among the folders and does not follow it
            tree = list(os.walk(top, onerror=lambda exc: closed.append(Path(exc.filename))))
            found = [Path(d) / n for d, folders, files in tree
                     for n in (*files, *(f for f in folders if (Path(d) / f).is_symlink()))]
            for folder in (Path(d) for d, *_ in tree if Path(d) != top):
                out += named(folder.relative_to(top).as_posix(), folder.name, marks)
        out += [f"{path.relative_to(top).as_posix()}: UNREAD, a folder that may not be opened" for path in closed]
        for path in sorted(found, key=lambda p: p.parts):   # Windows compares paths without their case
            name = path.relative_to(top).as_posix() if path != top else path.name
            count += 1
            out += named(name, path.name, marks) if path != top else []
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
        pack, model = Pack(args.pack), Model(args.model)
        if pack.model_sha256 != model.sha256:
            raise Invalid("this is not the model that the pack was made for; a text that both hold would be overlooked")
        found, count = scan(args.paths, markers(pack, model))
        print("\n".join([*(f"TRACE {t}" for t in dict.fromkeys(found)),
                         f"{'NOT CLEAN' if found else 'NO TRACE'} of {pack.id} {pack.version} in {count} files"]))
        return 1 if found or not count else 0
    session = Session(args.session)
    if args.command == "on":
        model, pack = switch_on(session)
        print(f"ON {pack.label} {pack.version}, {pack.scenario}\n"
              f"pack_sha256 {pack.sha256}\nmodel_sha256 {model.sha256}")
    elif args.command == "off":
        if session.state() is not None:
            session.switch.unlink(missing_ok=True)
        try:
            now = f"model_sha256 {Model(session.model).sha256}"
        except Invalid as exc:
            now = str(exc)
        print(f"OFF, model only\n{now}")
    elif args.command == "status":
        on = session.on()
        mode = f"model only; with --demo, {on[1].label} {on[1].version}" if on else "model only"
        mode = f"connected to {session.live}" if session.live else mode
        print(f"{mode}\nmodel_sha256 {Model(session.model).sha256}")
    else:
        out = ask(session, args.question, args.demo)
        text = json.dumps(out, indent=2, ensure_ascii=False) + "\n"
        if args.export is not None:
            try:
                with open(args.export, "x", encoding="utf-8", newline="\n") as f:
                    f.write(text)
            except OSError as exc:
                raise Invalid(f"cannot write the export: {type(exc).__name__}; it must be a new file") from None
        print(text, end="")
    return 0


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = p.add_subparsers(dest="command", required=True)
    for name in ("on", "off", "status", "ask"):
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
        print(f"ERROR the switch cannot be changed: {type(exc).__name__}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):   # the same bytes on every computer
        stream.reconfigure(encoding="utf-8", errors=stream.errors)
    sys.exit(main())
