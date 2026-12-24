"""Tests for check_answer.py, the exact-answer check, beside the ontology skill's presence runner.

Run from this folder:
  uv run --no-project --python=">=3.11" --with rdflib python -m unittest test_check_answer

Each case writes a candidate, a query and an answer contract to a temporary folder, runs the public entry point
(main, and once the script itself), and asserts the exit code, the verdict, the diagnostic and the typed terms the
report names. The same candidate also goes through run_regression.py, so the presence and absence contracts are
shown to stay as they were. The candidates are deliberately tiny and synthetic: one item with one amount.
"""
import contextlib
import hashlib
import io
import itertools
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import textwrap
import unittest
import warnings
from pathlib import Path
from unittest import mock

import check_answer
from check_answer import judge

run_regression = check_answer.presence_runner()

XSD_INTEGER = "<http://www.w3.org/2001/XMLSchema#integer>"
TEN = f'"10"^^{XSD_INTEGER}'
ELEVEN = f'"11"^^{XSD_INTEGER}'
AMOUNT_QUERY = "SELECT ?amount WHERE { <urn:example:item> <urn:example:amount> ?amount }\n"
NO_NEGATIVE_QUERY = ("# (must be none)\n"
                     "SELECT ?amount WHERE { ?item <urn:example:amount> ?amount FILTER (?amount < 0) }\n")
CONTRACT = {
    "contract": "exact-answer/1",
    "question": "CQ1",
    "query": "queries/amount.rq",
    "variable": "amount",
    "expected": TEN,
    "multiplicity": "exactly-one",
    "comparison": "rdf-term",
    "graph_scope": "default",
    "inference": "none",
    "basis": "The amount agreed with the reviewer before the candidate was built.",
}


def toml(fields):
    """Write a flat TOML table. Literal strings keep the double quotes inside RDF terms readable."""
    return "".join(f"{key} = '{value}'\n" for key, value in fields.items())


def run_main(argv):
    out = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
        code = check_answer.main(argv)
    return code, out.getvalue()


def sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


class Case(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir)
        self.write("queries/amount.rq", AMOUNT_QUERY)
        self.write("queries/no-negative.rq", NO_NEGATIVE_QUERY)
        self.write("expected.csv", "question,status,queries,waits_for\nCQ1,answerable,amount.rq;no-negative.rq,\n")

    def write(self, name, text):
        path = self.dir / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(textwrap.dedent(text), encoding="utf-8", newline="\n")
        return path

    def candidate(self, triples, name="candidate.ttl"):
        return self.write(name, triples)

    def contract(self, name="contract.toml", **changes):
        fields = {**CONTRACT, **changes}
        return self.write(name, toml({k: v for k, v in fields.items() if v is not None}))

    def check(self, *candidates, contract=None, extra=()):
        """Run the exact check with a JSON report; return (exit code, output, the one result)."""
        report = self.dir / "report.json"
        if report.exists():
            report.unlink()
        contract = contract or self.contract()
        argv = ["--contract", str(contract), "--report", str(report), *extra, *map(str, candidates)]
        code, out = run_main(argv)
        if not report.exists():
            return code, out, None
        self.assertReadsBack(report.read_bytes(), contract)
        return code, out, json.loads(report.read_text(encoding="utf-8"))["results"][0]

    def assertReadsBack(self, raw, contract):
        """Every report this script writes is one parse_report accepts, and every result from the contract as it
        reads is one recorded_problem accepts, so the readiness check never refuses a genuine report."""
        data = check_answer.parse_report(raw)
        fields, expectation, contract_sha256 = check_answer.read_contract(contract)
        for result in data["results"]:
            if result["contract_sha256"] == contract_sha256:
                query = Path(contract).parent / fields["query"]
                self.assertIsNone(check_answer.recorded_problem(fields, expectation, query, result))

    def presence(self, *candidates):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            code = run_regression.main(["--expected", str(self.dir / "expected.csv"),
                                        "--queries", str(self.dir / "queries"), *map(str, candidates)])
        return code, out.getvalue()


class ExactInteger(Case):
    def test_eleven_passes_existence_and_fails_exact_ten(self):
        data = self.candidate("<urn:example:item> <urn:example:amount> 11 .\n")
        code, out = self.presence(data)
        self.assertEqual(code, 0, out)
        self.assertIn("answerable 1", out)
        code, out, result = self.check(data)
        self.assertEqual(code, 1, out)
        self.assertEqual((result["status"], result["diagnostic"]), ("fail", "wrong-value"))
        self.assertEqual(result["expected"], TEN)
        self.assertEqual(result["observed"], [ELEVEN])
        self.assertIn(f"FAIL CQ1 ?amount wrong-value: expected {TEN}, observed {ELEVEN}", out)
        self.assertTrue(result["remedy"])

    def test_ten_passes_existence_and_exact_ten(self):
        data = self.candidate("<urn:example:item> <urn:example:amount> 10 .\n")
        self.assertEqual(self.presence(data)[0], 0)
        code, out, result = self.check(data)
        self.assertEqual(code, 0, out)
        self.assertEqual((result["status"], result["diagnostic"]), ("pass", None))
        self.assertEqual(result["observed"], [TEN])
        self.assertIn("PASS CQ1 ?amount", out)

    def test_absence_check_stays_green_and_still_catches_a_negative(self):
        for amount in ("10", "11"):
            with self.subTest(amount=amount):
                self.assertEqual(self.presence(self.candidate(f"<urn:example:item> <urn:example:amount> {amount} .\n"))[0], 0)
        negative = self.candidate("<urn:example:item> <urn:example:amount> -1 .\n")
        code, out = self.presence(negative)
        self.assertEqual(code, 1)
        self.assertIn("no-negative.rq: 1 row(s), expected none", out)

    def test_string_ten_fails_the_strict_datatype_comparison(self):
        data = self.candidate('<urn:example:item> <urn:example:amount> "10" .\n')
        self.assertEqual(self.presence(data)[0], 0)
        code, out, result = self.check(data)
        self.assertEqual(code, 1, out)
        self.assertEqual((result["status"], result["diagnostic"]), ("fail", "wrong-datatype"))
        self.assertEqual(result["observed"], ['"10"^^<http://www.w3.org/2001/XMLSchema#string>'])

    def test_a_language_tagged_ten_fails_as_a_datatype_difference(self):
        code, out, result = self.check(self.candidate('<urn:example:item> <urn:example:amount> "10"@EN .\n'))
        self.assertEqual((code, result["diagnostic"]), (1, "wrong-datatype"), out)
        self.assertEqual(result["observed"], ['"10"@en'])

    def test_a_non_canonical_integer_form_compares_as_rdflib_reads_it(self):
        # rdflib rewrites a valid integer's lexical form to its canonical one on reading, so "010" reads as "10".
        # The contract's expected term is read the same way, so both sides compare canonical forms.
        code, out, result = self.check(self.candidate(f'<urn:example:item> <urn:example:amount> "010"^^{XSD_INTEGER} .\n'))
        self.assertEqual(code, 0, out)
        self.assertEqual(result["observed"], [TEN])
        code, out, result = self.check(self.candidate("<urn:example:item> <urn:example:amount> 10 .\n"),
                                       contract=self.contract(expected=f'"010"^^{XSD_INTEGER}'))
        self.assertEqual((code, result["expected"]), (0, TEN), out)

    def test_a_decimal_keeps_its_trailing_zeros(self):
        # Upstream behaviour, recorded so a change in rdflib shows: unlike an integer, a decimal is not rewritten.
        decimal = "<http://www.w3.org/2001/XMLSchema#decimal>"
        data = self.candidate(f'<urn:example:item> <urn:example:amount> "10.00"^^{decimal} .\n')
        code, out, result = self.check(data, contract=self.contract(expected=f'"10.0"^^{decimal}'))
        self.assertEqual((code, result["diagnostic"]), (1, "wrong-value"), out)
        self.assertEqual(result["observed"], [f'"10.00"^^{decimal}'])

    def test_an_expected_iri_matches_only_that_iri(self):
        contract = self.contract(expected="<urn:example:ten>")
        data = self.candidate("<urn:example:item> <urn:example:amount> <urn:example:ten> .\n")
        self.assertEqual(self.check(data, contract=contract)[0], 0)
        literal = self.candidate('<urn:example:item> <urn:example:amount> "urn:example:ten" .\n', "literal.ttl")
        code, out, result = self.check(literal, contract=contract)
        self.assertEqual((code, result["diagnostic"]), (1, "wrong-datatype"), out)


class RowDiagnostics(Case):
    def test_zero_rows_is_missing(self):
        data = self.candidate("<urn:example:other> <urn:example:amount> 10 .\n")
        code, out, result = self.check(data)
        self.assertEqual((code, result["status"], result["diagnostic"]), (1, "fail", "missing"), out)
        self.assertEqual(result["observed"], [])

    def test_two_identical_rows_are_a_duplicate_not_a_pass(self):
        self.write("queries/amount.rq", "SELECT ?amount WHERE { ?item <urn:example:amount> ?amount }\n")
        data = self.candidate("<urn:example:a> <urn:example:amount> 10 .\n<urn:example:b> <urn:example:amount> 10 .\n")
        code, out, result = self.check(data)
        self.assertEqual((code, result["diagnostic"]), (1, "duplicate"), out)
        self.assertEqual(result["observed"], [TEN, TEN])

    def test_two_different_values_are_reported_as_multiple_values(self):
        self.write("queries/amount.rq", "SELECT ?amount WHERE { ?item <urn:example:amount> ?amount }\n")
        data = self.candidate("<urn:example:a> <urn:example:amount> 10 .\n<urn:example:b> <urn:example:amount> 11 .\n")
        code, out, result = self.check(data)
        self.assertEqual((code, result["diagnostic"]), (1, "multiple-values"), out)
        self.assertEqual(sorted(result["observed"]), [TEN, ELEVEN])

    def test_a_row_with_the_variable_unbound_is_not_a_missing_row(self):
        self.write("queries/amount.rq",
                   "SELECT ?item ?amount WHERE { ?item a <urn:example:Item> "
                   "OPTIONAL { ?item <urn:example:amount> ?amount } }\n")
        data = self.candidate("<urn:example:item> a <urn:example:Item> .\n")
        code, out, result = self.check(data)
        self.assertEqual((code, result["diagnostic"]), (1, "unbound"), out)
        self.assertEqual(result["observed"], [None])
        self.assertIn("observed unbound", out)

    def test_rows_with_the_variable_unbound_are_unbound_however_many_there_are(self):
        self.write("queries/amount.rq",
                   "SELECT ?item ?amount WHERE { ?item a <urn:example:Item> "
                   "OPTIONAL { ?item <urn:example:amount> ?amount } }\n")
        for triples in ("<urn:example:a> a <urn:example:Item> .\n<urn:example:b> a <urn:example:Item> .\n",
                        "<urn:example:a> a <urn:example:Item> .\n<urn:example:b> a <urn:example:Item> .\n"
                        "<urn:example:b> <urn:example:amount> 10 .\n"):
            with self.subTest(triples=triples):
                code, out, result = self.check(self.candidate(triples))
                self.assertEqual((code, result["diagnostic"]), (1, "unbound"), out)

    def test_an_unbound_row_counts_when_only_the_compared_variable_is_projected(self):
        # Iterating an rdflib result skips a solution with no projected variable bound; the check must not.
        self.write("queries/amount.rq",
                   "SELECT ?amount WHERE { ?item a <urn:example:Item> OPTIONAL { ?item <urn:example:amount> ?amount } }\n")
        for triples in ("<urn:example:item> a <urn:example:Item> .\n",
                        "<urn:example:a> a <urn:example:Item> .\n<urn:example:b> a <urn:example:Item> .\n"
                        "<urn:example:b> <urn:example:amount> 10 .\n"):
            with self.subTest(triples=triples):
                code, out, result = self.check(self.candidate(triples))
                self.assertEqual((code, result["diagnostic"]), (1, "unbound"), out)

    def test_an_invalid_value_fails_whatever_rdflib_reads_it_as(self):
        boolean = "<http://www.w3.org/2001/XMLSchema#boolean>"
        self.write("queries/amount.rq", "SELECT ?amount WHERE { <urn:example:item> <urn:example:flag> ?amount }\n")
        data = self.candidate(f'<urn:example:item> <urn:example:flag> "yes"^^{boolean} .\n')
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")   # rdflib warns that "yes" is not a boolean
            code, out, result = self.check(data, contract=self.contract(expected=f'"false"^^{boolean}'))
        self.assertEqual((code, result["status"], result["diagnostic"]), (1, "fail", "invalid-value"), out)

    def test_each_diagnostic_is_distinct(self):
        self.assertEqual(len(set(check_answer.REMEDIES)), len(check_answer.REMEDIES))
        self.assertTrue({"missing", "duplicate", "multiple-values", "unbound", "wrong-value", "wrong-datatype",
                         "unsupported-graph-scope", "unsupported-inference", "named-graph-input",
                         "dataset-query", "service-query", "invalid-value"} <= set(check_answer.REMEDIES))

    def test_a_value_with_a_line_break_is_reported_on_one_line(self):
        # The candidate's label holds a line feed, a carriage return, a backslash and two double quotes.
        self.write("queries/amount.rq", "SELECT ?amount WHERE { <urn:example:item> <urn:example:label> ?amount }\n")
        data = self.candidate('<urn:example:item> <urn:example:label> "a\\nb\\rc \\\\ \\"d\\"" .\n')
        code, out, result = self.check(data, contract=self.contract(expected='"a b"'))
        self.assertEqual((code, result["diagnostic"]), (1, "wrong-value"), out)
        [observed] = result["observed"]
        self.assertEqual(observed, '"a\\nb\\rc \\\\ \\"d\\""^^<http://www.w3.org/2001/XMLSchema#string>')
        self.assertEqual(len(out.splitlines()), 2, out)   # one verdict line and one candidate line
        self.assertEqual(check_answer.term_key(check_answer.read_expected(observed)),
                         ("a\nb\rc \\ \"d\"", check_answer.XSD_STRING))


class Blocked(Case):
    def assert_blocked(self, code, out, result, diagnostic):
        self.assertEqual(code, 3, out)
        self.assertEqual((result["status"], result["diagnostic"]), ("blocked", diagnostic))
        self.assertIn(f"BLOCKED CQ1 {diagnostic}", out)
        self.assertNotIn("PASS", out)

    def test_an_unsupported_inference_mode_is_blocked_even_when_the_value_matches(self):
        data = self.candidate("<urn:example:item> <urn:example:amount> 10 .\n")
        for mode in ("rdfs", "owl-rl", "None", ""):
            with self.subTest(mode=mode):
                self.assert_blocked(*self.check(data, contract=self.contract(inference=mode)), "unsupported-inference")

    def test_an_unsupported_graph_scope_is_blocked(self):
        data = self.candidate("<urn:example:item> <urn:example:amount> 10 .\n")
        for scope in ("named:<urn:example:g>", "union", "Default"):
            with self.subTest(scope=scope):
                self.assert_blocked(*self.check(data, contract=self.contract(graph_scope=scope)),
                                    "unsupported-graph-scope")

    def test_an_unsupported_multiplicity_or_comparison_is_blocked(self):
        data = self.candidate("<urn:example:item> <urn:example:amount> 10 .\n")
        self.assert_blocked(*self.check(data, contract=self.contract(multiplicity="at-least-one")),
                            "unsupported-multiplicity")
        self.assert_blocked(*self.check(data, contract=self.contract(comparison="numeric-value")),
                            "unsupported-comparison")

    def test_named_graph_triples_block_the_default_scope(self):
        default = self.candidate("<urn:example:item> <urn:example:amount> 10 .\n")
        for name, text in {"named.trig": "<urn:example:g> { <urn:example:item> <urn:example:amount> 11 . }\n",
                           "named.nq": "<urn:example:item> <urn:example:amount> \"11\"^^" + XSD_INTEGER
                                       + " <urn:example:g> .\n"}.items():
            with self.subTest(file=name):
                self.assert_blocked(*self.check(default, self.candidate(text, name)), "named-graph-input")

    def test_a_query_naming_a_dataset_is_blocked(self):
        data = self.candidate("<urn:example:item> <urn:example:amount> 10 .\n")
        for query in ("SELECT ?amount WHERE { GRAPH ?g { <urn:example:item> <urn:example:amount> ?amount } }\n",
                      "SELECT ?amount FROM <urn:example:g> WHERE { <urn:example:item> <urn:example:amount> ?amount }\n",
                      "SELECT ?amount WHERE { <urn:example:item> <urn:example:amount> ?amount "
                      "FILTER EXISTS { GRAPH ?g { ?s ?p ?o } } }\n"):
            with self.subTest(query=query):
                self.write("queries/amount.rq", query)
                self.assert_blocked(*self.check(data), "dataset-query")

    def test_a_query_calling_a_remote_endpoint_is_blocked_without_a_connection(self):
        data = self.candidate("<urn:example:item> <urn:example:amount> 10 .\n")

        def refuse(*args, **kwargs):
            raise AssertionError("the check opened a network connection")

        for query in ("SELECT ?amount WHERE { SERVICE <http://example.invalid/sparql> "
                      "{ <urn:example:item> <urn:example:amount> ?amount } }\n",
                      "SELECT ?amount WHERE { <urn:example:item> <urn:example:amount> ?amount "
                      "OPTIONAL { SERVICE SILENT <http://example.invalid/sparql> { ?x ?y ?z } } }\n",
                      "SELECT ?amount WHERE { <urn:example:item> <urn:example:amount> ?amount "
                      "FILTER EXISTS { SERVICE <http://example.invalid/sparql> { ?x ?y ?z } } }\n"):
            with self.subTest(query=query):
                self.write("queries/amount.rq", query)
                with mock.patch.object(socket, "socket", refuse), \
                        mock.patch.object(socket, "create_connection", refuse):
                    self.assert_blocked(*self.check(data), "service-query")

    def test_a_blocked_contract_outranks_nothing_a_failure_reports(self):
        data = self.candidate("<urn:example:item> <urn:example:amount> 11 .\n")
        blocked = self.contract("blocked.toml", question="CQ2", inference="rdfs")
        failed = self.contract("failed.toml")
        code, out = run_main(["--contract", str(blocked), "--contract", str(failed), str(data)])
        self.assertEqual(code, 1, out)
        self.assertIn("BLOCKED CQ2 unsupported-inference", out)
        self.assertIn("FAIL CQ1 ?amount wrong-value", out)


class Evidence(Case):
    def test_the_report_records_hashes_and_the_candidate_is_unchanged(self):
        data = self.candidate("<urn:example:item> <urn:example:amount> 11 .\n")
        before = data.read_bytes()
        code, out, result = self.check(data)
        self.assertEqual(code, 1, out)
        self.assertEqual(data.read_bytes(), before)
        [entry] = result["candidates"]
        self.assertEqual(entry["sha256_before"], sha256(data))
        self.assertEqual(entry["sha256_after"], sha256(data))
        self.assertIn(f"candidate {data.as_posix()} sha256 {sha256(data)} unchanged", out)
        self.assertEqual(result["query_sha256"], sha256(self.dir / "queries/amount.rq"))
        self.assertEqual(result["contract_sha256"], sha256(self.dir / "contract.toml"))
        for key in ("contract", "question", "variable", "comparison", "multiplicity", "graph_scope", "inference",
                    "basis"):
            self.assertEqual(result[key], CONTRACT[key])
        self.assertEqual(result["query"], (self.dir / "queries/amount.rq").as_posix())
        self.assertEqual(set(result["tools"]), {"check_answer", "python", "rdflib"})

    def test_a_candidate_changed_during_the_check_fails(self):
        data = self.candidate("<urn:example:item> <urn:example:amount> 10 .\n")
        real = check_answer.select_bindings

        def tamper(graph, query, variable):
            rows = real(graph, query, variable)
            data.write_text(data.read_text(encoding="utf-8") + "# edited\n", encoding="utf-8", newline="\n")
            return rows

        with mock.patch.object(check_answer, "select_bindings", tamper):
            code, out, result = self.check(data)
        self.assertEqual((code, result["status"], result["diagnostic"]), (1, "fail", "candidate-changed"), out)
        self.assertNotEqual(result["candidates"][0]["sha256_before"], result["candidates"][0]["sha256_after"])

    def test_the_verdict_comes_from_the_bytes_that_were_hashed(self):
        # Another process swaps the file to 11 after the first hash and restores it before the second, so both
        # hashes match. The verdict must come from the bytes that were hashed: exactly 10.
        data = self.candidate("<urn:example:item> <urn:example:amount> 10 .\n")
        original, real_parse, real_select = data.read_bytes(), check_answer.Graph.parse, check_answer.select_bindings

        def swap_then_parse(graph, *args, **kwargs):
            if "urn:x-check:" not in str(kwargs.get("data", "")):   # the candidate, not the contract's expected term
                data.write_text("<urn:example:item> <urn:example:amount> 11 .\n", encoding="utf-8", newline="\n")
            return real_parse(graph, *args, **kwargs)

        def select_then_restore(*args):
            rows = real_select(*args)
            data.write_bytes(original)
            return rows

        with mock.patch.object(check_answer.Graph, "parse", swap_then_parse), \
                mock.patch.object(check_answer, "select_bindings", select_then_restore):
            code, out, result = self.check(data)
        self.assertEqual((code, result["status"]), (0, "pass"), out)
        self.assertEqual(result["candidates"][0]["sha256_before"], sha256(data))

    def test_parsing_from_bytes_reads_each_format_and_base_as_parsing_the_path_does(self):
        files = {"relative.ttl": "<item> <amount> 10 .\n",
                 "plain.nt": "<urn:example:item> <urn:example:amount> \"10\" .\n",
                 "doc.rdf": '<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#" xmlns:e="urn:example:">'
                            '<rdf:Description rdf:about="item"><e:amount>10</e:amount></rdf:Description></rdf:RDF>\n',
                 "no-extension": "<item> <urn:example:amount> 10 .\n"}
        for name, text in files.items():
            with self.subTest(file=name):
                path = self.candidate(text, name)
                graph = check_answer.load([path])[0].default_graph   # load reads into a dataset
                self.assertEqual(set(graph), set(check_answer.Graph().parse(path)))
                self.assertEqual(len(graph), 1)

    def test_a_blocked_contract_on_a_changed_candidate_says_it_was_not_evaluated(self):
        data = self.candidate("<urn:example:item> <urn:example:amount> 10 .\n")
        real = check_answer.load

        def tamper(paths):
            loaded = real(paths)
            data.write_text(data.read_text(encoding="utf-8") + "# edited\n", encoding="utf-8", newline="\n")
            return loaded

        with mock.patch.object(check_answer, "load", tamper):
            code, out, result = self.check(data, contract=self.contract(inference="rdfs"))
        self.assertEqual((code, result["diagnostic"]), (1, "candidate-changed"), out)
        self.assertIn("observed not evaluated", out)

    def test_the_check_needs_no_network(self):
        data = self.candidate("<urn:example:item> <urn:example:amount> 10 .\n")

        def refuse(*args, **kwargs):
            raise AssertionError("the check opened a network connection")

        with mock.patch.object(socket, "socket", refuse), mock.patch.object(socket, "create_connection", refuse):
            self.assertEqual(self.check(data)[0], 0)

    def test_the_script_runs_from_the_command_line(self):
        data = self.candidate("<urn:example:item> <urn:example:amount> 11 .\n")
        script = Path(check_answer.__file__)
        run = subprocess.run([sys.executable, "-B", str(script), "--contract", str(self.contract()), str(data)],
                             capture_output=True, text=True, cwd=self.dir, stdin=subprocess.DEVNULL, encoding="utf-8")
        self.assertEqual(run.returncode, 1, run.stdout + run.stderr)
        self.assertIn("FAIL CQ1 ?amount wrong-value", run.stdout)


class Template(Case):
    def test_the_template_is_a_valid_contract_that_the_documented_commands_run(self):
        skill = Path(check_answer.__file__).resolve().parents[1]
        shutil.copy(skill / "templates/answer-contract.toml", self.dir / "contract.toml")
        self.write("queries/cq1.rq", "SELECT ?value WHERE { <urn:example:item> <urn:example:amount> ?value }\n")
        data = self.candidate("<urn:example:item> <urn:example:amount> 10 .\n")
        report = self.dir / "out" / "report.json"
        report.parent.mkdir()
        # The two commands SKILL.md gives, run from the skill folder as it says.
        presence = subprocess.run(
            [sys.executable, "-B", "../ontology/scripts/run_regression.py", "--expected", str(self.dir / "expected.csv"),
             "--queries", str(self.dir / "queries"), str(data)],
            cwd=skill, capture_output=True, text=True, stdin=subprocess.DEVNULL, encoding="utf-8")
        self.assertEqual(presence.returncode, 1, presence.stdout)   # cq1.rq is not in the inventory: a real finding
        self.assertIn("cq1.rq: runnable query missing from the question inventory", presence.stdout)
        exact = subprocess.run(
            [sys.executable, "-B", "scripts/check_answer.py", "--contract", str(self.dir / "contract.toml"),
             "--report", str(report), str(data)],
            cwd=skill, capture_output=True, text=True, stdin=subprocess.DEVNULL, encoding="utf-8")
        self.assertEqual(exact.returncode, 0, exact.stdout + exact.stderr)
        self.assertIn(f"PASS CQ1 ?value: exactly {TEN}", exact.stdout)
        self.assertEqual(json.loads(report.read_text(encoding="utf-8"))["results"][0]["status"], "pass")


class InvalidInput(Case):
    def assert_invalid(self, argv_or_contract, needle, data=None):
        data = data or self.candidate("<urn:example:item> <urn:example:amount> 10 .\n")
        argv = argv_or_contract if isinstance(argv_or_contract, list) else ["--contract", str(argv_or_contract), str(data)]
        code, out = run_main(argv)
        self.assertEqual(code, 2, out)
        self.assertIn(needle, out)
        self.assertNotIn("PASS", out)

    def test_contract_fields_are_exact(self):
        self.assert_invalid(self.contract(basis=None), "missing basis")
        self.assert_invalid(self.contract(inference=None), "missing inference")
        self.assert_invalid(self.contract(graph_scope=None), "missing graph_scope")
        self.assert_invalid(self.contract(tolerance="0.01"), "unknown tolerance")
        self.assert_invalid(self.contract(contract="exact-answer/2"), "contract must be 'exact-answer/1'")
        self.assert_invalid(self.contract(basis=" "), "basis must not be empty")
        self.assert_invalid(self.write("bad.toml", "contract = [\n"), "cannot read contract")
        self.assert_invalid(self.write("number.toml", toml(CONTRACT).replace("variable = 'amount'", "variable = 1")),
                            "variable must be a string")

    def test_the_expected_term_must_be_one_n_triples_term(self):
        for expected, needle in (('"10"^^xsd:integer', "expected must be one N-Triples term"),
                                 ("10", "expected must be one N-Triples term"),
                                 ("_:b0", "expected must not be a blank node"),
                                 (f"{TEN} {TEN}", "expected must be one N-Triples term"),
                                 (f'"ten"^^{XSD_INTEGER}', "expected is not a valid value of its datatype")):
            with self.subTest(expected=expected):
                self.assert_invalid(self.contract(expected=expected), needle)
        # A trailing comment would end the synthetic statement early and hide what follows; it is refused.
        for expected in (f"{TEN} . # {ELEVEN}", '"10" . # note', f"{TEN} <urn:x-check:p> {TEN}"):
            with self.subTest(expected=expected):
                self.assert_invalid(self.contract(expected=expected), "expected must be one N-Triples term")
        # A second line could repeat the same statement, which a graph would merge into one; it is refused instead.
        with self.assertRaisesRegex(check_answer.Invalid, "on one line"):
            check_answer.read_expected(f"{TEN} .\n<urn:x-check:s> <urn:x-check:p> {TEN}")

    def test_the_query_must_be_a_select_that_projects_the_variable(self):
        self.write("queries/ask.rq", "ASK { ?s ?p ?o }\n")
        self.assert_invalid(self.contract(query="queries/ask.rq"), "must be a SELECT query")
        self.assert_invalid(self.contract(variable="total"), "does not project ?total")
        self.assert_invalid(self.contract(query="queries/none.rq"), "cannot read query")
        self.write("queries/broken.rq", "SELECT ?amount WHERE {\n")
        self.assert_invalid(self.contract(query="queries/broken.rq"), "cannot read query")

    def test_a_nul_byte_in_a_path_is_invalid_input(self):
        path = self.contract()
        lines = [l if not l.startswith("query") else 'query = "queries/amount\\u0000.rq"'
                 for l in path.read_text(encoding="utf-8").splitlines()]
        path.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")   # a TOML escape, so the contract itself parses
        self.assert_invalid(path, "cannot")
        self.assert_invalid(["--contract", str(self.contract()), str(self.dir / "data\x00.ttl")], "cannot")

    def test_a_query_that_fails_while_running_is_invalid_input(self):
        with mock.patch.object(check_answer.Graph, "query", side_effect=RuntimeError("engine stopped")):
            self.assert_invalid(self.contract(), "cannot run query")

    def test_unreadable_candidates_and_arguments(self):
        self.assert_invalid(self.contract(), "cannot read candidate", data=self.dir / "absent.ttl")
        self.assert_invalid(self.contract(), "cannot read candidate", data=self.candidate("not turtle", "bad.ttl"))
        self.assert_invalid(["--contract"], "usage")
        remote = self.candidate('{"@context": "http://example.invalid/ctx.jsonld", "@id": "urn:example:item"}\n',
                                "candidate.jsonld")
        self.assert_invalid(self.contract(), "JSON-LD is not accepted", data=remote)

    def test_the_report_cannot_overwrite_an_input(self):
        data = self.candidate("<urn:example:item> <urn:example:amount> 10 .\n")
        before = data.read_bytes()
        for target in (data, self.dir / "contract.toml", self.dir / "queries/amount.rq"):
            with self.subTest(target=target.name):
                contract = self.contract()
                code, out = run_main(["--contract", str(contract), "--report", str(target), str(data)])
                self.assertEqual(code, 2, out)
                self.assertIn("report would overwrite an input", out)
        self.assertEqual(data.read_bytes(), before)

    def test_the_report_cannot_be_another_name_for_an_input(self):
        data = self.candidate("<urn:example:item> <urn:example:amount> 10 .\n")
        before = data.read_bytes()
        aliases = [self.dir / "link.ttl"]
        aliases[0].hardlink_to(data)
        if (self.dir / "CANDIDATE.TTL").exists():   # a case-insensitive file system
            aliases.append(self.dir / "CANDIDATE.TTL")
        for alias in aliases:
            with self.subTest(alias=alias.name):
                code, out = run_main(["--contract", str(self.contract()), "--report", str(alias), str(data)])
                self.assertEqual(code, 2, out)
                self.assertIn("report would overwrite an input", out)
                self.assertEqual(data.read_bytes(), before)

    def test_a_link_to_an_input_made_at_the_report_path_during_the_run_is_not_written_through(self):
        data = self.candidate("<urn:example:item> <urn:example:amount> 10 .\n")
        before, report, real = data.read_bytes(), self.dir / "report.json", check_answer.select_bindings

        def link_then_select(*args):
            report.hardlink_to(data)
            return real(*args)

        with mock.patch.object(check_answer, "select_bindings", link_then_select):
            code, out = run_main(["--contract", str(self.contract()), "--report", str(report), str(data)])
        self.assertEqual(code, 2, out)
        self.assertIn("report would overwrite an input", out)
        self.assertNotIn("PASS", out)
        self.assertEqual(data.read_bytes(), before)
        # Had the check missed the link, the rename would still replace the link, not the candidate.
        report.unlink()
        report.symlink_to(data)
        with mock.patch.object(check_answer, "check_report_path"):
            check_answer.write_report(str(report), set(), "{}\n")
        self.assertEqual(data.read_bytes(), before)
        self.assertFalse(report.is_symlink())

    def test_a_candidate_named_twice_is_refused(self):
        data = self.candidate("<urn:example:item> <urn:example:amount> 10 .\n")
        link = self.dir / "same.ttl"
        link.hardlink_to(data)
        for second in (data, self.dir / "queries" / ".." / "candidate.ttl", link):
            with self.subTest(second=str(second.relative_to(self.dir))):
                self.assert_invalid(["--contract", str(self.contract()), str(data), str(second)],
                                    "candidate named twice", data=data)

    def test_a_report_that_cannot_be_written_prints_no_verdict(self):
        data = self.candidate("<urn:example:item> <urn:example:amount> 10 .\n")
        self.assert_invalid(["--contract", str(self.contract()), "--report", "", str(data)], "report path is empty",
                            data=data)
        if hasattr(os, "geteuid") and os.geteuid() != 0:   # root, and Windows, read a folder whatever its mode
            locked = self.dir / "locked"
            locked.mkdir()
            locked.chmod(0)
            self.addCleanup(locked.chmod, 0o755)
            for report in (locked / "report.json", locked / "sub" / "report.json"):
                with self.subTest(report=str(report.relative_to(self.dir))):
                    code, out = run_main(["--contract", str(self.contract()), "--report", str(report), str(data)])
                    self.assertEqual(code, 2, out)
                    self.assertNotIn("PASS", out)
        for report, needle in ((self.dir / "absent" / "report.json", "report folder does not exist"),
                               (self.dir / "queries", "report is a folder")):
            with self.subTest(report=report.name):
                self.assert_invalid(["--contract", str(self.contract()), "--report", str(report), str(data)], needle)
        argv = ["--contract", str(self.contract()), "--report", str(self.dir / "r.json"), str(data)]
        with mock.patch.object(check_answer.os, "replace", side_effect=PermissionError("read-only")):
            self.assert_invalid(argv, "cannot write report", data=data)
        self.assertEqual([p.name for p in self.dir.glob(".r.json.*")], [])   # the temporary file is removed


# A small alphabet: the expected term, another value of its datatype, the same lexical form with another datatype,
# and an unbound variable. Every list of up to four observations is judged.
EXPECTED = ("10", XSD_INTEGER)
ALPHABET = (EXPECTED, ("11", XSD_INTEGER), ("10", "<http://www.w3.org/2001/XMLSchema#string>"), None)


class JudgeProperties(unittest.TestCase):
    def test_every_short_observation_list(self):
        for n in range(5):
            for observed in itertools.product(ALPHABET, repeat=n):
                observed = list(observed)
                with self.subTest(observed=observed):
                    status, diagnostic = judge(EXPECTED, observed)
                    self.assertEqual(status == "pass", observed == [EXPECTED])
                    self.assertEqual(diagnostic is None, status == "pass")
                    self.assertEqual(diagnostic == "missing", n == 0)
                    bound = None not in observed
                    self.assertEqual(diagnostic == "unbound", n > 0 and not bound)
                    self.assertEqual(diagnostic == "duplicate", n > 1 and bound and len(set(observed)) == 1)
                    self.assertEqual(diagnostic == "multiple-values", n > 1 and bound and len(set(observed)) > 1)
                    self.assertEqual(diagnostic == "wrong-value", n == 1 and observed[0] == ALPHABET[1])
                    self.assertEqual(diagnostic == "wrong-datatype", n == 1 and observed[0] == ALPHABET[2])
                    self.assertIn(status, ("pass", "fail"))


def judge_up_to_three(lexical: int, kind: int, a: int, a_kind: int, a_unbound: bool, b: int, b_kind: int,
                      b_unbound: bool, c: int, c_kind: int, c_unbound: bool, n: int) -> tuple:
    """Bounded symbolic check of judge: any expected term against zero to three rows, any of them unbound.

    judge compares terms only with ==, so integers stand in for lexical forms and kinds: CrossHair can cover
    every integer path, while a symbolic string has unbounded lengths and never confirms. The check covers judge's
    logic, not the reading of terms, which the tests above exercise through main. It returns judge's whole verdict,
    so a failing diagnostic paired with a passing status breaks a condition.

    pre: 0 <= n <= 3
    post: __return__[0] in ("pass", "fail")
    post: (__return__[0] == "pass") == (__return__[1] is None)
    post: (__return__[0] == "pass") == (n == 1 and not a_unbound and (a, a_kind) == (lexical, kind))
    post: (__return__[1] == "missing") == (n == 0)
    post: (__return__[1] == "unbound") == ((n >= 1 and a_unbound) or (n >= 2 and b_unbound) or (n == 3 and c_unbound))
    post: (__return__[1] == "duplicate") == (__return__[1] != "unbound" and ((n == 2 and (a, a_kind) == (b, b_kind)) or (n == 3 and (a, a_kind) == (b, b_kind) == (c, c_kind))))
    post: (__return__[1] == "multiple-values") == (n > 1 and __return__[1] not in ("unbound", "duplicate"))
    post: (__return__[1] == "wrong-datatype") == (n == 1 and not a_unbound and a == lexical and a_kind != kind)
    post: (__return__[1] == "wrong-value") == (n == 1 and not a_unbound and a != lexical)
    """
    rows = [None if a_unbound else (a, a_kind), None if b_unbound else (b, b_kind), None if c_unbound else (c, c_kind)]
    return judge((lexical, kind), rows[:n])


class ReadBack(Case):
    def test_a_term_that_is_not_valid_unicode_is_an_input_error(self):
        """A \\uDCFF escape decodes to a lone surrogate. The check refuses it rather than write a report the
        readiness check would refuse, whether it sits in the expected term or in a candidate's value."""
        for expected, value in (('"\\uDCFF"', '"\\uDCFF"'), (TEN, '"\\uDCFF"')):
            with self.subTest(expected=expected, value=value):
                data = self.candidate(f"<urn:example:item> <urn:example:amount> {value} .\n")
                code, out, result = self.check(data, contract=self.contract(expected=expected))
                self.assertEqual((code, result), (2, None), out)
                self.assertIn("not valid Unicode", out)

    def test_a_report_for_the_empty_question_reads_back(self):
        """A contract may name the empty question; its report must still read back cleanly."""
        data = self.candidate("<urn:example:item> <urn:example:amount> 10 .\n")
        code, out, result = self.check(data, contract=self.contract(question=""))
        self.assertEqual((code, result["question"]), (0, ""), out)

    def test_a_report_with_an_iri_rdflib_decoded_reads_back(self):
        """rdflib decodes \\u escapes in an IRI, a space included, and check_answer.py writes the IRI as rdflib
        holds it; the report must still read back cleanly (check runs assertReadsBack)."""
        for expected, term in (("<urn:a\\u0020b>", "<urn:a\\u0020b>"), ("<urn:a\\u003Eb>", "<urn:a\\u003Eb>"),
                               ('"1"^^<urn:d\\u0020t>', '"1"^^<urn:d\\u0020t>')):
            with self.subTest(expected=expected):
                data = self.candidate(f"<urn:example:item> <urn:example:amount> {term} .\n", name="candidate.nt")
                code, out, result = self.check(data, contract=self.contract(expected=expected))
                self.assertEqual((code, result["status"]), (0, "pass"), out)

if __name__ == "__main__":
    unittest.main()
