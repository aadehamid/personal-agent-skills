"""Tests for check_answer.py, the exact-answer check, beside the ontology skill's presence runner.

Run from this folder:
  uv run --no-project --with rdflib python -m unittest test_check_answer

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
import shutil
import socket
import subprocess
import sys
import tempfile
import textwrap
import unittest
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
        path.write_text(textwrap.dedent(text), encoding="utf-8")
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
        argv = ["--contract", str(contract or self.contract()), "--report", str(report), *extra,
                *map(str, candidates)]
        code, out = run_main(argv)
        result = json.loads(report.read_text())["results"][0] if report.exists() else None
        return code, out, result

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

    def test_rdflib_drops_a_row_whose_only_projected_variable_is_unbound(self):
        # Upstream behaviour, recorded so a change in rdflib shows here: the row reads as missing. Both fail.
        self.write("queries/amount.rq",
                   "SELECT ?amount WHERE { ?item a <urn:example:Item> OPTIONAL { ?item <urn:example:amount> ?amount } }\n")
        code, out, result = self.check(self.candidate("<urn:example:item> a <urn:example:Item> .\n"))
        self.assertEqual((code, result["diagnostic"]), (1, "missing"), out)

    def test_each_diagnostic_is_distinct(self):
        self.assertEqual(len(set(check_answer.REMEDIES)), len(check_answer.REMEDIES))
        self.assertTrue({"missing", "duplicate", "multiple-values", "unbound", "wrong-value", "wrong-datatype",
                         "unsupported-graph-scope", "unsupported-inference", "named-graph-input",
                         "dataset-query"} <= set(check_answer.REMEDIES))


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
        self.assertIn(f"candidate {data} sha256 {sha256(data)} unchanged", out)
        self.assertEqual(result["query_sha256"], sha256(self.dir / "queries/amount.rq"))
        self.assertEqual(result["contract_sha256"], sha256(self.dir / "contract.toml"))
        for key in ("contract", "question", "variable", "comparison", "multiplicity", "graph_scope", "inference",
                    "basis"):
            self.assertEqual(result[key], CONTRACT[key])
        self.assertEqual(result["query"], str(self.dir / "queries/amount.rq"))
        self.assertEqual(set(result["tools"]), {"check_answer", "python", "rdflib"})

    def test_a_candidate_changed_during_the_check_fails(self):
        data = self.candidate("<urn:example:item> <urn:example:amount> 10 .\n")
        real = check_answer.select_bindings

        def tamper(graph, query, variable):
            rows = real(graph, query, variable)
            data.write_text(data.read_text() + "# edited\n")
            return rows

        with mock.patch.object(check_answer, "select_bindings", tamper):
            code, out, result = self.check(data)
        self.assertEqual((code, result["status"], result["diagnostic"]), (1, "fail", "candidate-changed"), out)
        self.assertNotEqual(result["candidates"][0]["sha256_before"], result["candidates"][0]["sha256_after"])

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
                             capture_output=True, text=True, cwd=self.dir, stdin=subprocess.DEVNULL)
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
            cwd=skill, capture_output=True, text=True, stdin=subprocess.DEVNULL)
        self.assertEqual(presence.returncode, 1, presence.stdout)   # cq1.rq is not in the inventory: a real finding
        self.assertIn("cq1.rq: runnable query missing from the question inventory", presence.stdout)
        exact = subprocess.run(
            [sys.executable, "-B", "scripts/check_answer.py", "--contract", str(self.dir / "contract.toml"),
             "--report", str(report), str(data)],
            cwd=skill, capture_output=True, text=True, stdin=subprocess.DEVNULL)
        self.assertEqual(exact.returncode, 0, exact.stdout + exact.stderr)
        self.assertIn(f"PASS CQ1 ?value: exactly {TEN}", exact.stdout)
        self.assertEqual(json.loads(report.read_text())["results"][0]["status"], "pass")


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

    def test_the_query_must_be_a_select_that_projects_the_variable(self):
        self.write("queries/ask.rq", "ASK { ?s ?p ?o }\n")
        self.assert_invalid(self.contract(query="queries/ask.rq"), "must be a SELECT query")
        self.assert_invalid(self.contract(variable="total"), "does not project ?total")
        self.assert_invalid(self.contract(query="queries/none.rq"), "cannot read query")
        self.write("queries/broken.rq", "SELECT ?amount WHERE {\n")
        self.assert_invalid(self.contract(query="queries/broken.rq"), "cannot read query")

    def test_unreadable_candidates_and_arguments(self):
        self.assert_invalid(self.contract(), "cannot read candidate", data=self.dir / "absent.ttl")
        self.assert_invalid(self.contract(), "cannot read candidate", data=self.candidate("not turtle", "bad.ttl"))
        self.assert_invalid(["--contract"], "usage")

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
                    self.assertEqual(diagnostic == "duplicate", n > 1 and len(set(observed)) == 1)
                    self.assertEqual(diagnostic == "multiple-values", n > 1 and len(set(observed)) > 1)
                    self.assertEqual(diagnostic == "unbound", observed == [None])
                    self.assertEqual(diagnostic == "wrong-value", n == 1 and observed[0] == ALPHABET[1])
                    self.assertEqual(diagnostic == "wrong-datatype", n == 1 and observed[0] == ALPHABET[2])
                    self.assertIn(status, ("pass", "fail"))


def judge_up_to_three(lexical: int, kind: int, a: int, a_kind: int, b: int, b_kind: int, c: int, c_kind: int,
                      a_unbound: bool, n: int) -> str:
    """Bounded symbolic check of judge: any expected term against zero to three rows, the first maybe unbound.

    judge compares terms only with ==, so integers stand in for lexical forms and kinds: CrossHair can cover
    every integer path, while a symbolic string has unbounded lengths and never confirms. The check covers judge's
    logic, not the reading of terms, which the tests above exercise through main.

    pre: 0 <= n <= 3
    post: (__return__ == "pass") == (n == 1 and not a_unbound and (a, a_kind) == (lexical, kind))
    post: (__return__ == "missing") == (n == 0)
    post: (__return__ == "unbound") == (n == 1 and a_unbound)
    post: (__return__ == "duplicate") == (not a_unbound and ((n == 2 and (a, a_kind) == (b, b_kind)) or (n == 3 and (a, a_kind) == (b, b_kind) == (c, c_kind))))
    post: (__return__ == "multiple-values") == (n > 1 and __return__ != "duplicate")
    post: (__return__ == "wrong-datatype") == (n == 1 and not a_unbound and a == lexical and a_kind != kind)
    post: (__return__ == "wrong-value") == (n == 1 and not a_unbound and a != lexical)
    """
    first = None if a_unbound else (a, a_kind)
    status, diagnostic = judge((lexical, kind), [first, (b, b_kind), (c, c_kind)][:n])
    return diagnostic or status


if __name__ == "__main__":
    unittest.main()
