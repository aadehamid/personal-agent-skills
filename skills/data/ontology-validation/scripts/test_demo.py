"""Tests for demo.py: one ontology alone, with a made-up demonstration, and with a live source.

Run from this folder:
    uv run --no-project --python=">=3.11" --with rdflib python -m unittest test_demo
"""
import contextlib
import gzip
import hashlib
import http.server
import io
import itertools
import json
import os
import shutil
import sqlite3
import sys
import tempfile
import threading
import unittest
import zipfile
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import demo  # noqa: E402

SPACE = "https://demo.example/short-delivery/"
MODEL = """@prefix : <https://purchasing.example/terms#> .
@prefix owl: <http://www.w3.org/2002/07/owl#> .
@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .
<https://purchasing.example/terms> a owl:Ontology .
:Order a owl:Class ; rdfs:label "Purchase order"@en .
:ordered a owl:DatatypeProperty ; rdfs:label "units ordered"@en .
:received a owl:DatatypeProperty ; rdfs:label "units received"@en .
"""
RECORDS = f"""@prefix : <https://purchasing.example/terms#> .
@prefix d: <{SPACE}> .
d:order-1 a :Order ; :ordered 10 ; :received 8 ; :note "Pallet of blue heron feeders" .
d:order-2 a :Order ; :ordered 5 .
d:order-3 a :Order ; :ordered 4 ; :received 4 ; :note "Purchase order" .
"""
DIFFERENCES = """PREFIX : <https://purchasing.example/terms#>
SELECT ?order ?difference WHERE { ?order :ordered ?o . OPTIONAL { ?order :received ?r } BIND(?o - ?r AS ?difference) }
"""
TERMS = """PREFIX owl: <http://www.w3.org/2002/07/owl#>
SELECT (COUNT(?s) AS ?described) WHERE { ?s a ?kind }
"""
COUNT = "PREFIX : <https://purchasing.example/terms#> SELECT (COUNT(?o) AS ?orders) WHERE { ?o a :Order }\n"
MISSING = """PREFIX : <https://purchasing.example/terms#>
SELECT ?order WHERE { ?order :ordered ?o FILTER NOT EXISTS { ?order :received ?r } }
"""
RULE = "A demonstration order is held when eight units arrive"
INTEGER = "http://www.w3.org/2001/XMLSchema#integer"


def sha(text):
    return hashlib.sha256(text.encode() if isinstance(text, str) else text).hexdigest()


class Case(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir, ignore_errors=True)
        for name, text in (("model.ttl", MODEL), ("differences.rq", DIFFERENCES), ("terms.rq", TERMS), ("count.rq", COUNT),
                           ("missing.rq", MISSING)):
            (self.dir / name).write_text(text)
        self.pack()
        self.session()

    def session(self, binding="[demo]\npack = 'pack'\n", name="session.toml", state="state", questions=None):
        text = f"session = 'ontology-session/1'\nmodel = ['model.ttl']\nstate = '{state}'\n"
        for q, reads in (questions or (("differences", "data"), ("missing", "data"), ("count", "data"), ("terms", "model"))):
            text += f"[[question]]\nid = '{q}'\nquery = '{q}.rq'\nreads = '{reads}'\n"
        (self.dir / name).write_text(text + binding)
        return name

    def pack(self, records=RECORDS, answer=2, model=None, folder="pack", space=SPACE):
        where = self.dir / folder
        where.mkdir(exist_ok=True)
        (where / "records.ttl").write_text(records)
        head = "multiplicity = 'multiset'\norder = 'any'\ncomparison = 'rdf-term'\ngraph_scope = 'default'\ninference = 'none'\n"
        (where / "missing.toml").write_text(
            f"contract = 'answer-set/1'\nquestion = 'missing'\nquery = 'missing.rq'\nvariables = ['order']\n{head}"
            f"expected = [['<{SPACE}order-2>']]\nbasis = 'The second order has no receipt.'\n")
        (where / "count.toml").write_text(
            f"contract = 'exact-answer/1'\nquestion = 'count'\nquery = 'count.rq'\nvariable = 'orders'\nexpected = "
            f"'\"{answer + 1}\"^^<{INTEGER}>'\nmultiplicity = 'exactly-one'\ncomparison = 'rdf-term'\ngraph_scope = 'default'\n"
            "inference = 'none'\nbasis = 'Three orders were made up.'\n")
        for q in ("missing.rq", "count.rq"):
            shutil.copy(self.dir / q, where / q)
        text = (f"demo = 'ontology-demo/1'\nid = 'short-delivery'\nversion = '1'\nscenario = 'Ten ordered, eight received'\n"
                f"namespace = '{space}'\nmodel_sha256 = '{model or demo.model_digest([self.dir / 'model.ttl'])}'\nrules = ['{RULE}']\n"
                f"[[file]]\npath = 'records.ttl'\nsha256 = '{sha(records)}'\n")
        for q in ("missing.rq", "count.rq"):
            text += f"[[query]]\npath = '{q}'\nsha256 = '{sha((where / q).read_bytes())}'\n"
        for c in ("missing.toml", "count.toml"):
            text += f"[[expect]]\npath = '{c}'\nsha256 = '{sha((where / c).read_bytes())}'\n"
        (where / "demo.toml").write_text(text)

    def run_(self, *args, code=0):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            got = demo.main([str(a) if i != 1 or args[0] == "scan" else str(self.dir / a) for i, a in enumerate(args)])
        self.assertEqual(got, code, out.getvalue() + err.getvalue())
        self.out = out.getvalue()
        return out.getvalue() + err.getvalue()

    def ask(self, question, *more, code=0, session="session.toml"):
        said = self.run_("ask", session, question, *more, code=code)
        return json.loads(self.out) if code == 0 else said

    def tree(self, *skip):
        return {str(p.relative_to(self.dir)): p.read_bytes() for p in self.dir.rglob("*") if p.is_file()
                and p.relative_to(self.dir).parts[0] not in skip}


class Switch(Case):
    def test_off_on_off_on_and_removed(self):
        before = self.tree()
        plain = self.ask("terms")
        self.assertEqual((plain["mode"], plain["label"], plain["rows"]), ("model-only", None, [[f'"4"^^<{INTEGER}>']]))
        self.assertIn("No operational data connected. This is not the answer zero.", self.ask("count", code=1))
        self.assertIn("switched off", self.ask("count", "--demo", code=1))
        answers = []
        for _ in range(2):
            self.assertIn("ON Synthetic demonstration: short-delivery 1", self.run_("on", "session.toml"))
            shown = self.ask("differences", "--demo")
            self.assertEqual((shown["mode"], shown["label"], shown["demo"]["version"]), ("demonstration", "Synthetic demonstration: short-delivery", "1"))
            self.assertEqual(sorted(map(str, shown["rows"])), sorted(map(str, [
                [f"<{SPACE}order-1>", f'"2"^^<{INTEGER}>'], [f"<{SPACE}order-2>", None], [f"<{SPACE}order-3>", f'"0"^^<{INTEGER}>']])))
            self.assertEqual(self.ask("missing", "--demo")["rows"], [[f"<{SPACE}order-2>"]])
            answers.append(sorted(map(str, shown["rows"])))
            self.assertIn("No operational data", self.ask("differences", code=1), "without --demo there is no demonstration")
            self.assertEqual(self.ask("terms", "--demo"), plain)
            self.assertIn("with --demo", self.run_("status", "session.toml"))
            self.run_("off", "session.toml")
            for question in ("differences", "missing", "count"):
                self.assertNotIn("order-", self.ask(question, "--demo", code=1))
            self.assertEqual(self.ask("terms"), plain)
            self.assertTrue((self.dir / "state/pack").is_dir())
        self.assertEqual(*answers)
        self.assertIn(f"\nmodel_sha256 {demo.model_digest([self.dir / 'model.ttl'])}\n", self.run_("status", "session.toml"))
        self.assertEqual(self.tree("state"), before)
        self.run_("on", "session.toml")
        self.run_("remove", "session.toml")
        self.assertEqual(self.tree(), before)
        self.assertFalse((self.dir / "state").exists())
        for command in ("off", "remove"):
            self.assertIn("OFF", self.run_(command, "session.toml"))
        self.assertEqual(self.tree(), before)

    def test_a_pack_for_another_model_is_refused(self):
        self.pack(model="0" * 64)
        self.assertIn("another version of the model", self.run_("on", "session.toml", code=1))
        self.assertFalse((self.dir / "state").exists())

    def test_a_model_that_changes_ends_the_demonstration(self):
        self.run_("on", "session.toml")
        (self.dir / "model.ttl").write_text(MODEL + ":Invoice a owl:Class .\n")
        self.assertIn("changed since", self.ask("count", "--demo", code=1))
        self.assertIn("changed since", self.run_("status", "session.toml", code=1))
        self.run_("off", "session.toml")
        self.assertIn("another version of the model", self.run_("on", "session.toml", code=1))

    def test_an_installed_pack_that_changes_is_refused(self):
        self.run_("on", "session.toml")
        (self.dir / "state/pack/records.ttl").write_text(RECORDS.replace("8", "9"))
        self.assertIn("damaged", self.ask("count", "--demo", code=1))
        (self.dir / "state/mode.json").write_text("{")
        self.assertIn("damaged", self.ask("count", "--demo", code=1))
        self.assertIn("No operational data", self.ask("count", code=1))

    def test_another_whole_pack_in_the_place_of_the_installed_one(self):
        self.run_("on", "session.toml")
        self.pack(RECORDS.replace("8", "7"))
        shutil.rmtree(self.dir / "state/pack")
        shutil.copytree(self.dir / "pack", self.dir / "state/pack")
        self.assertIn("changed since", self.ask("count", "--demo", code=1))

    def test_a_folder_that_the_tool_did_not_make_is_never_touched(self):
        (self.dir / "mine/pack").mkdir(parents=True)
        (self.dir / "mine/pack/work.txt").write_text("mine")
        (self.dir / "mine/mode.json").write_text("{}")
        (self.dir / "other").symlink_to(self.dir / "mine")
        before = self.tree()
        for state in ("mine", "other", "."):
            self.session(state=state)
            before["session.toml"] = (self.dir / "session.toml").read_bytes()
            for command in ("on", "off", "remove", "status"):
                with self.subTest(state=state, command=command):
                    self.run_(command, "session.toml", code=2)
                    self.assertEqual(self.tree(), before)

    def test_a_link_to_a_state_folder_is_not_followed(self):
        self.run_("on", "session.toml")
        (self.dir / "linked").symlink_to(self.dir / "state")
        self.session(state="linked", name="other.toml")
        for command in ("on", "off", "remove", "status"):
            self.assertIn("not made by this tool", self.run_(command, "other.toml", code=2))
        self.assertIn("with --demo", self.run_("status", "session.toml"))

    def test_a_pack_that_does_not_give_its_answers_stays_off(self):
        self.pack(answer=6)
        self.assertIn("count (wrong-value)", self.run_("on", "session.toml", code=1))
        self.assertIn("switched off", self.ask("count", "--demo", code=1))

    def test_a_failed_switch_leaves_the_demonstration_off(self):
        self.run_("on", "session.toml")
        self.pack(answer=6)
        self.run_("on", "session.toml", code=1)
        self.assertIn("switched off", self.ask("count", "--demo", code=1))

    def test_a_pack_for_another_query(self):
        (self.dir / "count.rq").write_text(COUNT + "# a new version\n")
        self.assertIn("another query of count", self.run_("on", "session.toml", code=1))

    def test_an_expected_answer_whose_query_the_pack_does_not_name(self):
        toml = self.dir / "pack/demo.toml"
        entry = f"[[query]]\npath = 'count.rq'\nsha256 = '{sha(COUNT)}'\n"
        self.assertIn(entry, toml.read_text())
        toml.write_text(toml.read_text().replace(entry, ""))
        self.assertIn("uses a query that the pack does not name", self.run_("on", "session.toml", code=2))
        self.assertIn("switched off", self.ask("count", "--demo", code=1))

    def test_a_question_the_session_does_not_have(self):
        self.session(questions=(("count", "data"),))
        self.assertIn("no question of this session", self.run_("on", "session.toml", code=2))

    def test_a_model_that_holds_something_of_the_pack(self):
        (self.dir / "model.ttl").write_text(MODEL + f"<{SPACE}order-9> a :Order .\n")
        self.pack()
        self.assertIn("model itself holds", self.run_("on", "session.toml", code=1))

    def test_an_export_is_new_and_labelled(self):
        self.run_("on", "session.toml")
        self.ask("count", "--demo", "--export", self.dir / "count.json")
        self.assertEqual(json.loads((self.dir / "count.json").read_text())["label"], "Synthetic demonstration: short-delivery")
        self.ask("terms", "--export", self.dir / "count.json", code=2)
        self.assertIn("Synthetic demonstration: short-delivery", (self.dir / "count.json").read_text())
        self.run_("off", "session.toml")
        self.ask("count", "--demo", "--export", self.dir / "off.json", code=1)
        self.assertFalse((self.dir / "off.json").exists())


class Packs(Case):
    def test_records_only(self):
        for more, words in ((":Order :note \"changed\" .", "not about an IRI"), ("[] a :Order .", "not about an IRI"),
                            ("d:X a <http://www.w3.org/2002/07/owl#Class> .", "defines a term"),
                            ("d:X a <http://www.w3.org/1999/02/22-rdf-syntax-ns#Property> .", "defines a term"),
                            ("d:X <http://www.w3.org/2000/01/rdf-schema#subClassOf> :Order .", "states a rule"),
                            ("d:X <http://www.w3.org/2002/07/owl#sameAs> :Order .", "states a rule")):
            with self.subTest(more):
                self.pack(RECORDS + more + "\n")
                self.assertIn(words, self.run_("on", "session.toml", code=2))
        self.pack("# nothing\n")
        self.assertIn("no record", self.run_("on", "session.toml", code=2))

    def test_data_in_a_named_graph(self):
        text = (self.dir / "pack/demo.toml").read_text()
        data = RECORDS.replace("d:order-3 a", "GRAPH d:g { d:order-9 a :Order }\nd:order-3 a")
        (self.dir / "pack/records.trig").write_text(data)
        (self.dir / "pack/demo.toml").write_text(text.replace("records.ttl", "records.trig").replace(sha(RECORDS), sha(data)))
        self.assertIn("must not name a graph", self.run_("on", "session.toml", code=2))

    def test_a_file_that_is_not_the_one_named(self):
        (self.dir / "pack/records.ttl").write_text(RECORDS + "\n")
        self.assertIn("file 1 is not the file", self.run_("on", "session.toml", code=2))

    def test_paths_stay_inside_the_pack(self):
        good = (self.dir / "pack/demo.toml").read_text()
        for path in ("../model.ttl", "/etc/hosts", "./records.ttl", "a\\\\b.ttl", "demo.toml"):
            with self.subTest(path):
                (self.dir / "pack/demo.toml").write_text(good.replace("path = 'records.ttl'", f'path = "{path}"'))
                self.assertIn("a file inside the pack", self.run_("on", "session.toml", code=2))
        (self.dir / "pack/demo.toml").write_text(good)
        (self.dir / "pack/records.ttl").rename(self.dir / "elsewhere.ttl")
        (self.dir / "pack/records.ttl").symlink_to(self.dir / "elsewhere.ttl")
        self.assertIn("is a link", self.run_("on", "session.toml", code=2))

    def test_files_that_are_not_valid(self):
        good, session = (self.dir / "pack/demo.toml").read_text(), (self.dir / "session.toml").read_text()
        for a, b in (("ontology-demo/1", "x"), ("version = '1'", "version = ''"), (SPACE, "https://demo.example"), ("scenario", "scene"),
                     ("rules = [", "rules = [''"), ("[[file]]", "[[files]]")):
            with self.subTest(b):
                (self.dir / "pack/demo.toml").write_text(good.replace(a, b, 1))
                self.run_("on", "session.toml", code=2)
        (self.dir / "pack/demo.toml").write_text(good)
        for a, b in (("ontology-session/1", "x"), ("'data'", "'both'"), ("id = 'missing'", "id = 'differences'"), ("'state'", "'.'"),
                     ("'state'", "'pack'"), ("'state'", "'pack/state'"), ("[demo]", "[live]\nquery_url = 'https://a.example/q'\n[demo]"), ("model = [", "model = ['model.ttl', ")):
            with self.subTest(b):
                (self.dir / "session.toml").write_text(session.replace(a, b, 1))
                self.run_("on", "session.toml", code=2)
        (self.dir / "session.toml").write_text(session.replace("id = 'terms'", "id = 'count'"))
        self.assertIn("used once", self.run_("on", "session.toml", code=2))

    def test_a_query_that_reaches_elsewhere(self):
        for body in ("SERVICE <http://127.0.0.1:9/q> { ?s ?p ?o }", "GRAPH ?g { ?s ?p ?o }"):
            (self.dir / "count.rq").write_text("SELECT * WHERE { " + body + " }")
            self.assertIn("another service", self.ask("count", code=2))


class Live(Case):
    def serve(self, status=200, body=None, location=None):
        test, self.asked = self, []

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                self.do_POST(200)

            def do_POST(self, status=status):
                test.asked.append(self.rfile.read(int(self.headers["Content-Length"] or 0)).decode())
                self.send_response(status)
                if location and status != 200:
                    self.send_header("Location", location)
                self.end_headers()
                self.wfile.write(body if body is not None else json.dumps({"head": {"vars": ["orders"]}, "results": {"bindings": [
                    {"orders": {"type": "literal", "datatype": INTEGER, "value": "41"}}]}}).encode())

            def log_message(self, *args):
                pass
        server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.session(f"[live]\nquery_url = 'http://127.0.0.1:{server.server_port}/q'\n", "live.toml")
        return server

    def test_a_live_source_answers(self):
        self.serve()
        out = self.ask("count", session="live.toml")
        self.assertEqual((out["mode"], out["label"], out["rows"]), ("connected", None, [[f'"41"^^<{INTEGER}>']]))
        self.assertNotIn("model_sha256", out, "nobody checked which version the store holds")
        self.assertEqual(self.ask("terms", session="live.toml")["mode"], "model-only")
        self.assertEqual(len(self.asked), 1)

    def test_a_live_source_that_fails_never_brings_the_demonstration(self):
        """The demo pack lies beside it, installed and switched on for another session in the same state folder."""
        self.run_("on", "session.toml")
        self.session("[live]\nquery_url = 'http://127.0.0.1:9/q'\n", "live.toml")
        said = self.ask("count", session="live.toml", code=1)
        self.assertIn("unavailable. No other data was used", said)
        self.assertNotIn("demo", said.lower())
        self.assertIn("no demonstration", self.ask("count", "--demo", session="live.toml", code=2))
        self.assertIn("names no demo pack", self.run_("on", "live.toml", code=2))
        for status, body, location in ((500, b"", None), (200, b"<html>", None), (200, b'{"head": {}, "boolean": true}', None),
                                       (302, None, "/elsewhere"), (303, None, "/elsewhere"), (200, b'{"head"', None)):
            with self.subTest(status=status, body=body):
                self.serve(status, body, location)
                self.assertIn("unavailable", self.ask("count", session="live.toml", code=1))

    def test_a_source_that_goes_away(self):
        server = self.serve()
        self.ask("count", session="live.toml")
        server.shutdown()
        server.server_close()
        self.assertIn("unavailable", self.ask("count", session="live.toml", code=1))

    def test_addresses(self):
        for url in ("http://store.example/q", "ftp://a.example/q", "https://user:pw@a.example/q", "https://user@a.example/q", "file:///etc/hosts", "https://", "x"):
            with self.subTest(url):
                self.session(f"[live]\nquery_url = '{url}'\n", "live.toml")
                self.assertNotIn("pw", self.run_("status", "live.toml", code=2))
        self.session("[live]\nquery_url = 'https://a.example/q'\n", "live.toml")
        self.assertIn("connected to https://a.example/q", self.run_("status", "live.toml"))

    def test_nothing_else_opens_a_connection(self):
        with mock.patch("socket.socket.connect", side_effect=AssertionError("NETWORK")):
            self.run_("on", "session.toml")
            self.ask("count", "--demo")
            self.run_("scan", self.dir / "pack", "--model", self.dir / "model.ttl", self.dir / "model.ttl")
            self.run_("remove", "session.toml")


class Scan(Case):
    def scan(self, *paths, code):
        return self.run_("scan", self.dir / "pack", "--model", self.dir / "model.ttl", *paths, code=code)

    def test_a_clean_release_and_a_marked_one(self):
        self.assertIn("NO TRACE of short-delivery 1 in 1 files", self.scan(self.dir / "model.ttl", code=0))
        self.assertIn("records.ttl: the namespace", self.scan(self.dir / "pack", code=1))

    def test_every_disguise_is_found(self):
        out = self.dir / "out"
        note = "Pallet of blue heron feeders"
        for n, (name, data, words) in enumerate((
                ("index.json", json.dumps({"iri": SPACE + "order-1"}).replace("/", "\\/"), "the namespace"),
                ("link.txt", "see https%3A%2F%2Fdemo.example%2Fshort-delivery%2Forder-1", "the namespace"),
                ("rule.md", "Held: a  demonstration ORDER is held\nwhen eight units arrive.", "a made-up rule"),
                ("label.csv", "synthetic demonstration: Short-Delivery,2", "the label"), ("note.txt", note.upper(), "a text of the pack"),
                ("note.json", json.dumps(note).replace("b", "\\u0062"), "a text of the pack"),
                ("split.ttl", "@prefix x: <https://demo.example/> . x:short-delivery\\/order-1 a x:Y .", "the namespace"),
                ("wide.bin", b"\0" + b"\0" + note.encode("utf-16-le"), "a text of the pack"),
                ("page.html", f"<p>{note.replace(' ', '&#32;')}</p>", "a text of the pack"),
                ("https___demo", "", None), ("synthetic demonstration: short-delivery.txt", "", "the label"),
                ("bad.ttl", note + " <", "a text of the pack"))):
            with self.subTest(name):
                shutil.rmtree(out, ignore_errors=True)
                out.mkdir()
                (out / name).write_bytes(data if isinstance(data, bytes) else data.encode())
                said = self.scan(out, code=1 if words else 0)
                self.assertIn(f"TRACE {name}: {words}" if words else "NO TRACE", said)

    def test_inside_a_zip_and_a_database(self):
        inner = io.BytesIO()
        with zipfile.ZipFile(inner, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr("deep/index.js", f"var x = '{SPACE}order-1'")
        with zipfile.ZipFile(self.dir / "release.zip", "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr("inner.zip", inner.getvalue())
        self.assertIn("release.zip!inner.zip!deep/index.js: the namespace", self.scan(self.dir / "release.zip", code=1))
        with contextlib.closing(sqlite3.connect(self.dir / "memory.db")) as db, db:
            db.execute("CREATE TABLE facts (text)")
            db.execute("INSERT INTO facts VALUES (?)", (RULE,))
        said = self.scan(self.dir / "memory.db", code=1)
        self.assertIn("memory.db: a made-up rule", said)
        self.assertIn("memory.db: UNREAD, not a text file", said)

    def test_what_cannot_be_read_is_not_clean(self):
        out = self.dir / "out"
        out.mkdir()
        (out / "a.gz").write_bytes(gzip.compress(SPACE.encode()))
        (out / "a.bz2").write_bytes(b"BZh91AY no zero byte in it")
        (out / "b.zip").write_bytes(b"PK\x03\x04broken")
        (out / "c.ttl").write_text("not turtle <")
        (out / "d").symlink_to(self.dir / "pack")
        (out / "e.txt").symlink_to(self.dir / "nowhere")
        (out / "f.pdf").write_bytes(b"%PDF-1.7")
        (out / "g.png").write_bytes(b"\x89PNG" + b"a" * 9000 + b"\0")
        said = self.scan(out, code=1)
        for name in ("a.gz", "a.bz2", "b.zip", "c.ttl", "d", "e.txt", "f.pdf", "g.png"):
            self.assertIn(f"TRACE {name}: UNREAD", said)
        self.assertIn("a.gz: UNREAD, compressed", said)
        self.assertIn("NOT CLEAN", said)
        self.run_("scan", self.dir / "pack", "--model", self.dir / "model.ttl", self.dir / "absent", code=2)
        (self.dir / "empty").mkdir()
        self.assertIn("in 0 files", self.scan(self.dir / "empty", code=1))

    def test_a_wide_text_file_is_read(self):
        (self.dir / "wide.txt").write_text("nothing to see", encoding="utf-16")
        self.scan(self.dir / "wide.txt", code=0)

    def test_a_text_that_the_model_has_too_is_no_trace(self):
        (self.dir / "report.txt").write_text("Purchase order. Label a synthetic demonstration as such.")
        self.scan(self.dir / "report.txt", code=0)

    def test_after_the_demonstration_only_its_export_shows_it(self):
        self.run_("on", "session.toml")
        self.ask("missing", "--demo", "--export", self.dir / "shown.json")
        self.run_("off", "session.toml")
        self.ask("terms", "--export", self.dir / "terms.json")
        self.assertIn("NO TRACE", self.scan(self.dir / "terms.json", self.dir / "model.ttl", code=0))
        self.assertIn("shown.json: the label", self.scan(self.dir / "shown.json", code=1))


def source_rule(reads_data: bool, live: bool, reached: bool, on: bool, asked: bool) -> str:
    """
    post: (__return__ == "demo") == (reads_data and not live and on and asked)
    post: (__return__ == "live") == (reads_data and live and reached)
    post: (__return__ == "unavailable") == (reads_data and live and not reached)
    post: (__return__ == "model") == (not reads_data)
    post: (__return__ in ("off", "nothing")) == (reads_data and not live and not (on and asked))
    """
    return demo.answered_from(reads_data, live, reached, on, asked)


class Rule(unittest.TestCase):
    def test_every_case(self):
        for reads, live, reached, on, asked in itertools.product((False, True), repeat=5):
            got = source_rule(reads, live, reached, on, asked)
            want = ("model" if not reads else ("live" if reached else "unavailable") if live else
                    ("demo" if on else "off") if asked else "nothing")
            self.assertEqual(got, want)


if __name__ == "__main__":
    unittest.main()
