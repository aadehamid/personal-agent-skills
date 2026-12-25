"""Tests for answer-set contracts in check_answer.py: typed rows under a frozen contract for units, precision,
multiplicity, order and named-graph scope.

Run from this folder:
  uv run --no-project --python=">=3.11" --with rdflib python -m unittest test_answer_set

Each case writes a candidate, a query and an answer-set contract to a temporary folder and runs the public entry
point, as test_check_answer.py does for exact-answer contracts. The candidates are tiny and synthetic: two items,
each with an amount and the unit of that amount.
"""
import itertools
import json
import shutil
import socket
import subprocess
import sys
import unittest
from collections import Counter
from pathlib import Path
from unittest import mock

import check_answer
from answer_set import judge_set, match
from test_check_answer import CONTRACT, Case, run_main

XSD = "http://www.w3.org/2001/XMLSchema#"
DECIMAL = f"<{XSD}decimal>"
DOUBLE = f"<{XSD}double>"
A, B, C = "<urn:example:a>", "<urn:example:b>", "<urn:example:c>"
KG, G = "<urn:example:unit:kg>", "<urn:example:unit:g>"
G1, G2 = "<urn:example:graph:1>", "<urn:example:graph:2>"
SET_QUERY = "SELECT ?item ?amount ?unit WHERE { ?item <urn:example:amount> ?amount ; <urn:example:unit> ?unit }\n"
ORDERED_QUERY = SET_QUERY.rstrip("\n") + " ORDER BY ?item\n"
GRAPH_QUERY = ("SELECT ?item ?amount ?unit WHERE { GRAPH ?g { ?item <urn:example:amount> ?amount ; "
               "<urn:example:unit> ?unit } }\n")


def dec(lexical):
    return f'"{lexical}"^^{DECIMAL}'


ROWS = [[A, dec("10.00"), KG], [B, dec("2.5"), KG]]
SET_CONTRACT = {
    "contract": "answer-set/1",
    "question": "CQ2",
    "query": "set-queries/set.rq",
    "variables": ["item", "amount", "unit"],
    "expected": ROWS,
    "multiplicity": "multiset",
    "order": "any",
    "comparison": "rdf-term",
    "graph_scope": "default",
    "inference": "none",
    "basis": "The amounts and units agreed with the reviewer before the candidate was built.",
    "units": {"amount": "unit"},
}


def toml_value(value):
    if isinstance(value, str):
        return f"'{value}'"
    if isinstance(value, list):
        return "[" + ", ".join(toml_value(v) for v in value) + "]"
    return "{ " + ", ".join(f"{k} = {toml_value(v)}" for k, v in value.items()) + " }"


def triples(rows):
    return "".join(f"{item} <urn:example:amount> {amount} ; <urn:example:unit> {unit} .\n" for item, amount, unit in rows)


class SetCase(Case):
    def setUp(self):
        super().setUp()
        self.write("set-queries/set.rq", SET_QUERY)
        self.write("set-queries/ordered.rq", ORDERED_QUERY)
        self.write("set-queries/graph.rq", GRAPH_QUERY)

    def set_contract(self, name="set.toml", **changes):
        fields = {**SET_CONTRACT, **changes}
        return self.write(name, "".join(f"{k} = {toml_value(v)}\n" for k, v in fields.items() if v is not None))

    def run_set(self, rows=ROWS, candidate=None, **changes):
        return self.check(candidate or self.candidate(triples(rows)), contract=self.set_contract(**changes))

    def assertVerdict(self, outcome, code, status, diagnostic):
        got_code, out, result = outcome
        self.assertEqual((got_code, result["status"], result["diagnostic"]), (code, status, diagnostic), out)
        return result


class Permitted(SetCase):
    def test_the_rows_as_listed_pass(self):
        result = self.assertVerdict(self.run_set(), 0, "pass", None)
        self.assertEqual(sorted(result["observed"]), [[A, dec("10.00"), KG], [B, dec("2.5"), KG]])

    def test_a_permitted_reorder_passes(self):
        self.assertVerdict(self.run_set(expected=[ROWS[1], ROWS[0]]), 0, "pass", None)

    def test_a_reorder_fails_when_the_contract_fixes_the_order(self):
        result = self.assertVerdict(self.run_set(query="set-queries/ordered.rq", order="as-listed",
                                                 expected=[ROWS[1], ROWS[0]]), 1, "fail", "wrong-order")
        self.assertEqual(result["mismatch"]["expected_row"], 1)
        self.assertEqual(result["mismatch"]["observed_row"], 1)
        self.assertIn("as-listed", result["mismatch"]["policy"])
        self.assertVerdict(self.run_set(query="set-queries/ordered.rq", order="as-listed"), 0, "pass", None)

    def test_a_value_on_the_declared_precision_boundary_passes(self):
        expected = [[A, dec("10.005"), KG], [B, dec("2.495"), KG]]
        self.assertVerdict(self.run_set(expected=expected, tolerance={"amount": "0.005"}), 0, "pass", None)

    def test_a_value_just_past_the_boundary_fails_with_the_binding_and_policy(self):
        expected = [[A, dec("10.0051"), KG], [B, dec("2.5"), KG]]
        result = self.assertVerdict(self.run_set(expected=expected, tolerance={"amount": "0.005"}),
                                    1, "fail", "outside-tolerance")
        self.assertEqual(result["mismatch"], {
            "expected_row": 1, "observed_row": 1, "variable": "amount", "expected": dec("10.0051"),
            "observed": dec("10.00"), "policy": "same datatype, within 0.005"})

    def test_without_a_tolerance_the_comparison_is_exact(self):
        expected = [[A, dec("10.005"), KG], [B, dec("2.5"), KG]]
        result = self.assertVerdict(self.run_set(expected=expected), 1, "fail", "wrong-value")
        self.assertEqual(result["mismatch"]["policy"], "rdf-term")

    def test_a_tolerance_does_not_cross_datatypes(self):
        rows = [[A, f'"10.0"^^{DOUBLE}', KG], [B, dec("2.5"), KG]]
        result = self.assertVerdict(self.run_set(rows=rows, tolerance={"amount": "0.5"}), 1, "fail", "wrong-datatype")
        self.assertEqual(result["mismatch"]["variable"], "amount")

    def test_doubles_under_a_tolerance(self):
        cases = [('"1.0E1"', '"10.004"', 0, "pass", None), ('"NaN"', '"NaN"', 0, "pass", None),
                 ('"INF"', '"1.0E308"', 1, "fail", "outside-tolerance"), ('"-0.0"', '"0.004"', 0, "pass", None),
                 ('"INF"', '"INF"', 0, "pass", None), ('"-INF"', '"-INF"', 0, "pass", None),
                 ('"INF"', '"-INF"', 1, "fail", "outside-tolerance")]
        for observed, expected, code, status, diagnostic in cases:
            with self.subTest(observed=observed, expected=expected):
                self.write("set-queries/double.rq", "SELECT ?item ?amount ?unit WHERE { VALUES (?item ?amount ?unit) "
                                                    f"{{ ({A} {observed}^^{DOUBLE} {KG}) }} }}\n")
                self.assertVerdict(self.run_set(query="set-queries/double.rq", tolerance={"amount": "0.005"},
                                                expected=[[A, f"{expected}^^{DOUBLE}", KG]]), code, status, diagnostic)

    def test_tolerance_matches_do_not_depend_on_which_row_is_tried_first(self):
        # Expected 10.00 accepts both observed amounts, expected 10.02 only 10.01: pairing 10.00 with the first
        # acceptable row (10.01) leaves 10.02 nothing, though a full pairing exists.
        self.write("set-queries/listed.rq", "SELECT ?item ?amount ?unit WHERE { VALUES (?item ?amount ?unit) { "
                                        f"({A} {dec('10.01')} {KG}) ({A} {dec('9.99')} {KG}) }} }}\n")
        expected = [[A, dec("10.00"), KG], [A, dec("10.02"), KG]]
        self.assertVerdict(self.run_set(expected=expected, tolerance={"amount": "0.01"}, query="set-queries/listed.rq"),
                           0, "pass", None)

    def test_the_first_mismatch_in_listed_order_is_reported(self):
        rows = [[A, dec("10.00"), KG], [B, dec("3.5"), KG], [C, dec("1"), KG]]
        expected = [[A, dec("10.00"), KG], [B, dec("2.5"), KG], [C, dec("2"), KG]]
        result = self.assertVerdict(self.run_set(rows=rows, expected=expected), 1, "fail", "wrong-value")
        self.assertEqual((result["mismatch"]["expected_row"], result["mismatch"]["variable"],
                          result["mismatch"]["observed"]), (2, "amount", dec("3.5")))

    def test_an_expected_empty_answer_passes_only_with_no_rows(self):
        self.assertVerdict(self.run_set(rows=[], candidate=self.candidate("<urn:x> <urn:y> <urn:z> .\n"),
                                        expected=[]), 0, "pass", None)
        result = self.assertVerdict(self.run_set(expected=[]), 1, "fail", "unexpected-row")
        self.assertEqual(result["mismatch"]["observed_row"], 1)


class FailsAtTheSameRowCount(SetCase):
    def test_a_wrong_unit_fails_even_when_the_amount_matches(self):
        rows = [[A, dec("10.00"), G], [B, dec("2.5"), KG]]
        result = self.assertVerdict(self.run_set(rows=rows), 1, "fail", "wrong-unit")
        self.assertEqual(len(result["observed"]), len(result["expected"]))
        self.assertEqual(result["mismatch"], {
            "expected_row": 1, "observed_row": 1, "variable": "unit", "expected": KG, "observed": G,
            "policy": "unit of ?amount, rdf-term"})

    def test_a_wrong_unit_is_reported_before_the_amount_it_qualifies(self):
        rows = [[A, dec("10000"), G], [B, dec("2.5"), KG]]
        result = self.assertVerdict(self.run_set(rows=rows, tolerance={"amount": "0.5"}), 1, "fail", "wrong-unit")
        self.assertEqual(result["mismatch"]["variable"], "unit")

    def test_a_unit_takes_precedence_only_over_the_value_it_qualifies(self):
        rows = [[A, dec("10.00"), KG], [C, dec("2.5"), G]]
        result = self.assertVerdict(self.run_set(rows=rows), 1, "fail", "wrong-value")
        self.assertEqual(result["mismatch"]["variable"], "item")

    def test_two_values_may_share_one_unit(self):
        self.write("set-queries/range.rq", "SELECT ?item ?low ?high ?unit WHERE { VALUES (?item ?low ?high ?unit) { "
                                           f"({A} {dec('1')} {dec('2')} {G}) }} }}\n")
        result = self.assertVerdict(self.run_set(query="set-queries/range.rq", variables=["item", "low", "high", "unit"],
                                                 expected=[[A, dec("1"), dec("2"), KG]],
                                                 units={"low": "unit", "high": "unit"}), 1, "fail", "wrong-unit")
        self.assertEqual(result["mismatch"]["policy"], "unit of ?low, ?high, rdf-term")

    def test_an_extra_duplicate_fails_at_an_identical_row_count(self):
        self.write("set-queries/listed.rq", "SELECT ?item ?amount ?unit WHERE { ?item <urn:example:listedIn> ?list ; "
                                        "<urn:example:amount> ?amount ; <urn:example:unit> ?unit }\n")
        candidate = self.candidate(triples([ROWS[0]]) + f"{A} <urn:example:listedIn> <urn:example:l1>, "
                                                        "<urn:example:l2> .\n")
        result = self.assertVerdict(self.run_set(candidate=candidate, query="set-queries/listed.rq"),
                                    1, "fail", "duplicate")
        self.assertEqual((len(result["observed"]), len(result["expected"])), (2, 2))
        self.assertEqual((result["mismatch"]["expected_row"], result["mismatch"]["observed_row"]), (1, 2))
        self.assertIn("in more rows than the contract expects", result["remedy"])

    def test_a_missing_graph_fails_even_when_every_row_matches(self):
        candidate = self.candidate(f"{G1} {{ {triples(ROWS)} }}\n", name="candidate.trig")
        result = self.assertVerdict(self.run_set(candidate=candidate, graph_scope="named", graphs=[G1, G2],
                                                 query="set-queries/graph.rq"), 1, "fail", "missing-graph")
        self.assertEqual(sorted(result["observed"]), [[A, dec("10.00"), KG], [B, dec("2.5"), KG]])   # order 'any'
        self.assertEqual(result["mismatch"]["graph"], G2)

    def test_every_required_graph_present_passes(self):
        candidate = self.candidate(f"{G1} {{ {triples([ROWS[0]])} }}\n{G2} {{ {triples([ROWS[1]])} }}\n",
                                   name="candidate.trig")
        self.assertVerdict(self.run_set(candidate=candidate, graph_scope="named", graphs=[G1, G2],
                                        query="set-queries/graph.rq"), 0, "pass", None)

    def test_graph_reads_the_named_graphs_and_not_the_default_graph(self):
        candidate = self.candidate(triples([[C, dec("1"), KG]]) + f"{G1} {{ {triples([ROWS[0]])} }}\n"
                                   f"{G2} {{ {triples([ROWS[1]])} }}\n", name="candidate.trig")
        result = self.assertVerdict(self.run_set(candidate=candidate, graph_scope="named", graphs=[G1, G2],
                                                 query="set-queries/graph.rq"), 0, "pass", None)
        self.assertNotIn(C, [row[0] for row in result["observed"]])

    def test_rows_in_an_unlisted_graph_do_not_satisfy_the_named_scope(self):
        candidate = self.candidate(f"{G1} {{ <urn:x> <urn:y> <urn:z> . }}\n{G2} {{ {triples(ROWS)} }}\n",
                                   name="candidate.trig")
        self.assertVerdict(self.run_set(candidate=candidate, graph_scope="named", graphs=[G1],
                                        query="set-queries/graph.rq"), 1, "fail", "missing")

    def test_rows_in_the_default_graph_do_not_satisfy_the_named_scope(self):
        candidate = self.candidate(triples(ROWS) + f"{G1} {{ <urn:x> <urn:y> <urn:z> . }}\n", name="candidate.trig")
        self.assertVerdict(self.run_set(candidate=candidate, graph_scope="named", graphs=[G1]), 1, "fail", "missing")

    def test_a_missing_graph_reports_no_rows_from_outside_the_listed_graphs(self):
        for outside in (f"_:g {{ {triples(ROWS)} }}\n", f"{G2} {{ {triples(ROWS)} }}\n", triples(ROWS)):
            with self.subTest(outside=outside[:12]):
                candidate = self.candidate(outside + f"{G1} {{ }}\n", name="candidate.trig")
                result = self.assertVerdict(self.run_set(candidate=candidate, graph_scope="named", graphs=[G1],
                                                         query="set-queries/graph.rq"), 1, "fail", "missing-graph")
                self.assertEqual(result["observed"], [])

    def test_a_blank_node_graph_is_never_a_named_graph(self):
        dataset = check_answer.Dataset()
        dataset.graph(check_answer.BNode("urn:example:graph:1")).add(
            (check_answer.URIRef("urn:x"), check_answer.URIRef("urn:y"), check_answer.URIRef("urn:z")))
        self.assertEqual(check_answer.named_graphs(dataset), {})

    def test_a_graph_named_like_the_default_graph_is_refused_in_any_spelling(self):
        spellings = {"plain.trig": f"<urn:x-rdflib:default> {{ {triples(ROWS)} }}\n",
                     "prefix.trig": f"@prefix d: <urn:x-rdflib:> . d:default {{ {triples(ROWS)} }}\n",
                     "escape.trig": f"<urn:x-rdflib:defaul\\u0074> {{ {triples(ROWS)} }}\n",
                     "escape.nq": '<urn:x> <urn:y> "1" <urn:x-rdflib:defaul\\u0074> .\n'}
        for name, text in spellings.items():
            with self.subTest(name=name):
                code, out, result = self.run_set(candidate=self.candidate(text, name=name))
                self.assertEqual((code, result), (2, None), out)
                self.assertIn("rdflib's own name for the default graph", out)
        mention = self.candidate(triples(ROWS) + '# urn:x-rdflib:default\n<urn:x> <urn:y> "urn:x-rdflib:default" .\n')
        self.assertVerdict(self.run_set(candidate=mention), 0, "pass", None)   # a mention is not a graph name

    def test_an_empty_graph_counts_as_missing(self):
        candidate = self.candidate(f"{G1} {{ {triples(ROWS)} }}\n{G2} {{ }}\n", name="candidate.trig")
        self.assertVerdict(self.run_set(candidate=candidate, graph_scope="named", graphs=[G1, G2],
                                        query="set-queries/graph.rq"), 1, "fail", "missing-graph")


class OtherDiagnostics(SetCase):
    def test_no_rows_is_missing(self):
        self.assertVerdict(self.run_set(rows=[], candidate=self.candidate("<urn:x> <urn:y> <urn:z> .\n")),
                           1, "fail", "missing")

    def test_a_missing_row_and_an_unexpected_row(self):
        result = self.assertVerdict(self.run_set(rows=[ROWS[0]]), 1, "fail", "missing-row")
        self.assertEqual((result["mismatch"]["expected_row"], result["mismatch"]["observed_row"]), (2, None))
        rows = ROWS + [[C, dec("1"), KG]]
        result = self.assertVerdict(self.run_set(rows=rows), 1, "fail", "unexpected-row")
        self.assertEqual((result["mismatch"]["expected_row"], result["mismatch"]["observed_row"]), (None, 3))

    def test_an_unbound_cell_is_reported_with_its_row_and_variable(self):
        self.write("set-queries/optional.rq", "SELECT ?item ?amount ?unit WHERE { ?item <urn:example:amount> ?amount "
                                          "OPTIONAL { ?item <urn:example:unit> ?unit } }\n")
        candidate = self.candidate(triples(ROWS[:1]) + f"{B} <urn:example:amount> {dec('2.5')} .\n")
        result = self.assertVerdict(self.run_set(candidate=candidate, query="set-queries/optional.rq"),
                                    1, "fail", "unbound")
        self.assertEqual((result["mismatch"]["observed_row"], result["mismatch"]["variable"]), (2, "unit"))

    def test_an_invalid_value_fails(self):
        rows = [[A, dec("ten"), KG], [B, dec("2.5"), KG]]
        self.assertVerdict(self.run_set(rows=rows), 1, "fail", "invalid-value")

    def test_the_report_records_hashes_and_the_candidate_is_unchanged(self):
        candidate = self.candidate(triples(ROWS))
        before = candidate.read_bytes()
        _, out, result = self.check(candidate, contract=self.set_contract())
        self.assertEqual(candidate.read_bytes(), before)
        [entry] = result["candidates"]
        self.assertEqual(entry["sha256_before"], entry["sha256_after"])
        self.assertEqual(len(result["contract_sha256"]), 64)
        self.assertEqual(len(result["query_sha256"]), 64)
        self.assertIn("unchanged", out)

    def test_a_candidate_changed_during_the_check_fails_with_no_verdict(self):
        for changes in ({}, {"inference": "rdfs"}, {"units": {}, "expected": [[A, dec("1"), KG], ROWS[1]]}):
            with self.subTest(changes=changes):
                data = self.candidate(triples(ROWS))
                real = check_answer.sha256

                def edit_then_hash(path):
                    Path(path).write_text(Path(path).read_text(encoding="utf-8") + "# edited\n", encoding="utf-8", newline="\n")
                    return real(path)

                with mock.patch.object(check_answer, "sha256", edit_then_hash):
                    code, out, result = self.check(data, contract=self.set_contract(**changes))
                self.assertEqual((code, result["status"], result["diagnostic"], result["mismatch"]),
                                 (1, "fail", "candidate-changed", None), out)
                self.assertIn("FAIL CQ2 candidate-changed: a candidate changed while the check ran", out)

    def test_the_report_names_the_contract_version_and_the_right_remedy(self):
        result = self.assertVerdict(self.run_set(rows=[[A, f'"10.0"^^{DOUBLE}', KG], ROWS[1]],
                                                 tolerance={"amount": "0.5"}), 1, "fail", "wrong-datatype")
        self.assertEqual(result["tools"]["check_answer"], "answer-set/1")
        self.assertIn("within one datatype", result["remedy"])

    def test_the_check_needs_no_network_even_when_the_query_names_one(self):
        def refuse(*args, **kwargs):
            raise AssertionError("the check opened a network connection")

        for query in ("from-named", "service"):
            with self.subTest(query=query), mock.patch.object(socket, "socket", refuse), \
                    mock.patch.object(socket, "create_connection", refuse):
                self.write(f"set-queries/{query}.rq", ("SELECT ?item ?amount ?unit FROM NAMED <http://192.0.2.1/g> "
                                                       if query == "from-named" else
                                                       "SELECT ?item ?amount ?unit WHERE { SERVICE "
                                                       "<http://192.0.2.1/sparql> ") + GRAPH_QUERY.split("WHERE", 1)[1]
                           + ("" if query == "from-named" else "}\n"))
                candidate = self.candidate(f"{G1} {{ {triples(ROWS)} }}\n", name="candidate.trig")
                self.assertVerdict(self.run_set(candidate=candidate, graph_scope="named", graphs=[G1],
                                                query=f"set-queries/{query}.rq"), 3, "blocked",
                                   "dataset-query" if query == "from-named" else "service-query")
        self.assertIn("GRAPH in the default graph scope", check_answer.remedy({"contract": "answer-set/1",
                                                                               "diagnostic": "dataset-query"}))

    def test_exact_answer_and_answer_set_contracts_run_together(self):
        candidate = self.candidate(triples(ROWS) + "<urn:example:item> <urn:example:amount> 10 .\n")
        report = self.dir / "both.json"
        code, out = run_main(["--contract", str(self.contract()), "--contract", str(self.set_contract()),
                              "--report", str(report), str(candidate)])
        results = json.loads(report.read_text(encoding="utf-8"))["results"]
        self.assertEqual((code, [r["contract"] for r in results], [r["status"] for r in results]),
                         (0, [CONTRACT["contract"], "answer-set/1"], ["pass", "pass"]), out)

    def test_presence_and_absence_stay_green_on_the_same_candidate(self):
        candidate = self.candidate(triples(ROWS) + "<urn:example:item> <urn:example:amount> 10 .\n")
        code, out = self.presence(candidate)
        self.assertEqual(code, 0, out)


class Blocked(SetCase):
    def test_an_unknown_inference_profile_is_blocked_even_when_the_rows_match(self):
        for profile in ("rdfs", "owl-rl", "owl2-dl", ""):
            with self.subTest(profile=profile):
                result = self.assertVerdict(self.run_set(inference=profile), 3, "blocked", "unsupported-inference")
                self.assertIsNone(result["observed"])

    def test_an_unknown_order_or_multiplicity_is_blocked(self):
        self.assertVerdict(self.run_set(order="by-label"), 3, "blocked", "unsupported-order")
        self.assertVerdict(self.run_set(multiplicity="set"), 3, "blocked", "unsupported-multiplicity")
        self.assertVerdict(self.run_set(comparison="numeric"), 3, "blocked", "unsupported-comparison")
        self.assertVerdict(self.run_set(graph_scope="union"), 3, "blocked", "unsupported-graph-scope")

    def test_every_blocked_diagnostic_has_a_remedy(self):
        names = {f"unsupported-{key.replace('_', '-')}" for key in check_answer.SET_SUPPORTED}
        names |= {"named-graph-input", "dataset-query", "service-query"}
        for name in names:
            self.assertTrue(check_answer.remedy({"contract": "answer-set/1", "diagnostic": name}), name)

    def test_named_graph_input_blocks_the_default_scope(self):
        candidate = self.candidate(f"{G1} {{ {triples(ROWS)} }}\n", name="candidate.trig")
        self.assertVerdict(self.run_set(candidate=candidate), 3, "blocked", "named-graph-input")

    def test_graph_in_the_query_blocks_the_default_scope(self):
        self.assertVerdict(self.run_set(query="set-queries/graph.rq"), 3, "blocked", "dataset-query")

    def test_from_blocks_the_named_scope_because_rdflib_would_fetch_it(self):
        self.write("set-queries/from.rq", "SELECT ?item ?amount ?unit FROM NAMED <http://192.0.2.1/g> WHERE { GRAPH ?g "
                                      "{ ?item <urn:example:amount> ?amount ; <urn:example:unit> ?unit } }\n")
        candidate = self.candidate(f"{G1} {{ {triples(ROWS)} }}\n", name="candidate.trig")
        self.assertVerdict(self.run_set(candidate=candidate, graph_scope="named", graphs=[G1],
                                        query="set-queries/from.rq"), 3, "blocked", "dataset-query")

    def test_service_is_blocked(self):
        self.write("set-queries/service.rq", "SELECT ?item ?amount ?unit WHERE { SERVICE <http://192.0.2.1/sparql> { "
                                         "?item <urn:example:amount> ?amount ; <urn:example:unit> ?unit } }\n")
        self.assertVerdict(self.run_set(query="set-queries/service.rq"), 3, "blocked", "service-query")


class InvalidContracts(SetCase):
    def invalid(self, message, **changes):
        code, out, result = self.run_set(**changes)
        self.assertEqual((code, result), (2, None), out)
        self.assertIn(message, out)

    def test_contract_fields_are_checked(self):
        self.invalid("missing order", order=None)
        self.invalid("unknown colour", colour="red")
        self.invalid("variables must be", variables="item")
        self.invalid("variables must be", variables=["item", "item"])
        self.invalid("variables must be", variables=[[]])   # once crashed: a list cannot go in a set
        self.invalid("variables must be", variables=[{}])
        self.invalid("expected row 2 has 2 terms", expected=[ROWS[0], ROWS[1][:2]])
        self.invalid("expected must be one N-Triples term", expected=[ROWS[0], [B, "2.5", KG]])
        self.invalid("does not project ?colour", variables=["item", "amount", "unit", "colour"],
                     expected=[r + [A] for r in ROWS])

    def test_tolerances_are_checked(self):
        self.invalid("tolerance for amount must be", tolerance={"amount": "-0.1"})
        self.invalid("tolerance for amount must be", tolerance={"amount": "1E3"})
        self.invalid("tolerance names colour", tolerance={"colour": "0.1"})
        self.invalid("tolerance for item needs numeric", tolerance={"item": "0.1"})
        self.invalid("tolerance for unit", tolerance={"unit": "0.1"})

    def test_units_are_checked(self):
        self.invalid("units names colour", units={"colour": "unit"})
        self.invalid("units names colour", units={"amount": "colour"})
        self.invalid("units maps amount to itself", units={"amount": "amount"})
        self.invalid("which has a unit of its own", units={"amount": "unit", "unit": "item"})

    def test_graphs_match_the_scope(self):
        self.invalid("graphs", graph_scope="named", query="set-queries/graph.rq")
        self.invalid("graphs", graphs=[G1])
        self.invalid("graphs must be absolute IRIs", graph_scope="named", graphs=[dec("1")], query="set-queries/graph.rq")
        self.invalid("graphs must be absolute IRIs", graph_scope="named", graphs=["<g1>"], query="set-queries/graph.rq")
        self.invalid("rdflib's own name", graph_scope="named", graphs=["<urn:x-rdflib:default>"],
                     query="set-queries/graph.rq")

    def test_a_fixed_order_needs_an_ordered_query(self):
        self.invalid("ORDER BY", order="as-listed")
        self.write("set-queries/inner.rq", "SELECT ?item ?amount ?unit WHERE { { " + SET_QUERY.strip()
                   + " ORDER BY ?item } }\n")
        self.invalid("ORDER BY", order="as-listed", query="set-queries/inner.rq")


class Template(SetCase):
    def test_the_template_is_a_valid_contract_that_the_documented_command_runs(self):
        skill = Path(check_answer.__file__).resolve().parents[1]
        shutil.copy(skill / "templates/answer-set-contract.toml", self.dir / "contract.toml")
        self.write("queries/cq2.rq", SET_QUERY)
        org = "https://id.example.org/"
        data = self.candidate(triples([[f"<{org}item/1>", dec("10.004"), f"<{org}unit/kg>"],
                                       [f"<{org}item/2>", dec("2.5"), f"<{org}unit/kg>"]]))
        report = self.dir / "out" / "report.json"
        report.parent.mkdir()
        run = subprocess.run(
            [sys.executable, "-B", "scripts/check_answer.py", "--contract", str(self.dir / "contract.toml"),
             "--report", str(report), str(data)],
            cwd=skill, capture_output=True, text=True, stdin=subprocess.DEVNULL, encoding="utf-8")
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        self.assertIn("PASS CQ2: 2 rows match (any order, multiset)", run.stdout)
        self.assertEqual(json.loads(report.read_text(encoding="utf-8"))["results"][0]["status"], "pass")


def brute_force_size(n_expected, n_observed, edge):
    """The largest number of pairs any one-to-one pairing can make: every injection, tried."""
    small, large = (n_expected, n_observed) if n_expected <= n_observed else (n_observed, n_expected)
    best = 0
    for chosen in itertools.permutations(range(large), small):
        pairs = zip(range(small), chosen) if n_expected <= n_observed else zip(chosen, range(small))
        best = max(best, sum(1 for i, j in pairs if edge(i, j)))
    return best


class MatchProperties(unittest.TestCase):
    def test_every_pairing_up_to_three_by_three_is_maximal(self):
        for n_expected, n_observed in itertools.product(range(4), repeat=2):
            for bits in itertools.product((False, True), repeat=n_expected * n_observed):
                edge = lambda i, j: bits[i * n_observed + j]  # noqa: E731
                with self.subTest(n_expected=n_expected, n_observed=n_observed, bits=bits):
                    owner = match(n_expected, [[j for j in range(n_observed) if edge(i, j)]
                                               for i in range(n_expected)])
                    self.assertTrue(all(edge(i, j) for j, i in owner.items()))
                    self.assertEqual(len(set(owner.values())), len(owner))
                    self.assertEqual(len(owner), brute_force_size(n_expected, n_observed, edge))


# Cells for the judge property: two values of a column, the second unbound in observed rows only.
X, Y = ("x", "k"), ("y", "k")


def cells(expected_row, observed_row):
    return [(c, "unbound" if o is None else "wrong-value" if o != e else None)
            for c, (e, o) in enumerate(zip(expected_row, observed_row))]


class JudgeProperties(unittest.TestCase):
    def test_every_small_answer_set(self):
        rows = [(X,), (Y,)]
        for n_expected, n_observed in itertools.product(range(3), repeat=2):
            for expected in itertools.product(rows, repeat=n_expected):
                for observed in itertools.product(rows + [(None,)], repeat=n_observed):
                    for ordered in (False, True):
                        with self.subTest(expected=expected, observed=observed, ordered=ordered):
                            status, diagnostic, _ = judge_set(list(expected), list(observed), cells, ordered)
                            bound = all(o[0] is not None for o in observed)
                            same_multiset = bound and Counter(expected) == Counter(observed)
                            passes = same_multiset and (not ordered or list(expected) == list(observed))
                            self.assertEqual(status == "pass", passes)
                            self.assertEqual(diagnostic is None, status == "pass")
                            self.assertEqual(diagnostic == "missing", n_observed == 0 and n_expected > 0)
                            self.assertEqual(diagnostic == "wrong-order", ordered and same_multiset and not passes)


def match_up_to_three(e00: bool, e01: bool, e02: bool, e10: bool, e11: bool, e12: bool, e20: bool, e21: bool,
                      e22: bool) -> int:
    """Bounded symbolic check of match: every acceptance relation between three expected and three observed rows.

    A tolerance makes acceptance non-transitive, so pairing each expected row with its first acceptable row can miss
    a full pairing that exists. The condition says match returns a valid one-to-one pairing as large as the best
    of every pairing. Three by three covers every smaller answer set too: a row that accepts nothing changes no
    pairing's size, so it stands in for an absent row.

    post: __return__ == brute_force_size(3, 3, lambda i, j: (e00, e01, e02, e10, e11, e12, e20, e21, e22)[i * 3 + j])
    """
    bits = (e00, e01, e02, e10, e11, e12, e20, e21, e22)
    owner = match(3, [[j for j in range(3) if bits[i * 3 + j]] for i in range(3)])
    if any(not (0 <= i < 3 and 0 <= j < 3 and bits[i * 3 + j]) for j, i in owner.items()):
        return -1
    if len(set(owner.values())) != len(owner):
        return -1
    return len(owner)


if __name__ == "__main__":
    unittest.main()
