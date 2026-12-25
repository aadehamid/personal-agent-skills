#!/usr/bin/env python3
"""Tests for deliver.py, on two datasets of a small SPARQL server in this process (pyoxigraph answers the requests).

Set RDF_STORE_LIVE_SLOTS to the base URLs of two empty Fuseki datasets that nothing else uses, with a space between
them, to run the class Delivers against them too. The run empties both.

Run: uv run --no-project --python=">=3.11" --with pyoxigraph --with rdflib python -m unittest test_deliver
"""
import contextlib
from datetime import datetime, timedelta, timezone
import http.server
import io
import itertools
import json
import os
from pathlib import Path
import shutil
import tempfile
import threading
import unittest
from unittest import mock
import urllib.parse
import urllib.request

import pyoxigraph as ox

import deliver
import rdfstore as rs

INTEGER = "http://www.w3.org/2001/XMLSchema#integer"
LENDING, FINES = "https://e.org/lending/{}", "https://e.org/fines/{}"
STATES = ("current", "stale", "damaged", "unavailable")
PREFIXES = """@prefix owl: <http://www.w3.org/2002/07/owl#> .
@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .
@prefix e: <https://e.org/> .
"""


class Handler(http.server.BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def reply(self, code, body=b"", kind="text/plain"):
        self.send_response(code)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def handle_one(self):
        url = urllib.parse.urlsplit(self.path)
        _, slot, service = url.path.split("/")
        store, body = self.server.stores[slot], self.rfile.read(int(self.headers.get("Content-Length") or 0)).decode()
        self.server.seen.append((slot, service))
        asked = sum(s == slot for s, _ in self.server.seen)
        broken = self.server.broken and self.server.broken(slot, service, asked)
        if broken == "part" and service == "update" and " ;\n" in body:
            store.update(" ;\n".join(body.split(" ;\n")[:2]))   # the first graph arrives and the second does not
            return self.reply(500)
        if broken == "before":
            return self.reply(500)
        if service == "data":
            graph = urllib.parse.parse_qs(url.query, keep_blank_values=True).get("graph")
            name = ox.NamedNode(graph[0]) if graph else ox.DefaultGraph()
            out = 200, rs.nt_bytes(ox.Dataset(store), name), "application/n-triples"
        elif service == "update":
            store.update(body)
            if self.server.after_update:
                self.server.after_update(store, body)
            out = (204,)
        else:
            q = urllib.parse.parse_qs(body)
            graphs = {k: [ox.NamedNode(g) for g in q.get(p, [])] for k, p in
                      (("default_graph", "default-graph-uri"), ("named_graphs", "named-graph-uri"))}
            scope = graphs if any(graphs.values()) else {}
            found = store.query(q["query"][0], **scope).serialize(format=ox.QueryResultsFormat.JSON)
            if self.server.answer and scope:
                found = self.server.answer(found)
            out = 200, found, "application/sparql-results+json"
        self.reply(500) if broken == "after" else self.reply(*out)

    do_GET = do_POST = handle_one


class Base(unittest.TestCase):
    live = None

    def setUp(self):
        self.dir, self.numbers = Path(tempfile.mkdtemp()), itertools.count()
        self.addCleanup(shutil.rmtree, self.dir)
        if self.live:
            self.bases = dict(zip("ab", self.live))
            for base in self.live:
                self.update(base, "DROP ALL")
        else:
            self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
            self.server.stores, self.server.seen = {"a": ox.Store(), "b": ox.Store()}, []
            self.server.broken = self.server.after_update = self.server.answer = None
            threading.Thread(target=self.server.serve_forever, daemon=True).start()
            self.addCleanup(self.server.server_close)
            self.addCleanup(self.server.shutdown)
            self.bases = {s: f"http://127.0.0.1:{self.server.server_address[1]}/{s}" for s in "ab"}
        self.write("q.rq", "SELECT ?d WHERE { <https://e.org/Loan> <https://e.org/maxDays> ?d }")
        self.release("1.0.0", 21)
        self.release("1.1.0", 28)

    @staticmethod
    def update(base, text):
        urllib.request.urlopen(urllib.request.Request(base + "/update", text.encode(), {
            "Content-Type": "application/sparql-update"})).read()

    def write(self, name, text):
        (self.dir / name).write_text(text, encoding="utf-8", newline="\n")

    def release(self, version, days, **changes):
        """The files of one release, its question and its delivery file."""
        per_day = "0.50" if self.live else "0.5"   # Fuseki keeps 0.50; the store in this process rewrites it as 0.5
        self.write(f"lending-{version}.ttl", PREFIXES + f"""
<https://e.org/lending> a owl:Ontology ; owl:versionIRI <{LENDING.format(version)}> .
e:Loan a owl:Class ; rdfs:label "Loan"@en, "Prêt"@fr ; e:maxDays {days} ; e:clause [ rdfs:label "Return" ] .
""")
        self.write(f"fines-{version}.ttl", PREFIXES + f"""
<https://e.org/fines> a owl:Ontology ; owl:versionIRI <{FINES.format(version)}> .
e:Fine a owl:Class ; rdfs:label "Fine"@en ; e:perDay {per_day} ; e:clause [ rdfs:label "Waiver" ] .
""")
        self.write(f"days-{version}.toml", f"""contract = "exact-answer/1"
question = "CQ1"
query = "q.rq"
variable = "d"
expected = '"{days}"^^<{INTEGER}>'
multiplicity = "exactly-one"
comparison = "rdf-term"
graph_scope = "default"
inference = "none"
basis = "Lending rules"
""")
        self.delivery(version, **changes)

    def delivery(self, version, slots=True, **changes):
        data = {"delivery": "rdf-delivery/1", "consumer": "Lending desk",
                "files": [f"lending-{version}.ttl", f"fines-{version}.ttl"], "questions": [f"days-{version}.toml"],
                "fresh_days": 30, "if_not_current": "stop", "record": "current.json", **changes}
        if not slots:
            del data["record"]
        text = "".join(f"{k} = {json.dumps(v)}\n" for k, v in data.items() if v is not None)
        for s, base in self.bases.items() if slots else ():
            text += f"[slots.{s}]\n" + "".join(f'{k} = "{base}/{k}"\n' for k in ("data", "query", "update"))
        self.write(f"delivery-{version}.toml", text)

    def run_tool(self, *args):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            code = deliver.main([str(a) for a in args])
        return code, out.getvalue()

    def load(self, version, slot, *more):
        """(exit code, output, report) of a load."""
        report = self.dir / f"report-{next(self.numbers)}.json"
        code, out = self.run_tool("load", self.dir / f"delivery-{version}.toml", "--slot", slot, "--report", report,
                                  *more)
        return code, out, json.loads(report.read_text(encoding="utf-8")) if report.exists() else None

    def status(self, *more):
        code, out = self.run_tool("status", self.dir / "current.json", *more)
        return code, next((s for s in STATES if f"{s}: slot " in out), None), out

    def current(self):
        path = self.dir / "current.json"
        if not path.exists():
            return None
        c = json.loads(path.read_text(encoding="utf-8"))["current"]
        return c["slot"], c["release"]["graphs"]

    def held(self, slot):
        base = self.bases[slot]
        return rs.FusekiStore(base + "/data", base + "/query", base + "/update").export()

    def spoil(self, change):
        """After the release is written, the store holds what change leaves of it."""
        publish = rs.FusekiStore.publish

        def lossy(store, dataset):
            publish(store, dataset)
            self.update(store.update_url.removesuffix("/update"), change)
        return mock.patch.object(rs.FusekiStore, "publish", lossy)

    def deliver_first(self):
        code, out, _ = self.load("1.0.0", "a")
        self.assertEqual(code, 0, out)


OLD = ("a", [FINES.format("1.0.0"), LENDING.format("1.0.0")])
NEW = ("b", [FINES.format("1.1.0"), LENDING.format("1.1.0")])


class Delivers(Base):
    """What a consumer gets from a store. Runs on the server in this process, and on Fuseki in LiveFuseki."""

    def test_a_release_comes_back_whole_and_answers_its_questions(self):
        code, out, report = self.load("1.0.0", "a")
        self.assertEqual((code, self.current()), (0, OLD), out)
        self.assertEqual({k: c["passed"] for k, c in report["checks"].items()},
                         dict.fromkeys(("graphs", "datatypes", "triples", "answers"), True))
        self.assertEqual(report["checks"]["answers"]["questions"][0]["observed"], [f'"21"^^<{INTEGER}>'])
        self.assertEqual(self.status()[:2], (0, "current"))

    def test_a_lost_graph_is_rejected_though_the_answer_is_right(self):
        self.deliver_first()
        with self.spoil(f"DROP GRAPH <{FINES.format('1.1.0')}>"):
            code, out, report = self.load("1.1.0", "b")
        self.assertEqual({k: c["passed"] for k, c in report["checks"].items()},
                         {"graphs": False, "datatypes": False, "triples": False, "answers": True}, out)
        self.assertEqual(report["checks"]["graphs"]["missing"], [FINES.format("1.1.0")])
        self.assertEqual((code, report["accepted"], self.current()), (1, False, OLD))
        self.assertEqual(report["still_current"]["state"], "current")
        self.assertEqual(self.status()[:2], (0, "current"))
        code, out, _ = self.load("1.1.0", "b")
        self.assertEqual((code, self.current()), (2, OLD), out)
        self.assertIn("--clear", out)
        code, out, _ = self.load("1.1.0", "b", "--clear")
        self.assertEqual((code, self.current()), (0, NEW), out)

    def test_each_kind_of_loss_is_named_by_its_own_check(self):
        def swap(old, new):
            graph, loan = LENDING.format("1.1.0"), "<https://e.org/Loan>"
            return (f"DELETE DATA {{ GRAPH <{graph}> {{ {loan} {old} }} }} ; "
                    f"INSERT DATA {{ GRAPH <{graph}> {{ {loan} {new} }} }}")
        label, days = "<http://www.w3.org/2000/01/rdf-schema#label>", "<https://e.org/maxDays>"
        added = {"graphs", "triples", "datatypes"}
        for change, failed in (
                (swap(f'{label} "Loan"@en', f'{label} "Lone"@en'), {"triples"}),
                (swap(f'{label} "Loan"@en', f'{label} "Loan"'), {"triples", "datatypes"}),
                (swap(f'{label} "Loan"@en', f'{label} "Loan"@de'), {"triples", "datatypes"}),
                (swap(f"{days} 28", f"{days} 29"), {"triples", "answers"}),
                ("INSERT DATA { GRAPH <https://e.org/left> { <e:s> <e:p> <e:o> } }", added),
                ("INSERT DATA { <e:s> <e:p> <e:o> }", added)):
            with self.subTest(change=change), self.spoil(change):
                code, out, report = self.load("1.1.0", "b", "--clear")
                self.assertEqual((code, {k for k, c in report["checks"].items() if not c["passed"]}), (1, failed), out)
                self.assertIsNone(self.current())
                self.assertEqual(len(report["checks"]["graphs"]["extra"]), int(failed == added))

    def test_an_earlier_release_comes_back_without_a_write(self):
        self.deliver_first()
        self.assertEqual(self.load("1.1.0", "b")[0], 0)
        with mock.patch.object(rs.FusekiStore, "publish", side_effect=AssertionError):
            code, out, _ = self.load("1.0.0", "a")
        self.assertEqual((code, self.current()), (0, OLD), out)

    def test_the_same_release_can_be_loaded_again_and_again_to_refresh_it(self):
        self.deliver_first()
        for slot in "bab":
            code, out, _ = self.load("1.0.0", slot)
            self.assertEqual((code, self.current()[0]), (0, slot), out)
        code, out, _ = self.load("1.1.0", "a", "--clear")
        self.assertEqual((code, self.current()), (0, ("a", NEW[1])), out)

    def test_the_copy_in_use_is_never_written_to(self):
        self.deliver_first()
        for version in ("1.0.0", "1.1.0"):
            code, out, _ = self.load(version, "a", "--clear")
            self.assertEqual((code, self.current()), (2, OLD), out)
        self.assertEqual(self.status()[:2], (0, "current"))

    def test_a_copy_that_was_changed_or_emptied_is_damaged(self):
        self.deliver_first()
        for change in ("INSERT DATA { GRAPH <https://e.org/x> { <e:s> <e:p> 1 } }", "DROP ALL"):
            self.update(self.bases["a"], change)
            self.assertEqual(self.status()[:2], (1, "damaged"))
        self.assertIn("CQ1 has another answer", self.status()[2])
        self.assertEqual(self.load("1.0.0", "a")[0], 2)   # even an emptied copy in use is not written to
        self.assertEqual(self.load("1.0.0", "b")[0], 2)   # nothing shows that an empty slot is not this empty copy
        self.assertEqual(self.load("1.0.0", "b", "--apart")[0], 0)
        self.assertEqual(self.status()[:2], (0, "current"))

    def test_a_question_reads_the_graphs_that_its_contract_lists(self):
        self.write("g.rq", "SELECT ?g ?l WHERE { GRAPH ?g { ?c a <http://www.w3.org/2002/07/owl#Class> ; "
                           "<http://www.w3.org/2000/01/rdf-schema#label> ?l } }")
        for listed, rows, code in ((("fines",), ["fines"], 0), (("fines", "lending"), ["fines"], 1)):
            graphs = json.dumps([f"<https://e.org/{x}/1.0.0>" for x in listed])
            expected = json.dumps([[f"<https://e.org/{x}/1.0.0>", '"Fine"@en'] for x in rows])
            self.write("set.toml", "\n".join((
                'contract = "answer-set/1"', 'question = "CQ2"', 'query = "g.rq"', 'variables = ["g", "l"]',
                f"expected = {expected}",
                'multiplicity = "multiset"', 'order = "any"', 'comparison = "rdf-term"', 'graph_scope = "named"',
                f"graphs = {graphs}", 'inference = "none"', 'basis = "Rules"')))
            self.delivery("1.0.0", questions=["days-1.0.0.toml", "set.toml"])
            with self.subTest(listed=listed):
                got, out, _ = self.load("1.0.0", "a")
                self.assertEqual(got, code, out)
                if not code:
                    self.assertEqual(self.status()[:2], (0, "current"))
                    self.update(self.bases["a"], f"DROP GRAPH <{FINES.format('1.0.0')}>")
                    code, out = self.run_tool("status", self.dir / "current.json")
                    self.assertIn("CQ2 has another answer", out)   # not one from the graph that is still there
                    os.unlink(self.dir / "current.json")
                    self.update(self.bases["a"], "DROP ALL")


@unittest.skipUnless(os.environ.get("RDF_STORE_LIVE_SLOTS"), "set RDF_STORE_LIVE_SLOTS to two Fuseki dataset URLs")
class LiveFuseki(Delivers):
    live = os.environ.get("RDF_STORE_LIVE_SLOTS", "").split()


class Failures(Base):
    def test_whichever_request_fails_the_consumer_keeps_a_whole_copy(self):
        """Each request of the second load fails once: before the store acts, after it, or with one graph loaded."""
        self.deliver_first()
        self.assertEqual(self.load("1.1.0", "b")[0], 0)
        total = sum(s == "b" for s, _ in self.server.seen)
        writes = [n for n, (_, service) in enumerate((x for x in self.server.seen if x[0] == "b"), 1)
                  if service == "update"]
        self.assertEqual(len(writes), 1)
        self.assertGreater(total, 8)
        record = self.dir / "current.json"
        for n, when in [*itertools.product(range(1, total + 1), ("before", "after")), (writes[0], "part")]:
            with self.subTest(request=n, when=when):
                self.server.stores.update(a=ox.Store(), b=ox.Store())
                record.unlink()
                self.deliver_first()
                self.server.seen.clear()
                self.server.broken = lambda slot, service, asked: when if (slot, asked) == ("b", n) else None
                code, out, report = self.load("1.1.0", "b")
                self.server.broken = None
                self.assertEqual((code, self.current(), report["accepted"]), (1, OLD, False), out)
                self.assertEqual(report["still_current"]["state"], "current")
                if when == "part":
                    self.assertEqual(rs.named_graphs(self.held("b")), [FINES.format("1.1.0")])
                self.assertEqual(self.load("1.1.0", "b", "--clear")[0], 0)
                self.assertEqual(self.current(), NEW)

    def test_a_whole_copy_with_a_wrong_answer_is_rejected(self):
        self.deliver_first()
        self.server.answer = lambda found: found.replace(b'"28"', b'"27"')
        code, out, report = self.load("1.1.0", "b")
        self.assertEqual({k for k, c in report["checks"].items() if not c["passed"]}, {"answers"}, out)
        self.assertEqual((code, self.current()), (1, OLD))
        self.server.answer = lambda found: found.replace(b'"21"', b'"20"')
        self.assertEqual(self.status()[:2], (1, "damaged"))

    def test_a_store_that_does_not_answer_is_unavailable(self):
        self.deliver_first()
        self.server.broken = lambda *_: "before"
        self.assertEqual(self.status()[:2], (1, "unavailable"))
        self.server.broken = lambda slot, *_: "before" if slot == "a" else None
        self.assertEqual(self.load("1.1.0", "b", "--apart")[0], 0)

    def test_a_slot_that_is_the_dataset_in_use_under_another_name_is_not_emptied(self):
        self.deliver_first()
        self.server.stores["b"] = self.server.stores["a"]
        code, out, _ = self.load("1.1.0", "b", "--clear")
        self.assertEqual((code, self.current()), (2, OLD), out)
        self.assertIn("may be the dataset in use", out)
        self.assertEqual(self.status()[:2], (0, "current"))
        self.server.broken = lambda slot, *_: "before" if slot == "a" else None
        code, out, _ = self.load("1.1.0", "b", "--clear")
        self.server.broken = None
        self.assertEqual((code, self.current()), (2, OLD), out)
        self.assertEqual(self.status()[:2], (0, "current"))

    def test_an_emptied_dataset_in_use_is_not_written_to_under_another_name(self):
        self.deliver_first()
        self.server.stores["a"] = self.server.stores["b"]   # one dataset with two addresses, and its data was lost
        code, out, _ = self.load("1.1.0", "b", "--clear")
        self.assertEqual((code, len(self.held("b")), self.current()), (2, 0, OLD), out)
        self.assertIn("--apart", out)

    def test_the_operator_can_say_that_a_slot_is_another_dataset(self):
        self.deliver_first()
        self.server.broken = lambda slot, *_: "before" if slot == "a" else None
        self.assertEqual(self.load("1.1.0", "b")[0], 2)
        code, out, _ = self.load("1.1.0", "b", "--apart")
        self.assertEqual((code, self.current()), (0, NEW), out)

    def test_a_failed_refresh_keeps_the_proof_that_the_slots_are_two_datasets(self):
        self.deliver_first()
        self.server.broken = lambda slot, service, _: "after" if (slot, service) == ("b", "update") else None
        self.assertEqual(self.load("1.0.0", "b")[0], 1)
        self.server.broken = None
        self.assertEqual(self.load("1.0.0", "b")[0], 0)
        code, out, _ = self.load("1.1.0", "a", "--clear")
        self.assertEqual((code, self.current()), (0, ("a", NEW[1])), out)

    def test_a_question_whose_graph_was_lost_is_not_answered_from_another_graph(self):
        self.write("g.rq", "SELECT ?l WHERE { GRAPH ?g { ?c a <http://www.w3.org/2002/07/owl#Class> ; "
                           "<http://www.w3.org/2000/01/rdf-schema#label> ?l } }")
        self.write("set.toml", "\n".join((
            'contract = "answer-set/1"', 'question = "CQ2"', 'query = "g.rq"', 'variables = ["l"]',
            """expected = [['"Fine"@en']]""", 'multiplicity = "multiset"', 'order = "any"', 'comparison = "rdf-term"',
            'graph_scope = "named"', f'graphs = ["<{FINES.format("1.0.0")}>"]', 'inference = "none"',
            'basis = "Rules"')))
        self.delivery("1.0.0", questions=["set.toml"])
        self.server.after_update = lambda store, _: store.remove_graph(ox.NamedNode(FINES.format("1.0.0")))
        code, out, report = self.load("1.0.0", "a")
        answer = report["checks"]["answers"]["questions"][0]
        self.assertEqual((code, answer["observed"], answer["asked"]["graphs"]), (1, [], [FINES.format("1.0.0")]), out)

    def test_a_check_that_cannot_be_made_fails_alone(self):
        self.deliver_first()
        self.assertEqual(self.load("1.1.0", "b")[0], 0)
        total = sum(s == "b" for s, _ in self.server.seen)
        self.server.stores.update(a=ox.Store(), b=ox.Store())
        (self.dir / "current.json").unlink()
        self.deliver_first()
        self.server.seen.clear()
        # the question about blank nodes is the last request of a load
        self.server.broken = lambda slot, service, asked: "before" if (slot, asked) == ("b", total) else None
        code, out, report = self.load("1.1.0", "b")
        self.assertEqual(code, 1, out)
        self.assertEqual({k: c["passed"] for k, c in report["checks"].items()},
                         {"graphs": True, "datatypes": True, "triples": False, "answers": True})
        self.assertIn("did not say whether two graphs share a blank node", out)

    def test_a_blank_node_that_the_store_shares_between_graphs_is_a_loss(self):
        def merge(store, _):
            a, b = (next(q for q in store.quads_for_pattern(None, ox.NamedNode("https://e.org/clause"), None,
                                                            ox.NamedNode(g))) for g in NEW[1])
            for q in list(store.quads_for_pattern(b.object, None, None)):
                store.remove(q)
                store.add(ox.Quad(a.object, q.predicate, q.object, q.graph_name))
            store.remove(b)
            store.add(ox.Quad(b.subject, b.predicate, a.object, b.graph_name))
        self.deliver_first()
        self.server.after_update = merge
        code, out, report = self.load("1.1.0", "b")
        self.assertEqual({k for k, c in report["checks"].items() if not c["passed"]}, {"triples"}, out)
        self.assertEqual((code, self.current()), (1, OLD))
        self.assertIn("1 blank nodes are shared by two graphs", out)
        self.server.after_update = None
        code, out, _ = self.load("1.1.0", "b", "--clear")
        self.assertEqual(code, 0, out)
        merge(self.server.stores["b"], None)
        self.assertEqual(self.status()[:2], (1, "damaged"))

    def test_a_value_that_does_not_fit_its_datatype_is_no_recorded_answer(self):
        self.write("q.rq", "SELECT ?d WHERE { <https://e.org/Loan> <https://e.org/open> ?d }")
        self.write("lending-1.0.0.ttl", (self.dir / "lending-1.0.0.ttl").read_text(encoding="utf-8")
                   + "e:Loan e:open false .")
        path = self.dir / "days-1.0.0.toml"
        path.write_text(path.read_text(encoding="utf-8").replace(f'"21"^^<{INTEGER}>',
                                                 '"false"^^<http://www.w3.org/2001/XMLSchema#boolean>'), encoding="utf-8", newline="\n")
        self.deliver_first()
        self.server.answer = lambda found: found.replace(b'"false"', b'"yes"')
        self.assertEqual(self.status()[:2], (1, "damaged"))

    def test_a_file_that_cannot_be_written_stops_the_load_before_any_write(self):
        self.deliver_first()
        self.server.seen.clear()
        code, out = self.run_tool("load", self.dir / "delivery-1.1.0.toml", "--slot", "b",
                                  "--report", self.dir / "none/report.json")
        self.assertEqual((code, self.server.seen, self.current()), (2, [], OLD), out)

    def test_a_record_that_cannot_be_written_leaves_the_earlier_copy_current(self):
        write = rs.write_atomically
        for fails_on in (b'"apart": [', b'"slot": "b"'):   # the proof before the load, or the switch after it
            with self.subTest(fails_on=fails_on):
                self.server.stores.update(a=ox.Store(), b=ox.Store())
                (self.dir / "current.json").unlink(missing_ok=True)
                self.deliver_first()

                def full(path, data):
                    if str(path).endswith("current.json") and fails_on in data:
                        raise OSError("disk full")
                    write(path, data)
                with mock.patch.object(rs, "write_atomically", full):
                    code, out, report = self.load("1.1.0", "b")
                self.assertEqual((code, report["accepted"], self.current()), (1, False, OLD), out)
                self.assertEqual(report["still_current"]["state"], "current")
                self.assertEqual(len(self.held("b")) > 0, fails_on != b'"apart": [')

    def test_a_report_that_cannot_be_written_does_not_hide_the_outcome(self):
        with mock.patch.object(rs, "write_atomically", side_effect=[None, OSError("disk full")]):
            code, out, _ = self.load("1.0.0", "a")
        self.assertEqual(code, 1)
        self.assertIn("DELIVERED", out)
        self.assertIn("the report was not written", out)

    def test_a_record_that_another_run_changed_is_left_as_it_is(self):
        self.deliver_first()
        record, checks = self.dir / "current.json", deliver.checks

        def meanwhile(*args):
            record.write_text(record.read_text(encoding="utf-8") + "\n", encoding="utf-8", newline="\n")
            return checks(*args)
        with mock.patch.object(deliver, "checks", meanwhile):
            code, out, _ = self.load("1.1.0", "b")
        self.assertEqual((code, self.current()), (1, OLD), out)
        self.assertIn("another run changed the record", out)

    def test_a_release_that_does_not_answer_its_own_questions_reaches_no_store(self):
        shutil.copy(self.dir / "days-1.1.0.toml", self.dir / "days-1.0.0.toml")
        code, out, _ = self.load("1.0.0", "a")
        self.assertEqual((code, self.server.seen, self.current()), (1, [], None), out)


    def test_the_copy_in_use_is_looked_at_again_after_a_failed_load(self):
        self.deliver_first()
        self.server.stores["a"].update("DROP ALL")
        self.server.broken = lambda slot, service, _: "before" if (slot, service) == ("b", "update") else None
        self.assertEqual(self.load("1.1.0", "b", "--apart")[2]["still_current"]["state"], "damaged")

    def test_the_order_of_an_answer_counts_when_the_question_asks_for_one(self):
        self.write("l.rq", "SELECT ?l WHERE { <https://e.org/Loan> <http://www.w3.org/2000/01/rdf-schema#label> ?l } "
                           "ORDER BY LANG(?l)")

        def turned(found):
            data = json.loads(found)
            data["results"]["bindings"].reverse()
            return json.dumps(data).encode()
        for order, state in (("as-listed", "damaged"), ("any", "current")):
            with self.subTest(order=order):
                self.server.stores["a"], self.server.answer = ox.Store(), None
                (self.dir / "current.json").unlink(missing_ok=True)
                self.write("labels.toml", "\n".join((
                    'contract = "answer-set/1"', 'question = "CQ3"', 'query = "l.rq"', 'variables = ["l"]',
                    """expected = [['"Loan"@en'], ['"Prêt"@fr']]""", 'multiplicity = "multiset"', f'order = "{order}"',
                    'comparison = "rdf-term"', 'graph_scope = "default"', 'inference = "none"', 'basis = "Rules"')))
                self.delivery("1.0.0", questions=["labels.toml"])
                self.deliver_first()
                self.server.answer = turned
                self.assertEqual(self.status()[1], state)


class Freshness(Base):
    def test_a_copy_is_stale_after_its_days_or_after_a_new_release(self):
        self.deliver_first()
        later = datetime.now(timezone.utc)
        for days, state in ((0, "current"), (29.9, "current"), (30.1, "stale"), (-1, "stale")):
            with self.subTest(days=days), mock.patch.object(deliver, "now", return_value=later + timedelta(days=days)):
                self.assertEqual(self.status()[1], state)
        self.assertEqual(self.status("--contract", self.dir / "delivery-1.0.0.toml")[:2], (0, "current"))
        code, state, out = self.status("--contract", self.dir / "delivery-1.1.0.toml")
        self.assertEqual((code, state), (1, "stale"))
        self.assertIn("names another release", out)

    def test_a_copy_is_stale_when_the_delivery_file_asks_for_something_else(self):
        self.deliver_first()
        delivery, question = self.dir / "delivery-1.0.0.toml", self.dir / "days-1.0.0.toml"
        for path, old, new in ((delivery, "fresh_days = 30", "fresh_days = 2"), (delivery, '"stop"', '"use-files"'),
                               (delivery, "Lending desk", "Another desk"), (question, "Lending rules", "Other rules"),
                               (question, '"21"', '"99"'), (self.dir / "q.rq", "?d }", "?d  }")):
            with self.subTest(new=new):
                before = path.read_text(encoding="utf-8")
                path.write_text(before.replace(old, new), encoding="utf-8", newline="\n")
                code, state, out = self.status("--contract", delivery)
                path.write_text(before, encoding="utf-8", newline="\n")
                self.assertEqual((code, state), (1, "stale"), out)
                self.assertIn("other questions or terms", out)
                self.assertIn("read the release files" if new == '"use-files"' else "consumer: stop", out)

    def test_a_copy_is_stale_when_a_release_file_was_packed_again(self):
        self.deliver_first()
        path = self.dir / "lending-1.0.0.ttl"
        path.write_text(path.read_text(encoding="utf-8") + "# packed again\n", encoding="utf-8", newline="\n")
        code, state, out = self.status("--contract", self.dir / "delivery-1.0.0.toml")
        self.assertEqual((code, state), (1, "stale"), out)
        self.assertIn("other release files", out)

    def test_the_consumer_is_told_what_its_contract_allows(self):
        for allowed, told in (("stop", "consumer: stop"), ("use-files", "consumer: read the release files instead")):
            with self.subTest(allowed=allowed):
                (self.dir / "current.json").unlink(missing_ok=True)
                self.server.stores["a"] = ox.Store()
                self.delivery("1.0.0", if_not_current=allowed)
                self.deliver_first()
                self.assertIn("consumer: use the store", self.status()[2])
                self.server.stores["a"] = ox.Store()
                self.assertIn(told, self.status()[2])

    def test_the_record_names_the_release_and_needs_no_other_file(self):
        self.deliver_first()
        current = json.loads((self.dir / "current.json").read_text(encoding="utf-8"))["current"]
        self.assertEqual([f["sha256"] for f in current["release"]["files"]],
                         [deliver.digest(self.dir / f"{n}-1.0.0.ttl") for n in ("lending", "fines")])
        self.assertEqual([f["graphs"] for f in current["release"]["files"]], [[OLD[1][1]], [OLD[1][0]]])
        for f in self.dir.iterdir():
            if f.name != "current.json":
                f.unlink()
        self.assertEqual(self.status()[:2], (0, "current"))


class FilesOnly(Base):
    def test_the_files_answer_without_a_store(self):
        self.delivery("1.0.0", slots=False)
        with mock.patch("urllib.request.urlopen", side_effect=AssertionError):
            code, out = self.run_tool("ask", self.dir / "delivery-1.0.0.toml")
        self.assertEqual(code, 0, out)
        self.assertIn(f'pass CQ1: "21"^^<{INTEGER}>', out)
        shutil.copy(self.dir / "days-1.1.0.toml", self.dir / "days-1.0.0.toml")
        code, out = self.run_tool("ask", self.dir / "delivery-1.0.0.toml")
        self.assertEqual(code, 1)
        self.assertIn("fail CQ1", out)


class Input(Base):
    def test_a_field_that_does_not_fit_is_refused_before_any_request(self):
        for change in ({"delivery": "rdf-delivery/2"}, {"consumer": " "}, {"files": []}, {"files": "x"},
                       {"files": ["lending-1.0.0.ttl"] * 2}, {"questions": []}, {"questions": ["none.toml"]},
                       {"files": ["none.ttl"]}, {"fresh_days": 0}, {"fresh_days": True}, {"fresh_days": None},
                       {"if_not_current": "guess"}, {"record": None}, {"extra": 1}):
            with self.subTest(change=change):
                self.delivery("1.0.0", **change)
                self.assertEqual((self.load("1.0.0", "a")[0], self.server.seen), (2, []))
        self.delivery("1.0.0")
        path = self.dir / "delivery-1.0.0.toml"
        good = path.read_text(encoding="utf-8")
        for old, new in (("/b/", "/a/"), ("http://", "ftp://"), ("http://", "http://user:word@"),
                         ("[slots.a]\n", "[slots.a]\nmore = \"x\"\n")):
            with self.subTest(new=new):
                path.write_text(good.replace(old, new), encoding="utf-8", newline="\n")
                self.assertEqual((self.load("1.0.0", "a")[0], self.server.seen), (2, []))
        path.write_text(good, encoding="utf-8", newline="\n")
        self.assertEqual(self.load("1.0.0", "c")[0], 2)

    def test_a_release_file_that_changes_while_it_is_read_is_refused(self):
        pack = rs.pack

        def later(*args):
            self.write("fines-1.0.0.ttl", (self.dir / "fines-1.0.0.ttl").read_text(encoding="utf-8") + "\n")
            return pack(*args)
        with mock.patch.object(rs, "pack", later):
            self.assertEqual((self.load("1.0.0", "a")[0], self.server.seen), (2, []))

    def test_a_query_that_changes_after_the_delivery_was_read_is_not_asked(self):
        delivery = deliver.Delivery(self.dir / "delivery-1.0.0.toml", True)
        self.write("q.rq", (self.dir / "q.rq").read_text(encoding="utf-8") + "# another word\n")
        with self.assertRaisesRegex(deliver.rs.BadInput, "changed after the delivery was read"):
            deliver.answers(delivery, delivery.dataset)

    def test_the_terms_name_the_contract_that_was_parsed(self):
        ca, path = deliver.checker(), self.dir / "days-1.0.0.toml"
        read, good = ca.read_contract, path.read_text(encoding="utf-8")

        def later(name):   # the file is put back as soon as it was parsed
            found = read(name)
            path.write_text(good, encoding="utf-8", newline="\n")
            return found
        path.write_text(good.replace("Lending rules", "Other rules"), encoding="utf-8", newline="\n")
        with mock.patch.object(ca, "read_contract", later):
            delivery = deliver.Delivery(self.dir / "delivery-1.0.0.toml", True)
        self.assertEqual(delivery.terms["questions"][0], delivery.questions[0][3])
        self.assertNotEqual(delivery.terms["questions"][0], deliver.digest(path))

    def test_a_blank_node_in_two_graphs_is_refused_before_any_request(self):
        self.write("two.nq", "_:x <e:p> <e:o> <e:g1> .\n_:x <e:p> <e:o> <e:g2> .\n")
        self.delivery("1.0.0", files=["two.nq"])
        self.assertEqual((self.load("1.0.0", "a")[0], self.server.seen), (2, []))

    def test_a_release_file_without_statements_is_refused(self):
        for name in ("empty.ttl", "empty.nq"):
            self.write(name, "# nothing\n")
            self.delivery("1.0.0", files=["lending-1.0.0.ttl", name])
            with open(self.dir / "delivery-1.0.0.toml", "a", encoding="utf-8", newline="\n") as f:
                f.write('[graphs]\n"empty.ttl" = "https://e.org/empty"\n' if name == "empty.ttl" else "")
            self.assertEqual((self.load("1.0.0", "a")[0], self.server.seen), (2, []))

    def test_a_file_without_a_version_takes_its_graph_name_from_the_delivery(self):
        self.write("shapes.ttl", "<https://e.org/S> a <https://e.org/Shape> .")
        self.delivery("1.0.0", files=["lending-1.0.0.ttl", "shapes.ttl"])
        self.assertEqual(self.load("1.0.0", "a")[0], 2)
        with open(self.dir / "delivery-1.0.0.toml", "a", encoding="utf-8", newline="\n") as f:
            f.write('[graphs]\n"shapes.ttl" = "https://e.org/shapes"\n')
        self.assertEqual(self.load("1.0.0", "a")[0], 0)
        self.assertEqual(self.current(), ("a", [LENDING.format("1.0.0"), "https://e.org/shapes"]))

    def test_a_file_that_is_no_record_is_refused(self):
        self.assertEqual(self.status()[0], 2)
        self.deliver_first()
        record = self.dir / "current.json"
        good = json.loads(record.read_text(encoding="utf-8"))
        for spoil in (lambda c: c.pop("release"), lambda c: c.update(urls={}), lambda c: c.update(answers=[{}]),
                      lambda c: c.pop("terms"), lambda c: c.update(loaded_at="2026-12-22T10:00:00"),
                      lambda c: c.update(fresh_days="30")):
            bad = json.loads(json.dumps(good))
            spoil(bad["current"])
            record.write_text(json.dumps(bad), encoding="utf-8", newline="\n")
            self.assertEqual(self.status()[0], 2)
            self.assertEqual(self.load("1.1.0", "b")[0], 2)
        for text in ("", "[]", "{}", '{"record": "other", "current": {}}'):
            record.write_text(text, encoding="utf-8", newline="\n")
            self.assertEqual(self.status()[0], 2)

    def test_a_report_replaces_nothing(self):
        self.write("earlier.json", "{}")
        for name in ("earlier.json", "lending-1.0.0.ttl", "current.json", "days-1.0.0.toml"):
            before = (self.dir / name).read_text(encoding="utf-8") if (self.dir / name).exists() else None
            code, _ = self.run_tool("load", self.dir / "delivery-1.0.0.toml", "--slot", "a",
                                    "--report", self.dir / name)
            self.assertEqual((code, self.server.seen), (2, []))
            self.assertEqual((self.dir / name).read_text(encoding="utf-8") if before else None, before)

    def test_the_template_is_a_sound_delivery_file(self):
        text = (Path(deliver.__file__).parents[1] / "templates/delivery.toml").read_text(encoding="utf-8")
        self.write("delivery-1.0.0.toml", text.replace("lending.ttl", "lending-1.0.0.ttl")
                   .replace("max-loan-days.toml", "days-1.0.0.toml"))
        self.assertEqual(sorted(deliver.Delivery(self.dir / "delivery-1.0.0.toml", True).slots), ["a", "b"])


def state_rule(reached: bool, same_data: bool, same_answers: bool, age: int, fresh: int, superseded: bool) -> str:
    """
    pre: fresh > 0
    post: (__return__ == "current") == (reached and same_data and same_answers and not superseded and 0 <= age <= fresh)
    post: (__return__ == "unavailable") == (not reached)
    post: (__return__ == "damaged") == (reached and not (same_data and same_answers))
    """
    return deliver.state(reached, same_data, same_answers, age, fresh, superseded)


if __name__ == "__main__":
    unittest.main()
