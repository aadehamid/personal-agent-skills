#!/usr/bin/env python3
"""Deliver an RDF release to one consumer: load it beside the copy in use, and switch only to a copy that passes.

Run: uv run --no-project --python=">=3.11" --with pyoxigraph --with rdflib python deliver.py <command> ...

  ask <delivery.toml>
      Answer the consumer's questions from the release files. This needs no store.
  load <delivery.toml> --slot <name> [--clear] [--report <new.json>]
      Load the release into a slot that is not in use, check the slot, and make it the current copy if every check
      passes. A slot that already holds this exact release is checked and not written, which is also the way back to
      an earlier release. A slot that holds anything else is emptied only with --clear.
      Nothing is written to a slot until it was shown to be another dataset than the one in use: both answered, and
      they held different data. The record remembers that at once. --apart is your word for it when nothing shows it.
  status <record.json> [--contract <delivery.toml>] [--report <new.json>]
      Say whether a consumer may use the current copy. This needs only the record, and no release files.

A slot is one dataset of a store that speaks the SPARQL 1.1 Protocol, Update and Graph Store Protocol, such as Jena
Fuseki. Give a delivery two slots, so that the copy in use is never written to. No other program may write to a slot.

The delivery file (templates/delivery.toml) is TOML, and its paths are relative to it:
  delivery        "rdf-delivery/1"
  consumer        who uses the copy, and for what
  files           the release files, as rdfstore.py reads them (one named graph for each Turtle or N-Triples file)
  graphs          optional; a table from a file to its graph IRI, as rdfstore.py --graph
  questions       the answer contracts of the ontology-validation skill (check_answer.py) that the consumer relies on
  fresh_days      for how many days after its load a copy counts as fresh
  if_not_current  what the consumer does then: "stop", or "use-files" to read the release files instead
  record          the file that names the current copy; not needed for ask
  slots           a table for each slot, with its data, query and update URL; not needed for ask

Four checks run on a loaded slot, each by itself, whatever the others say:
  graphs     the store has the named graphs of the release and no other
  datatypes  for each graph and predicate, the same number of values of each datatype, language and kind
  triples    the same RDFC-1.0 hash (references/no-loss.md), over everything the store holds, and no blank node that
             two graphs share, because a release has none
  answers    the store itself gives the expected answer to each question
A right answer therefore never excuses a lost graph, and a complete copy never excuses a wrong answer. A question with
graph_scope "default" reads the release's graphs merged; one with "named" reads the graphs that its contract lists.

The record names the current copy: its slot, its release (each file's SHA-256 and graphs, and the dataset's hash), when
it was loaded, what the delivery file asked for, and the answers the store gave. It changes only after all four checks
pass, in one rename. After a failed load it still names the copy it named before, and that copy is checked again.
status compares the store with the record and reports one state:
  current      the data and the answers are the recorded ones, and the copy is fresh
  stale        they are, but the copy is older than fresh_days, or --contract names another release, other files,
               questions or terms than those it was delivered for
  damaged      the data or an answer is no longer the recorded one
  unavailable  the store did not answer

Exit 0: the release was delivered, the copy is current, or every answer is as expected. Exit 1: it was not, or is not,
or the report could not be written, and the output says which. Exit 2: an input is wrong; no store was written to.
"""
import argparse
from collections import Counter
from datetime import datetime, timezone
import hashlib
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import tomllib
import urllib.parse

import pyoxigraph as ox
from rdflib import Dataset, Graph, Literal, Variable
from rdflib.query import Result

import rdfstore as rs

VERSION, RECORD = "rdf-delivery/1", "rdf-delivery-record/1"


def checker():
    """The ontology-validation skill's answer checker, which reads and judges the questions."""
    scripts = Path(__file__).resolve().parents[2] / "ontology-validation" / "scripts"
    if str(scripts) not in sys.path:
        sys.path.append(str(scripts))
    try:
        import check_answer
    except ImportError as exc:
        raise rs.BadInput(f"needs the ontology-validation skill beside this one, at {scripts}: {exc}") from exc
    return check_answer


def state(reached, same_data, same_answers, age_days, fresh_days, superseded):
    """What a consumer is told of the copy. test_deliver.state_rule states this rule for CrossHair."""
    if not reached:
        return "unavailable"
    if not (same_data and same_answers):
        return "damaged"
    return "current" if not superseded and 0 <= age_days <= fresh_days else "stale"


def now():
    return datetime.now(timezone.utc)


# ---- the delivery file -------------------------------------------------------------------

def is_text(value):
    return isinstance(value, str) and bool(value.strip())


def texts(value):
    return isinstance(value, list) and bool(value) and all(map(is_text, value)) and len(set(value)) == len(value)


def is_slot(value):
    if not isinstance(value, dict) or set(value) != {"data", "query", "update"}:
        return False
    if not all(map(is_text, value.values())):
        return False
    parts = [urllib.parse.urlsplit(u) for u in value.values()]
    return all(p.scheme in ("http", "https") and p.hostname and "@" not in p.netloc for p in parts)


FIELDS = {
    "delivery": (lambda v: v == VERSION, f'"{VERSION}"'),
    "consumer": (is_text, "a text"),
    "files": (texts, "a list of different file names"),
    "questions": (texts, "a list of different file names"),
    "fresh_days": (lambda v: type(v) is int and v > 0, "a whole number of days above 0"),
    "if_not_current": (lambda v: v in ("stop", "use-files"), '"stop" or "use-files"'),
}
OPTIONAL = {
    "graphs": (lambda v: isinstance(v, dict) and all(map(is_text, v.values())), "a table from a file to an IRI"),
    "record": (is_text, "a file name"),
    "slots": (lambda v: isinstance(v, dict) and v and all(map(is_slot, v.values())),
              "a table for each slot with exactly a data, a query and an update URL (http or https, no password)"),
}


class Delivery:
    """A delivery file, its release and its questions, each file read once."""

    def __init__(self, path, needs_store):
        try:
            data = tomllib.loads(Path(path).read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise rs.BadInput(f"cannot read {path}: {exc}") from None
        wrong = sorted(set(data) - set(FIELDS) - set(OPTIONAL))
        if wrong:
            raise rs.BadInput(f"{path}: unknown field {wrong[0]}")
        for name, (fits, what) in {**FIELDS, **OPTIONAL}.items():
            if name not in data and (name in OPTIONAL and not (needs_store and name in ("record", "slots"))):
                continue
            if name not in data or not fits(data[name]):
                raise rs.BadInput(f"{path}: {name} must be {what}")
        self.data, here = data, Path(path).parent
        self.slots = data.get("slots", {})
        used = [u for s in self.slots.values() for u in set(s.values())]
        if len(set(used)) != len(used):
            raise rs.BadInput(f"{path}: two slots share a URL")
        self.record = str(here / data["record"]) if "record" in data else None
        files = [str(here / f) for f in data["files"]]
        unknown = sorted(set(data.get("graphs", {})) - set(data["files"]))
        if unknown:
            raise rs.BadInput(f"{path}: graphs names {unknown[0]}, which is not in files")
        named = rs.parse_graph_options([f"{here / f}={iri}" for f, iri in data.get("graphs", {}).items()], files)
        before = [digest(f) for f in files]
        inside = [file_graphs(f, named) for f in files]
        self.dataset = rs.pack(files, named)
        if before != [digest(f) for f in files]:
            raise rs.BadInput("a release file changed while it was read; run it again")
        for q in self.dataset:
            rs.check_term(q)
        if rs.shared_blank_nodes(self.dataset):
            raise rs.BadInput("a blank node occurs in more than one graph, which such a store cannot hold; "
                              "skolemize the files first (rdfstore.py skolemize)")
        self.graphs = rs.named_graphs(self.dataset)
        self.lines = rs.canonical_lines(self.dataset)
        self.release = {"files": [{"name": f, "sha256": d, "graphs": g}
                                  for f, d, g in zip(data["files"], before, inside)],
                        "graphs": self.graphs, "quads": len(self.dataset), "hash": rs.lines_hash(self.lines)}
        self.inputs = [str(path), *files]
        self.questions = []
        ca = checker()
        for name in data["questions"]:
            try:
                fields, expected, sha = ca.read_contract(here / name)
            except ca.Invalid as exc:
                raise rs.BadInput(str(exc)) from None
            self.questions.append((here / name, fields, expected, sha))
            self.inputs += [str(here / name), str((here / name).parent / fields["query"])]
        try:   # each contract by the bytes that were parsed, each query by its file
            self.queries = [digest(path.parent / fields["query"]) for path, fields, _, _ in self.questions]
            self.terms = {"questions": [d for q, query in zip(self.questions, self.queries) for d in (q[3], query)],
                          **{k: data[k] for k in ("consumer", "fresh_days", "if_not_current")}}
        except OSError as exc:
            raise rs.BadInput(f"cannot read a question's query: {exc}") from None


def file_graphs(path, named):
    """The graphs that a release file fills. A store cannot keep the name of a graph that holds nothing."""
    quads = rs.read_quads(path)
    if not quads:
        raise rs.BadInput(f"{path} holds no statement, so no store can keep its graph; leave the file out")
    if path.endswith(".nq"):
        return sorted({q.graph_name.value for q in quads if isinstance(q.graph_name, ox.NamedNode)})
    return [named.get(os.path.realpath(path)) or rs.graph_iri(quads, path)]


def digest(path):
    with open(path, "rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


# ---- questions ---------------------------------------------------------------------------

def rdflib_views(dataset):
    """The dataset as rdflib reads it: its graphs merged into one, and its named graphs."""
    merged, named = Graph(), Dataset()
    merged.parse(data=ox.serialize((ox.Triple(q.subject, q.predicate, q.object) for q in dataset),
                                   format=ox.RdfFormat.N_TRIPLES), format="nt")
    named.parse(data=rs.nquads_text(dataset), format="nquads")
    return merged, named


def ask_store(slot, text, default, named):
    """The store's answer to a query over exactly these graphs, by the dataset parameters of the SPARQL Protocol."""
    body = urllib.parse.urlencode([("query", text), *(("default-graph-uri", g) for g in default),
                                   *(("named-graph-uri", g) for g in named)]).encode()
    _, data = connect(slot)._request(slot["query"], "POST", body, {
        "Content-Type": "application/x-www-form-urlencoded", "Accept": "application/sparql-results+json"})
    return Result.parse(io.BytesIO(data), format="json").bindings


RESULT = ("question", "status", "diagnostic", "observed", "mismatch", "contract_sha256")


def answers(delivery, dataset, slot=None):
    """Each question's result over the dataset, answered by the slot's store, or by rdflib when there is none.

    Each result also holds what status needs to ask the store the same question again."""
    ca, (merged, named) = checker(), rdflib_views(dataset)
    out = []
    for (path, fields, expected, sha), query_sha in zip(delivery.questions, delivery.queries):
        scoped, asked = fields.get("graph_scope") == "named", {}

        def ask(graph, query, variables):
            if hashlib.sha256(query.text.encode()).hexdigest() != query_sha:   # the checker has read the file again
                raise rs.BadInput("the query changed after the delivery was read; run it again")
            graphs = sorted(map(str, expected.graphs)) if scoped else delivery.graphs
            asked.update(query=query.text, variables=variables, scope="named" if scoped else "default", graphs=graphs)
            rows = (ask_store(slot, query.text, [] if scoped else graphs, graphs if scoped else [])
                    if slot else graph.query(query).bindings)
            return [[row.get(Variable(v)) for v in variables] for row in rows]
        try:
            r = ca.evaluate(path, fields, expected, sha, named if scoped else merged, scoped, ask)
            result = {k: r.get(k) for k in RESULT}
        except ca.Invalid as exc:
            if not slot:
                raise rs.BadInput(str(exc)) from None
            result = {"question": fields["question"], "status": "fail", "diagnostic": "no-answer", "observed": None,
                      "mismatch": str(exc), "contract_sha256": sha}
        out.append({**result, "ordered": fields.get("order") == "as-listed", "asked": asked})
    return out


def rows_key(rows, ordered):
    """Rows to compare with the recorded ones, whose order counts only when the question asks for an order."""
    rows = [json.dumps(r if isinstance(r, list) else [r]) for r in rows]
    return rows if ordered else sorted(rows)


# ---- checks ------------------------------------------------------------------------------

def kinds(dataset):
    """How many values of each kind stand under each predicate of each graph."""
    def kind(o):
        if isinstance(o, ox.Literal):
            return f"@{o.language}" if o.language else o.datatype.value
        return "IRI" if isinstance(o, ox.NamedNode) else "blank node"
    return Counter((q.graph_name.value if isinstance(q.graph_name, ox.NamedNode) else "(default graph)",
                    q.predicate.value, kind(q.object)) for q in dataset)


SHARED = """SELECT DISTINCT ?g ?b WHERE { GRAPH ?g { { ?b ?p ?o } UNION { ?s ?p ?b } FILTER(isBlank(?b)) } }"""


def shared_in_store(slot):
    """How many blank nodes two graphs of the store share. An export reads each graph by itself and cannot show it."""
    graphs = Counter(row[Variable("b")] for row in ask_store(slot, SHARED, [], []))
    return sum(n > 1 for n in graphs.values())


def checks(delivery, held, slot):
    """The four checks of what a slot holds, each made whatever the others find."""
    want, have = set(delivery.graphs), {g for g, _, _ in kinds(held)}
    a, b = kinds(delivery.dataset), kinds(held)
    _, triples = rs.compare(delivery.dataset, held, delivery.lines)
    replies = answers(delivery, held, slot)
    try:
        shared = shared_in_store(slot)
        sharing = [f"{shared} blank nodes are shared by two graphs"] if shared else []
    except Exception as exc:   # the other checks still count
        sharing = [f"the store did not say whether two graphs share a blank node: {type(exc).__name__}: {exc}"]
    return {"graphs": {"passed": want == have, "missing": sorted(want - have), "extra": sorted(have - want)},
            "datatypes": {"passed": a == b, "differ": [
                {"graph": g, "predicate": p, "kind": k, "release": a[g, p, k], "store": b[g, p, k]}
                for g, p, k in sorted(a.keys() | b.keys()) if a[g, p, k] != b[g, p, k]]},
            "triples": {"passed": triples["hashes_equal"] and not sharing, "release": triples["expected_hash"],
                        "store": triples["actual_hash"], "diff": triples.get("diff", []) + sharing},
            "answers": {"passed": all(r["status"] == "pass" for r in replies), "questions": replies}}


# ---- the store and the record ------------------------------------------------------------

def connect(slot):
    return rs.FusekiStore(slot["data"], slot["query"], slot["update"])


def read_record(path):
    """The record and its bytes, or (None, None) when there is none yet."""
    try:
        raw = Path(path).read_bytes()
    except FileNotFoundError:
        return None, None
    except OSError as exc:
        raise rs.BadInput(f"cannot read {path}: {exc}") from None
    try:
        record = json.loads(raw)
        current = record["current"]
        fits = (record["record"] == RECORD and is_slot(current["urls"]) and is_text(current["slot"])
                and is_text(current["release"]["hash"]) and type(current["fresh_days"]) is int
                and datetime.fromisoformat(current["loaded_at"]).tzinfo and isinstance(current["answers"], list)
                and all({"question", "observed", "ordered", "asked"} <= set(r) for r in current["answers"])
                and isinstance(current["terms"], dict) and isinstance(record["apart"], list))
    except (ValueError, KeyError, TypeError, AttributeError):
        fits = False
    if not fits:
        raise rs.BadInput(f"{path} is not a delivery record")
    return record, raw


def look(current, wanted=None):
    """The state of the current copy, by the record alone, and why. wanted is a delivery to compare it with."""
    slot, why, ca = current["urls"], [], checker()
    try:
        same_data = (rs.dataset_hash(connect(slot).export()) == current["release"]["hash"]
                     and not shared_in_store(slot))
        if not same_data:
            why.append("the store no longer holds the recorded data")
        same_answers = True
        for r in current["answers"]:
            q, scoped = r["asked"], r["asked"]["scope"] == "named"
            rows = ask_store(slot, q["query"], [] if scoped else q["graphs"], q["graphs"] if scoped else [])
            seen = [[ca.show(ca.observed_key(row.get(Variable(v)))) for v in q["variables"]] for row in rows]
            unreadable = any(isinstance(t, Literal) and t.ill_typed for row in rows for t in row.values())
            if unreadable or rows_key(seen, r["ordered"]) != rows_key(r["observed"], r["ordered"]):
                same_answers = False
                why.append(f"{r['question']} has another answer than when the copy was loaded")
        reached = True
    except Exception as exc:   # the network, the store, or a reply that is no RDF
        reached = same_data = same_answers = False
        why = [f"the store did not answer: {type(exc).__name__}: {exc}"]
    age = (now() - datetime.fromisoformat(current["loaded_at"])).total_seconds() / 86400
    fresh_days = wanted.data["fresh_days"] if wanted else current["fresh_days"]
    other = [] if wanted is None else [
        what for what, differs in (("another release", wanted.release["hash"] != current["release"]["hash"]),
                                   ("other release files", wanted.release["files"] != current["release"]["files"]),
                                   ("other questions or terms", wanted.terms != current["terms"])) if differs]
    found = state(reached, same_data, same_answers, age, fresh_days, bool(other))
    if found == "stale":
        why.append(f"the delivery file names {' and '.join(other)}; load it" if other else
                   f"it was loaded {int(age)} days ago and counts as fresh for {fresh_days}")
    fallback = wanted.data["if_not_current"] if wanted else current["if_not_current"]
    return {"state": found, "why": why, "slot": current["slot"], "graphs": current["release"]["graphs"],
            "loaded_at": current["loaded_at"],
            "consumer": "use the store" if found == "current" else
            "read the release files instead" if fallback == "use-files" else "stop"}


def told(s):
    return [f"{s['state']}: slot {s['slot']}, {', '.join(s['graphs'])}, loaded {s['loaded_at']}",
            *(f"  {w}" for w in s["why"]), f"  consumer: {s['consumer']}"]


# ---- commands ----------------------------------------------------------------------------

def cmd_ask(args):
    delivery = Delivery(args.delivery, False)
    results = answers(delivery, delivery.dataset)
    print(f"release files: {', '.join(delivery.graphs)}, {delivery.release['quads']} quads, "
          f"hash {delivery.release['hash']}")
    return tell_answers(results), None


def tell_answers(results):
    for r in results:
        rows = [" ".join(map(str, row if isinstance(row, list) else [row])) for row in r["observed"] or []]
        reason = f" ({r['diagnostic']})" if r["diagnostic"] else ""
        print(f"  {r['status']} {r['question']}: {'; '.join(rows) or 'no rows'}{reason}")
    return all(r["status"] == "pass" for r in results)


def cmd_load(args, delivery=None):
    """Load a delivery. A caller that read and compared the files already gives what it read."""
    delivery = delivery or Delivery(args.delivery, True)
    if args.slot not in delivery.slots:
        raise rs.BadInput(f"{args.delivery} has no slot {args.slot}")
    if args.report:
        rs.refuse_aliases([args.report, delivery.record], delivery.inputs)
    slot = delivery.slots[args.slot]
    record, raw = read_record(delivery.record)
    current = record and record["current"]
    if current and set(current["urls"].values()) & set(slot.values()):
        raise rs.BadInput(f"slot {args.slot} is in use; load into another slot, or run status")
    print("answers from the release files:")
    if not tell_answers(answers(delivery, delivery.dataset)):
        print("REJECTED the release files themselves do not give the expected answers; the store was not touched")
        return False, None
    for path in (delivery.record, args.report):
        if path:
            can_write(path)
    report = {"report": "rdf-delivery-load/1", "slot": args.slot, "release": delivery.release, "accepted": False}
    try:
        held = connect(slot).export()
        if record and both(slot, record) not in record["apart"] and (args.apart or hold_other_data(held, record)):
            record["apart"].append(both(slot, record))
            raw = save(delivery.record, record, raw)   # now, because a load that fails later may destroy the proof
        fill(delivery, slot, args, record, held)
        report["checks"] = checks(delivery, connect(slot).export(), slot)
        for name, c in report["checks"].items():
            print(f"{'PASS' if c['passed'] else 'FAIL'} {name}")
            for line in c.get("diff", []) + [f"missing {g}" for g in c.get("missing", [])] + [
                    f"extra {g}" for g in c.get("extra", [])]:
                print(f"  {line}")
        print("answers from the store:")
        tell_answers(report["checks"]["answers"]["questions"])
        report["accepted"] = all(c["passed"] for c in report["checks"].values())
    except rs.BadInput:
        raise
    except Exception as exc:
        report["error"] = f"{type(exc).__name__}: {exc}"
        print(f"FAIL the load stopped: {report['error']}")
    if report["accepted"]:
        entry = {"slot": args.slot, "urls": slot, "consumer": delivery.data["consumer"], "release": delivery.release,
                 "loaded_at": now().isoformat(timespec="seconds"), "fresh_days": delivery.data["fresh_days"],
                 "if_not_current": delivery.data["if_not_current"], "terms": delivery.terms,
                 "answers": report["checks"]["answers"]["questions"]}
        try:
            save(delivery.record, {"record": RECORD, "current": entry, "apart": record["apart"] if record else []}, raw)
            print(f"DELIVERED slot {args.slot} is the current copy")
        except (rs.BadInput, OSError) as exc:
            report["accepted"], report["error"] = False, str(exc)
            print(f"FAIL nothing was switched: {exc}")
    if not report["accepted"]:
        print("REJECTED this load is not the current copy")
        if current:
            report["still_current"] = look(current)
            print("\n".join(["the copy in use before this load, checked again:", *told(report["still_current"])]))
        else:
            print("no copy is current")
    return report["accepted"], report


def can_write(path):
    """Refuse a file whose folder takes no new file, before any store is written to."""
    try:
        tempfile.TemporaryFile(dir=os.path.dirname(os.path.abspath(path))).close()
    except OSError as exc:
        raise rs.BadInput(f"cannot write {path}: {exc}") from None


def both(slot, record):
    return sorted([slot, record["current"]["urls"]], key=json.dumps)


def hold_other_data(held, record):
    """Whether the copy in use answers and holds other data than this. One dataset never holds two things at a time."""
    try:
        return rs.dataset_hash(held) != rs.dataset_hash(connect(record["current"]["urls"]).export())
    except Exception:   # the copy in use does not answer, so nothing is shown
        return False


def fill(delivery, slot, args, record, held):
    """Put the release into the slot, unless it is there already. Never write to a slot that may be the one in use."""
    if len(held) and rs.dataset_hash(held) == delivery.release["hash"] and not shared_in_store(slot):
        return
    if record and both(slot, record) not in record["apart"]:
        raise rs.BadInput(f"slot {args.slot} may be the dataset in use under another address: the copy in use holds "
                          "the same data or does not answer. It was not written to. If you are sure that it is another "
                          "dataset, run this again with --apart")
    if len(held):
        if not args.clear:
            raise rs.BadInput(f"slot {args.slot} holds {len(held)} quads of something else; empty it with --clear")
        connect(slot)._request(slot["update"], "POST", b"DROP ALL", {"Content-Type": "application/sparql-update"})
    connect(slot).publish(delivery.dataset)


def save(path, record, raw):
    """Write the record, unless another run changed it since it was read, and return its bytes."""
    if read_record(path)[1] != raw:
        raise rs.BadInput("another run changed the record")
    new = json.dumps(record, indent=2).encode()
    rs.write_atomically(path, new)
    return new


def cmd_status(args):
    record, _ = read_record(args.record)
    if record is None:
        raise rs.BadInput(f"there is no record at {args.record}")
    wanted = Delivery(args.contract, True) if args.contract else None
    if args.report:
        rs.refuse_aliases([args.report], [args.record, *(wanted.inputs if wanted else [])])
        can_write(args.report)
    found = look(record["current"], wanted)
    print("\n".join(told(found)))
    return found["state"] == "current", {"report": "rdf-delivery-status/1", **found}


def main(argv=None):
    p = argparse.ArgumentParser(prog="deliver.py", description=__doc__.split("\n")[0])
    sub = p.add_subparsers(dest="command", required=True)
    s = sub.add_parser("ask")
    s.add_argument("delivery")
    s = sub.add_parser("load")
    s.add_argument("delivery")
    s.add_argument("--slot", required=True)
    s.add_argument("--clear", action="store_true")
    s.add_argument("--apart", action="store_true")
    s.add_argument("--report")
    s = sub.add_parser("status")
    s.add_argument("record")
    s.add_argument("--contract")
    s.add_argument("--report")
    try:
        args = p.parse_args(argv)
    except SystemExit as exc:
        return 2 if exc.code else 0
    try:
        if getattr(args, "report", None) and os.path.lexists(args.report):
            raise rs.BadInput(f"{args.report} exists; a report is never replaced")
        passed, report = {"ask": cmd_ask, "load": cmd_load, "status": cmd_status}[args.command](args)
        if report and args.report:
            try:
                rs.write_atomically(args.report, (json.dumps(report, indent=2) + "\n").encode())
            except OSError as exc:
                print(f"FAIL the report was not written: {exc}. The outcome above stands.")
                return 1
        return 0 if passed else 1
    except (rs.BadInput, OSError, SyntaxError, ValueError) as exc:
        print(f"ERROR {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):   # the same bytes on every computer
        stream.reconfigure(encoding="utf-8", errors=stream.errors)
    sys.exit(main())
