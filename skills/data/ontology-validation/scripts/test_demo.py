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
import subprocess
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
d:order-2 a :Order ; :ordered 5 ; :note "Entrepôt Nord-Est" .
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


DRIVE = ("C:records.ttl", "C:/records.ttl", "1:records.ttl")   # a drive leaves the folder without "/" or "..", and is refused on every host


def sha(text):
    return hashlib.sha256(text.encode() if isinstance(text, str) else text).hexdigest()


class Case(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir, ignore_errors=True)
        for name, text in (("model.ttl", MODEL), ("differences.rq", DIFFERENCES), ("terms.rq", TERMS), ("count.rq", COUNT),
                           ("missing.rq", MISSING)):
            (self.dir / name).write_text(text, encoding="utf-8", newline="\n")
        self.pack()
        self.session()

    def session(self, binding="[demo]\npack = 'pack'\n", name="session.toml", questions=None, model="'model.ttl'"):
        text = f"session = 'ontology-session/1'\nmodel = [{model}]\n"
        for q, reads in (questions or (("differences", "data"), ("missing", "data"), ("count", "data"), ("terms", "model"))):
            text += f"[[question]]\nid = '{q}'\nquery = '{q}.rq'\nreads = '{reads}'\n"
        (self.dir / name).write_text(text + binding, encoding="utf-8", newline="\n")
        return name

    def pack(self, records=RECORDS, answer=2, model=None, folder="pack", space=SPACE):
        where = self.dir / folder
        where.mkdir(exist_ok=True)
        (where / "records.ttl").write_text(records, encoding="utf-8", newline="\n")
        head = "multiplicity = 'multiset'\norder = 'any'\ncomparison = 'rdf-term'\ngraph_scope = 'default'\ninference = 'none'\n"
        (where / "missing.toml").write_text(
            f"contract = 'answer-set/1'\nquestion = 'missing'\nquery = 'missing.rq'\nvariables = ['order']\n{head}"
            f"expected = [['<{SPACE}order-2>']]\nbasis = 'The second order has no receipt.'\n", encoding="utf-8", newline="\n")
        (where / "count.toml").write_text(
            f"contract = 'exact-answer/1'\nquestion = 'count'\nquery = 'count.rq'\nvariable = 'orders'\nexpected = "
            f"'\"{answer + 1}\"^^<{INTEGER}>'\nmultiplicity = 'exactly-one'\ncomparison = 'rdf-term'\ngraph_scope = 'default'\n"
            "inference = 'none'\nbasis = 'Three orders were made up.'\n", encoding="utf-8", newline="\n")
        for q in ("missing.rq", "count.rq"):
            shutil.copy(self.dir / q, where / q)
        text = (f"demo = 'ontology-demo/1'\nid = 'short-delivery'\nversion = '1'\nscenario = 'Ten ordered, eight received'\n"
                f"namespace = '{space}'\nmodel_sha256 = '{model or demo.Model([self.dir / 'model.ttl']).sha256}'\nrules = ['{RULE}']\n"
                f"[[file]]\npath = 'records.ttl'\nsha256 = '{sha(records)}'\n")
        for q in ("missing.rq", "count.rq"):
            text += f"[[query]]\npath = '{q}'\nsha256 = '{sha((where / q).read_bytes())}'\n"
        for c in ("missing.toml", "count.toml"):
            text += f"[[expect]]\npath = '{c}'\nsha256 = '{sha((where / c).read_bytes())}'\n"
        (where / "demo.toml").write_text(text, encoding="utf-8", newline="\n")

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

    def tree(self):
        return {p.relative_to(self.dir).as_posix(): p.read_bytes() if p.is_file() else None for p in self.dir.rglob("*")}


class Switch(Case):
    def test_off_on_off_on_off_and_removed(self):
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
            self.assertEqual(shown["rows"], [
                [f"<{SPACE}order-1>", f'"2"^^<{INTEGER}>'], [f"<{SPACE}order-2>", None], [f"<{SPACE}order-3>", f'"0"^^<{INTEGER}>']])
            self.assertEqual(self.ask("missing", "--demo")["rows"], [[f"<{SPACE}order-2>"]])
            answers.append(shown)
            self.assertIn("No operational data", self.ask("differences", code=1), "without --demo there is no demonstration")
            self.assertEqual(self.ask("terms", "--demo"), plain)
            self.assertIn("with --demo", self.run_("status", "session.toml"))
            self.run_("off", "session.toml")
            for question in ("differences", "missing", "count"):
                self.assertNotIn("order-", self.ask(question, "--demo", code=1))
            self.assertEqual(self.ask("terms"), plain)
            self.assertEqual(self.tree(), before)
        self.assertEqual(*answers)
        self.assertIn(f"\nmodel_sha256 {demo.Model([self.dir / 'model.ttl']).sha256}\n", self.run_("status", "session.toml"))
        self.run_("on", "session.toml")
        self.assertEqual(set(self.tree()) - set(before), {"session.toml.demo-on"})
        shutil.rmtree(self.dir / "pack")
        self.assertIn("cannot be used", self.ask("count", "--demo", code=1))
        self.assertEqual(self.ask("terms"), plain)
        for _ in range(2):
            self.assertIn("OFF", self.run_("off", "session.toml"))
            self.assertIn("switched off", self.ask("count", "--demo", code=1))
            self.assertEqual(self.ask("terms"), plain)
        self.assertEqual(self.tree(), {k: v for k, v in before.items() if not k.startswith("pack")})

    def test_a_pack_for_another_model_is_refused(self):
        self.pack(model="0" * 64)
        self.assertIn("another version of the model", self.run_("on", "session.toml", code=1))
        self.assertFalse((self.dir / "session.toml.demo-on").exists())

    def test_a_model_that_changes_ends_the_demonstration(self):
        self.run_("on", "session.toml")
        (self.dir / "model.ttl").write_text(MODEL + ":Invoice a owl:Class .\n", encoding="utf-8", newline="\n")
        self.assertIn("run on again", self.ask("count", "--demo", code=1))
        self.assertIn("run on again", self.run_("status", "session.toml", code=1))
        self.run_("off", "session.toml")
        self.assertIn("another version of the model", self.run_("on", "session.toml", code=1))

    def test_a_model_question_needs_no_pack(self):
        self.run_("on", "session.toml")
        plain = self.ask("terms")
        (self.dir / "pack/records.ttl").write_text("broken <", encoding="utf-8", newline="\n")
        self.assertEqual(self.ask("terms", "--demo"), plain)

    def test_the_order_that_a_query_asks_for_is_kept(self):
        self.run_("on", "session.toml")
        (self.dir / "differences.rq").write_text(DIFFERENCES + "ORDER BY DESC(?order)", encoding="utf-8", newline="\n")
        self.assertEqual([row[0][-2] for row in self.ask("differences", "--demo")["rows"]], ["3", "2", "1"])

    def test_a_pack_that_changes_is_refused(self):
        self.run_("on", "session.toml")
        (self.dir / "pack/records.ttl").write_text(RECORDS.replace("8", "9"), encoding="utf-8", newline="\n")
        self.assertIn("not the file that demo.toml names", self.ask("count", "--demo", code=1))
        self.pack(RECORDS.replace("8", "9"))
        self.assertIn("run on again", self.ask("count", "--demo", code=1))
        self.assertIn("No operational data", self.ask("count", code=1))
        self.run_("on", "session.toml")
        self.ask("count", "--demo")

    def test_a_query_that_changes_ends_the_demonstration(self):
        self.run_("on", "session.toml")
        (self.dir / "count.rq").write_text(COUNT.replace("?o a :Order", "?o :received ?r"), encoding="utf-8", newline="\n")
        self.assertIn("another query of count", self.ask("count", "--demo", code=1))
        self.assertIn("another query of count", self.ask("differences", "--demo", code=1))

    def test_a_query_that_changes_while_the_question_is_answered(self):
        """Saved for a moment by a colleague: what runs is what was checked."""
        self.run_("on", "session.toml")
        changed, real = COUNT.replace("?o a :Order", "?o :received ?r"), demo.ca.read_query
        for first, second in ((changed, COUNT), (COUNT, changed)):
            (self.dir / "count.rq").write_text(first, encoding="utf-8", newline="\n")

            def read_query(path, variables):
                out = real(path, variables)
                if Path(path).parent == self.dir:
                    (self.dir / "count.rq").write_text(second, encoding="utf-8", newline="\n")
                return out
            with mock.patch.object(demo.ca, "read_query", read_query):
                if first == COUNT:
                    self.assertEqual(self.ask("count", "--demo")["rows"], [[f'"3"^^<{INTEGER}>']])
                else:
                    self.assertIn("another query of count", self.ask("count", "--demo", code=1))

    def test_a_question_without_an_expected_answer_is_asked_as_it_is_now(self):
        self.run_("on", "session.toml")
        (self.dir / "differences.rq").write_text(COUNT, encoding="utf-8", newline="\n")
        self.assertEqual(self.ask("differences", "--demo")["rows"], [[f'"3"^^<{INTEGER}>']])

    def test_a_file_that_appears_while_the_pack_is_checked_is_kept(self):
        switch, real = self.dir / "session.toml.demo-on", demo.check
        for text, words in (("my notes", "not a switch"), (None, "somebody else")):
            def check(*args):
                switch.write_text(text or "x", encoding="utf-8", newline="\n")
                return real(*args)
            state = demo.Session.state if text else lambda session: None
            with self.subTest(text), mock.patch.object(demo, "check", check), mock.patch.object(demo.Session, "state", state):
                self.assertIn(words, self.run_("on", "session.toml", code=2))
            self.assertEqual(switch.read_text(encoding="utf-8"), text or "x")
            switch.unlink()

    def test_a_switch_that_was_interrupted(self):
        before = self.tree()
        for command in ("on", "off"):
            (self.dir / "session.toml.demo-on").write_bytes(b"")
            self.assertIn("run on again", self.ask("count", "--demo", code=1))
            self.run_(command, "session.toml")
        self.assertEqual(self.tree(), before)
        with mock.patch.object(demo.json, "dumps", side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
            self.run_("on", "session.toml")
        self.assertLessEqual(set(self.tree()) - set(before), {"session.toml.demo-on"})

    def test_off_without_the_model(self):
        self.run_("on", "session.toml")
        (self.dir / "model.ttl").unlink()
        self.assertIn("OFF, model only\ncannot read the model", self.run_("off", "session.toml"))
        self.assertFalse((self.dir / "session.toml.demo-on").exists())

    def test_blank_nodes_have_the_same_names_in_every_export(self):
        (self.dir / "model.ttl").write_text(MODEL + ":Order rdfs:subClassOf [ a owl:Restriction ], [ a owl:Class ] .\n", encoding="utf-8", newline="\n")
        (self.dir / "differences.rq").write_text("SELECT ?s ?o WHERE { ?s ?p ?o }", encoding="utf-8", newline="\n")
        self.pack()
        self.run_("on", "session.toml")
        first = self.ask("differences", "--demo")
        self.assertIn("_:b1", str(first))
        for _ in range(4):
            self.assertEqual(self.ask("differences", "--demo"), first)

    def test_blank_nodes_of_two_files(self):
        for name in ("a.ttl", "b.ttl"):
            (self.dir / name).write_text(MODEL + "".join(f"[] rdfs:label '{name}{i}' .\n" for i in range(3)), encoding="utf-8", newline="\n")
        self.session(model="'a.ttl', 'b.ttl'", questions=(("differences", "model"),))
        (self.dir / "differences.rq").write_text("SELECT ?s ?o WHERE { ?s <http://www.w3.org/2000/01/rdf-schema#label> ?o "
                                                 "FILTER isBlank(?s) }", encoding="utf-8", newline="\n")
        self.assertEqual({json.dumps(self.ask("differences")["rows"]) for _ in range(12)},
                         {json.dumps([[f"_:b{k * 3 + i + 1}", f'"{name}{i}"'] for k, name in enumerate(("a.ttl", "b.ttl"))
                                      for i in range(3)])})

    def test_rows_that_the_query_leaves_open_are_the_same_every_time(self):
        """Ties after ORDER BY, and which rows LIMIT keeps, each in a process of its own."""
        more = "".join(f":C{i} a owl:Class ; rdfs:subClassOf [ rdfs:label 'x{i}' ] .\n" for i in range(30))
        (self.dir / "model.ttl").write_text(MODEL + more, encoding="utf-8", newline="\n")
        for query in ("SELECT ?s ?k WHERE { ?s a ?k } ORDER BY ?k", "SELECT * WHERE { ?s ?p ?o } ORDER BY ?p",
                      "SELECT ?s ?p ?o WHERE { ?s ?p ?o } LIMIT 9", "SELECT ?s ?o WHERE { ?s rdfs:label ?o } LIMIT 9"):
            query = "PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#> " + query
            (self.dir / "differences.rq").write_text(query, encoding="utf-8", newline="\n")
            self.pack()
            self.run_("on", "session.toml")
            said = {subprocess.run([sys.executable, "-W", "ignore", demo.__file__, "ask", str(self.dir / "session.toml"),
                                    "differences", "--demo"], capture_output=True, check=True,
                                   env={**os.environ, "PYTHONHASHSEED": str(seed)}).stdout for seed in range(1, 5)}
            self.assertEqual(len(said), 1, query)

    def test_two_sessions_have_their_own_demonstration(self):
        self.pack(RECORDS.replace("8", "7"), folder="other")
        self.session("[demo]\npack = 'other'\n", "other.toml")
        self.run_("on", "session.toml")
        self.assertIn("switched off", self.ask("differences", "--demo", session="other.toml", code=1))
        self.run_("on", "other.toml")
        for session, answer in (("session.toml", 2), ("other.toml", 3)):
            self.assertIn([f"<{SPACE}order-1>", f'"{answer}"^^<{INTEGER}>'], self.ask("differences", "--demo", session=session)["rows"])
        self.run_("off", "session.toml")
        self.ask("count", "--demo", session="other.toml")

    def test_the_answer_comes_from_the_records_that_were_checked(self):
        """The pack is replaced by another whole one while a question is answered."""
        self.run_("on", "session.toml")
        real = demo.check

        def check(*args):
            graph = real(*args)
            self.pack(RECORDS.replace("8", "7"))
            return graph
        with mock.patch.object(demo, "check", check):
            out = self.ask("differences", "--demo")
        self.assertIn([f"<{SPACE}order-1>", f'"2"^^<{INTEGER}>'], out["rows"])

    def test_a_contract_that_changes_while_it_is_read(self):
        with mock.patch.object(demo.ca, "read_contract", lambda path, real=demo.ca.read_contract: (*real(path)[:2], "0" * 64)):
            self.assertIn("changed while it was read", self.run_("on", "session.toml", code=1))
        real = demo.ca.evaluate
        with mock.patch.object(demo.ca, "evaluate", lambda *args: {**real(*args), "query_sha256": "0" * 64}):
            self.assertIn("changed while it was read", self.run_("on", "session.toml", code=1))

    def test_a_model_of_two_files_wherever_they_lie(self):
        (self.dir / "more").mkdir()
        more = self.dir / "more/extra.ttl"
        more.write_text(MODEL.replace("Purchase order", "Order form"), encoding="utf-8", newline="\n")
        self.session(model="'model.ttl', 'more/extra.ttl'")
        self.pack(model=demo.Model([more, self.dir / "model.ttl"]).sha256)
        self.run_("on", "session.toml")
        self.ask("count", "--demo")
        more.write_text("<extra> a <https://purchasing.example/terms#Order> .", encoding="utf-8", newline="\n")
        self.pack(model=demo.Model([more, self.dir / "model.ttl"]).sha256)
        self.assertIn("not written in full", self.run_("on", "session.toml", code=2))
        (self.dir / "model.jsonld").write_text('{"@id": "https://purchasing.example/x", "https://purchasing.example/y": 1}', encoding="utf-8", newline="\n")
        self.session(model="'model.jsonld'")
        self.assertIn("must not be JSON-LD", self.ask("terms", code=2))
        self.session(model="'model.ttl', './model.ttl'")
        self.assertIn("named twice", self.run_("status", "session.toml", code=2))

    def test_a_switch_that_the_tool_did_not_write_is_never_touched(self):
        switch = self.dir / "session.toml.demo-on"
        self.run_("on", "session.toml")
        switch.rename(self.dir / "a-switch")
        for text in ("my notes", "{", "[]", '{"state": "x"}', self.dir / "a-switch", self.dir / "nowhere"):
            switch.unlink(missing_ok=True)
            switch.write_text(text, encoding="utf-8", newline="\n") if isinstance(text, str) else switch.symlink_to(text)
            before = self.tree()
            for command in ("on", "off", "status"):
                with self.subTest(text=text, command=command):
                    self.assertIn("not a switch that this tool wrote", self.run_(command, "session.toml", code=2))
                    self.assertEqual(self.tree(), before)
            self.ask("count", "--demo", code=2)

    def test_a_pack_that_does_not_give_its_answers_stays_off(self):
        self.pack(answer=6)
        self.assertIn("count (wrong-value)", self.run_("on", "session.toml", code=1))
        self.assertIn("switched off", self.ask("count", "--demo", code=1))

    def test_a_failed_switch_changes_nothing(self):
        self.run_("on", "session.toml")
        self.pack(answer=6)
        before = self.tree()
        self.run_("on", "session.toml", code=1)
        (self.dir / "pack/count.toml").write_text("not TOML", encoding="utf-8", newline="\n")
        text = (self.dir / "pack/demo.toml").read_text(encoding="utf-8").splitlines()
        text[-1] = f"sha256 = '{sha('not TOML')}'"
        (self.dir / "pack/demo.toml").write_text("\n".join(text), encoding="utf-8", newline="\n")
        before.update({n: (self.dir / n).read_bytes() for n in ("pack/count.toml", "pack/demo.toml")})
        self.assertIn("cannot read contract", self.run_("on", "session.toml", code=2))
        self.assertEqual(self.tree(), before)
        self.ask("count", "--demo", code=1)

    def test_a_pack_for_another_query(self):
        (self.dir / "count.rq").write_text(COUNT + "# a new version\n", encoding="utf-8", newline="\n")
        self.assertIn("another query of count", self.run_("on", "session.toml", code=1))

    def test_an_expected_answer_whose_query_the_pack_does_not_name(self):
        toml = self.dir / "pack/demo.toml"
        entry = f"[[query]]\npath = 'count.rq'\nsha256 = '{sha(COUNT)}'\n"
        self.assertIn(entry, toml.read_text(encoding="utf-8"))
        toml.write_text(toml.read_text(encoding="utf-8").replace(entry, ""), encoding="utf-8", newline="\n")
        self.assertIn("uses a query that the pack does not name", self.run_("on", "session.toml", code=2))
        self.assertIn("switched off", self.ask("count", "--demo", code=1))

    def test_an_expected_answer_to_a_question_the_pack_cannot_answer(self):
        for questions in ((("count", "data"),), (("count", "data"), ("missing", "model"))):
            self.session(questions=questions)
            self.assertIn('missing, which is no "data" question', self.run_("on", "session.toml", code=2))

    def test_a_model_that_holds_something_of_the_pack(self):
        (self.dir / "model.ttl").write_text(MODEL + f"<{SPACE}order-9> a :Order .\n", encoding="utf-8", newline="\n")
        self.pack()
        self.assertIn("model itself holds", self.run_("on", "session.toml", code=1))
        (self.dir / "model.n3").write_text(MODEL + "@prefix x: <https://demo.example/> . x:short-delivery\\/order-1 a :Order .\n", encoding="utf-8", newline="\n")
        self.session(model="'model.n3'")
        self.pack(model=demo.Model([self.dir / "model.n3"]).sha256)
        self.assertIn("model itself holds", self.run_("on", "session.toml", code=1))

    def test_an_export_is_new_and_labelled(self):
        self.run_("on", "session.toml")
        self.ask("count", "--demo", "--export", self.dir / "count.json")
        self.assertEqual(json.loads((self.dir / "count.json").read_text(encoding="utf-8"))["label"], "Synthetic demonstration: short-delivery")
        self.ask("terms", "--export", self.dir / "count.json", code=2)
        self.assertIn("Synthetic demonstration: short-delivery", (self.dir / "count.json").read_text(encoding="utf-8"))
        self.run_("off", "session.toml")
        self.ask("count", "--demo", "--export", self.dir / "off.json", code=1)
        self.assertFalse((self.dir / "off.json").exists())


class Packs(Case):
    def test_records_only(self):
        for more, words in ((":Order :note \"changed\" .", "not about an IRI"), ("[] a :Order .", "not about an IRI"),
                            ("d:X a <http://www.w3.org/2002/07/owl#Class> .", "defines a term"),
                            ("d:X a <http://www.w3.org/1999/02/22-rdf-syntax-ns#Property> .", "defines a term"),
                            ("d:X <http://www.w3.org/2000/01/rdf-schema#subClassOf> :Order .", "about terms"),
                            ("d:X <http://www.w3.org/2002/07/owl#sameAs> :Order .", "about terms"),
                            ("d:X <http://www.w3.org/2004/02/skos/core#broader> d:Y .", "about terms"),
                            ("d:X a d:Kind .", "class of its own"), ("d:X d:weight 4 .", "property of its own"),
                            ("d:X :next <y> .", "not written in full")):
            with self.subTest(more):
                self.pack(RECORDS + more + "\n")
                self.assertIn(words, self.run_("on", "session.toml", code=2))
        self.pack(RECORDS + 'd:order-4 <http://www.w3.org/2000/01/rdf-schema#label> "an order" .\n')
        self.run_("on", "session.toml")
        self.pack("# nothing\n")
        self.assertIn("no record", self.run_("on", "session.toml", code=2))

    def test_data_in_a_named_graph(self):
        text = (self.dir / "pack/demo.toml").read_text(encoding="utf-8")
        data = RECORDS.replace("d:order-3 a", "GRAPH d:g { d:order-9 a :Order }\nd:order-3 a")
        (self.dir / "pack/records.trig").write_text(data, encoding="utf-8", newline="\n")
        (self.dir / "pack/demo.toml").write_text(text.replace("records.ttl", "records.trig").replace(sha(RECORDS), sha(data)), encoding="utf-8", newline="\n")
        self.assertIn("must not name a graph", self.run_("on", "session.toml", code=2))

    def test_a_file_that_is_not_the_one_named(self):
        (self.dir / "pack/records.ttl").write_text(RECORDS + "\n", encoding="utf-8", newline="\n")
        self.assertIn("file 1 is not the file", self.run_("on", "session.toml", code=2))

    def test_paths_stay_inside_the_pack(self):
        good = (self.dir / "pack/demo.toml").read_text(encoding="utf-8")
        for path in ("../model.ttl", "/etc/hosts", "./records.ttl", "a\\\\b.ttl", "demo.toml", *DRIVE):
            with self.subTest(path):
                (self.dir / "pack/demo.toml").write_text(good.replace("path = 'records.ttl'", f'path = "{path}"'), encoding="utf-8", newline="\n")
                self.assertIn("a file inside the pack", self.run_("on", "session.toml", code=2))
        (self.dir / "pack/demo.toml").write_text(good, encoding="utf-8", newline="\n")
        (self.dir / "pack/records.ttl").rename(self.dir / "elsewhere.ttl")
        (self.dir / "pack/records.ttl").symlink_to(self.dir / "elsewhere.ttl")
        self.assertIn("is a link", self.run_("on", "session.toml", code=2))
        (self.dir / "shared").mkdir()
        (self.dir / "elsewhere.ttl").rename(self.dir / "shared/records.ttl")
        (self.dir / "pack/data").symlink_to(self.dir / "shared")
        (self.dir / "pack/demo.toml").write_text(good.replace("'records.ttl'", "'data/records.ttl'"), encoding="utf-8", newline="\n")
        self.assertIn("lies behind one", self.run_("on", "session.toml", code=2))
        (self.dir / "pack/data").unlink()
        (self.dir / "shared").rename(self.dir / "pack/data")
        self.run_("on", "session.toml")

    def test_files_that_are_not_valid(self):
        good, session = (self.dir / "pack/demo.toml").read_text(encoding="utf-8"), (self.dir / "session.toml").read_text(encoding="utf-8")
        for a, b in (("ontology-demo/1", "x"), ("version = '1'", "version = ''"), (SPACE, "https://demo.example"), ("scenario", "scene"),
                     ("rules = [", "rules = [''"), ("[[file]]", "[[files]]")):
            with self.subTest(b):
                (self.dir / "pack/demo.toml").write_text(good.replace(a, b, 1), encoding="utf-8", newline="\n")
                self.run_("on", "session.toml", code=2)
        (self.dir / "pack/demo.toml").write_text(good, encoding="utf-8", newline="\n")
        for a, b in (("ontology-session/1", "x"), ("'data'", "'both'"), ("id = 'missing'", "id = 'differences'"), ("[demo]", "[live]\nquery_url = 'https://a.example/q'\n[demo]"), ("model = [", "model = ['absent.ttl', ")):
            with self.subTest(b):
                (self.dir / "session.toml").write_text(session.replace(a, b, 1), encoding="utf-8", newline="\n")
                self.run_("on", "session.toml", code=2)
        (self.dir / "session.toml").write_text(session.replace("id = 'terms'", "id = 'count'"), encoding="utf-8", newline="\n")
        self.assertIn("used once", self.run_("on", "session.toml", code=2))

    def test_a_query_that_reaches_elsewhere(self):
        for body in ("SERVICE <http://127.0.0.1:9/q> { ?s ?p ?o }", "GRAPH ?g { ?s ?p ?o }"):
            (self.dir / "count.rq").write_text("SELECT * WHERE { " + body + " }", encoding="utf-8", newline="\n")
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
        self.serve(body=self.reply(["difference", "order"], {"difference": (2, INTEGER), "order": ("x", None)}, {"order": ("y", None)}))
        self.assertEqual(self.ask("differences", session="live.toml")["rows"], [['"x"', f'"2"^^<{INTEGER}>'], ['"y"', None]])
        self.serve(body=self.reply(["order", "difference"]))
        self.assertEqual(self.ask("differences", session="live.toml")["rows"], [])
        self.serve(body=self.reply(["order", "difference"], {"order": ("z", None)}, {"order": ("a", None)}))
        self.assertEqual(self.ask("differences", session="live.toml")["rows"], [['"a"', None], ['"z"', None]])
        for query in ("SELECT (MAX(?o) AS ?orders) WHERE { ?k ?p ?o }",
                      "SELECT * WHERE { { SELECT (COUNT(?o) AS ?orders) WHERE { ?o ?p ?k } } }"):
            (self.dir / "count.rq").write_text(query, encoding="utf-8", newline="\n")
            self.serve(body=self.reply(["orders"]))
            self.assertIn("unavailable", self.ask("count", session="live.toml", code=1))
        for query, rows in (("SELECT ?k (COUNT(?o) AS ?orders) WHERE { ?o a ?k } GROUP BY ?k", ()),
                            ("SELECT (COUNT(?o) AS ?orders) WHERE { ?o a ?k } HAVING (COUNT(?o) > 9)", ()),
                            ("SELECT (MAX(?o) AS ?orders) WHERE { ?k ?p ?o }", ({},)),
                            ("SELECT ?orders WHERE { { SELECT (COUNT(?o) AS ?n) (MAX(?o) AS ?orders) WHERE { ?o ?p ?k } } }", ({},))):
            with self.subTest(query):
                (self.dir / "count.rq").write_text(query, encoding="utf-8", newline="\n")
                self.serve(body=self.reply(["orders", "k"] if "?k (" in query else ["orders"], *rows))
                self.assertEqual(len(self.ask("count", session="live.toml")["rows"]), len(rows))

    def test_a_proxy_is_not_used(self):
        self.serve()
        with mock.patch.dict(os.environ, {"http_proxy": "http://127.0.0.1:9", "no_proxy": "", "NO_PROXY": ""}):
            self.assertEqual(self.ask("count", session="live.toml")["rows"], [[f'"41"^^<{INTEGER}>']])

    def reply(self, names, *rows):
        return json.dumps({"head": {"vars": names}, "results": {"bindings": [{
            k: {"type": "literal", "value": str(v), **({"datatype": t} if t else {})} for k, (v, t) in row.items()}
            for row in rows]}}).encode()

    def test_a_live_source_that_fails_never_brings_the_demonstration(self):
        """The demo pack lies beside it, switched on for another session in the same folder."""
        self.run_("on", "session.toml")
        self.session("[live]\nquery_url = 'http://127.0.0.1:9/q'\n", "live.toml")
        said = self.ask("count", session="live.toml", code=1)
        self.assertIn("unavailable. No other data was used", said)
        self.assertNotIn("demo", said.lower())
        self.assertIn("no demonstration", self.ask("count", "--demo", session="live.toml", code=2))
        self.assertIn("names no demo pack", self.run_("on", "live.toml", code=2))
        for status, body, location in ((500, b"", None), (200, b"<html>", None), (200, b'{"head": {}, "boolean": true}', None),
                                       (302, None, "/elsewhere"), (303, None, "/elsewhere"), (200, b'{"head"', None), (200, self.reply(["other"], {"other": (42, INTEGER)}), None),
                                       (200, self.reply(["orders"], {"orders": ("unknown", INTEGER)}), None),
                                       (200, self.reply(["orders"], {"orders": (1, INTEGER), "x": (1, INTEGER)}), None),
                                       (200, self.reply(["orders", "x"], {"orders": (1, INTEGER)}), None),
                                       (200, self.reply(["orders"]), None), (200, self.reply(["orders"], {}), None),
                                       (200, self.reply(["orders"], {"orders": ("forty one", None)}), None),
                                       (200, self.reply(["orders"], *[{"orders": (1, INTEGER)}] * 2), None)):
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
            self.run_("off", "session.toml")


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
                ("split.n3", "@prefix x: <https://demo.example/> . x:short-delivery\\/order-1 a x:Y .", "the namespace"),
                ("base.xml", """<?xml version="1.0"?><rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#"
                    xml:base="https://demo.example/x"><rdf:Description rdf:about="short-delivery/order-1"><rdf:value>1</rdf:value>
                    </rdf:Description></rdf:RDF>""", "the namespace"),
                ("page-wide.html", "<p>Pallet of <em>blue</em> heron feeders</p>".encode("utf-16"), "a text of the pack"),
                ("page.md", "Write \"@context\" and http://www.w3.org/1999/02/22-rdf-syntax-ns# in a <file>.", None),
                ("plain.xml", "<a>nothing</a>", None), ("sheet.xml", '<worksheet><c r="A1"><v>0</v></c></worksheet>', None),
                ("wide.bin", b"\0" + b"\0" + note.encode("utf-16-le"), "a text of the pack"),
                ("page.html", f"<p>{note.replace(' ', '&#32;')}</p>", "a text of the pack"),
                ("https___demo", "", None), ("synthetic demonstration: short-delivery.txt", "", "the label"),
                ("bad.ttl", note + " <", "a text of the pack"),
                ("part.html", "<p>Pallet of <em>blue</em> heron feed<b>ers</b></p>", "a text of the pack"),
                ("scenario.md", "Shown: ten ordered, eight received.", "the scenario"),
                ("wide.txt", note.encode("utf-16"), "a text of the pack"),
                ("old.txt", "Entrepôt Nord-Est".encode("cp1252"), "a text of the pack"),
                ("compact.jsonld", json.dumps({"@context": {"d": SPACE[:21]}, "@id": "d:short-delivery/order-1", "d:x": 1}), "the namespace"),
                ("compact.json", json.dumps({"@context": {"d": SPACE[:21]}, "@id": "d:short-delivery/order-1", "d:x": 1}), "the namespace"),
                ("value.jsonld", json.dumps({"@id": "urn:s", "urn:p": {"@type": "@json", "@value": {"@context": "http://127.0.0.1:9/"}}}), None),
                ("settings.json", '{"%40context": "ordinary JSON", "@reverse": true}', None),
                ("long.txt", note.replace(" ", "\\U00000020"), "a text of the pack"))):
            with self.subTest(name):
                if ":" in name and sys.platform == "win32":
                    self.skipTest("Windows allows no colon in a file name")
                shutil.rmtree(out, ignore_errors=True)
                out.mkdir()
                (out / name).write_bytes(data if isinstance(data, bytes) else data.encode())
                said = self.scan(out, code=1 if words else 0)
                self.assertIn(f"TRACE {name}: {words}" if words else "NO TRACE", said)

    def test_a_file_in_a_folder_is_named_with_forward_slashes(self):
        """On Windows too, and in one order everywhere: capital letters first."""
        for name in ("deep/B.txt", "deep/a.txt", "deep/down/c.txt"):
            (self.dir / "out" / name).parent.mkdir(parents=True, exist_ok=True)
            (self.dir / "out" / name).write_text(f"{SPACE}order-1", encoding="utf-8", newline="\n")
        said = self.scan(self.dir / "out", code=1)
        self.assertEqual([line.split()[1] for line in said.splitlines() if "the namespace" in line], ["deep/B.txt:", "deep/a.txt:", "deep/down/c.txt:"])

    def test_inside_a_zip_and_a_database(self):
        inner = io.BytesIO()
        with zipfile.ZipFile(inner, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr("deep/index.js", f"var x = '{SPACE}order-1'")
        with zipfile.ZipFile(self.dir / "release.zip", "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr("inner.zip", inner.getvalue())
        for place in ("archive", "entry"):
            with zipfile.ZipFile(self.dir / "comment.zip", "w") as z:
                info = zipfile.ZipInfo("notes.txt")
                info.comment, z.comment = (RULE.encode(), b"") if place == "entry" else (b"", RULE.encode())
                z.writestr(info, "nothing")
            self.assertIn("a made-up rule", self.scan(self.dir / "comment.zip", code=1))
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
        (out / "empty.zip").write_bytes(b"")
        (out / "part.xlsx").write_bytes(b"PK")
        (out / "c.ttl").write_text("not turtle <", encoding="utf-8", newline="\n")
        (out / "d").symlink_to(self.dir / "pack")
        (out / "e.txt").symlink_to(self.dir / "nowhere")
        (out / "f.pdf").write_bytes(b"%PDF-1.7")
        (out / "h.txt").write_bytes("caf\u00e9".encode("cp1252"))
        (out / "i.jsonld").write_text('{"@context": "http://127.0.0.1:9/context", "@id": "x:y"}', encoding="utf-8", newline="\n")
        (out / "j.json").write_text('{"@graph": [{"@context": [{"@import": "http://127.0.0.1:9/context"}], "@id": "x:y"}]}', encoding="utf-8", newline="\n")
        (out / "l.json").write_text('{"@context": [["http://127.0.0.1:9/context"]], "@id": "x:y"}', encoding="utf-8", newline="\n")
        (out / "m.json-ld").write_text('{"@context": [["http://127.0.0.1:9/context"]], "@id": "x:y"}', encoding="utf-8", newline="\n")
        (out / "n.json").write_text('{"\\u0040context": "http://127.0.0.1:9/context", "@id": "x:y"}', encoding="utf-8", newline="\n")
        (out / "k").mkdir()
        shut = ["k"] if hasattr(os, "geteuid") and os.geteuid() != 0 else []   # root, and Windows, look in whatever the mode
        (out / "k").chmod(0 if shut else 0o700)
        self.addCleanup((out / "k").chmod, 0o700)
        (out / "g.png").write_bytes(b"\x89PNG" + b"a" * 9000 + b"\0")
        said = self.scan(out, code=1)
        for name in ("empty.zip", "part.xlsx", "a.gz", "a.bz2", "b.zip", "c.ttl", "d", "e.txt", "f.pdf", "g.png", "h.txt", "i.jsonld", "j.json", *shut):
            self.assertIn(f"TRACE {name}: UNREAD", said)
        self.assertIn("a.gz: UNREAD, compressed", said)
        for name in ("i.jsonld", "j.json", "l.json", "m.json-ld", "n.json"):
            self.assertIn(f"{name}: UNREAD, JSON-LD with a context that lies elsewhere", said)
        self.assertIn("NOT CLEAN", said)
        self.run_("scan", self.dir / "pack", "--model", self.dir / "model.ttl", self.dir / "absent", code=2)
        (self.dir / "empty").mkdir()
        self.assertIn("in 0 files", self.scan(self.dir / "empty", code=1))

    @unittest.skipIf(sys.platform == "win32", "Windows allows no colon in the name of a folder")
    def test_the_names_of_folders(self):
        top = self.dir / "Synthetic demonstration: short-delivery"
        (top / "synthetic demonstration: short-delivery 2").mkdir(parents=True)
        (top / "notes.txt").write_text("nothing", encoding="utf-8", newline="\n")
        said = self.scan(top, code=1)
        self.assertIn("TRACE Synthetic demonstration: short-delivery: the label", said)
        self.assertIn("TRACE synthetic demonstration: short-delivery 2: the label", said)
        (self.dir / "clean").mkdir()
        (self.dir / "clean/notes.txt").write_text("nothing", encoding="utf-8", newline="\n")
        (self.dir / "linked").mkdir()
        (self.dir / "linked/synthetic demonstration: short-delivery").symlink_to(self.dir / "clean")
        self.assertIn(": the label", self.scan(self.dir / "linked/synthetic demonstration: short-delivery", code=1))
        (self.dir / "clean").rename(self.dir / "synthetic demonstration: short-delivery 2")
        (self.dir / "plain").symlink_to(self.dir / "synthetic demonstration: short-delivery 2")
        self.assertIn(": the label", self.scan(self.dir / "plain", code=1))

    def test_only_with_the_model_that_the_pack_was_made_for(self):
        """A model that took over a text of the pack would hide that text."""
        (self.dir / "copy.ttl").write_text(MODEL + ':Order rdfs:comment "Pallet of blue heron feeders" .\n', encoding="utf-8", newline="\n")
        self.assertIn("copy.ttl: a text of the pack", self.scan(self.dir / "copy.ttl", code=1))
        shutil.copy(self.dir / "copy.ttl", self.dir / "model.ttl")
        self.assertIn("not the model that the pack was made for", self.scan(self.dir / "copy.ttl", code=2))

    def test_a_time_is_no_text(self):
        time = '"2026-12-23T00:00:00Z"^^<http://www.w3.org/2001/XMLSchema#dateTime>'
        self.pack(RECORDS + f"d:order-4 :at {time} .\n")
        (self.dir / "release.ttl").write_text(MODEL + f"<https://purchasing.example/terms> :issued {time} .\n", encoding="utf-8", newline="\n")
        self.scan(self.dir / "release.ttl", code=0)

    def test_a_model_that_writes_a_shared_text_in_another_way(self):
        (self.dir / "model.ttl").write_text(MODEL.replace("Purchase order", 'Purchase \\"order\\"'), encoding="utf-8", newline="\n")
        self.pack(RECORDS.replace("Purchase order", 'Purchase \\u0022order\\"'))
        self.scan(self.dir / "model.ttl", code=0)

    def test_a_wide_text_file_is_read(self):
        (self.dir / "wide.txt").write_text("nothing to see", encoding="utf-16", newline="\n")
        self.scan(self.dir / "wide.txt", code=0)

    def test_a_text_that_the_model_has_too_is_no_trace(self):
        (self.dir / "report.txt").write_text("Purchase order. Label a synthetic demonstration as such.", encoding="utf-8", newline="\n")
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
