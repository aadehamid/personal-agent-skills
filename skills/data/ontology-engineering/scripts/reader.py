#!/usr/bin/env python3
"""Answer callers from the graphs and passages that each may read, and stop as soon as a permission is withdrawn.

Run: uv run --no-project --python=">=3.11" --with rdflib --with owlrl python reader.py <command> ...

  token --out <new file>            Make a caller's secret and print the SHA-256 that the access file holds.
  apply <access.toml> --state <folder>
                                    Put this access file in force. When the command returns, no answer that the file
                                    no longer permits leaves the service. A new state folder is open to its owner
                                    only. Put it in a folder that no other account can change: who can rename the
                                    state folder can put another one in its place.
  serve --state <folder> [--port N] Answer on 127.0.0.1 until stopped.

The access file (templates/access.toml, contract ontology-access/1) is TOML, and its paths are relative to it:
  access    "ontology-access/1"
  revision  a whole number that grows with each change
  graph     a table for each graph: iri, file (.ttl or .nt), sha256, and optionally derived_from, the IRIs of the
            graphs that its facts were concluded from. Such a graph is closed to whoever may not read all of them
  sources   optional: file and sha256 of the ontology-discovery skill's sources record, for passages
  intake    optional: the folder that takes suggested edits
  role      a table for each role: name, purposes, interfaces, and optionally graphs and sources (ids)
  caller    a table for each caller: id, token_sha256 and roles
Whatever the file does not permit is closed. A role's purpose, interface and graphs count together: two roles never
combine into a permission that neither gives.

A caller sends its secret as "Authorization: Bearer <secret>" to http://127.0.0.1:<port>/<purpose>/<interface>:
  query     the SPARQL 1.1 Protocol: SELECT, ASK, CONSTRUCT and DESCRIBE. GRAPH reaches each graph the caller may
            read, and the default graph is all of them together
  infer     the same with RDFS conclusions: in each graph those that follow from it alone, and in the default graph
            those that follow from all of them together
  search    ?text=     the literals that hold the text
  excerpt   ?source=&first=&last=    these lines of a text source, as recorded. A compiled copy names its original,
            and is shown only while its words are the original's
  export    every graph the caller may read, as N-Quads
  about     these graphs with their digests
  suggest   a POST of JSON with about, change and reason. It becomes a file in the intake folder and changes nothing
Every interface asks the same rule, and only then builds its answer, from the permitted graphs alone. A closed graph
therefore cannot show in a count, a conclusion, an error or an empty answer.

A passage is looked up again each time. Any other answer is kept in memory under the exact graphs it was built from,
so a caller who lost one of them never finds it.
Before an answer leaves, the access file in force is read again under a shared lock that is held until the answer is
handed over; apply takes the same lock alone. An answer that was handed over before apply returned cannot be called
back. A caller who reads slowly is cut off after 5 seconds, so apply never waits longer for one.

HTTP status 403 has one body for every refusal: an unknown caller, purpose or interface, a withdrawn role, and a
source that is closed or does not exist. 400 is a request that cannot be answered, and 503 a file that is not the one
that the access file names; both only for a caller who has the permission. A graph that was loaded with the named
digest goes on answering when its file changes later. A passage gets 503 also when a closed source cannot be read,
because nobody can then tell whether the passage repeats it, and for a copy that does not match its original; the
reply does not say which file it was. If the access file in force cannot be read, everybody is refused.

Exit 0: done. Exit 1: in force, but a file it names is missing or another one, so answers from it are not available.
Exit 2: an argument or the access file is not valid; what was in force still is.
"""
import argparse
from collections import OrderedDict
import contextlib
from datetime import datetime, timezone
import hashlib
import http.server
import json
import logging
import os
from pathlib import Path
import re
import secrets
import socketserver
import sys
import threading
import tomllib
import urllib.parse

import owlrl
import rdflib
from rdflib import Dataset, Graph, Literal, URIRef
from rdflib.graph import DATASET_DEFAULT_GRAPH_ID
from rdflib.plugins.sparql import CUSTOM_EVALS
from rdflib.plugins.sparql.algebra import translateQuery
from rdflib.plugins.sparql.parser import parseQuery
from rdflib.plugins.sparql.parserutils import CompValue

sys.dont_write_bytecode = True   # importing portable must write no __pycache__ beside the scripts
import portable  # noqa: E402

VERSION, STATE, SUGGESTION = "ontology-access/1", "ontology-access-state/1", "ontology-suggestion/1"
INTERFACES = ("query", "infer", "search", "excerpt", "export", "about", "suggest")
NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,127}")
SHA256 = re.compile(r"[0-9a-f]{64}")
IRI = re.compile(r"[A-Za-z][A-Za-z0-9+.-]*:[^\x00-\x20<>\"{}|^`\\]+")
FORMATS = {".ttl": "turtle", ".nt": "nt"}
SEND_SECONDS, BODY_LIMIT, FOUND_LIMIT, KEPT = 5, 64 << 10, 50, 256
# FROM opens a file or a page and SERVICE calls another host, whatever the caller may read.
OUTSIDE = {"DatasetClause", "ServiceGraphPattern"}
# A second asking may give another value, so these answers are not kept.
CHANGING = {"Builtin_NOW", "Builtin_RAND", "Builtin_UUID", "Builtin_STRUUID", "Builtin_BNODE"}
NOTE = "Covers only the graphs listed here. A missing answer does not mean that something is not so."
rdflib.NORMALIZE_LITERALS = False   # an export and an answer show each value as its file wrote it


class Invalid(ValueError):
    """An argument or an access file that is not valid. Nothing was put in force."""


class Refused(Exception):
    """The caller does not have this permission. Every reason looks the same from outside."""
    status, body = 403, b'{"error": "refused"}\n'


class Unusable(Exception):
    """A permitted request that cannot be answered. It says nothing about why."""
    status, body = 400, b'{"error": "the request cannot be answered"}\n'


class Unavailable(Exception):
    """A file is not the one that the access file names."""
    status, body = 503, b'{"error": "not available"}\n'


# ---- the decision ------------------------------------------------------------------------

def reach(roles, purpose, interface, items):
    """What the roles open for one purpose through one interface. Each role counts by itself."""
    return {item for role in roles if purpose in role["purposes"] and interface in role["interfaces"]
            for item in role[items]}


def without_closed(held, derived_from):
    """The held graphs whose premises are all held too, however far back. derived_from has no circle."""
    def is_open(graph):
        return graph in held and all(is_open(premise) for premise in derived_from.get(graph, ()))
    return {graph for graph in held if is_open(graph)}


# ---- the access file ---------------------------------------------------------------------

def table(raw, where, required, optional=()):
    if not isinstance(raw, dict):
        raise Invalid(f"{where} must be a table")
    unknown, missing = raw.keys() - {*required, *optional}, [k for k in required if k not in raw]
    if unknown or missing:
        raise Invalid(f"{where} {'lacks ' + missing[0] if missing else 'has an unknown field'}; its fields are "
                      f"{', '.join([*required, *optional])}")
    return raw


def texts(value, where, pattern=NAME):
    if not isinstance(value, list) or not all(isinstance(v, str) and pattern.fullmatch(v) for v in value) or \
            len(set(value)) != len(value):
        raise Invalid(f"{where} must be a list of different names" + (" (IRIs)" if pattern is IRI else ""))
    return value


def text(value, where, pattern=None):
    if not isinstance(value, str) or not (pattern.fullmatch(value) if pattern else value.strip()):
        raise Invalid(f"{where} is not valid")
    return value


def tables(raw, name):
    found = raw.get(name, [])
    if not isinstance(found, list):
        raise Invalid(f"{name} must be written as [[{name}]]")
    return found


class Policy:
    """One access file. It is checked by itself: a file that it names may be missing, and a withdrawal still counts."""

    def __init__(self, content, folder):
        self.content, self.folder = content, Path(folder)
        try:
            raw = tomllib.loads(content)
        except (tomllib.TOMLDecodeError, RecursionError):
            raise Invalid("the access file is not TOML") from None
        table(raw, "the access file", ("access", "revision", "graph", "role", "caller"), ("sources", "intake"))
        if raw["access"] != VERSION:
            raise Invalid(f"access must be {VERSION!r}")
        self.revision = raw["revision"]
        if type(self.revision) is not int or self.revision < 1:
            raise Invalid("revision must be a whole number from 1")
        self.graphs, self.derived_from = {}, {}
        for g in tables(raw, "graph"):
            table(g, "a graph", ("iri", "file", "sha256"), ("derived_from",))
            iri, sha = text(g["iri"], "a graph's iri", IRI), text(g["sha256"], "a graph's sha256", SHA256)
            if iri == str(DATASET_DEFAULT_GRAPH_ID):
                raise Invalid("a graph has the name that rdflib gives to the default graph")
            if iri in self.graphs or sha in {s for _, s in self.graphs.values()}:
                raise Invalid("two graphs have one iri or one sha256; the looser one would show what the other closes")
            if Path(text(g["file"], "a graph's file")).suffix not in FORMATS:
                raise Invalid("a graph's file must be .ttl or .nt")
            self.graphs[iri] = g["file"], sha
            self.derived_from[iri] = texts(g.get("derived_from", []), "derived_from", IRI)
        self.check_premises()
        self.sources = None
        if "sources" in raw:
            s = table(raw["sources"], "sources", ("file", "sha256"))
            self.sources = text(s["file"], "the sources file"), text(s["sha256"], "the sources' sha256", SHA256)
        self.intake = text(raw["intake"], "intake") if "intake" in raw else None
        self.roles = {}
        for r in tables(raw, "role"):
            table(r, "a role", ("name", "purposes", "interfaces"), ("graphs", "sources"))
            role = {"purposes": texts(r["purposes"], "a role's purposes"),
                    "interfaces": texts(r["interfaces"], "a role's interfaces"),
                    "graphs": texts(r.get("graphs", []), "a role's graphs", IRI),
                    "sources": texts(r.get("sources", []), "a role's sources")}
            if text(r["name"], "a role's name", NAME) in self.roles:
                raise Invalid("two roles have one name")
            if set(role["interfaces"]) - set(INTERFACES):
                raise Invalid(f"a role's interfaces must be among {', '.join(INTERFACES)}")
            if set(role["graphs"]) - self.graphs.keys():
                raise Invalid("a role names a graph that has no table")
            if role["sources"] and not self.sources:
                raise Invalid("a role names sources, and the access file has none")
            if "suggest" in role["interfaces"] and not self.intake:
                raise Invalid("a role may suggest edits, and the access file has no intake folder")
            self.roles[r["name"]] = role
        self.callers, ids = {}, set()
        for c in tables(raw, "caller"):
            table(c, "a caller", ("id", "token_sha256", "roles"))
            sha = text(c["token_sha256"], "a caller's token_sha256", SHA256)
            if text(c["id"], "a caller's id", NAME) in ids or sha in self.callers:
                raise Invalid("two callers have one id or one secret")
            if set(texts(c["roles"], "a caller's roles")) - self.roles.keys():
                raise Invalid("a caller has a role that has no table")
            ids.add(c["id"])
            self.callers[sha] = c["id"], [self.roles[name] for name in c["roles"]]

    def check_premises(self):
        done = set()
        while len(done) < len(self.graphs):
            ready = {g for g, premises in self.derived_from.items() if g not in done and done.issuperset(premises)}
            if not ready:
                raise Invalid("derived_from names a graph that has no table, or goes round in a circle")
            done |= ready

    def view(self, secret, purpose, interface):
        """Who asks and what they may read here, or a refusal."""
        who, roles = self.callers.get(hashlib.sha256(secret.encode()).hexdigest(), (None, []))
        if not any(purpose in r["purposes"] and interface in r["interfaces"] for r in roles):
            raise Refused
        graphs = without_closed(reach(roles, purpose, interface, "graphs"), self.derived_from)
        return View(who, tuple(sorted((g, self.graphs[g][1], self.graphs[g][0]) for g in graphs)),
                    tuple(sorted(reach(roles, purpose, interface, "sources"))), self.sources and self.sources[1])

    def files(self):
        return [*self.graphs.values(), *([self.sources] if self.sources else [])]

    def read(self, name, sha):
        """The bytes of a file that is the one named."""
        try:
            data = (self.folder / name).read_bytes()
        except OSError:
            raise Unavailable from None
        if hashlib.sha256(data).hexdigest() != sha:
            raise Unavailable
        return data


class View(tuple):
    """What one caller may read for one purpose through one interface: who, graphs, sources, sources_sha256."""
    __slots__ = ()

    def __new__(cls, who, graphs, sources, sources_sha):
        return super().__new__(cls, (who, graphs, sources, sources_sha))

    who, graphs, sources, sources_sha = (property(lambda self, i=i: self[i]) for i in range(4))

    def covers(self):
        """A name for these graphs that says nothing about any other."""
        return hashlib.sha256(json.dumps([entry[:2] for entry in self.graphs]).encode()).hexdigest()


# ---- the boundary ------------------------------------------------------------------------

@contextlib.contextmanager
def locked(state, name, shared):
    try:
        fd = portable.open_plain(Path(state) / name, os.O_RDWR | os.O_CREAT, steady=True)
    except OSError as exc:
        raise Invalid(f"cannot open a lock in the state folder: {exc.strerror}") from None
    try:
        portable.lock(fd, shared)
        try:
            yield
        finally:
            portable.unlock(fd)
    finally:
        os.close(fd)


@contextlib.contextmanager
def handing_over(state):
    """Shared, for the last look at the permission and the handing over of one answer. Whoever waits to put an access
    file in force holds the door, so new answers queue behind it."""
    with contextlib.ExitStack() as held:
        with locked(state, "door.lock", True):
            held.enter_context(locked(state, "gate.lock", True))
        yield


@contextlib.contextmanager
def changing(state):
    with locked(state, "door.lock", False), locked(state, "gate.lock", False):
        yield


def in_force(state):
    """The access file in force, or None before the first apply."""
    try:
        raw = json.loads((Path(state) / "active.json").read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    except (OSError, ValueError, RecursionError):
        raise Invalid("the access file in force cannot be read, so everybody is refused") from None
    if not isinstance(raw, dict) or raw.get("state") != STATE or not isinstance(raw.get("content"), str) or \
            not isinstance(raw.get("folder"), str):
        raise Invalid("the access file in force cannot be read, so everybody is refused")
    return raw["content"], raw["folder"]


def write_new(path, data):
    """A new file that only its owner can read, whole or not at all."""
    fd = portable.open_plain(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
    except BaseException:
        os.unlink(path)
        raise


def apply(path, state):
    """Put an access file in force. A file that it names is looked at only afterwards: a withdrawal never waits."""
    path, state = Path(path).resolve(), Path(state)
    try:
        policy = Policy(path.read_bytes().decode("utf-8"), path.parent)
    except (OSError, UnicodeDecodeError):
        raise Invalid("the access file cannot be read") from None
    try:
        portable.make_private(state)
    except FileExistsError:
        if not state.is_dir():
            raise
    if not portable.private(state):
        raise Invalid("the state folder must be open to its owner only (chmod 700; on Windows, a folder that no other account can read)")
    with changing(state):
        before = in_force(state)
        if before and before != (policy.content, str(policy.folder)):
            revision = Policy(*before).revision
            if policy.revision <= revision:
                raise Invalid(f"revision {policy.revision} is not above revision {revision}, which is in force")
        new = state / f".active.{secrets.token_hex(8)}"
        write_new(new, json.dumps({"state": STATE, "folder": str(policy.folder), "content": policy.content}).encode())
        portable.replace(new, state / "active.json")
    return policy


# ---- the answers -------------------------------------------------------------------------

def discovery():
    """The ontology-discovery skill's rules for passages: what is restricted, and what repeats it."""
    scripts = Path(__file__).resolve().parents[2] / "ontology-discovery" / "scripts"
    if str(scripts) not in sys.path:
        sys.path.append(str(scripts))
    try:
        import trace_claim
    except ImportError:
        raise Unavailable from None
    return trace_claim


def parts(node):
    """The name of every part of a parsed query, wherever it stands."""
    if isinstance(node, CompValue):
        yield node.name
        node = list(node.values())
    if isinstance(node, (list, tuple)) or type(node).__name__ == "ParseResults":
        for part in node:
            yield from parts(part)


def conclude(graph):
    """Add what follows by RDFS from the graph alone."""
    owlrl.DeductiveClosure(owlrl.RDFS_Semantics, axiomatic_triples=False, datatype_axioms=False).expand(graph)
    for triple in list(graph):   # RDFS alone also concludes facts about texts and numbers
        if isinstance(triple[0], Literal):
            graph.remove(triple)


def only_named_graphs(ctx, part):
    """No solutions inside a graph that the dataset does not have. rdflib alone takes it for an empty graph, so that
    ASK { GRAPH <no-such-graph> {} } is true."""
    if part.name == "Graph" and ctx[part.term] is not None:
        there = {graph.identifier for graph in ctx.dataset.contexts()} - {DATASET_DEFAULT_GRAPH_ID}
        if ctx[part.term] not in there:
            return iter(())
    raise NotImplementedError   # rdflib's word for: go on as usual


CUSTOM_EVALS["reader"] = only_named_graphs


def as_json(value):
    return (json.dumps(value, ensure_ascii=False, indent=1) + "\n").encode()


class Reader:
    """The service without its transport. answer() is the only way out."""

    def __init__(self, state):
        self.state, self.kept, self.loaded, self.datasets = state, OrderedDict(), {}, OrderedDict()
        self.policy, self.seen = None, None
        self.one_at_a_time, self.guard = threading.Lock(), threading.Lock()

    def current(self):
        """The policy in force now. What was built for an earlier one is dropped."""
        try:
            found = in_force(self.state)
            with self.guard:
                if found != self.seen:
                    self.policy, self.seen = None, None
                    self.kept.clear()
                    self.policy, self.seen = found and Policy(*found), found
                policy = self.policy
        except Invalid:
            raise Refused from None
        if policy is None:
            raise Refused
        return policy

    def answer(self, secret, purpose, interface, request, hand_over):
        """Build the answer or the error, look at the permission again, and hand it over while nothing can change."""
        while True:   # once, and once more after each change that this caller's view did not survive
            policy = self.current()
            view = policy.view(secret, purpose, interface)
            try:
                given = request()
                built = None if interface == "suggest" else self.build(policy, view, interface, given)
            except (Unusable, Unavailable) as exc:   # tells of the view too, so it waits for the same last look
                built = exc
            with handing_over(self.state):
                now = self.current()
                if now.view(secret, purpose, interface) == view:
                    try:
                        return hand_over(built or self.suggest(now, view, purpose, given))
                    except (Unusable, Unavailable) as exc:
                        return hand_over(exc)

    def build(self, policy, view, interface, request):
        """The answer from what the view permits, kept under exactly that."""
        # Who asks is no part of the key: two callers with one view have one answer.
        key = interface, view[1:], tuple(sorted(request.items()))
        with self.guard:
            if key in self.kept:
                self.kept.move_to_end(key)
                return self.kept[key]
        with self.one_at_a_time:
            named = {(iri, sha, name) for iri, (name, sha) in policy.graphs.items()}
            self.loaded = {key: graph for key, graph in self.loaded.items() if key in named}
            media, body, keep = getattr(self, interface)(policy, view, **self.arguments(interface, request))
        built = media, body, view.covers()
        if keep:
            with self.guard:
                self.kept[key] = built
                while len(self.kept) > KEPT:
                    self.kept.popitem(last=False)
        return built

    @staticmethod
    def arguments(interface, request):
        required = {"query": {"query"}, "infer": {"query"}, "search": {"text"},
                    "excerpt": {"source", "first", "last"}}.get(interface, set())
        optional = {"accept", "default-graph-uri", "named-graph-uri"} if interface in ("query", "infer") else set()
        if not required <= request.keys() <= required | optional:
            raise Unusable
        return {k.replace("-", "_"): v for k, v in request.items()}

    # Each interface returns the media type, the body and whether to keep the answer.

    def query(self, policy, view, query, accept="", default_graph_uri=(), named_graph_uri=(), infer=False):
        try:
            parsed = parseQuery(query)
            used = set(parts(parsed))
            translated = translateQuery(parsed)
        except Exception:
            raise Unusable from None
        if used & OUTSIDE:
            raise Unusable
        dataset = self.dataset(policy, view, default_graph_uri, named_graph_uri, infer)
        try:
            result = dataset.query(translated)
            if result.type in ("SELECT", "ASK"):
                xml = "sparql-results+xml" in accept and "sparql-results+json" not in accept
                media = f"application/sparql-results+{'xml' if xml else 'json'}"
                body = result.serialize(format="xml" if xml else "json")
            else:
                media, body = "application/n-triples", result.graph.serialize(format="nt", encoding="utf-8")
        except Exception:   # its message can hold values
            raise Unusable from None
        return media, body, not used & CHANGING

    def infer(self, policy, view, **request):
        return self.query(policy, view, infer=True, **request)

    def dataset(self, policy, view, default, named, infer):
        """The permitted graphs as the query asks for them. A closed graph is as absent as one that never was."""
        key = view.graphs, default, named, infer
        if key not in self.datasets:
            chosen = bool(default or named)
            dataset = Dataset(default_union=not chosen)
            together = dataset.default_graph
            for entry in view.graphs:
                iri = entry[0]
                if chosen and iri not in default and iri not in named:
                    continue
                graph = self.graph(policy, *entry)
                if not chosen or iri in named:
                    own = dataset.graph(URIRef(iri))   # there even when it is empty
                    for triple in graph:
                        own.add(triple)
                    if infer:
                        conclude(own)
                if iri in default or infer and not chosen:
                    for triple in graph:
                        together.add(triple)
            if infer:
                conclude(together)
            self.datasets[key] = dataset
            while len(self.datasets) > 4:
                self.datasets.popitem(last=False)
        return self.datasets[key]

    def graph(self, policy, iri, sha, name):
        # The name of a graph completes the relative names in its file, and the file's ending says how to read it.
        key = iri, sha, name
        if key not in self.loaded:
            data, graph = policy.read(name, sha), Graph()
            try:
                graph.parse(data=data, format=FORMATS[Path(name).suffix], publicID=iri)
            except Exception:
                raise Unavailable from None
            self.loaded[key] = graph
        return self.loaded[key]

    def listed(self, view):
        return {"covers": view.covers(), "graphs": [{"graph": g, "sha256": sha} for g, sha, _ in view.graphs],
                "note": NOTE}

    def about(self, policy, view):
        return "application/json", as_json(self.listed(view)), True

    def search(self, policy, view, text):
        wanted, found = text.casefold(), []
        if not wanted.strip():
            raise Unusable
        for entry in view.graphs:
            for s, p, o in self.graph(policy, *entry):
                if isinstance(o, Literal) and wanted in str(o).casefold():
                    found.append({"subject": str(s) if isinstance(s, URIRef) else None, "property": str(p),
                                  "text": str(o), "language": o.language, "graph": entry[0]})
        found.sort(key=lambda f: json.dumps(f, sort_keys=True))
        return "application/json", as_json({**self.listed(view), "found": found[:FOUND_LIMIT],
                                            "more": len(found) > FOUND_LIMIT}), True

    def excerpt(self, policy, view, source, first, last):
        if not (re.fullmatch("[1-9][0-9]{0,8}", first) and re.fullmatch("[1-9][0-9]{0,8}", last)) or \
                int(first) > int(last):
            raise Unusable
        if not policy.sources:
            raise Refused
        tc, (first, last) = discovery(), (int(first), int(last))
        try:
            sources = tc.read_sources(str(policy.folder / policy.sources[0]), policy.sources[1])
            for sid, s in sources.items():   # what this caller may not read is restricted for this caller
                s["restricted"] = s["restricted"] or sid not in view.sources
            s = sources.get(source)
            if not s or tc.withheld_whole(s, sources):
                raise Refused
            if s["kind"] == "workbook":   # it has columns, not lines
                raise Unusable
            names, runs = tc.restricted_material(sources, tc.restricted_docs(sources, sources))
        except tc.Invalid:
            raise Unavailable from None
        # Many sources share a version such as "v1", so it does not give a closed one away.
        names = [(label, name) for label, name in names if not label.endswith("version")]
        docs = {d["id"]: tc.Document(d) for d in (s, sources.get(s.get("compiled_from"))) if d}
        lines = docs[source].lines[first - 1:last]
        passage = {"source": source, "lines": [first, last], "quote": " ".join(line or "" for line in lines)}
        found = tc.trace(passage, sources, docs, runs)
        if found["status"] == "withheld":
            raise Refused
        if docs[source].current and last > len(docs[source].lines):
            raise Unusable
        if found["status"] != "verified":   # another file, unreadable, or a copy whose words are not its original's
            raise Unavailable
        about = {k: found[k] for k in ("interview", "compiled_from", "compiled_by") if k in found}
        said = [v for part in (found["locator"], *about.values())
                for v in (part.values() if isinstance(part, dict) else [part])]
        if any(tc.repeated(v, names, runs) for v in (*said, passage["quote"]) if isinstance(v, str)):
            raise Refused
        return "application/json", as_json({**found["locator"], "sha256": s["sha256"], **about, "text": lines}), False

    def export(self, policy, view):
        dataset = Dataset()
        for entry in view.graphs:
            for triple in self.graph(policy, *entry):
                dataset.graph(URIRef(entry[0])).add(triple)
        lines = sorted(line for line in dataset.serialize(format="nquads").splitlines() if line)
        return "application/n-quads", "".join(line + "\n" for line in lines).encode(), True

    def suggest(self, policy, view, purpose, request):
        """Write a suggested edit to the intake folder, the only place that a caller's words can reach."""
        try:
            given = json.loads(request["body"])
        except (KeyError, ValueError, RecursionError):
            raise Unusable from None
        if not isinstance(given, dict) or given.keys() != {"about", "change", "reason"} or \
                not all(isinstance(v, str) and v.strip() for v in given.values()):
            raise Unusable
        sid = secrets.token_hex(16)
        note = {"suggestion": SUGGESTION, "id": sid, "from": view.who, "purpose": purpose,
                "received_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), **given}
        try:
            write_new(policy.folder / policy.intake / f"{sid}.json", as_json(note))
        except (OSError, UnicodeEncodeError):
            raise Unavailable from None
        return "application/json", as_json({"received": sid, "note": "Waits for review. Nothing was changed."}), ""


# ---- the transport -----------------------------------------------------------------------

class Handler(http.server.BaseHTTPRequestHandler):
    server_version, sys_version, timeout = "reader", "", 10

    def log_message(self, *args):   # a request line can hold a caller's question
        pass

    def reply(self, status, media, body, covers=""):
        self.connection.settimeout(SEND_SECONDS)   # for the whole answer, because it is sent in one call
        head = [f"HTTP/1.0 {status} {http.HTTPStatus(status).phrase}", f"Date: {self.date_time_string()}",
                f"Content-Type: {media}", f"Content-Length: {len(body)}", "Cache-Control: no-store",
                "X-Content-Type-Options: nosniff", *([f"Access-Covers: {covers}"] if covers else [])]
        self.connection.sendall("\r\n".join(head).encode() + b"\r\n\r\n" + body)

    def request_fields(self, interface, query_string, body):
        """The request as one table. A parameter that is given twice is refused, except for the lists of graphs."""
        kind = self.headers.get_content_type()
        pairs = urllib.parse.parse_qsl(query_string, keep_blank_values=True)
        try:
            if interface == "suggest":
                return {"body": body.decode("utf-8")}
            if self.command == "POST" and kind == "application/sparql-query":
                pairs.append(("query", body.decode("utf-8")))
            elif self.command == "POST" and kind == "application/x-www-form-urlencoded":
                pairs += urllib.parse.parse_qsl(body.decode("utf-8"), keep_blank_values=True)
            elif body:
                raise Unusable
        except UnicodeDecodeError:
            raise Unusable from None
        fields = {}
        for name, value in pairs:
            if name in ("default-graph-uri", "named-graph-uri"):
                fields[name] = tuple(sorted({*fields.get(name, ()), value}))
            elif name in fields:
                raise Unusable
            else:
                fields[name] = value
        if interface in ("query", "infer"):
            fields["accept"] = self.headers.get("Accept", "")
        return fields

    def respond(self):
        self.close_connection = True
        url, length = urllib.parse.urlsplit(self.path), self.headers.get("Content-Length", "0")
        try:
            fits = re.fullmatch("[0-9]{1,9}", length) and int(length) <= BODY_LIMIT
            body = self.rfile.read(int(length)) if fits else b""   # before any reply, so that the reply arrives
            _, purpose, interface = url.path.split("/") if url.path.count("/") == 2 else ("", "", "")
            scheme, _, secret = self.headers.get("Authorization", "").partition(" ")
            methods = {"query": ("GET", "POST"), "infer": ("GET", "POST"), "suggest": ("POST",)}
            if scheme != "Bearer" or self.command not in methods.get(interface, ("GET",)):
                raise Refused
            reader = self.server.reader

            def request():
                if not fits:
                    raise Unusable
                return self.request_fields(interface, url.query, body)

            def hand_over(built):
                if isinstance(built, Exception):
                    self.reply(built.status, "application/json", built.body)
                else:
                    self.reply(200, *built)
            reader.answer(secret, purpose, interface, request, hand_over)
        except Refused as exc:
            with contextlib.suppress(OSError):
                self.reply(exc.status, "application/json", exc.body)
        except OSError:   # the caller went away or read too slowly
            pass

    do_GET = do_POST = respond


class Server(http.server.ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, reader, port):
        self.reader = reader
        super().__init__(("127.0.0.1", port), Handler)

    def server_bind(self):   # without the parent's DNS question for this host's name, which can take half a minute
        socketserver.TCPServer.server_bind(self)
        self.server_name, self.server_port = self.server_address

    def handle_error(self, request, client_address):   # a traceback can hold values
        print("ERROR a request failed inside the service", file=sys.stderr, flush=True)


# ---- the command line --------------------------------------------------------------------

def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("token").add_argument("--out", required=True)
    put = commands.add_parser("apply")
    put.add_argument("access")
    put.add_argument("--state", required=True)
    serve = commands.add_parser("serve")
    serve.add_argument("--state", required=True)
    serve.add_argument("--port", type=int, default=13040)
    args = parser.parse_args(argv)
    try:
        if args.command == "token":
            secret = secrets.token_urlsafe(32)
            write_new(args.out, secret.encode())
            print(f"token_sha256 = \"{hashlib.sha256(secret.encode()).hexdigest()}\"")
            return 0
        if args.command == "apply":
            policy, code = apply(args.access, args.state), 0
            print(f"IN FORCE revision {policy.revision}")
            for name, sha in policy.files():
                try:
                    policy.read(name, sha)
                except Unavailable:
                    code = 1
                    print(f"NOT AVAILABLE {name!r}: missing, or not the file with this sha256")
            return code
        logging.getLogger("rdflib").setLevel(logging.CRITICAL)   # its messages can hold values
        if in_force(args.state) is None:
            raise Invalid("no access file is in force; run apply first")
        with Server(Reader(args.state), args.port) as server:
            print(f"LISTENING http://127.0.0.1:{server.server_address[1]}", flush=True)
            server.serve_forever()
    except KeyboardInterrupt:
        return 0
    except (Invalid, OSError, OverflowError) as exc:
        print(f"ERROR {exc.strerror or 'the system refused' if isinstance(exc, OSError) else exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):   # the same bytes on every computer
        stream.reconfigure(encoding="utf-8", errors=stream.errors)
    sys.exit(main())
