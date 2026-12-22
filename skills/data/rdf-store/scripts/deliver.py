#!/usr/bin/env python3
"""Deliver an RDF release to one consumer: load it beside the copy in use, and switch only to a copy that passes.

Run: uv run --no-project --with pyoxigraph --with rdflib python deliver.py <command> ...

  ask <delivery.toml>
      Answer the consumer's questions from the release files. This needs no store.
  load <delivery.toml> --slot <name> [--clear] [--report <new.json>]
      Load the release into a slot that is not in use, check the slot, and make it the current copy if every check
      passes. A slot that already holds this exact release is checked and not written, which is also the way back to
      an earlier release. A slot that holds anything else is emptied only with --clear.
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
  triples    the same RDFC-1.0 hash (references/no-loss.md), over everything the store holds
  answers    the store itself gives the expected answer to each question
A right answer therefore never excuses a lost graph, and a complete copy never excuses a wrong answer. A question with
graph_scope "default" reads the release's graphs merged; one with "named" reads the graphs that its contract lists.

The record names the current copy: its slot, its release (each file's SHA-256 and graph, and the dataset's hash), when
it was loaded, and the answers the store gave. It changes only after all four checks pass, in one rename. After a
failed load it still names the copy it named before, and that copy is checked again. status compares the store with
the record and reports one state:
  current      the data and the answers are the recorded ones, and the copy is fresh
  stale        they are, but the copy is older than fresh_days, or --contract names another release
  damaged      the data or an answer is no longer the recorded one
  unavailable  the store did not answer

Exit 0: the release was delivered, the copy is current, or every answer is as expected. Exit 1: it was not, or is not.
Exit 2: an input is wrong; the store was not written to.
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
import tomllib
import urllib.parse

import pyoxigraph as ox
from rdflib import Dataset, Graph, Variable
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
        self.release = {"files": [{"name": f, "sha256": d} for f, d in zip(data["files"], before)],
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
    for path, fields, expected, sha in delivery.questions:
        scoped, asked = fields.get("graph_scope") == "named", {}

        def ask(graph, query, variables):
            graphs = sorted(ca.named_graphs(graph)) if scoped else delivery.graphs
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


def checks(delivery, held, slot):
    """The four checks of what a slot holds, each made whatever the others find."""
    want, have = set(delivery.graphs), {g for g, _, _ in kinds(held)}
    a, b = kinds(delivery.dataset), kinds(held)
    _, triples = rs.compare(delivery.dataset, held, delivery.lines)
    replies = answers(delivery, held, slot)
    return {"graphs": {"passed": want == have, "missing": sorted(want - have), "extra": sorted(have - want)},
            "datatypes": {"passed": a == b, "differ": [
                {"graph": g, "predicate": p, "kind": k, "release": a[g, p, k], "store": b[g, p, k]}
                for g, p, k in sorted(a.keys() | b.keys()) if a[g, p, k] != b[g, p, k]]},
            "triples": {"passed": triples["hashes_equal"], "release": triples["expected_hash"],
                        "store": triples["actual_hash"], "diff": triples.get("diff", [])},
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
                and all({"question", "observed", "ordered", "asked"} <= set(r) for r in current["answers"]))
    except (ValueError, KeyError, TypeError, AttributeError):
        fits = False
    if not fits:
        raise rs.BadInput(f"{path} is not a delivery record")
    return record, raw


def look(current, superseded):
    """The state of the current copy, by the record alone, and why."""
    slot, why, ca = current["urls"], [], checker()
    try:
        same_data = rs.dataset_hash(connect(slot).export()) == current["release"]["hash"]
        if not same_data:
            why.append("the store no longer holds the recorded data")
        same_answers = True
        for r in current["answers"]:
            q, scoped = r["asked"], r["asked"]["scope"] == "named"
            rows = ask_store(slot, q["query"], [] if scoped else q["graphs"], q["graphs"] if scoped else [])
            seen = [[ca.show(ca.observed_key(row.get(Variable(v)))) for v in q["variables"]] for row in rows]
            if rows_key(seen, r["ordered"]) != rows_key(r["observed"], r["ordered"]):
                same_answers = False
                why.append(f"{r['question']} has another answer than when the copy was loaded")
        reached = True
    except Exception as exc:   # the network, the store, or a reply that is no RDF
        reached = same_data = same_answers = False
        why = [f"the store did not answer: {type(exc).__name__}: {exc}"]
    age = (now() - datetime.fromisoformat(current["loaded_at"])).total_seconds() / 86400
    found = state(reached, same_data, same_answers, age, current["fresh_days"], superseded)
    if found == "stale":
        why.append("the delivery file names another release" if superseded else
                   f"it was loaded {int(age)} days ago and counts as fresh for {current['fresh_days']}")
    return {"state": found, "why": why, "slot": current["slot"], "graphs": current["release"]["graphs"],
            "loaded_at": current["loaded_at"],
            "consumer": "use the store" if found == "current" else
            "read the release files instead" if current["if_not_current"] == "use-files" else "stop"}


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


def cmd_load(args):
    delivery = Delivery(args.delivery, True)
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
    report = {"report": "rdf-delivery-load/1", "slot": args.slot, "release": delivery.release, "accepted": False}
    try:
        fill(delivery, slot, args, current)
        held = connect(slot).export()
        report["checks"] = checks(delivery, held, slot)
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
                 "if_not_current": delivery.data["if_not_current"],
                 "answers": report["checks"]["answers"]["questions"]}
        if read_record(delivery.record)[1] != raw:
            report["accepted"], report["error"] = False, "another run changed the record"
            print("FAIL another run changed the record; nothing was switched")
        else:
            rs.write_atomically(delivery.record, json.dumps({"record": RECORD, "current": entry}, indent=2).encode())
            print(f"DELIVERED slot {args.slot} is the current copy")
    if not report["accepted"]:
        print("REJECTED this load is not the current copy")
        if current:
            report["still_current"] = look(current, False)
            print("\n".join(["the copy in use before this load, checked again:", *told(report["still_current"])]))
        else:
            print("no copy is current")
    return report["accepted"], report


def live_hash(current):
    """The hash of what the slot in use holds now, or None when it does not answer."""
    try:
        return rs.dataset_hash(connect(current["urls"]).export())
    except Exception:   # an unreachable copy serves nobody, so there is nothing to protect
        return None


def fill(delivery, slot, args, current):
    """Put the release into the slot, unless it is there already. Never empty a slot that may be the one in use."""
    held = connect(slot).export()
    if len(held):
        found = rs.dataset_hash(held)
        if found == delivery.release["hash"]:
            return
        if current and found == live_hash(current):
            raise rs.BadInput(f"slot {args.slot} holds the same data as the copy in use, so both may be one dataset; "
                              "it was not written to")
        if not args.clear:
            raise rs.BadInput(f"slot {args.slot} holds {len(held)} quads of something else; empty it with --clear")
        connect(slot)._request(slot["update"], "POST", b"DROP ALL", {"Content-Type": "application/sparql-update"})
    connect(slot).publish(delivery.dataset)


def cmd_status(args):
    record, _ = read_record(args.record)
    if record is None:
        raise rs.BadInput(f"there is no record at {args.record}")
    superseded = False
    if args.contract:
        superseded = Delivery(args.contract, True).release["hash"] != record["current"]["release"]["hash"]
    if args.report:
        rs.refuse_aliases([args.report], [args.record, *([args.contract] if args.contract else [])])
    found = look(record["current"], superseded)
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
            rs.write_atomically(args.report, (json.dumps(report, indent=2) + "\n").encode())
        return 0 if passed else 1
    except (rs.BadInput, OSError, SyntaxError, ValueError) as exc:
        print(f"ERROR {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
