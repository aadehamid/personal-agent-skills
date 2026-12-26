"""Tests for run_regression.py, check_shapes.py, check_cardinality.py, check_packages.py and check_code_lists.py.

Run from this folder:
  uv run --no-project --with rdflib --with pyyaml --with pyshacl python -m unittest test_validation

Each check gets a clean case that passes and one planted error per failure it claims, asserting the
failure names what was planted, so a check that passes vacuously, or fails for another reason, fails here.
The fixtures are a small library ontology, as in the templates.
"""
import contextlib
import csv
import hashlib
import http.server
import importlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import textwrap
import threading
import unittest
from pathlib import Path
from unittest import mock

from rdflib import Graph

import check_cardinality
import check_code_lists
import check_packages
import check_shapes
import read_rdf
import run_regression

PREFIXES = textwrap.dedent("""\
    @prefix lib: <https://id.example.org/library/> .
    @prefix skos: <http://www.w3.org/2004/02/skos/core#> .
    @prefix sh: <http://www.w3.org/ns/shacl#> .
    @prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .
    @prefix xsd: <http://www.w3.org/2001/XMLSchema#> .
    """)


def run_main(main, argv):
    out = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
        code = main(argv)
    return code, out.getvalue()


class Files(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir)

    def write(self, name, text, prefixes=True):
        path = os.path.join(self.dir, name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8", newline="\n") as f:
            f.write((PREFIXES if prefixes else "") + textwrap.dedent(text))
        return path


BOOKS = """\
    lib:dune a lib:Book ; rdfs:label "Dune"@en ; lib:genre lib:fiction .
    lib:fiction a skos:Concept ; skos:inScheme lib:Genre .
    lib:Genre a skos:ConceptScheme .
    """


class Regression(Files):
    FIXTURE_QUERIES = {
        "q1-books.rq": "SELECT ?b WHERE { ?b a <https://id.example.org/library/Book> }\n",
        "q2-unlabelled.rq": (
            "# Books without a label (must be none)\n"
            "SELECT ?b WHERE { ?b a <https://id.example.org/library/Book> "
            "FILTER NOT EXISTS { ?b <http://www.w3.org/2000/01/rdf-schema#label> ?l } }\n"
        ),
    }

    def setUp(self):
        super().setUp()
        self.data = self.write("books.ttl", BOOKS)
        self.queries = os.path.join(self.dir, "queries")
        os.mkdir(self.queries)

    def run_rows(self, *rows, files=None):
        names = {name for row in csv.reader(rows) for name in row[2].split(";")}
        for name in names & self.FIXTURE_QUERIES.keys():
            self.write(f"queries/{name}", self.FIXTURE_QUERIES[name], False)
        expected = self.write("expected.csv", "question,status,queries,waits_for\n" + "".join(r + "\n" for r in rows), False)
        return run_main(run_regression.main, ["--expected", expected, "--queries", self.queries, *(files or [self.data])])

    def test_clean_questions_pass(self):
        code, out = self.run_rows("1,answerable,q1-books.rq;q2-unlabelled.rq,", "2,partial,q1-books.rq,the catalog page",
                                  "3,waiting:Step 7,,", "4,parked:DEC-12,,", "5,drafted,,")
        self.assertEqual(code, 0, out)
        self.assertIn("answerable 1, partial 1, waiting 1, parked 1, drafted 1", out)

    def test_a_query_with_no_rows_fails(self):
        empty = self.write("empty.ttl", "")
        code, out = self.run_rows("1,answerable,q1-books.rq,", files=[empty])
        self.assertEqual(code, 1)
        self.assertIn("Q1 q1-books.rq: no rows", out)

    def test_a_must_be_none_query_with_rows_fails(self):
        unlabelled = self.write("unlabelled.ttl", "lib:emma a lib:Book .\n")
        code, out = self.run_rows("1,answerable,q2-unlabelled.rq,", files=[self.data, unlabelled])
        self.assertEqual(code, 1)
        self.assertIn("Q1 q2-unlabelled.rq: 1 row(s), expected none", out)

    def test_a_row_whose_variables_are_all_unbound_counts(self):
        select = "WHERE { ?b a <https://id.example.org/library/Book> OPTIONAL { ?b <https://id.example.org/library/reviewer> ?r } }"
        self.write("other.ttl", "lib:emma a lib:Book .\n")
        for names, files, rows in (("?r", [self.data], 1), ("?r", [self.data, os.path.join(self.dir, "other.ttl")], 2),
                                   ("DISTINCT ?r", [self.data, os.path.join(self.dir, "other.ttl")], 1), ("?b ?r", [self.data], 1)):
            with self.subTest(names=names, rows=rows):
                self.write("queries/unbound.rq", f"# Books (must be none)\nSELECT {names} {select}\n", False)
                code, out = self.run_rows("1,answerable,unbound.rq,", files=files)
                self.assertEqual(code, 1, out)
                self.assertIn(f"Q1 unbound.rq: {rows} row(s), expected none", out)
                self.write("queries/unbound.rq", f"SELECT {names} {select}\n", False)
                self.assertEqual(self.run_rows("1,answerable,unbound.rq,", files=files)[0], 0)

    def test_a_construct_counts_its_triples(self):
        for kind, rows in (("Book", 1), ("Magazine", 0)):
            text = f"CONSTRUCT {{ ?b a <urn:seen> }} WHERE {{ ?b a <https://id.example.org/library/{kind}> }}\n"
            with self.subTest(kind=kind):
                self.write("queries/made.rq", "# (must be none)\n" + text, False)
                self.assertEqual(self.run_rows("1,answerable,made.rq,")[0], 1 if rows else 0)
                self.write("queries/made.rq", text, False)
                self.assertEqual(self.run_rows("1,answerable,made.rq,")[0], 0 if rows else 1)

    def test_rdf_dataset_inputs_with_only_default_graph_facts_are_checked(self):
        unlabelled = self.write("default.trig", "lib:emma a lib:Book .\n")
        code, out = self.run_rows("1,answerable,q2-unlabelled.rq,", files=[self.data, unlabelled])
        self.assertEqual(code, 1, out)
        self.assertIn("Q1 q2-unlabelled.rq: 1 row(s), expected none", out)

    def test_named_graph_facts_fail_before_an_absence_check_can_pass(self):
        cases = {
            "named.trig": "<urn:catalog> { <urn:emma> a <https://id.example.org/library/Book> . }",
            "named.nq": "<urn:emma> <http://www.w3.org/1999/02/22-rdf-syntax-ns#type> "
                        "<https://id.example.org/library/Book> <urn:x-rdflib:default> .",
            "named.jsonld": '{"@id":"urn:catalog","@graph":'
                            '[{"@id":"urn:emma","@type":"https://id.example.org/library/Book"}]}',
        }
        for name, data in cases.items():
            with self.subTest(file=name):
                named = self.write(name, data, False)
                code, out = self.run_rows("1,answerable,q2-unlabelled.rq,", files=[self.data, named])
                self.assertEqual(code, 2, out)
                self.assertIn(f"{named}: contains named-graph triples", out)
                self.assertNotIn("competency coverage:", out)

    def test_an_unlisted_runnable_query_fails_coverage(self):
        self.write("queries/README.md", "Questions for the catalog.\n", False)
        self.write("queries/parts/q2-catalog.rq", "ASK { ?s ?p ?o }\n", False)
        code, out = self.run_rows("1,answerable,q1-books.rq,")
        self.assertEqual(code, 1, out)
        self.assertIn("parts/q2-catalog.rq: runnable query missing from the question inventory", out)
        code, out = self.run_rows("1,answerable,q1-books.rq;parts/q2-catalog.rq,")
        self.assertEqual(code, 0, out)

    def test_dataset_scoped_queries_fail_before_an_absence_check_can_pass(self):
        cases = [
            "SELECT ?s WHERE { GRAPH <urn:absent> { ?s ?p ?o } }",
            "SELECT ?s FROM <urn:absent> WHERE { ?s a <urn:missing-type> }",
            "SELECT ?s FROM NAMED <urn:absent> WHERE { ?s a <urn:missing-type> }",
            "SELECT ?s WHERE { ?s ?p ?o FILTER EXISTS { GRAPH ?g { ?s ?p ?o } } }",
        ]
        for query in cases:
            with self.subTest(query=query):
                self.write("queries/dataset.rq", f"# (must be none)\n{query}\n", False)
                code, out = self.run_rows("1,answerable,dataset.rq,")
                self.assertEqual(code, 1, out)
                self.assertIn("Q1 dataset.rq: uses GRAPH or FROM. Use a project regression harness.", out)

    def test_a_query_that_calls_another_server_is_refused_without_a_call(self):
        self.write("queries/away.rq", "", False)
        there = "<http://192.0.2.1/sparql> { ?s ?p ?o }"
        with mock.patch("socket.socket.connect", side_effect=AssertionError("the query opened a connection")) as call:
            for query in (f"SELECT ?s WHERE {{ SERVICE {there} }}",
                          f"SELECT ?s WHERE {{ ?s ?p ?o OPTIONAL {{ SERVICE SILENT {there} }} }}",
                          f"ASK {{ ?s ?p ?o FILTER EXISTS {{ SERVICE SILENT {there} }} }}",
                          f"SELECT ?s WHERE {{ {{ SELECT ?s WHERE {{ SERVICE {there} }} }} }}",
                          "SELECT ?s WHERE { ?s ?p ?where SERVICE ?where { ?a ?b ?c } }"):
                for marker in ("", "# (must be none)\n"):
                    with self.subTest(query=query, marker=marker):
                        self.write("queries/away.rq", f"{marker}{query}\n", False)
                        code, out = self.run_rows("1,answerable,away.rq,")
                        self.assertEqual(code, 1, out)
                        self.assertIn("Q1 away.rq: uses SERVICE, which calls another server. Save a copy of that "
                                      "data in the project and ask it as a named graph in a project regression harness.", out)
        call.assert_not_called()

    def test_dataset_keywords_in_comments_and_literals_are_ordinary_text(self):
        self.write("queries/terms.rq", '# GRAPH, SERVICE and FROM\nASK { BIND ("FROM NAMED SERVICE" AS ?term) }\n', False)
        code, out = self.run_rows("1,answerable,terms.rq,")
        self.assertEqual(code, 0, out)

    def test_the_marker_counts_only_on_the_first_comment_line(self):
        self.write("queries/q3.rq", "SELECT ?b WHERE { ?b a <https://id.example.org/library/Magazine> }\n"
                                    "# (must be none)\n", False)
        code, out = self.run_rows("1,answerable,q3.rq,")
        self.assertEqual(code, 1)
        self.assertIn("Q1 q3.rq: no rows", out)

    def test_each_status_rule_fails_when_broken(self):
        cases = {
            "1,partial,q1-books.rq,": "Q1: partial must name what the rest waits for",
            "1,answerable,,": "Q1: answerable with no query",
            "1,answerable,q1-books.rq,the portal": "Q1: answerable but names something it waits for",
            "1,waiting:,,": "Q1: waiting must name what it waits for",
            "1,parked:,,": "Q1: parked must name what it was parked by",
            "1,parked:DEC-1,q1-books.rq,": "Q1: parked but lists queries",
            "1,waiting:Step 7,q1-books.rq,": "Q1: waiting but lists queries",
            "1,done,,": "Q1: unknown status 'done'",
            "1,answerable,missing.rq,": "Q1 missing.rq: cannot run",
        }
        for row, message in cases.items():
            with self.subTest(row=row):
                code, out = self.run_rows(row)
                self.assertEqual(code, 1, out)
                self.assertIn(message, out)

    def test_a_question_listed_twice_fails(self):
        code, out = self.run_rows("1,answerable,q1-books.rq,", "1,drafted,,")
        self.assertEqual(code, 1)
        self.assertIn("Q1: listed twice", out)

    def test_the_template_expected_file_runs(self):
        template = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "templates", "regression-expected.csv")
        code, out = run_main(run_regression.main, ["--expected", template, "--queries", self.queries, self.data])
        self.assertEqual(code, 0, out)
        self.assertIn("2 questions; answerable 0, partial 0, waiting 0, parked 0, drafted 2", out)

    def test_wrong_columns_or_no_questions_is_a_usage_error(self):
        bad = self.write("bad.csv", "question,status\n1,answerable\n", False)
        self.assertEqual(run_main(run_regression.main, ["--expected", bad, "--queries", self.queries, self.data])[0], 2)
        self.assertEqual(self.run_rows()[0], 2)

    def test_a_later_query_with_no_rows_fails(self):
        self.write("queries/q3-magazines.rq", "SELECT ?m WHERE { ?m a <https://id.example.org/library/Magazine> }\n", False)
        code, out = self.run_rows("1,answerable,q1-books.rq;q3-magazines.rq,")
        self.assertEqual(code, 1)
        self.assertIn("Q1 q3-magazines.rq: no rows", out)

    def test_the_marker_after_blank_lines_still_counts(self):
        self.write("queries/q3.rq", "\n\n# none unlabelled (must be none)\nSELECT ?b WHERE { ?b a <https://id.example.org/library/Magazine> }\n", False)
        self.assertEqual(self.run_rows("1,answerable,q3.rq,")[0], 0)

    def test_a_plain_comment_is_not_the_marker(self):
        self.write("queries/q3.rq", "# magazines\nSELECT ?m WHERE { ?m a <https://id.example.org/library/Magazine> }\n", False)
        code, out = self.run_rows("1,answerable,q3.rq,")
        self.assertEqual(code, 1)
        self.assertIn("Q1 q3.rq: no rows", out)

    def test_ask_counts_true_as_a_row_and_false_as_none(self):
        self.write("queries/ask.rq", "ASK { ?b a <https://id.example.org/library/Book> }\n", False)
        self.assertEqual(self.run_rows("1,answerable,ask.rq,")[0], 0)
        self.write("queries/ask.rq", "ASK { ?b a <https://id.example.org/library/Magazine> }\n", False)
        code, out = self.run_rows("1,answerable,ask.rq,")
        self.assertEqual(code, 1)
        self.assertIn("Q1 ask.rq: no rows", out)
        self.write("queries/ask.rq", "# (must be none)\nASK { ?b a <https://id.example.org/library/Book> }\n", False)
        code, out = self.run_rows("1,answerable,ask.rq,")
        self.assertEqual(code, 1)
        self.assertIn("Q1 ask.rq: 1 row(s), expected none", out)

    def test_more_status_rules_fail_when_broken(self):
        cases = {"1,partial,,the portal": "Q1: partial with no query",
                 "1,waiting:   ,,": "Q1: waiting must name what it waits for",
                 "1,parked: ,,": "Q1: parked must name what it was parked by"}
        for row, message in cases.items():
            with self.subTest(row=row):
                code, out = self.run_rows(row)
                self.assertEqual(code, 1, out)
                self.assertIn(message, out)

    def test_the_coverage_line_counts_every_question(self):
        code, out = self.run_rows("1,answerable,q1-books.rq,", "2,drafted,,", "3,parked:DEC-1,,")
        self.assertEqual(code, 0, out)
        self.assertIn("competency coverage: 3 questions; answerable 1, partial 0, waiting 0, parked 1, drafted 1", out)

    def test_a_draft_query_runs_shows_its_rows_and_never_counts(self):
        """A draft may answer, answer nothing or be broken: the run says which, passes and counts no question as answerable."""
        self.write("queries/none.rq", "SELECT ?m WHERE { ?m a <https://id.example.org/library/Magazine> }\n", False)
        self.write("queries/broken.rq", "SELECT ?b WHERE { ?b a \n", False)
        self.write("queries/banned.rq", "# (must be none)\nSELECT ?b WHERE { ?b a <https://id.example.org/library/Book> }\n", False)
        code, out = self.run_rows("1,drafted,q1-books.rq;q2-unlabelled.rq,", "2,drafted,none.rq;broken.rq;absent.rq,", "3,drafted,banned.rq,")
        self.assertEqual(code, 0, out)
        self.assertIn("answerable 0, partial 0, waiting 0, parked 0, drafted 3", out)
        self.assertNotIn("FAIL", out)
        self.assertRegex(out, r"DRAFT Q1 q1-books\.rq: \d+ row\(s\); a draft counts for nothing\n"
                              r"  \?b=<https://id\.example\.org/library/")
        self.assertIn("DRAFT Q1 q2-unlabelled.rq: no rows, as marked; a draft counts for nothing", out)
        self.assertIn("DRAFT Q2 none.rq: no rows; a draft counts for nothing", out)
        self.assertIn("DRAFT Q2 broken.rq: cannot run: ", out)
        self.assertIn("DRAFT Q2 absent.rq: cannot run: ", out)
        self.assertRegex(out, r"DRAFT Q3 banned\.rq: \d+ row\(s\), expected none; a draft counts for nothing")

    def test_a_draft_query_asks_no_other_server_and_no_named_graph(self):
        with mock.patch("socket.socket.connect", side_effect=AssertionError("the query opened a connection")) as call:
            for query, why in (("SELECT ?s WHERE { SERVICE SILENT <http://192.0.2.1/sparql> { ?s ?p ?o } }", "uses SERVICE"),
                               ("SELECT ?s WHERE { GRAPH ?g { ?s ?p ?o } }", "uses GRAPH or FROM")):
                with self.subTest(query=query):
                    self.write("queries/away.rq", query + "\n", False)
                    code, out = self.run_rows("1,drafted,away.rq,")
                    self.assertEqual(code, 0, out)
                    self.assertIn(f"DRAFT Q1 away.rq: {why}", out)
                    self.assertNotIn("row", out.split("DRAFT")[1])
        call.assert_not_called()

    def test_a_draft_shows_at_most_ten_rows_each_on_one_line(self):
        self.write("queries/many.rq", "SELECT ?n ?t ?u WHERE { VALUES ?n { 12 11 10 9 8 7 6 5 4 3 2 1 } BIND (\"two\\nlines\" AS ?t) } ORDER BY ?n\n", False)
        code, out = self.run_rows("1,drafted,many.rq,")
        self.assertEqual(code, 0, out)
        shown = [line for line in out.splitlines() if line.startswith("  ?n=")]
        self.assertEqual(len(shown), 10, out)
        self.assertTrue(shown[0].startswith('  ?n="1"') and shown[9].startswith('  ?n="10"'), out)
        self.assertIn("two\\nlines", shown[0])
        self.assertNotIn("?u", out)
        self.assertIn("  and 2 more", out)

    def test_a_draft_ask_and_a_draft_construct_show_their_answer(self):
        self.write("queries/ask.rq", "ASK { ?b a <https://id.example.org/library/Magazine> }\n", False)
        self.write("queries/make.rq", "CONSTRUCT { <urn:a> <urn:b> <urn:c> } WHERE { }\n", False)
        self.write("queries/yes.rq", "ASK { ?b a <https://id.example.org/library/Book> }\n", False)
        self.write("queries/about.rq", "DESCRIBE <https://id.example.org/library/dune>\n", False)
        code, out = self.run_rows("1,drafted,ask.rq;make.rq;yes.rq;about.rq,")
        self.assertEqual(code, 0, out)
        self.assertIn("DRAFT Q1 yes.rq: 1 row(s); a draft counts for nothing\n  true\n", out)
        self.assertIn('  <https://id.example.org/library/dune> <http://www.w3.org/2000/01/rdf-schema#label> "Dune"@en\n', out)
        self.assertIn("DRAFT Q1 ask.rq: no rows; ", out)
        self.assertIn("  <urn:a> <urn:b> <urn:c>", out)

    def test_a_draft_row_without_values_is_shown_as_one(self):
        self.write("queries/empty.rq", "SELECT ?r WHERE { VALUES ?r { UNDEF } }\n", False)
        code, out = self.run_rows("1,drafted,empty.rq,")
        self.assertEqual(code, 0, out)
        self.assertIn("DRAFT Q1 empty.rq: 1 row(s); a draft counts for nothing\n  (a row with no values)\n", out)

    def printed(self, seed, *rows):
        """What the runner really prints, as its own process: exit code and bytes."""
        expected = self.write("expected.csv", "question,status,queries,waits_for\n" + "".join(r + "\n" for r in rows), False)
        done = subprocess.run([sys.executable, "-B", run_regression.__file__, "--expected", expected, "--queries", self.queries, self.data],
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT, env={**os.environ, "PYTHONHASHSEED": str(seed)})
        return done.returncode, done.stdout

    def test_a_value_that_cannot_be_printed_stops_no_run(self):
        """A lone surrogate has no UTF-8 form, and an IRI with a space no Turtle form."""
        self.write("queries/odd.rq", 'SELECT ?x ?y WHERE { BIND ("\\uD800" AS ?x) BIND (IRI("urn:a b") AS ?y) }\n', False)
        self.write("queries/none.rq", "ASK { <urn:no> <urn:no> <urn:no> }\n", False)
        code, out = self.printed(1, "1,drafted,odd.rq,", "2,answerable,none.rq,")
        self.assertEqual(code, 1, out)
        self.assertIn(b"DRAFT Q1 odd.rq: 1 row(s)", out)
        self.assertIn(b"\\ud800", out)
        self.assertIn(b"FAIL Q2 none.rq: no rows", out)
        self.assertEqual(self.printed(1, "1,drafted,odd.rq,", "2,drafted,none.rq,")[0], 0)
        self.assertEqual(self.printed(1, "1,answerable,odd.rq,", "2,drafted,none.rq,")[0], 0)

    def test_drafts_print_the_same_on_every_run(self):
        self.write("queries/all.rq", "SELECT * WHERE { ?s ?p ?o }\n", False)
        self.write("queries/make.rq", "CONSTRUCT { ?s <urn:has> [ <urn:type> ?o ] } WHERE { ?s a ?o }\n", False)
        self.write("queries/named.rq", "SELECT ?s ?p ?o WHERE { ?s ?p ?o }\n", False)
        self.write("queries/inner.rq", "SELECT ?s WHERE { { SELECT ?s WHERE { ?s ?p ?o } ORDER BY ?s LIMIT 9 } }\n", False)
        self.write("queries/graph.rq", "CONSTRUCT { ?s ?p ?o } WHERE { ?s ?p ?o } ORDER BY ?s\n", False)
        self.write("queries/about.rq", "DESCRIBE ?s WHERE { ?s a ?o } ORDER BY ?s\n", False)
        runs = {self.printed(seed, "1,drafted,all.rq;make.rq;named.rq;inner.rq;graph.rq;about.rq,") for seed in range(1, 7)}
        self.assertEqual(len(runs), 1, runs)
        (code, out), = runs
        self.assertEqual(code, 0, out)
        self.assertRegex(out.decode(), r"DRAFT Q1 all\.rq: .*\n  \?o=.* \?p=.* \?s=")      # SELECT * has no order of its own
        self.assertRegex(out.decode(), r"DRAFT Q1 named\.rq: .*\n  \?s=.* \?p=.* \?o=")    # a named list has

    def test_a_draft_row_tells_one_blank_node_from_two(self):
        self.data = self.write("blank.ttl", "lib:a lib:p [ rdfs:label \"x\" ] , [ rdfs:label \"y\" ] .\n")
        self.write("queries/one.rq", "SELECT ?s ?t WHERE { ?a <https://id.example.org/library/p> ?s, ?t FILTER (?s = ?t) }\n", False)
        self.write("queries/two.rq", "SELECT ?s ?t WHERE { ?a <https://id.example.org/library/p> ?s, ?t FILTER (?s != ?t) }\n", False)
        code, out = self.run_rows("1,drafted,one.rq;two.rq,")
        self.assertEqual(code, 0, out)
        self.assertEqual([line for line in out.splitlines() if line.startswith("  ")], ["  ?s=_:1 ?t=_:1"] * 2 + ["  ?s=_:1 ?t=_:2"] * 2)

    def test_a_draft_runs_only_a_query_file_that_is_in_the_folder(self):
        """Any other name is said to be none, stops nothing, and leaves an unlisted file in the folder a failure."""
        outside = self.write("outside.rq", "SELECT ?s WHERE { ?s ?p ?o }\n", False)
        inside = self.write("queries/t.rq", "SELECT ?s WHERE { ?s ?p ?o }\n", False)
        for name in ("../outside.rq", outside, inside, "missing/../t.rq", "./t.rq", "nul\0.rq", "x" * 5000 + ".rq", "."):
            with self.subTest(name=name[:40]):
                code, out = self.run_rows(f"1,drafted,{name},")
                self.assertEqual(code, 1, out)
                self.assertIn(": cannot run: no such query file in the query folder\n", out)
                self.assertNotIn("?s=", out)
                self.assertIn("FAIL t.rq: runnable query missing from the question inventory", out)
        code, out = self.run_rows("1,drafted,t.rq,")
        self.assertEqual(code, 0, out)

    @unittest.skipIf(os.name == "nt", "an ordinary Windows account makes no links")
    def test_a_draft_link_out_of_the_folder_or_to_itself_is_not_run(self):
        os.symlink(self.write("outside.rq", "SELECT ?s WHERE { ?s ?p ?o }\n", False), os.path.join(self.queries, "link.rq"))
        os.symlink(os.path.join(self.queries, "loop.rq"), os.path.join(self.queries, "loop.rq"))
        self.write("queries/none.rq", "ASK { <urn:no> <urn:no> <urn:no> }\n", False)
        code, out = self.run_rows("1,drafted,link.rq;loop.rq,", "2,answerable,none.rq,")
        self.assertEqual(code, 1, out)
        self.assertIn("DRAFT Q1 link.rq: cannot run: no such query file in the query folder", out)
        self.assertIn("DRAFT Q1 loop.rq: cannot run: no such query file in the query folder", out)
        self.assertEqual([line for line in out.splitlines() if line.startswith("FAIL")], ["FAIL Q2 none.rq: no rows"])
        self.assertNotIn("?s=", out)

    def test_a_draft_cannot_print_a_line_that_looks_like_a_failure(self):
        for made_up in ("x\nFAIL Q2 fake.rq", "x\u2028FAIL Q2 fake.rq", "x\x85FAIL Q2 fake.rq"):
            with self.subTest(made_up=made_up):
                self.write("queries/q.rq", "SELECT ?x WHERE { BIND (" + json.dumps(made_up) + " AS ?x) }\n", False)
                code, out = self.run_rows(f'"1{made_up}",drafted,"{made_up};q.rq",')
                self.assertEqual(code, 0, out)
                self.assertFalse([line for line in out.splitlines() if line.startswith("FAIL")], out)
        self.write("queries/iri.rq", 'SELECT ?x WHERE { BIND (IRI("urn:a\\nFAIL Q2 fake.rq: no rows\\n") AS ?x) }\n', False)
        code, out = self.printed(1, "1,drafted,iri.rq;q.rq,")     # with what the library writes to stderr
        self.assertEqual(code, 0, out)
        self.assertIn(b"DRAFT Q1 iri.rq: 1 row(s)", out)
        self.assertFalse([line for line in out.splitlines() if line.startswith(b"FAIL")], out)

    def test_a_draft_beside_a_failing_question_does_not_hide_the_failure(self):
        self.write("queries/none.rq", "SELECT ?m WHERE { ?m a <https://id.example.org/library/Magazine> }\n", False)
        code, out = self.run_rows("1,answerable,none.rq,", "2,drafted,q1-books.rq,")
        self.assertEqual(code, 1, out)
        self.assertIn("FAIL Q1 none.rq: no rows", out)

    def test_an_unreadable_data_file_is_a_usage_error(self):
        bad = self.write("bad.ttl", "lib:dune a .\n")
        self.assertEqual(self.run_rows("1,answerable,q1-books.rq,", files=[bad])[0], 2)


SHAPES = """\
    lib:BookShape a sh:NodeShape ; sh:targetClass lib:Book ;
        sh:property [ sh:path rdfs:label ; sh:minCount 1 ] .
    """


class OnlyTheFiles(Files):
    """A check reads the files it was given and asks no server, whichever script runs it."""

    def setUp(self):
        super().setUp()
        self.calls = calls = []

        class Server(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                calls.append(self.path)
                body = b'{"@context": {"title": "https://id.example.org/library/title"}}'
                self.send_response(200)
                self.send_header("Content-Type", "application/ld+json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args):
                pass

        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Server)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{server.server_port}/"

    def every_script(self, path):
        """The exit code and output of each script that reads RDF files in any format, with path among its files."""
        good = self.write("good.ttl", "lib:a a lib:Book .\n")
        self.write("queries/q.rq", "ASK { ?s ?p ?o }", prefixes=False)
        expected = self.write("expected.csv", "question,status,queries,waits_for\n1,answerable,q.rq,\n", prefixes=False)
        yield "run_regression", run_main(run_regression.main, ["--expected", expected, "--queries", os.path.join(self.dir, "queries"), path])
        for script in (check_shapes, check_cardinality, check_code_lists):
            yield script.__name__ + " data", run_main(script.main, ["--shapes", good, "--data", path])
            yield script.__name__ + " shapes", run_main(script.main, ["--shapes", path, "--data", good])

    def document(self, name, context, **more):
        return self.write(name, json.dumps({"@context": context, "@id": "https://id.example.org/library/a", "title": "A"} | more), prefixes=False)

    def test_a_context_that_lies_elsewhere_is_refused_and_not_fetched(self):
        url = self.url + "context"
        cases = (("one.jsonld", url, {}), ("list.jsonld", [{}, url], {}), ("lists.jsonld", [[{}, [url]]], {}), ("import.json", {"@version": 1.1, "@import": url}, {}),
                 ("term.json-ld", {"@version": 1.1, "part": {"@id": "https://id.example.org/part", "@context": url}}, {"part": {"title": "B"}}),
                 ("inside.JSONLD", {}, {"https://id.example.org/part": {"@context": url, "title": "B"}}))
        for name, context, more in cases:
            for script, (code, out) in self.every_script(self.document(name, context, **more)):
                with self.subTest(name=name, script=script):
                    self.assertEqual(code, 2, out)
                    self.assertIn(f"names a context by its address ({url})", out)
                    self.assertIn("copy that context into the file", out)
        self.assertEqual(self.calls, [])

    def test_a_context_written_as_a_data_address_is_refused(self):
        for script, (code, out) in self.every_script(self.document("data.jsonld", "data:application/ld+json,%7B%7D")):
            with self.subTest(script):
                self.assertEqual(code, 2, out)
                self.assertIn("names a context by its address (data:", out)

    def test_a_context_in_another_file_is_refused(self):
        self.write("context.jsonld", '{"@context": {"title": "https://id.example.org/library/title"}}', prefixes=False)
        for script, (code, out) in self.every_script(self.document("near.jsonld", "context.jsonld")):
            with self.subTest(script):
                self.assertEqual(code, 2, out)
                self.assertIn("/context.jsonld). To check the file on its own", out)

    def test_a_context_in_the_file_still_works(self):
        path = self.document("own.jsonld", [None, {"title": "https://id.example.org/library/title"}])
        for script, (code, out) in self.every_script(path):
            with self.subTest(script):
                self.assertNotEqual(code, 2, out)
        graph = Graph()
        read_rdf.load(graph, path)
        self.assertEqual([str(p) for p in graph.predicates()], ["https://id.example.org/library/title"])

    def test_a_file_means_what_it_means_to_rdflib(self):
        for name, text in (("a.ttl", "<> <#p> <b> ."), ("no-ending", "<> <#p> <b> ."), ("a#b %20.nt", "<urn:a> <urn:p> <urn:b> ."),
                           ("a.jsonld", '{"@id": "", "https://id.example.org/p": {"@id": "b"}}'),
                           ("latin.rdf", '<?xml version="1.0" encoding="iso-8859-1"?><rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#"><rdf:Description rdf:about=""><rdf:value>caf\u00e9</rdf:value></rdf:Description></rdf:RDF>'),
                           ("a.rdf", '<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#"><rdf:Description rdf:about=""><rdf:value rdf:resource="b"/></rdf:Description></rdf:RDF>')):
            with self.subTest(name):
                path, graph = os.path.join(self.dir, name), Graph()
                Path(path).write_bytes(text.encode("iso-8859-1"))   # the character set that latin.rdf names
                read_rdf.load(graph, path)
                self.assertEqual((len(graph), set(graph)), (1, set(Graph().parse(path))))

    def test_what_only_looks_like_a_context_elsewhere_is_read(self):
        for name, text in (("value.jsonld", {"@id": "urn:s", "urn:p": {"@type": "@json", "@value": {"@context": self.url}}}),
                           ("term.jsonld", {"@context": {"p": {"@id": "urn:p", "@type": "@json"}}, "@id": "urn:s", "p": {"@context": self.url, "@import": self.url}})):
            with self.subTest(name):
                path, graph = self.write(name, json.dumps(text), prefixes=False), Graph()
                read_rdf.load(graph, path)
                self.assertEqual((len(graph), set(graph)), (1, set(Graph().parse(path))))
        self.assertEqual(self.calls, [])

    def test_rdflib_is_left_as_it_was(self):
        path = self.document("one.jsonld", self.url + "context")
        with self.assertRaises(ValueError):
            read_rdf.load(Graph(), path)
        self.assertEqual((len(Graph().parse(path)), self.calls), (1, ["/context"]))

    def test_the_name_of_a_file_near_here_does_not_choose_its_format(self):
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(self.dir)
        self.write("jsonld", "<> <urn:p> <child> .", prefixes=False)
        for name in ("jsonld", "./jsonld"):
            graph = Graph()
            read_rdf.load(graph, name)
            self.assertEqual((len(graph), set(graph)), (1, set(Graph().parse(name))))

    def test_an_address_is_no_file(self):
        for script, (code, out) in self.every_script(self.url + "data.jsonld"):
            with self.subTest(script):
                self.assertEqual(code, 2, out)
                self.assertIn("there is no such file", out)
        self.assertEqual(self.calls, [])


class WholeGraph(Files):
    def gate(self, data, shapes, *extra):
        return run_main(check_shapes.main, ["--shapes", *shapes, "--data", *data, *extra])

    def test_a_conforming_graph_passes(self):
        code, out = self.gate([self.write("books.ttl", BOOKS)], [self.write("shapes.ttl", SHAPES)])
        self.assertEqual(code, 0, out)

    def test_a_violation_fails_and_names_its_focus_node(self):
        code, out = self.gate([self.write("books.ttl", BOOKS + "lib:emma a lib:Book .\n")],
                              [self.write("shapes.ttl", SHAPES)])
        self.assertEqual(code, 1)
        self.assertIn("Violation on https://id.example.org/library/emma path http://www.w3.org/2000/01/rdf-schema#label", out)

    def test_a_warning_fails_too(self):
        shapes = SHAPES.replace("sh:minCount 1 ]", "sh:minCount 1 ; sh:severity sh:Warning ]")
        code, out = self.gate([self.write("books.ttl", BOOKS + "lib:emma a lib:Book .\n")],
                              [self.write("shapes.ttl", shapes)])
        self.assertEqual(code, 1)
        self.assertIn("Warning on https://id.example.org/library/emma", out)

    def test_a_cross_module_break_fails(self):
        # Each module conforms alone; together, the loans module points at a book the catalog never defines.
        catalog = self.write("catalog/catalog.ttl", BOOKS)
        loans = self.write("loans/loans.ttl", "lib:loan1 a lib:Loan ; lib:item lib:no-such-book .\n")
        shapes = self.write("loans/shapes.ttl", "lib:LoanShape a sh:NodeShape ; sh:targetClass lib:Loan ;\n"
                                                "    sh:property [ sh:path lib:item ; sh:class lib:Book ] .\n")
        code, out = self.gate([catalog, loans], [shapes])
        self.assertEqual(code, 1)
        self.assertIn("Violation on https://id.example.org/library/loan1 path https://id.example.org/library/item", out)

    def test_a_shapes_file_left_out_of_the_gate_fails(self):
        listed = self.write("modules/catalog/catalog-shapes.ttl", SHAPES)
        self.write("modules/catalog/shapes.ttl", "")  # not *-shapes.ttl, so not required
        self.write("modules/catalog/reshapes.ttl", "")
        left_out = self.write("modules/loans/loans-shapes.ttl", "")
        data = self.write("books.ttl", BOOKS)
        code, out = self.gate([data], [listed], "--every-shapes-file-under", os.path.join(self.dir, "modules"))
        self.assertEqual(code, 1)
        self.assertIn(f"shapes file not in the gate: {left_out.replace(os.sep, '/')}", out)   # one name on every system
        code, out = self.gate([data], [listed, left_out], "--every-shapes-file-under", os.path.join(self.dir, "modules"))
        self.assertEqual(code, 0, out)

    def test_an_unreadable_file_is_a_usage_error(self):
        bad = self.write("bad.ttl", "lib:dune a .\n")
        self.assertEqual(self.gate([bad], [self.write("shapes.ttl", SHAPES)])[0], 2)

    def test_an_info_result_fails_too(self):
        shapes = SHAPES.replace("sh:minCount 1 ]", "sh:minCount 1 ; sh:severity sh:Info ]")
        code, out = self.gate([self.write("books.ttl", BOOKS + "lib:emma a lib:Book .\n")], [self.write("shapes.ttl", shapes)])
        self.assertEqual(code, 1)
        self.assertIn("Info on https://id.example.org/library/emma", out)

    def test_a_rule_that_supplies_a_missing_value_fails(self):
        # The rule would add the label the shape requires; the gate refuses rules instead of running them.
        rule = SHAPES + ("lib:LabelRule a sh:NodeShape ; sh:targetClass lib:Book ;\n"
                         "    sh:rule [ a sh:TripleRule ; sh:subject sh:this ; sh:predicate rdfs:label ; sh:object \"x\"@en ] .\n")
        code, out = self.gate([self.write("books.ttl", BOOKS + "lib:emma a lib:Book .\n")], [self.write("shapes.ttl", rule)])
        self.assertEqual(code, 1)
        self.assertIn("FAIL Rule on https://id.example.org/library/LabelRule: sh:rule is not allowed", out)

    def test_a_shapes_root_that_is_not_a_directory_is_a_usage_error(self):
        data, shapes = self.write("books.ttl", BOOKS), self.write("shapes.ttl", SHAPES)
        code, out = self.gate([data], [shapes], "--every-shapes-file-under", os.path.join(self.dir, "no-such-dir"))
        self.assertEqual(code, 2)
        self.assertIn("ERROR not a directory", out)
        self.assertEqual(self.gate([data], [shapes], "--every-shapes-file-under", data)[0], 2)

    def test_a_malformed_shape_is_a_usage_error(self):
        bad = SHAPES.replace("sh:minCount 1", 'sh:minCount "one"')
        self.assertEqual(self.gate([self.write("books.ttl", BOOKS)], [self.write("shapes.ttl", bad)])[0], 2)


DECLARED = """\
    @prefix owl: <http://www.w3.org/2002/07/owl#> .
    lib:Book a owl:Class . lib:Copy a owl:Class .
    lib:genre a owl:ObjectProperty ; rdfs:domain lib:Book ; rdfs:range skos:Concept .
    lib:pages a owl:DatatypeProperty ; rdfs:domain lib:Book ; rdfs:range xsd:integer .
    lib:note a owl:AnnotationProperty .
    """
CARDINALITIES = """\
    lib:BookShape a sh:NodeShape ; sh:targetClass lib:Book ; sh:property lib:BookShape-genre, lib:BookShape-pages .
    lib:BookShape-genre a sh:PropertyShape ; sh:path lib:genre ; sh:minCount 1 .
    lib:BookShape-pages a sh:PropertyShape ; sh:path lib:pages ; sh:maxCount 1 .
    lib:NoteShape a sh:NodeShape ; sh:targetSubjectsOf lib:note ; sh:property [ sh:path lib:note ; sh:maxCount 1 ] .
    """


class Cardinality(Files):
    def check(self, data, shapes):
        return run_main(check_cardinality.main, ["--shapes", self.write("shapes.ttl", shapes),
                                                 "--data", self.write("data.ttl", data)])

    def test_every_property_shaped_passes(self):
        code, out = self.check(DECLARED, CARDINALITIES)
        self.assertEqual(code, 0, out)
        self.assertIn("(3 properties)", out)

    def test_the_skill_skeletons_pass(self):
        templates = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "templates")
        code, out = run_main(check_cardinality.main, ["--shapes", os.path.join(templates, "shapes-skeleton.ttl"),
                                                      "--data", os.path.join(templates, "ontology-skeleton.ttl")])
        self.assertEqual(code, 0, out)
        self.assertIn("(5 properties)", out)

    def test_a_property_with_no_cardinality_fails(self):
        shapes = CARDINALITIES.replace("sh:path lib:pages ; sh:maxCount 1", "sh:path lib:pages ; sh:datatype xsd:integer")
        code, out = self.check(DECLARED, shapes)
        self.assertEqual(code, 1)
        self.assertIn("FAIL cardinality: https://id.example.org/library/pages has no applied property shape", out)
        self.assertNotIn("library/genre", out)

    def test_a_declared_unused_property_still_needs_one(self):
        shapes = CARDINALITIES.replace("lib:NoteShape a sh:NodeShape ; sh:targetSubjectsOf lib:note ; sh:property [ sh:path lib:note ; sh:maxCount 1 ] .\n", "")
        code, out = self.check(DECLARED, shapes)
        self.assertEqual(code, 1)
        self.assertIn("FAIL cardinality: https://id.example.org/library/note has no applied property shape", out)

    def test_a_shape_for_another_class_does_not_count(self):
        # pages has domain Book; its only cardinality sits under a shape that targets Copy, so no Book is checked.
        shapes = CARDINALITIES.replace("sh:property lib:BookShape-genre, lib:BookShape-pages", "sh:property lib:BookShape-genre") \
            + "lib:CopyShape a sh:NodeShape ; sh:targetClass lib:Copy ; sh:property lib:BookShape-pages .\n"
        code, out = self.check(DECLARED, shapes)
        self.assertEqual(code, 1, out)
        self.assertIn("FAIL cardinality: https://id.example.org/library/pages", out)

    def test_a_shape_for_a_superclass_of_the_domain_counts(self):
        data = DECLARED + "lib:Item a owl:Class . lib:Book rdfs:subClassOf lib:Item .\n"
        shapes = CARDINALITIES.replace("sh:targetClass lib:Book", "sh:targetClass lib:Item")
        self.assertEqual(self.check(data, shapes)[0], 0)
        shapes = CARDINALITIES.replace("sh:targetClass lib:Book", "sh:targetClass lib:Copy")
        self.assertEqual(self.check(data, shapes)[0], 1)

    def test_an_implicit_class_target_counts(self):
        shapes = "@prefix owl: <http://www.w3.org/2002/07/owl#> .\n" + CARDINALITIES.replace(
            "lib:BookShape a sh:NodeShape ; sh:targetClass lib:Book ;", "lib:Book a sh:NodeShape, owl:Class ;")
        code, out = self.check(DECLARED, shapes)
        self.assertEqual(code, 0, out)

    def test_a_shape_reached_through_node_and_or_counts(self):
        # The cardinalities sit in shapes nothing targets; the targeted shape reaches them through sh:node and sh:and.
        for reuse in ("sh:node lib:Inner", "sh:and ( lib:Inner )", "sh:or ( lib:Inner )", "sh:xone ( lib:Inner )"):
            with self.subTest(reuse=reuse):
                shapes = CARDINALITIES.replace("lib:BookShape a sh:NodeShape ; sh:targetClass lib:Book ; sh:property lib:BookShape-genre, lib:BookShape-pages .",
                                               f"lib:BookShape a sh:NodeShape ; sh:targetClass lib:Book ; {reuse} .\n"
                                               "lib:Inner a sh:NodeShape ; sh:property lib:BookShape-genre, lib:BookShape-pages .")
                code, out = self.check(DECLARED, shapes)
                self.assertEqual(code, 0, out)

    def test_a_shape_below_a_property_shape_does_not_count(self):
        # Inner applies to the values of genre, not to books, so it says nothing about a book's genre or pages.
        shapes = CARDINALITIES.replace("sh:property lib:BookShape-genre, lib:BookShape-pages .",
                                       "sh:property [ sh:path lib:other ; sh:node lib:Inner ] .\n"
                                       "lib:Inner a sh:NodeShape ; sh:property lib:BookShape-genre, lib:BookShape-pages .")
        code, out = self.check(DECLARED, shapes)
        self.assertEqual(code, 1, out)
        self.assertIn("FAIL cardinality: https://id.example.org/library/genre", out)
        self.assertIn("FAIL cardinality: https://id.example.org/library/pages", out)

    def test_a_sparql_target_counts_for_no_property(self):
        # The query selects copies here; the check does not run queries, so neither query can count.
        for cls in ("Book", "Copy"):
            with self.subTest(cls=cls):
                shapes = CARDINALITIES.replace("sh:targetClass lib:Book", "sh:target [ a sh:SPARQLTarget ; sh:select "
                                               f"\"SELECT ?this WHERE {{ ?this a <https://id.example.org/library/{cls}> }}\" ]")
                code, out = self.check(DECLARED, shapes)
                self.assertEqual(code, 1, out)
                self.assertIn("FAIL cardinality: https://id.example.org/library/pages", out)

    def test_an_instance_target_counts_only_for_its_own_class(self):
        target = CARDINALITIES.replace("sh:targetClass lib:Book", "sh:targetNode lib:dune")
        self.assertEqual(self.check(DECLARED + "lib:dune a lib:Book .\n", target)[0], 0)
        code, out = self.check(DECLARED + "lib:dune a lib:Copy .\n", target)
        self.assertEqual(code, 1, out)
        self.assertIn("FAIL cardinality: https://id.example.org/library/pages", out)
        self.assertEqual(self.check(DECLARED, target)[0], 1)  # a node the data does not type shows nothing
        # One paperback does not stand in for every book, as sh:targetClass lib:Paperback does not.
        paperback = DECLARED + "lib:Paperback a owl:Class ; rdfs:subClassOf lib:Book .\nlib:dune a lib:Paperback .\n"
        code, out = self.check(paperback, target)
        self.assertEqual(code, 1, out)
        self.assertIn("FAIL cardinality: https://id.example.org/library/pages", out)

    def test_an_objects_or_subjects_target_counts_only_for_its_own_class(self):
        for kind, good, bad in (("sh:targetObjectsOf", {"d": "Copy", "r": "Book"}, {"d": "Book", "r": "Copy"}),
                                ("sh:targetSubjectsOf", {"d": "Book", "r": "Copy"}, {"d": "Copy", "r": "Book"})):
            with self.subTest(kind=kind):
                target = CARDINALITIES.replace("sh:targetClass lib:Book", f"{kind} lib:shelved")
                declared = DECLARED + "lib:shelved a owl:ObjectProperty ; rdfs:domain lib:{d} ; rdfs:range lib:{r} .\n"
                shelved = "lib:ShelvedShape a sh:NodeShape ; sh:targetSubjectsOf lib:shelved ; sh:property [ sh:path lib:shelved ; sh:maxCount 1 ] .\n"
                code, out = self.check(declared.format(**good), target + shelved)
                self.assertEqual(code, 0, out)
                for wrong in (bad, {**good, "r" if kind == "sh:targetObjectsOf" else "d": "Paperback"}):
                    subclass = "lib:Paperback a owl:Class ; rdfs:subClassOf lib:Book .\n"
                    code, out = self.check(declared.format(**wrong) + subclass, target + shelved)
                    self.assertEqual(code, 1, out)
                    self.assertIn("FAIL cardinality: https://id.example.org/library/pages", out)

    def test_a_property_with_no_domain_needs_its_subjects_targeted(self):
        # The annotation is used on a book and its only cardinality sits under a shape on copies.
        shapes = CARDINALITIES.replace("lib:NoteShape a sh:NodeShape ; sh:targetSubjectsOf lib:note ;",
                                       "lib:NoteShape a sh:NodeShape ; sh:targetClass lib:Copy ;")
        code, out = self.check(DECLARED + 'lib:dune a lib:Book ; lib:note "x"@en, "y"@en .\n', shapes)
        self.assertEqual(code, 1, out)
        self.assertIn("FAIL cardinality: https://id.example.org/library/note", out)

    def test_an_empty_node_shape_fails(self):
        # A class with no properties gets no node shape (shapes-skeleton.ttl); one that holds nothing can never fail.
        code, out = self.check(DECLARED, CARDINALITIES + "lib:CopyShape a sh:NodeShape ; sh:targetClass lib:Copy .\n")
        self.assertEqual(code, 1)
        self.assertIn("FAIL empty-shape: https://id.example.org/library/CopyShape holds no property shape and no constraint", out)

    def test_a_node_shape_with_a_constraint_but_no_property_shape_passes(self):
        code, out = self.check(DECLARED, CARDINALITIES + "lib:CopyShape a sh:NodeShape ; sh:targetClass lib:Copy ; sh:closed true .\n")
        self.assertEqual(code, 0, out)

    def test_a_deactivated_shape_is_not_applied(self):
        for dead in ("lib:BookShape-pages a sh:PropertyShape ; sh:deactivated true ;",
                     "lib:BookShape a sh:NodeShape ; sh:deactivated true ;"):
            with self.subTest(dead=dead):
                shapes = CARDINALITIES.replace(dead.replace(" sh:deactivated true ;", ""), dead)
                code, out = self.check(DECLARED, shapes)
                self.assertEqual(code, 1, out)
                self.assertIn("FAIL cardinality: https://id.example.org/library/pages", out)

    def test_a_property_shape_nothing_targets_is_not_applied(self):
        shapes = CARDINALITIES.replace("sh:property lib:BookShape-genre, lib:BookShape-pages", "sh:property lib:BookShape-genre")
        code, out = self.check(DECLARED, shapes)
        self.assertEqual(code, 1)
        self.assertIn("FAIL cardinality: https://id.example.org/library/pages", out)

    def test_a_property_shape_with_its_own_target_is_applied(self):
        loose = CARDINALITIES.replace("sh:property lib:BookShape-genre, lib:BookShape-pages", "sh:property lib:BookShape-genre")
        own = loose.replace("lib:BookShape-pages a sh:PropertyShape ;", "lib:BookShape-pages a sh:PropertyShape ; sh:targetClass lib:Book ;")
        self.assertEqual(self.check(DECLARED, own)[0], 0)
        other = loose.replace("lib:BookShape-pages a sh:PropertyShape ;", "lib:BookShape-pages a sh:PropertyShape ; sh:targetClass lib:Copy ;")
        self.assertEqual(self.check(DECLARED, other)[0], 1)

    def test_an_unreadable_file_is_a_usage_error(self):
        self.assertEqual(self.check("lib:x a .\n", CARDINALITIES)[0], 2)
        self.assertEqual(run_main(check_cardinality.main, ["--shapes", os.path.join(self.dir, "none.ttl"),
                                                           "--data", self.write("d.ttl", DECLARED)])[0], 2)


class AppliedShapeParity(Files):
    """check_cardinality.py and ontology-to-lpg's check_projection_rules.py read the same shapes as applied.
    The two stay separate code because a project copies this skill's scripts without the other skill."""

    @classmethod
    def setUpClass(cls):
        folder = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "ontology-to-lpg", "scripts")
        sys.path.append(folder)
        try:
            cls.projection = importlib.import_module("check_projection_rules")
        finally:
            sys.path.remove(folder)

    def paths(self, shapes):
        g = Graph().parse(data=PREFIXES + "@prefix owl: <http://www.w3.org/2002/07/owl#> .\n" + textwrap.dedent(shapes), format="turtle")
        return ({str(p).rsplit("/", 1)[-1] for p, _ in check_cardinality.applied_property_shapes(g)},
                {str(p).rsplit("/", 1)[-1] for p, _ in self.projection.applied_property_shapes(g)})

    def test_both_read_the_same_shapes_as_applied(self):
        inner = "lib:Inner a sh:NodeShape ; sh:property [ sh:path lib:pages ; sh:maxCount 1 ] .\n"
        own = "sh:property [ sh:path lib:pages ; sh:maxCount 1 ]"
        cases = {
            "class target": (f"lib:S a sh:NodeShape ; sh:targetClass lib:Book ; {own} .", {"pages"}),
            "instance target": (f"lib:S a sh:NodeShape ; sh:targetNode lib:dune ; {own} .", {"pages"}),
            "subjects target": (f"lib:S a sh:NodeShape ; sh:targetSubjectsOf lib:pages ; {own} .", {"pages"}),
            "objects target": (f"lib:S a sh:NodeShape ; sh:targetObjectsOf lib:item ; {own} .", {"pages"}),
            "implicit class": (f"lib:Book a sh:NodeShape, owl:Class ; {own} .", {"pages"}),
            "no target": (f"lib:S a sh:NodeShape ; {own} .", set()),
            "deactivated root": (f"lib:S a sh:NodeShape ; sh:targetClass lib:Book ; sh:deactivated true ; {own} .", set()),
            "deactivated property shape": ("lib:S a sh:NodeShape ; sh:targetClass lib:Book ; "
                                           "sh:property [ sh:path lib:pages ; sh:maxCount 1 ; sh:deactivated true ] .", set()),
            "sh:node": ("lib:S a sh:NodeShape ; sh:targetClass lib:Book ; sh:node lib:Inner .\n" + inner, {"pages"}),
            "sh:and": ("lib:S a sh:NodeShape ; sh:targetClass lib:Book ; sh:and ( lib:Inner ) .\n" + inner, {"pages"}),
            "sh:or": ("lib:S a sh:NodeShape ; sh:targetClass lib:Book ; sh:or ( lib:Inner ) .\n" + inner, {"pages"}),
            "sh:xone": ("lib:S a sh:NodeShape ; sh:targetClass lib:Book ; sh:xone ( lib:Inner ) .\n" + inner, {"pages"}),
            "deactivated sh:node": ("lib:S a sh:NodeShape ; sh:targetClass lib:Book ; sh:node lib:Inner .\n"
                                    + inner.replace("sh:NodeShape ;", "sh:NodeShape ; sh:deactivated true ;"), set()),
        }
        for name, (shapes, expected) in cases.items():
            with self.subTest(name):
                self.assertEqual(self.paths(shapes), (expected, expected))

    def test_the_two_recorded_differences(self):
        # Rule 2 asks whether any node's value is checked, and the loader's list reads that, so a shape below a
        # property shape counts there; here it says nothing about the root's own nodes.
        below = ("lib:S a sh:NodeShape ; sh:targetClass lib:Book ; sh:property [ sh:path lib:item ; sh:node lib:Inner ] .\n"
                 "lib:Inner a sh:NodeShape ; sh:property [ sh:path lib:pages ; sh:maxCount 1 ] .\n")
        self.assertEqual(self.paths(below), ({"item"}, {"item", "pages"}))
        # A property shape with its own target applies to its target's nodes; the projection reads property shapes
        # only through a node shape's sh:property.
        self.assertEqual(self.paths("lib:P a sh:PropertyShape ; sh:path lib:pages ; sh:maxCount 1 ; sh:targetClass lib:Book .\n"),
                         ({"pages"}, set()))


CORE_V1 = """\
    lib:dune a lib:Book ; rdfs:label "Dune"@en .
    """
LOANS = """\
    lib:loan1 a lib:Loan ; lib:item lib:dune .
    """
LOAN_SHAPES = """\
    lib:LoanShape a sh:NodeShape ; sh:targetClass lib:Loan ;
        sh:property [ sh:path lib:item ; sh:class lib:Book ; sh:minCount 1 ] .
    """


def sha256(path):
    with open(path, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()

TYPES = """\
    lib:dune a lib:Classic .
    """
NEEDS_BOOK = """\
    lib:Shelf a sh:NodeShape ; sh:targetNode lib:dune ; sh:property [ sh:path rdf:type ; sh:hasValue lib:Classic ] .
    """


class Packages(Files):
    def package(self, module, version, data, shapes="", depends_on=None):
        folder = os.path.join("releases", module, version)
        files = {f"{module}.ttl": self.write(os.path.join(folder, f"{module}.ttl"), data),
                 "shapes.ttl": self.write(os.path.join(folder, "shapes.ttl"), shapes)}
        manifest = {"module": module, "version": version, "depends_on": depends_on or {},
                    "files": {n: sha256(p) for n, p in files.items()}}
        with open(os.path.join(self.dir, folder, "manifest.json"), "w", encoding="utf-8", newline="\n") as f:
            json.dump(manifest, f)
        return os.path.join(self.dir, folder)

    def check(self, pins):
        expect = self.write("packages.txt", "# pinned by hand\n" + "".join(p + "\n" for p in pins), False)
        return run_main(check_packages.main, ["--releases", os.path.join(self.dir, "releases"), "--expect", expect])

    def setUp(self):
        super().setUp()
        self.package("catalog", "1.0.0", CORE_V1)
        self.loans = self.package("loans", "1.0.0", LOANS, LOAN_SHAPES, {"catalog": "1.0.0"})
        self.pins = ["catalog 1.0.0", "loans 1.0.0"]

    def test_clean_packages_pass(self):
        code, out = self.check(self.pins)
        self.assertEqual(code, 0, out)
        self.assertIn("2 release packages", out)

    def test_a_package_without_its_closure_fails(self):
        self.package("loans", "1.0.0", LOANS, LOAN_SHAPES, {})
        code, out = self.check(self.pins)
        self.assertEqual(code, 1)
        self.assertIn("loans 1.0.0: Violation on https://id.example.org/library/loan1", out)

    def test_a_changed_file_fails(self):
        with open(os.path.join(self.loans, "loans.ttl"), "a", encoding="utf-8", newline="\n") as f:
            f.write("lib:loan2 a lib:Loan ; lib:item lib:dune .\n")
        code, out = self.check(self.pins)
        self.assertEqual(code, 1)
        self.assertIn("loans 1.0.0: loans.ttl does not match its manifest hash", out)

    def test_a_file_outside_the_manifest_fails(self):
        self.write("releases/loans/1.0.0/notes.md", "", False)
        code, out = self.check(self.pins)
        self.assertEqual(code, 1)
        self.assertIn("loans 1.0.0: notes.md is not in the manifest", out)

    def test_an_unpinned_or_missing_package_fails(self):
        code, out = self.check(["catalog 1.0.0", "loans 2.0.0"])
        self.assertEqual(code, 1)
        self.assertIn("loans 1.0.0: package folder not pinned", out)
        self.assertIn("loans 2.0.0: pinned but no package folder", out)

    def test_a_required_version_that_does_not_exist_fails(self):
        self.package("loans", "1.0.0", LOANS, LOAN_SHAPES, {"catalog": "9.0.0"})
        code, out = self.check(self.pins)
        self.assertEqual(code, 1)
        self.assertIn("loans 1.0.0: cannot load the package or its closure", out)

    def test_the_highest_release_of_a_dependency_is_loaded(self):
        # loans needs catalog 1.0.0 directly and 1.10.0 through reviews; only 1.10.0 is loaded.
        self.package("catalog", "1.10.0", CORE_V1)
        self.package("reviews", "1.0.0", "", "", {"catalog": "1.10.0"})
        releases = os.path.join(self.dir, "releases")
        # Both orders: the lower release reached first, and the higher reached first.
        for order in ({"catalog": "1.0.0", "reviews": "1.0.0"}, {"reviews": "1.0.0", "catalog": "1.0.0"}):
            with self.subTest(order=list(order)):
                self.assertEqual(check_packages.closure(releases, order), {"catalog": "1.10.0", "reviews": "1.0.0"})

    def test_a_release_candidate_sorts_before_its_release(self):
        self.assertLess(check_packages.version_key("1.0.0-rc.1"), check_packages.version_key("1.0.0"))
        self.assertLess(check_packages.version_key("1.9.0"), check_packages.version_key("1.10.0"))

    def test_a_losing_release_brings_no_dependencies(self):
        # catalog 1.0.0 needs types 1.0.0, which types the book; catalog 1.1.0 does not. reviews needs
        # catalog 1.1.0, so 1.1.0 wins and types must not be loaded, in either order of the requirements.
        self.package("types", "1.0.0", TYPES)
        self.package("catalog", "1.0.0", CORE_V1, depends_on={"types": "1.0.0"})
        self.package("catalog", "1.1.0", CORE_V1)
        self.package("reviews", "1.0.0", "", depends_on={"catalog": "1.1.0"})
        releases = os.path.join(self.dir, "releases")
        for order in ({"catalog": "1.0.0", "reviews": "1.0.0"}, {"reviews": "1.0.0", "catalog": "1.0.0"}):
            with self.subTest(order=list(order)):
                self.assertEqual(check_packages.closure(releases, order), {"catalog": "1.1.0", "reviews": "1.0.0"})
        self.package("shelf", "1.0.0", "", "@prefix rdf: <http://www.w3.org/1999/02/22-rdf-syntax-ns#> .\n" + NEEDS_BOOK,
                             {"reviews": "1.0.0", "catalog": "1.0.0"})
        fails = check_packages.check_package(releases, "shelf", "1.0.0")
        self.assertTrue(any("Violation on https://id.example.org/library/dune" in f for f in fails), fails)

    def test_pre_releases_follow_semver_precedence(self):
        k = check_packages.version_key
        self.assertLess(k("1.0.0-rc.2"), k("1.0.0-rc.10"))
        self.assertLess(k("1.0.0-rc.10"), k("1.0.0"))
        self.assertLess(k("1.0.0-alpha"), k("1.0.0-alpha.1"))
        self.assertLess(k("1.0.0-1"), k("1.0.0-alpha"))
        self.package("catalog", "1.0.0-rc.2", CORE_V1)
        self.package("catalog", "1.0.0-rc.10", CORE_V1)
        releases = os.path.join(self.dir, "releases")
        self.assertEqual(check_packages.closure(releases, {"catalog": "1.0.0-rc.2"}), {"catalog": "1.0.0-rc.2"})
        self.package("bridge", "1.0.0", "", depends_on={"catalog": "1.0.0-rc.10"})
        self.assertEqual(check_packages.closure(releases, {"catalog": "1.0.0-rc.2", "bridge": "1.0.0"}),
                         {"catalog": "1.0.0-rc.10", "bridge": "1.0.0"})

    def test_a_closure_is_numeric_not_textual(self):
        self.package("catalog", "1.9.0", CORE_V1)
        self.package("catalog", "1.10.0", CORE_V1)
        self.package("bridge", "1.0.0", "", depends_on={"catalog": "1.10.0"})
        releases = os.path.join(self.dir, "releases")
        self.assertEqual(check_packages.closure(releases, {"catalog": "1.9.0", "bridge": "1.0.0"})["catalog"], "1.10.0")

    def test_each_broken_manifest_or_file_fails(self):
        def manifest(**kw):
            path = os.path.join(self.loans, "manifest.json")
            with open(path, encoding="utf-8") as f:
                m = json.load(f)
            m.update(kw)
            with open(path, "w", encoding="utf-8", newline="\n") as f:
                json.dump(m, f)
        cases = [
            (lambda: manifest(files=["loans.ttl"]), 'no readable manifest.json: manifest "files" is not an object'),
            (lambda: manifest(depends_on=["catalog"]), 'no readable manifest.json: manifest "depends_on" is not an object'),
            (lambda: Path(self.loans, "manifest.json").write_text("{not json", encoding="utf-8", newline="\n"), "no readable manifest.json"),
            (lambda: os.remove(os.path.join(self.loans, "shapes.ttl")), "shapes.ttl is in the manifest but missing"),
        ]
        for i, (breakit, message) in enumerate(cases):
            with self.subTest(case=i):
                self.loans = self.package("loans", "1.0.0", LOANS, LOAN_SHAPES, {"catalog": "1.0.0"})
                breakit()
                code, out = self.check(self.pins)
                self.assertEqual(code, 1, out)
                self.assertIn("loans 1.0.0: " + message, out)

    def test_a_package_without_its_turtle_or_with_bad_turtle_fails(self):
        self.package("loans", "1.0.0", LOANS, LOAN_SHAPES, {"catalog": "1.0.0"})
        os.rename(os.path.join(self.loans, "loans.ttl"), os.path.join(self.loans, "other.ttl"))
        code, out = self.check(self.pins)
        self.assertIn("loans 1.0.0: no loans.ttl", out)
        self.package("loans", "1.0.0", "lib:loan1 a .\n", LOAN_SHAPES, {"catalog": "1.0.0"})
        os.remove(os.path.join(self.loans, "other.ttl"))
        code, out = self.check(self.pins)
        self.assertEqual(code, 1)
        self.assertIn("loans 1.0.0: cannot parse or apply the package or its closure", out)

    def test_a_rule_in_package_shapes_fails(self):
        rule = LOAN_SHAPES + ("lib:Fix a sh:NodeShape ; sh:targetClass lib:Loan ;\n"
                              "    sh:rule [ a sh:TripleRule ; sh:subject sh:this ; sh:predicate lib:item ; sh:object lib:dune ] .\n")
        self.package("loans", "1.0.0", LOANS, rule, {"catalog": "1.0.0"})
        code, out = self.check(self.pins)
        self.assertEqual(code, 1)
        self.assertIn("loans 1.0.0: Rule on https://id.example.org/library/Fix: sh:rule is not allowed", out)

    def test_an_empty_releases_folder_fails(self):
        empty = os.path.join(self.dir, "empty")
        os.makedirs(empty)
        code, out = run_main(check_packages.main, ["--releases", empty, "--expect", self.write("p.txt", "", False)])
        self.assertEqual(code, 1)
        self.assertIn("FAIL no release package under", out)

    def test_a_closure_that_never_settles_fails(self):
        # a 1.0.0 needs b 1.0.0, which needs a 2.0.0; a 2.0.0 needs nothing, so b drops and a 1.0.0 returns.
        self.package("a", "1.0.0", "", depends_on={"b": "1.0.0"})
        self.package("b", "1.0.0", "", depends_on={"a": "2.0.0"})
        self.package("a", "2.0.0", "")
        with self.assertRaisesRegex(ValueError, "does not settle"):
            check_packages.closure(os.path.join(self.dir, "releases"), {"a": "1.0.0"})

    def test_bad_arguments_are_usage_errors(self):
        self.assertEqual(run_main(check_packages.main, ["--releases", os.path.join(self.dir, "nope"),
                                                        "--expect", self.write("p.txt", "", False)])[0], 2)
        bad = self.write("bad.txt", "loans one\n", False)
        self.assertEqual(run_main(check_packages.main, ["--releases", os.path.join(self.dir, "releases"), "--expect", bad])[0], 2)


CODED = """\
    lib:dune a lib:Book ; lib:genre lib:fiction ; lib:format lib:hardback .
    lib:Genre a skos:ConceptScheme .
    lib:Format a skos:ConceptScheme .
    lib:fiction a skos:Concept ; skos:inScheme lib:Genre .
    lib:poetry a skos:Concept ; skos:inScheme lib:Genre .
    lib:hardback a skos:Concept ; skos:inScheme lib:Format .
    """
GENRE_SHAPE = """\
    lib:GenreValue a sh:NodeShape ; sh:targetObjectsOf lib:genre ;
        sh:property [ sh:path skos:inScheme ; sh:hasValue lib:Genre ] .
    """
FORMAT_SHAPE = """\
    lib:BookFormat a sh:NodeShape ; sh:targetClass lib:Book ;
        sh:property [ sh:path lib:format ; sh:node lib:InFormat ] .
    lib:InFormat a sh:NodeShape ; sh:property [ sh:path skos:inScheme ; sh:hasValue lib:Format ] .
    """


class CodeLists(Files):
    def check(self, data, shapes, *extra):
        return run_main(check_code_lists.main, ["--shapes", self.write("shapes.ttl", shapes),
                                                "--data", self.write("data.ttl", data), *extra])

    def test_both_shape_forms_pass(self):
        code, out = self.check(CODED, GENRE_SHAPE + FORMAT_SHAPE)
        self.assertEqual(code, 0, out)
        self.assertIn("(2 properties)", out)

    def test_a_property_with_no_shape_fails(self):
        code, out = self.check(CODED, GENRE_SHAPE)
        self.assertEqual(code, 1)
        self.assertIn("FAIL covered: https://id.example.org/library/format takes values from", out)

    def test_class_skos_concept_is_not_a_membership_shape(self):
        shape = FORMAT_SHAPE.replace("sh:node lib:InFormat", "sh:class skos:Concept")
        code, out = self.check(CODED, GENRE_SHAPE + shape)
        self.assertEqual(code, 1)
        self.assertIn("FAIL covered: https://id.example.org/library/format", out)

    def test_a_shape_on_another_path_is_not_a_membership_shape(self):
        shape = FORMAT_SHAPE.replace("sh:path skos:inScheme ; sh:hasValue lib:Format", "sh:path skos:broader ; sh:hasValue lib:Format")
        code, out = self.check(CODED, GENRE_SHAPE + shape)
        self.assertEqual(code, 1)
        self.assertIn("FAIL covered: https://id.example.org/library/format", out)

    def test_a_value_in_another_list_fails(self):
        data = CODED + "lib:emma a lib:Book ; lib:genre lib:hardback .\n"
        code, out = self.check(data, GENRE_SHAPE + FORMAT_SHAPE)
        self.assertEqual(code, 1)
        self.assertIn("FAIL same-list: https://id.example.org/library/genre on https://id.example.org/library/emma", out)

    def test_a_shape_that_cannot_fail_fails(self):
        shape = GENRE_SHAPE.replace("sh:targetObjectsOf lib:genre ;", "sh:targetObjectsOf lib:genre ; sh:deactivated true ;")
        code, out = self.check(CODED, shape + FORMAT_SHAPE)
        self.assertEqual(code, 1)
        self.assertIn("FAIL bites: https://id.example.org/library/genre: moving https://id.example.org/library/dune's value to "
                      "https://id.example.org/library/hardback does not fire the shape for https://id.example.org/library/Genre", out)

    def test_one_code_list_cannot_test_its_shape(self):
        data = CODED.replace("lib:format lib:hardback ", "").replace("lib:Format a skos:ConceptScheme .\n", "") \
            .replace("lib:hardback a skos:Concept ; skos:inScheme lib:Format .\n", "")
        code, out = self.check(data, GENRE_SHAPE)
        self.assertEqual(code, 1)
        self.assertIn("FAIL bites: https://id.example.org/library/genre: no concept of another code list to test its shapes with", out)

    def test_a_scheme_left_out_is_not_a_code_list(self):
        code, out = self.check(CODED, GENRE_SHAPE, "--not-code-list=https://id.example.org/library/Format")
        self.assertEqual(code, 1)  # genre can no longer be tested against another list
        self.assertNotIn("library/format", out)

    def test_a_literal_value_fails_same_list(self):
        code, out = self.check(CODED + 'lib:emma a lib:Book ; lib:genre "prose" .\n', GENRE_SHAPE + FORMAT_SHAPE)
        self.assertEqual(code, 1)
        self.assertIn("FAIL same-list: https://id.example.org/library/genre on https://id.example.org/library/emma is prose", out)

    def test_a_value_with_no_list_fails_same_list(self):
        code, out = self.check(CODED + "lib:emma a lib:Book ; lib:genre lib:unlisted .\n", GENRE_SHAPE + FORMAT_SHAPE)
        self.assertEqual(code, 1)
        self.assertIn("is https://id.example.org/library/unlisted, which is not in https://id.example.org/library/Genre", out)

    def test_a_blank_node_concept_makes_a_code_list_property(self):
        data = CODED + "lib:emma a lib:Book ; lib:shelf [ a skos:Concept ; skos:inScheme lib:Format ] .\n"
        code, out = self.check(data, GENRE_SHAPE + FORMAT_SHAPE)
        self.assertEqual(code, 1)
        self.assertIn("FAIL covered: https://id.example.org/library/shelf", out)

    def test_two_pinned_lists_both_apply(self):
        second = "lib:GenreAlso a sh:NodeShape ; sh:targetObjectsOf lib:genre ;\n    sh:property [ sh:path skos:inScheme ; sh:hasValue lib:Format ] .\n"
        code, out = self.check(CODED, GENRE_SHAPE + second + FORMAT_SHAPE)
        self.assertEqual(code, 1)
        self.assertIn("FAIL same-list: https://id.example.org/library/genre on https://id.example.org/library/dune is "
                      "https://id.example.org/library/fiction, which is not in https://id.example.org/library/Format", out)

    def test_the_test_value_leaves_every_named_list(self):
        # fiction is in Genre and in Format; it sorts first but meets the genre pin, so it is never the witness.
        data = CODED + "lib:fiction skos:inScheme lib:Format .\nlib:afterword a skos:Concept ; skos:inScheme lib:Format .\n"
        code, out = self.check(data, GENRE_SHAPE + FORMAT_SHAPE)
        self.assertEqual(code, 0, out)

    def test_another_shape_firing_is_not_a_bite(self):
        # The genre pin is deactivated; a class constraint fires on the moved value instead. Not proof.
        dead = GENRE_SHAPE.replace("sh:targetObjectsOf lib:genre ;", "sh:targetObjectsOf lib:genre ; sh:deactivated true ;")
        other = "lib:GenreClass a sh:NodeShape ; sh:targetObjectsOf lib:genre ; sh:class lib:GenreTerm .\n"
        data = CODED + "lib:fiction a lib:GenreTerm .\nlib:poetry a lib:GenreTerm .\n"
        code, out = self.check(data, dead + other + FORMAT_SHAPE)
        self.assertEqual(code, 1)
        self.assertIn("does not fire the shape for https://id.example.org/library/Genre", out)

    def test_another_constraint_on_the_carrier_is_not_a_bite(self):
        # The nested pin is deactivated; sh:class on the same property shape fires on the moved value instead.
        carrier = FORMAT_SHAPE.replace("sh:node lib:InFormat ]", "sh:node lib:InFormat ; sh:class lib:FormatTerm ]") \
            .replace("lib:InFormat a sh:NodeShape ;", "lib:InFormat a sh:NodeShape ; sh:deactivated true ;")
        data = CODED + "lib:hardback a lib:FormatTerm .\n"
        code, out = self.check(data, GENRE_SHAPE + carrier)
        self.assertEqual(code, 1)
        self.assertIn("does not fire the shape for https://id.example.org/library/Format", out)

    def test_a_result_the_shape_already_gave_is_not_a_bite(self):
        # The sh:in shape targets only emma, whose genre is already wrong; moving dune's value reaches no
        # shape, so the result the shape already reports for emma must not count as the bite.
        only_emma = ("lib:EmmaGenre a sh:NodeShape ; sh:targetNode lib:emma ;\n"
                     "    sh:property [ sh:path lib:genre ; sh:in ( lib:fiction lib:poetry ) ] .\n")
        data = CODED + "lib:emma a lib:Book ; lib:genre lib:hardback .\n"
        code, out = self.check(data, only_emma + FORMAT_SHAPE)
        self.assertEqual(code, 1)
        self.assertIn("FAIL bites: https://id.example.org/library/genre: moving https://id.example.org/library/dune's value", out)

    def test_a_rule_in_the_shapes_fails(self):
        rule = ("lib:Fix a sh:NodeShape ; sh:targetClass lib:Book ;\n"
                "    sh:rule [ a sh:TripleRule ; sh:subject sh:this ; sh:predicate lib:genre ; sh:object lib:fiction ] .\n")
        code, out = self.check(CODED, GENRE_SHAPE + FORMAT_SHAPE + rule)
        self.assertEqual(code, 1)
        self.assertIn("FAIL bites: the shapes hold a sh:rule", out)

    def test_an_in_list_is_a_membership_constraint(self):
        in_list = ("lib:BookGenre a sh:NodeShape ; sh:targetClass lib:Book ;\n"
                   "    sh:property [ sh:path lib:genre ; sh:in ( lib:fiction lib:poetry ) ] .\n")
        self.assertEqual(self.check(CODED, in_list + FORMAT_SHAPE)[0], 0)
        code, out = self.check(CODED + "lib:emma a lib:Book ; lib:genre lib:hardback .\n", in_list + FORMAT_SHAPE)
        self.assertEqual(code, 1)
        self.assertIn("which is not in sh:in (https://id.example.org/library/fiction https://id.example.org/library/poetry)", out)

    def test_every_value_already_wrong_reports_same_list_only(self):
        data = CODED.replace("lib:genre lib:fiction", "lib:genre lib:hardback")
        code, out = self.check(data, GENRE_SHAPE + FORMAT_SHAPE)
        self.assertEqual(code, 1)
        self.assertIn("FAIL same-list", out)
        self.assertNotIn("FAIL bites", out)

    def test_the_skill_skeletons_pass(self):
        # A loan with a state from the skeleton's loan-state list, so the sh:in shape is exercised, and a
        # second code list, so the bite check has a concept from another list to move the state to.
        templates = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "templates")
        loan = self.write("loan.ttl", "lib:loan1 a lib:Loan ; lib:loanState lib:on-loan .\n"
                                      "lib:Format a skos:ConceptScheme .\n"
                                      "lib:hardback a skos:Concept ; skos:inScheme lib:Format .\n")
        code, out = run_main(check_code_lists.main, ["--shapes", os.path.join(templates, "shapes-skeleton.ttl"),
                                                      "--data", os.path.join(templates, "ontology-skeleton.ttl"), loan,
                                                      "--not-code-list=https://id.example.org/library/lending"])
        self.assertEqual(code, 0, out)
        self.assertIn("(1 properties)", out)

    def test_an_unreadable_file_is_a_usage_error(self):
        self.assertEqual(run_main(check_code_lists.main, ["--shapes", self.write("s.ttl", GENRE_SHAPE),
                                                          "--data", self.write("d.ttl", "lib:x a .\n")])[0], 2)

    def test_definitions_alone_do_not_pass(self):
        # The module declares its lists and no instance (domain-model.md, rule 9), so no property takes a value:
        # the run must fail, not pass over nothing.
        definitions = "\n".join(l for l in CODED.split("\n") if "lib:dune" not in l)
        code, out = self.check(definitions, GENRE_SHAPE + FORMAT_SHAPE)
        self.assertEqual(code, 1)
        self.assertIn("FAIL covered: no property takes a value from any code list (https://id.example.org/library/Format, "
                      "https://id.example.org/library/Genre); pass the shapes tests' illustration file as --data too", out)

    def test_the_skeleton_alone_does_not_pass(self):
        templates = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "templates")
        code, out = run_main(check_code_lists.main, ["--shapes", os.path.join(templates, "shapes-skeleton.ttl"),
                                                      "--data", os.path.join(templates, "ontology-skeleton.ttl"),
                                                      "--not-code-list=https://id.example.org/library/lending"])
        self.assertEqual(code, 1)
        self.assertIn("FAIL covered: no property takes a value from any code list (https://id.example.org/library/loan-state)", out)

    def test_a_shaped_property_no_value_exercises_fails(self):
        # genre is illustrated; format has a membership shape (deactivated, so it would never bite) and no value.
        data = CODED.replace(" ; lib:format lib:hardback", "")
        dead = FORMAT_SHAPE.replace("lib:InFormat a sh:NodeShape ;", "lib:InFormat a sh:NodeShape ; sh:deactivated true ;")
        code, out = self.check(data, GENRE_SHAPE + dead)
        self.assertEqual(code, 1)
        self.assertIn("FAIL unexercised: https://id.example.org/library/format has a membership shape but no value in the data takes it", out)
        self.assertNotIn("library/genre", out)
        self.assertEqual(self.check(data, GENRE_SHAPE + FORMAT_SHAPE)[0], 1)

    def test_a_shaped_property_whose_value_is_in_no_list_fails_same_list(self):
        # The value exists, so this is not "unexercised": same-list must name it.
        data = CODED.replace("lib:format lib:hardback", "lib:format lib:notAConcept")
        code, out = self.check(data, GENRE_SHAPE + FORMAT_SHAPE)
        self.assertEqual(code, 1)
        self.assertIn("FAIL same-list: https://id.example.org/library/format on https://id.example.org/library/dune is "
                      "https://id.example.org/library/notAConcept", out)
        self.assertNotIn("unexercised", out)

    def test_with_no_code_list_declared_same_list_and_unexercised_still_run(self):
        in_list = ("lib:BookGenre a sh:NodeShape ; sh:targetClass lib:Book ;\n"
                   "    sh:property [ sh:path lib:genre ; sh:in ( lib:fiction lib:poetry ) ] .\n")
        code, out = self.check("lib:dune a lib:Book ; lib:genre lib:notAConcept .\n", in_list)
        self.assertEqual(code, 1)
        self.assertIn("FAIL same-list: https://id.example.org/library/genre on https://id.example.org/library/dune is "
                      "https://id.example.org/library/notAConcept", out)
        code, out = self.check("lib:dune a lib:Book .\n", in_list)
        self.assertEqual(code, 1)
        self.assertIn("FAIL unexercised: https://id.example.org/library/genre", out)
        code, out = self.check("lib:dune a lib:Book ; lib:genre lib:fiction .\n", in_list)
        self.assertEqual(code, 0, out)  # a good value: no second list exists, so no bite test applies

    def test_a_module_with_no_code_list_passes_with_no_property(self):
        code, out = self.check("lib:dune a lib:Book ; rdfs:label \"Dune\"@en .\n", "")
        self.assertEqual(code, 0, out)
        self.assertIn("(0 properties)", out)
        code, out = self.check(CODED.replace("lib:genre lib:fiction ; lib:format lib:hardback", "rdfs:label \"Dune\"@en"), "",
                               "--not-code-list=https://id.example.org/library/Genre", "--not-code-list=https://id.example.org/library/Format")
        self.assertEqual(code, 0, out)


if __name__ == "__main__":
    unittest.main()
