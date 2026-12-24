r"""Tests for measure.py. The bakery, its deliveries and every figure are made up.

Run: uv run --no-project --python=">=3.11" --with rdflib --with pyshacl --with mcp-neo4j-data-modeling==0.8.2 \
         python -m unittest test_measure
Set LPG_REPLAY_LIVE_ENV to a connection file of an empty, disposable Neo4j to run the live tests too (with neo4j).
"""

import contextlib
from fractions import Fraction
import io
import json
import logging
import os
from pathlib import Path
import tempfile
import unittest
from unittest import mock

import rdflib
from rdflib import Literal
import measure
from replay import BadInput
from test_replay import Date, Node, Rows

B, U = "https://id.example.org/bakery/", "http://qudt.org/vocab/unit/"
XSD = "http://www.w3.org/2001/XMLSchema#"
PREFIXES = f"""@prefix b: <{B}> .
@prefix unit: <{U}> .
@prefix xsd: <http://www.w3.org/2001/XMLSchema#> .
"""
FORMULA = "Cost of the flour received, divided by its weight in kilograms."
ONTOLOGY = PREFIXES + f'b:flourCost a b:Measure ; b:formula "{FORMULA}" ; b:unit unit:EUR-PER-KiloGM .\n'
LINES = f"""PREFIX b: <{B}>
SELECT ?bakery ?month ?entry ?cost ?weight ?weightUnit WHERE {{
  ?entry b:bakery ?bakery ; b:cost ?cost ; b:weight ?weight ; b:weightUnit ?weightUnit ; b:receivedOn ?day .
  BIND(SUBSTR(STR(?day), 1, 7) AS ?month)
}}"""
COUNTED = f"PREFIX b: <{B}> SELECT ?entry WHERE {{ ?entry a b:DeliveryEntry }}"
CYPHER = "MATCH (r:b__Result) RETURN r.bakery AS bakery, r.month AS month, r.value AS value, r.unit AS unit"
APRIL, MAY, JUNE = "2026-04-01T00:00:00Z", "2026-05-01T00:00:00Z", "2026-06-01T00:00:00Z"
NORTH, SOUTH = (f"<{B}north>", '"2026-03"'), (f"<{B}south>", '"2026-03"')


def rounding_rule(numerator: int, denominator: int, mode: int) -> int:
    """The rounding that a reader expects, checked by CrossHair for every fraction it can reach.

    pre: 0 < denominator <= 50 and -500 <= numerator <= 500 and 0 <= mode <= 2
    post: abs(_ * denominator - numerator) < denominator
    post: mode == 2 or 2 * abs(_ * denominator - numerator) <= denominator
    post: mode != 2 or abs(_ * denominator) <= abs(numerator)
    post: mode != 0 or 2 * abs(_ * denominator - numerator) != denominator or _ % 2 == 0
    post: mode != 1 or 2 * abs(_ * denominator - numerator) != denominator or abs(_ * denominator) > abs(numerator)
    """
    return measure.rounded(numerator, denominator, measure.MODES[mode])


def standing_rule(same_at_its_cutoff: bool, same_now: bool) -> str:
    """
    post: (_ == "current") == (same_at_its_cutoff and same_now)
    post: (_ == "stale") == (not same_at_its_cutoff)
    """
    return measure.standing(same_at_its_cutoff, same_now)


def entry(
    name, record, bakery, cost, weight, unit="KiloGM", day="2026-03-04", recorded="2026-03-05T08:00:00Z", more=""
):
    return (
        f"b:{name} a b:DeliveryEntry ; b:delivery b:{record} ; b:bakery b:{bakery} ; b:cost {cost} ; "
        f'b:weight {weight} ; b:weightUnit unit:{unit} ; b:receivedOn "{day}"^^xsd:date ; '
        f'b:recordedAt "{recorded}"^^xsd:dateTime {more}.\n'
    )


DELIVERIES = [
    entry("d1-1", "d1", "north", "120.00", "100"),
    entry("d2-1", "d2", "north", "65.00", "50"),
    entry("d3-1", "d3", "south", "70.00", "70"),
]
CREDIT = entry("d1-2", "d1", "north", "90.00", "100", recorded="2026-04-10T08:00:00Z")


class Case(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.dir = Path(folder.name).resolve()
        self.write("bakery.ttl", ONTOLOGY)
        self.write("lines.rq", LINES)
        self.write("counted.rq", COUNTED)
        self.write("cost.cypher", CYPHER)
        self.deliveries(*DELIVERIES)
        self.raw = {
            "measure": measure.MEASURE,
            "id": B + "flourCost",
            "owner": "Head of purchasing",
            "definition": ["bakery.ttl"],
            "computes": "sum(cost) / sum(weight)",
            "lines": "lines.rq",
            "counted": "counted.rq",
            "grain": ["bakery", "month"],
            "entry": "entry",
            "cypher": "cost.cypher",
            "formula": {"property": B + "formula", "text": FORMULA},
            "unit": {"property": B + "unit", "is": U + "EUR-PER-KiloGM"},
            "sources": [{"file": "deliveries.ttl", "revision": "Export of 1 April"}],
            "versions": [{"of": B + "delivery", "recorded": B + "recordedAt"}],
            "inputs": {"cost": {"unit": U + "EUR"}, "weight": {"unit": U + "KiloGM", "unit_from": "weightUnit"}},
            "conversions": [{"from": U + "LB", "to": U + "KiloGM", "factor": "0.45359237", "source": "Agreement"}],
            "rounding": {"places": 2, "mode": "half-even", "reason": "The report shows cents."},
            "approved": [{"cutoff": APRIL, "basis": "By hand", "rows": [[*NORTH, "1.23"], [*SOUTH, "1.00"]]}],
        }

    def write(self, name, text):
        (self.dir / name).write_text(text, encoding="utf-8", newline="\n")

    def deliveries(self, *entries):
        self.write("deliveries.ttl", PREFIXES + "".join(entries))

    def toml(self, value):
        if isinstance(value, dict):
            return "{" + ", ".join(f"{json.dumps(k)} = {self.toml(v)}" for k, v in value.items()) + "}"
        if isinstance(value, list):
            return "[" + ", ".join(map(self.toml, value)) + "]"
        return json.dumps(value)

    def save(self):
        self.write("measure.toml", "".join(f"{k} = {self.toml(v)}\n" for k, v in self.raw.items()))

    def load(self):
        self.save()
        return measure.Measure(self.dir / "measure.toml")

    def run_at(self, cutoff=APRIL, previous=None, session=None):
        return measure.run(self.load(), cutoff, previous, session)

    @staticmethod
    def figures(record):
        return {tuple(f["grain"]): f["figure"] for f in record["figures"]}

    def untrusted(self, text, cutoff=APRIL):
        with self.assertRaises(measure.Untrusted) as caught:
            self.run_at(cutoff)
        self.assertIn(text, str(caught.exception))

    def refused(self, text, cutoff=APRIL):
        with self.assertRaises(BadInput) as caught:
            self.run_at(cutoff)
        self.assertIn(text, str(caught.exception))


class Calculation(Case):
    def test_the_figures_at_a_cutoff_with_their_trace(self):
        record = self.run_at()
        self.assertTrue(record["passed"])
        self.assertEqual(self.figures(record), {NORTH: "1.23", SOUTH: "1.00"})
        north = record["figures"][0]
        self.assertEqual((north["exact"], north["rounded_by"]), ("37/30", "-1/300"))
        self.assertEqual(north["entries"], [B + "d1-1", B + "d2-1"])
        self.assertEqual(
            record["basis"]["lines"][B + "d1-1"]["inputs"],
            {
                "cost": {"value": f'"120.00"^^<{XSD}decimal>', "unit": f"<{U}EUR>"},
                "weight": {"value": f'"100"^^<{XSD}integer>', "unit": f"<{U}KiloGM>"},
            },
        )
        self.assertEqual(record["basis"]["formula"], FORMULA)
        self.assertEqual(record["basis"]["rounding"]["reason"], "The report shows cents.")
        self.assertEqual(record["sources"][0]["revision"], "Export of 1 April")
        self.assertEqual(len(record["sources"][0]["sha256"]), 64)

    def test_a_later_credit_changes_later_cutoffs_only(self):
        self.deliveries(*DELIVERIES, CREDIT)
        self.assertEqual(self.figures(self.run_at(APRIL))[NORTH], "1.23")
        record = self.run_at(MAY)
        self.assertEqual(self.figures(record)[NORTH], "1.03")
        self.assertTrue(record["passed"])  # the approved close of April still comes out
        self.assertEqual(self.figures(self.run_at("2026-04-10T08:00:00Z"))[NORTH], "1.03")  # recorded at the cutoff
        self.assertEqual(self.figures(self.run_at("2026-04-10T09:59:59+02:00"))[NORTH], "1.23")

    def test_a_correction_can_move_an_entry_to_another_month(self):
        self.deliveries(
            *DELIVERIES,
            entry("d2-2", "d2", "north", "65.00", "50", day="2026-02-27", recorded="2026-04-10T08:00:00Z"),
        )
        figures = self.figures(self.run_at(MAY))
        self.assertEqual(figures, {NORTH: "1.20", SOUTH: "1.00", (NORTH[0], '"2026-02"'): "1.30"})

    def test_times_are_compared_with_every_decimal(self):
        times = "2026-04-10T08:00:00.1234567Z", "2026-04-10T08:00:00.1234568Z"
        for order in (1, -1):
            later = [
                entry(f"d1-{i}", "d1", "north", cost, "100", recorded=t)
                for i, cost, t in zip((8, 9), ("80.00", "90.00"), times)
            ]
            self.deliveries(*DELIVERIES, *later[::order])
            self.assertEqual(self.figures(self.run_at(MAY))[NORTH], "1.03")
            self.assertEqual(self.figures(self.run_at(times[0]))[NORTH], "0.97")

    def test_the_end_of_a_day_is_the_start_of_the_next(self):
        logging.disable(logging.WARNING)  # rdflib cannot read the hour 24, and logs a traceback
        self.addCleanup(logging.disable, logging.NOTSET)
        self.deliveries(*DELIVERIES, CREDIT.replace("2026-04-10T08:00:00Z", "2026-04-10T24:00:00Z"))
        self.assertEqual(self.figures(self.run_at("2026-04-10T23:59:59.9Z"))[NORTH], "1.23")
        for cutoff in ("2026-04-11T00:00:00Z", "2026-04-10T24:00:00.0Z"):
            self.assertEqual(self.figures(self.run_at(cutoff))[NORTH], "1.03")

    def test_an_approved_time_or_date_is_read_as_it_is_written(self):
        self.write(
            "lines.rq", LINES.replace("  BIND(SUBSTR(STR(?day), 1, 7) AS ?month)\n", "").replace("?day", "?month")
        )
        for kind, written, other in (
            ("dateTime", "2026-03-04T08:00:00.123456789Z", "2026-03-04T08:00:00.123456Z"),
            ("date", "2026-03-04+05:00", "2026-03-04"),
        ):
            self.raw["approved"][0]["rows"] = [[NORTH[0], f'"{written}"^^<{XSD}{kind}>', "1.20"]]
            for day, right in ((written, True), (other, False)):
                with self.subTest(day=day):
                    self.deliveries(DELIVERIES[0].replace('"2026-03-04"^^xsd:date', f'"{day}"^^xsd:{kind}'))
                    self.assertEqual(self.run_at()["passed"], right)
        self.assertTrue(rdflib.NORMALIZE_LITERALS)  # the setting is as it was

    def test_an_old_tie_that_a_later_entry_settled_does_no_harm(self):
        tie = [entry(f"d1-{i}", "d1", "north", f"{i}.00", "100", recorded="2026-04-02T08:00:00Z") for i in (7, 8)]
        self.deliveries(*DELIVERIES, *tie, CREDIT)
        self.assertEqual(self.figures(self.run_at(MAY))[NORTH], "1.03")
        self.untrusted("the last two entries", "2026-04-05T00:00:00Z")

    def test_a_date_and_a_text_are_two_grains(self):
        self.write(
            "lines.rq", LINES.replace("  BIND(SUBSTR(STR(?day), 1, 7) AS ?month)\n", "").replace("?day", "?month")
        )
        other = entry("d9-1", "d9", "north", "7.00", "1").replace("^^xsd:date ", " ")
        self.deliveries(DELIVERIES[0], other)
        date = '"2026-03-04"^^<http://www.w3.org/2001/XMLSchema#date>'
        self.assertEqual(self.figures(self.run_at()), {(NORTH[0], date): "1.20", (NORTH[0], '"2026-03-04"'): "7.00"})
        self.deliveries(*(d.replace('"2026-03-04"^^xsd:date', n) for d, n in zip(DELIVERIES, ("2.0", "2.00", "2.0"))))
        two = '"2"^^<http://www.w3.org/2001/XMLSchema#decimal>'  # two spellings of one number are one grain
        self.assertEqual(self.figures(self.run_at()), {(NORTH[0], two): "1.23", (SOUTH[0], two): "1.00"})

    def test_a_filter_sees_only_what_was_known(self):
        """An entry that was corrected out of the filter must not come back in its older version."""
        since = 'FILTER(?day >= "2026-03-01"^^<http://www.w3.org/2001/XMLSchema#date>)'
        self.write("lines.rq", LINES.replace("BIND", f"{since} BIND"))
        self.write("counted.rq", COUNTED.replace("}", f"; b:receivedOn ?day {since} }}"))
        self.deliveries(
            *DELIVERIES,
            entry("d2-2", "d2", "north", "65.00", "50", day="2026-02-27", recorded="2026-04-10T08:00:00Z"),
        )
        self.assertEqual(self.figures(self.run_at(MAY)), {NORTH: "1.20", SOUTH: "1.00"})

    def test_a_list_of_entries_loses_the_replaced_ones_too(self):
        note = "b:note a b:DeliveryNote ; b:lists b:d1-1, b:d1-2, b:d2-1, b:d3-1 .\n"
        self.write("counted.rq", f"PREFIX b: <{B}> SELECT ?entry WHERE {{ b:note b:lists ?entry }}")
        self.deliveries(*DELIVERIES, CREDIT, note)
        self.assertEqual(self.figures(self.run_at(MAY))[NORTH], "1.03")

    def test_units_convert_exactly_and_only_as_declared(self):
        self.deliveries(DELIVERIES[0], entry("d2-1", "d2", "north", "65.00", "50", "LB"), DELIVERIES[2])
        self.raw["approved"][0]["rows"][0][-1] = "1.51"
        record = self.run_at()
        self.assertTrue(record["passed"])
        self.assertEqual(record["converted"][B + "d2-1"]["weight"], "22.6796185")
        self.assertEqual(record["figures"][0]["exact"], str(Fraction(185) / (100 + Fraction("22.6796185"))))
        del self.raw["conversions"]
        self.untrusted("gives weight in a unit that no conversion covers")

    def test_the_arithmetic_is_exact(self):
        self.deliveries(*(entry(f"d{i}-1", f"d{i}", "north", "0.1", "1") for i in range(30)))
        self.write("lines.rq", LINES.replace(" ?weight ?weightUnit WHERE", " WHERE"))
        self.raw.update(
            computes="sum(cost)",
            inputs={"cost": {"unit": U + "EUR"}},
            approved=[{"cutoff": APRIL, "basis": "By hand", "rows": [[*NORTH, "3"]]}],
        )
        del self.raw["rounding"]
        record = self.run_at()
        self.assertEqual((record["figures"][0]["figure"], record["passed"]), ("3", True))
        self.assertNotIn("rounded_by", record["figures"][0])

    def test_what_the_formula_can_say(self):
        lines = [{"a": Fraction(1), "b": Fraction(4)}, {"a": Fraction(3), "b": Fraction(1, 2)}]
        for text, value in (
            ("sum(a * b) / sum(b)", Fraction(11, 9)),
            ("max(a) - min(b)", Fraction(5, 2)),
            ("sum(a) / count(b)", 2),
            ("-sum(a + b) * 0.1", Fraction(-17, 20)),
            ("(sum(a) + sum(b)) * 2", 17),
        ):
            with self.subTest(text=text):
                self.assertEqual(measure.arithmetic(text, ["a", "b"] if "b" in text else ["a"])(lines), value)
        for text in (
            "sum(a) + b",
            "a",
            "sum(sum(a)) + sum(b)",
            "sum(a ** b)",
            "sum(a, b) + sum(b)",
            "avg(a) + sum(b)",
            "sum(a",
            "__import__('os')",
            "sum(a.real) + sum(b)",
            "sum(a) + sum(b) + sum(c)",
            "sum(a) + sum(b) + 1_0",
            "sum(a) + sum(b) + True",
            "sum(a) if sum(b) else 1",
            "",
            "sum(a) // sum(b)",
        ):
            with self.subTest(text=text), self.assertRaises(BadInput):
                measure.arithmetic(text, ["a", "b"])
        with self.assertRaises(BadInput):
            measure.arithmetic("sum(a)", ["a", "b"])

    def test_rounding(self):
        for text, mode, wanted in (
            ("0.125", "half-even", "0.12"),
            ("0.135", "half-even", "0.14"),
            ("0.125", "half-up", "0.13"),
            ("-0.125", "half-up", "-0.13"),
            ("0.129", "down", "0.12"),
            ("-0.129", "down", "-0.12"),
            ("7", "half-even", "7.00"),
            ("0.001", "half-up", "0.00"),
        ):
            with self.subTest(text=text, mode=mode):
                rule = {"places": 2, "mode": mode}
                self.assertEqual(measure.text_of(measure.round_off(Fraction(text), rule), rule), wanted)
        self.assertEqual(
            [measure.shown(Fraction(t)) for t in ("1/3", "0.50", "-1/40", "100", "1/3125")],
            ["1/3", "0.5", "-0.025", "100", "0.00032"],
        )
        self.assertEqual(measure.text_of(Fraction(12), {"places": 0}), "12")


class Joins(Case):
    """The cost is in dollars, and a rate that can be corrected later converts it."""

    def setUp(self):
        super().setUp()
        self.write(
            "lines.rq",
            LINES.replace("?cost", "?rate ?perDollar ?cost", 1).replace(
                "BIND",
                "?rate b:rateMonth ?rateMonth ; b:perDollar ?perDollar . "
                "FILTER(?rateMonth = SUBSTR(STR(?day), 1, 7)) BIND",
            ),
        )
        self.raw["joined"] = ["rate"]
        self.raw["computes"] = "sum(cost * perDollar) / sum(weight)"
        self.raw["inputs"].update(cost={"unit": U + "USD"}, perDollar={"unit": U + "EUR-PER-USD"})
        self.raw["versions"].append({"of": B + "rateOf", "recorded": B + "recordedAt"})
        self.raw["versions"][0]["recorded"] = B + "enteredAt"
        self.raw["approved"][0]["rows"] = [[*NORTH, "0.62"], [*SOUTH, "0.50"]]
        self.rates(self.rate("r1", "0.5"))

    def rates(self, *rates):
        self.deliveries(*(d.replace("recordedAt", "enteredAt") for d in DELIVERIES), *rates)

    @staticmethod
    def rate(name, value, of="march", month="2026-03", recorded="2026-03-31T12:00:00Z"):
        return (
            f'b:{name} a b:RateEntry ; b:rateOf b:{of} ; b:rateMonth "{month}" ; b:perDollar {value} ; '
            f'b:recordedAt "{recorded}"^^xsd:dateTime .\n'
        )

    def test_a_joined_entry_is_the_one_known_at_the_cutoff(self):
        self.rates(self.rate("r1", "0.5"), self.rate("r2", "0.6", recorded="2026-04-20T12:00:00Z"))
        self.assertEqual(self.figures(self.run_at(APRIL)), {NORTH: "0.62", SOUTH: "0.50"})
        record = self.run_at(MAY)
        self.assertEqual(self.figures(record), {NORTH: "0.74", SOUTH: "0.60"})
        self.assertEqual(record["basis"]["lines"][B + "d1-1"]["joined"]["rate"]["entry"], B + "r2")

    def test_a_joined_entry_must_be_named(self):
        del self.raw["joined"]
        self.refused("list an entry that it joins")
        # one variable in two places does not make room for another one
        self.raw["inputs"]["weight"]["unit_from"] = "bakery"
        query = (self.dir / "lines.rq").read_text(encoding="utf-8")
        self.write("lines.rq", query.replace(" ?weightUnit WHERE", " WHERE"))
        self.refused("list an entry that it joins")

    def test_two_kinds_of_entry_can_share_the_recorded_property(self):
        self.raw["versions"][0]["recorded"] = B + "recordedAt"
        self.deliveries(*DELIVERIES, self.rate("r1", "0.5"), self.rate("r2", "0.6", recorded="2026-04-20T12:00:00Z"))
        self.assertEqual(self.figures(self.run_at(MAY)), {NORTH: "0.74", SOUTH: "0.60"})
        both = self.rate("r1", "0.5").replace("b:rateOf b:march", "b:rateOf b:march ; b:delivery b:d1")
        self.deliveries(*DELIVERIES, both)
        self.untrusted("exactly one record")

    def test_a_join_that_multiplies_a_line_is_found(self):
        self.rates(self.rate("r1", "0.5"), self.rate("r9", "0.5", of="march-again"))
        self.untrusted("more than one line")

    def test_a_join_that_drops_a_line_is_found(self):
        self.rates(self.rate("r1", "0.5", month="2026-02"))
        self.untrusted("3 entries that must count have no line")
        self.rates(
            self.rate("r1", "0.5", of="march"),
            self.rate("r2", "0.5", month="2026-02", recorded="2026-04-20T12:00:00Z"),
        )
        self.untrusted("3 entries that must count have no line", MAY)  # the older rate does not come back

    def test_a_joined_thing_without_a_recorded_time_is_no_entry(self):
        self.raw["versions"].pop()
        self.untrusted("no entry with a record and a recorded time")


class Trust(Case):
    """What stops a calculation, because a figure from it could be wrong."""

    def test_the_ontology_is_the_authority_for_formula_and_unit(self):
        for change, text in (
            (
                ("divided by its weight in kilograms", "divided by its weight in tonnes"),
                "the ontology's formula is not",
            ),
            (("EUR-PER-KiloGM", "EUR-PER-LB"), "the ontology's unit is not"),
            (
                ("b:unit unit:EUR-PER-KiloGM", "b:unit unit:EUR-PER-KiloGM, unit:EUR-PER-LB"),
                "holds 2 values for the measure's unit",
            ),
            (("b:formula", "b:note"), "holds 0 values for the measure's formula"),
        ):
            with self.subTest(text=text):
                self.write("bakery.ttl", ONTOLOGY.replace(*change))
                self.untrusted(text)
        self.write("bakery.ttl", ONTOLOGY.replace("unit:EUR-PER-KiloGM", f'"{U}EUR-PER-KiloGM"'))
        self.untrusted("the ontology's unit must be an IRI")
        self.write("bakery.ttl", ONTOLOGY.replace(f'"{FORMULA}"', "b:theFormula"))
        self.raw["formula"]["text"] = B + "theFormula"
        self.untrusted("the ontology's formula must be a text")
        self.write("bakery.ttl", ONTOLOGY.replace(f'"{FORMULA}"', "120"))
        self.raw["formula"]["text"] = "120"
        self.untrusted("the ontology's formula must be a text")
        self.write("bakery.ttl", ONTOLOGY.replace(f'"{FORMULA}"', f'"{FORMULA}"@en'))
        self.raw["formula"]["text"] = FORMULA
        self.assertTrue(self.run_at()["passed"])

    def test_entries_whose_order_in_time_is_not_known(self):
        plain = entry("d9-1", "d9", "north", "1.00", "1")
        for bad, text in (
            (plain.replace("b:d9-1", "b:d9-2") + plain, "the same recorded time"),
            (plain.replace("b:delivery b:d9 ;", ""), "exactly one record and one recorded time"),
            (
                plain.replace("b:delivery b:d9 ;", "b:delivery b:d9, b:d8 ;"),
                "exactly one record and one recorded time",
            ),
            (plain.replace("08:00:00Z", "08:00:00"), "exactly one record and one recorded time"),
            (plain.replace(" .\n", ' ; b:recordedAt "2026-03-06T08:00:00Z"^^xsd:dateTime .\n'), "exactly one record"),
            (plain.replace("08:00:00Z", "08:00:00.\u0661Z"), "exactly one record and one recorded time"),
            (plain.replace("08:00:00Z", "24:00:00.5Z"), "exactly one record and one recorded time"),
            (plain.replace("08:00:00Z", "24:00:01Z"), "exactly one record and one recorded time"),
            (plain.replace("08:00:00Z", "08:00:00+00:60"), "exactly one record and one recorded time"),
            (plain.replace("08:00:00Z", "08:00:00+15:00"), "exactly one record and one recorded time"),
            (plain.replace("xsd:dateTime", "xsd:string"), "exactly one record and one recorded time"),
            (plain.replace("xsd:dateTime", "xsd:date"), "exactly one record and one recorded time"),
        ):
            with self.subTest(text=text, bad=bad):
                self.deliveries(*DELIVERIES, bad)
                self.untrusted(text)
        self.raw["versions"][0] = {"of": B + "neverUsed", "recorded": B + "neverUsedEither"}
        self.deliveries(*DELIVERIES)
        self.untrusted("no entry with the properties in versions")

    def test_an_entry_without_a_value_or_with_a_second_one(self):
        self.write(
            "lines.rq", LINES.replace("b:cost ?cost ;", "").replace("BIND", "OPTIONAL { ?entry b:cost ?cost } BIND")
        )
        self.deliveries(*DELIVERIES, entry("d9-1", "d9", "north", "1.00", "1").replace("b:cost 1.00 ;", ""))
        self.untrusted("a line has no cost")
        self.write("lines.rq", LINES)
        self.untrusted("1 entries that must count have no line")
        self.deliveries(*DELIVERIES, entry("d9-1", "d9", "north", "1.00, 2.00", "1"))
        self.untrusted("more than one line")

    def test_blank_nodes_are_fine_except_as_entries(self):
        self.write("bakery.ttl", ONTOLOGY + "b:Bakery b:restrictedBy [ b:onProperty b:formula ] .\n")
        self.deliveries(*DELIVERIES, "b:north b:address [ b:street 1 ] .\n")
        self.assertTrue(self.run_at()["passed"])
        self.deliveries(*DELIVERIES, entry("d9-1", "d9", "north", "1.00", "1").replace("b:d9-1 a", "[] a"))
        self.untrusted("an entry or its record is a blank node")
        self.deliveries(*DELIVERIES, entry("d9-1", "d9", "north", "1.00", "1").replace("b:d9 ;", "[ b:number 9 ] ;"))
        self.untrusted("an entry or its record is a blank node")
        self.deliveries(*DELIVERIES, entry("d9-1", "d9", "north", "1.00", "1").replace("b:north", "[ b:number 9 ]"))
        self.untrusted("a figure is about a blank node")

    def test_what_a_figure_is_about_must_be_valid_on_every_python(self):
        logging.disable(logging.WARNING)
        self.addCleanup(logging.disable, logging.NOTSET)
        self.write(
            "lines.rq", LINES.replace("  BIND(SUBSTR(STR(?day), 1, 7) AS ?month)\n", "").replace("?day", "?month")
        )
        for value, kind, right in (
            ("2026-03-04T24:00:00Z", "dateTime", True),
            ("2026-03-04T24:00:00", "dateTime", True),
            ("2026-03-04T08:00:00", "dateTime", True),
            ("2026-03-04T08:00:00Z", "dateTimeStamp", True),
            ("2026-03-04", "date", True),
            ("2026-03-04Z", "date", True),
            ("7.50", "decimal", True),
            ("true", "boolean", True),
            ("2026-03", "gYearMonth", True),
            ("24:00:00Z", "time", True),
            ("false", "boolean", True),
            ("0", "integer", True),
            ("0.00", "decimal", True),
            ("", "string", True),
            ("INF", "float", True),
            ("2026-03-04T24:00:00.000000001Z", "dateTime", False),
            ("2026-03-04T08:00:00", "dateTimeStamp", False),
            ("2026-03-04", "dateTime", False),
            ("24:00:01Z", "time", False),
            ("2026-03-04T08:00:00+15:00", "dateTime", False),
            ("INF", "decimal", False),
            ("2026-02-30", "date", False),
            ("2026-03-04T08:00:00Z", "date", False),
            ("\u0661", "integer", False),
            ("-5", "nonNegativeInteger", False),
            ("yes", "boolean", False),
        ):
            with self.subTest(value=value, kind=kind):
                self.deliveries(DELIVERIES[0].replace('"2026-03-04"^^xsd:date', f'"{value}"^^xsd:{kind}'))
                rows = [[NORTH[0], f'"{value}"^^<{XSD}{kind}>', "1.20"]]
                self.raw["approved"][0]["rows"] = rows if right else []
                if right:
                    self.assertTrue(self.run_at()["passed"])
                    continue
                self.untrusted("not valid for its datatype")
                self.raw["approved"][0]["rows"] = rows
                self.refused("not valid for its datatype")

    def test_one_value_has_one_name(self):
        for kind, *spellings in (
            ("dateTime", "2026-04-01T00:00:00Z", "2026-03-31T24:00:00Z", "2026-03-31T24:00:00.0+00:00"),
            ("dateTime", "2026-03-04T08:00:00.12", "2026-03-04T08:00:00.1200", " 2026-03-04T08:00:00.12 "),
            ("dateTimeStamp", "2026-03-04T08:00:00+01:00", "2026-03-04T08:00:00.00+01:00"),
            ("date", "2026-03-04Z", "2026-03-04+00:00", "2026-03-04-00:00"),
            ("time", "00:00:00Z", "24:00:00Z", "00:00:00.0+00:00"),
            ("boolean", "false", "0"),
            ("integer", "0", "-0", "+00"),
            ("float", "INF", "+INF"),
        ):
            for text in spellings:
                with self.subTest(kind=kind, text=text):
                    name = measure.name_of(Literal(text, datatype=XSD + kind, normalize=False))
                    self.assertEqual(name, f'"{spellings[0]}"^^<{XSD}{kind}>')
        names = {
            measure.name_of(Literal(text, datatype=XSD + kind, normalize=False))
            for text, kind in (
                ("2026-03-04T08:00:00Z", "dateTime"),
                ("2026-03-04T08:00:00", "dateTime"),
                ("2026-03-04T09:00:00+01:00", "dateTime"),
                ("2026-03-04T08:00:00.0000000001Z", "dateTime"),
                ("2026-03-04T08:00:00Z", "dateTimeStamp"),
                ("2026-03-04", "date"),
                ("2026-03-04Z", "date"),
                ("0", "integer"),
                ("0", "boolean"),
            )
        }
        self.assertEqual(len(names - {None}), 9)

    def test_a_line_that_must_not_count(self):
        self.write("counted.rq", COUNTED.replace("}", "; b:bakery b:north }"))
        self.untrusted("1 lines are of entries that must not")

    def test_values_that_are_no_number_and_a_zero_divisor(self):
        for value in (
            '"12"',
            '"INF"^^xsd:double',
            '"twelve"^^xsd:decimal',
            "b:north",
            '"-5"^^xsd:nonNegativeInteger',
            '"1e999"^^xsd:double',
            '"1e39"^^xsd:float',
            '"1e2"^^xsd:decimal',
            '"\u0661\u0662\u0660"^^xsd:integer',
            '"1.2e\u0662"^^xsd:double',
            '"\u00a0120"^^xsd:integer',
        ):
            with self.subTest(value=value):
                self.deliveries(*DELIVERIES, entry("d9-1", "d9", "north", value, "1"))
                self.untrusted("not a finite number")
        self.deliveries(*DELIVERIES, entry("d9-1", "d9", "west", "1.00", "0"))
        self.untrusted("divides by zero")
        self.deliveries(*DELIVERIES[:2], entry("d3-1", "d3", "south", '"7e1"^^xsd:double', '"70"^^xsd:float'))
        self.assertTrue(self.run_at()["passed"])

    def test_a_query_that_would_do_the_arithmetic_itself_is_refused(self):
        for lines, text in (
            (LINES.replace("b:cost ?cost", "b:cost ?c").replace("BIND", "BIND(?c * 2 AS ?cost) BIND"), "calculates"),
            (LINES + " LIMIT 2", "groups or limits"),
            (LINES.replace("?entry b:bakery", "GRAPH ?g { ?entry a ?t } ?entry b:bakery"), "uses GRAPH"),
            (LINES.replace("SELECT ?bakery", "SELECT"), "must be a SPARQL SELECT query that returns"),
            (
                LINES.replace(
                    "?cost ?weight ?weightUnit WHERE", "(SUM(?c) AS ?cost) ?weight ?weightUnit WHERE"
                ).replace("b:cost ?cost", "b:cost ?c")
                + " GROUP BY ?bakery ?month ?entry ?weight ?weightUnit",
                "groups or limits",
            ),
        ):
            with self.subTest(text=text):
                self.write("lines.rq", lines)
                self.refused(text)

    def test_an_input_that_changes_during_the_run_is_refused(self):
        m = self.load()
        self.deliveries(*DELIVERIES, CREDIT)
        with self.assertRaises(BadInput) as caught:
            measure.run(m, APRIL)
        self.assertIn("changed while it was read", str(caught.exception))


class Approved(Case):
    def test_an_approved_figure_that_does_not_come_out_fails_the_run(self):
        self.raw["approved"][0]["rows"] = [[*NORTH, "1.24"], [f"<{B}west>", '"2026-03"', "2"]]
        record = self.run_at()
        self.assertFalse(record["passed"])
        self.assertEqual(
            {tuple(d["grain"]): d["how"] for d in record["approved"][0]["differences"]},
            {NORTH: ["rounded-differently"], SOUTH: ["unexpected"], (f"<{B}west>", '"2026-03"'): ["missing"]},
        )

    def test_a_correction_written_over_the_original_close_fails_the_run(self):
        self.deliveries(entry("d1-1", "d1", "north", "90.00", "100"), *DELIVERIES[1:])
        record = self.run_at(MAY)
        self.assertEqual([d["how"] for d in record["approved"][0]["differences"]], [["another-figure"]])
        self.assertFalse(record["passed"])

    def test_that_a_cutoff_has_no_figure_can_be_approved(self):
        self.write("lines.rq", LINES.replace("?entry b:bakery", "?entry b:status b:received ; b:bakery"))
        self.write("counted.rq", COUNTED.replace("}", "; b:status b:received }"))
        first = [d.replace(" ; b:bakery", " ; b:status b:received ; b:bakery") for d in DELIVERIES]
        gone = [d.replace("-1 a", "-2 a").replace("2026-03-05T08", "2026-04-10T08") for d in DELIVERIES]
        self.deliveries(*first, *gone)
        self.raw["approved"].append({"cutoff": MAY, "basis": "Every delivery was withdrawn", "rows": []})
        record = self.run_at(MAY)
        self.assertEqual((record["passed"], self.figures(record)), (True, {}))
        self.deliveries(*first, *gone[:2])
        record = self.run_at(MAY)
        self.assertEqual([d["how"] for d in record["approved"][1]["differences"]], [["unexpected"]])
        del self.raw["approved"][1]["rows"]
        self.refused("approved lacks rows")

    def test_the_corrected_figure_can_be_approved_beside_the_original(self):
        self.deliveries(*DELIVERIES, CREDIT)
        self.raw["approved"].append({"cutoff": MAY, "basis": "By hand", "rows": [[*NORTH, "1.03"], [*SOUTH, "1.00"]]})
        self.assertTrue(self.run_at(JUNE)["passed"])


class Previous(Case):
    def setUp(self):
        super().setUp()
        self.first = json.loads(json.dumps(self.run_at()))

    def judged(self, cutoff=MAY):
        record = self.run_at(cutoff, self.first)
        self.assertEqual(record["passed"], record["previous"]["standing"] == "current")
        return record["previous"]

    def test_a_calculation_is_current_while_nothing_it_used_changed(self):
        self.assertEqual(self.judged()["standing"], "current")
        self.deliveries(*DELIVERIES, entry("d9-1", "d9", "north", "5.00", "1", recorded="2026-05-20T08:00:00Z"))
        self.raw["sources"][0]["revision"] = "Export of 20 May"
        self.assertEqual(self.judged(MAY)["standing"], "current")

    def test_a_later_entry_supersedes_it(self):
        self.deliveries(*DELIVERIES, CREDIT)
        old = self.judged()
        self.assertEqual((old["standing"], old["changed"]), ("superseded", []))
        self.assertEqual(old["figures"], [{"grain": list(NORTH), "was": "1.23", "is": "1.03"}])
        self.assertEqual(old["entries"], {"no_longer_used": [B + "d1-1"], "new": [B + "d1-2"], "changed": []})

    def test_a_later_entry_that_rounds_to_the_same_figure_is_named(self):
        self.deliveries(*DELIVERIES, CREDIT.replace("90.00", "120.01"))
        old = self.judged()
        self.assertEqual((old["standing"], old["figures"], old["entries"]["new"]), ("superseded", [], [B + "d1-2"]))

    def test_an_edited_recorded_time_or_record_makes_it_stale(self):
        for change in (
            ("2026-03-05T08", "2026-03-06T08"),
            ("b:delivery b:d1", "b:delivery b:d7"),
            ("b:delivery b:d1", f'b:delivery "{B}d1"'),
            ("b:weight 100", 'b:weight "100"^^xsd:decimal'),
            ("unit:KiloGM", f'"{U}KiloGM"'),
        ):
            with self.subTest(change=change):
                self.deliveries(DELIVERIES[0].replace(*change), *DELIVERIES[1:])
                old = self.judged()
                self.assertEqual((old["standing"], old["changed"]), ("stale", ["the source entries"]))
                self.assertEqual(old["entries"]["changed"], [B + "d1-1"])

    def test_a_changed_basis_makes_it_stale(self):
        def unit_of_the_source():
            self.deliveries(DELIVERIES[0], entry("d2-1", "d2", "north", "65.00", "50", "LB"), DELIVERIES[2])

        def measures_unit():
            self.write("bakery.ttl", ONTOLOGY.replace("EUR-PER-KiloGM", "EUR-PER-LB"))
            self.raw["unit"]["is"] = U + "EUR-PER-LB"
            self.raw["inputs"]["weight"]["unit"] = U + "LB"
            self.raw["conversions"][0].update({"from": U + "KiloGM", "to": U + "LB", "factor": "1/0.45359237"})

        def formula():
            self.write("bakery.ttl", ONTOLOGY.replace("Cost of", "Net cost of"))
            self.raw["formula"]["text"] = FORMULA.replace("Cost of", "Net cost of")

        for change, parts, figure in (
            (unit_of_the_source, ["the source entries"], "1.51"),
            (measures_unit, ["the unit", "the units of the inputs", "a conversion", "the source entries"], "0.56"),
            (formula, ["the approved formula"], None),
            (lambda: self.raw["conversions"][0].update(factor="0.45"), ["a conversion"], None),
            (lambda: self.raw["rounding"].update(places=1), ["the rounding"], "1.2"),
            (lambda: self.raw.update(computes="sum(cost) / sum(weight) * 1"), ["the arithmetic"], None),
            (lambda: self.write("lines.rq", LINES + "\n"), ["the query for the lines"], None),
            (lambda: self.write("counted.rq", COUNTED + "\n"), ["the query for the entries that count"], None),
        ):
            with self.subTest(parts=parts):
                first = self.first
                self.setUp()
                self.first = first
                change()
                self.raw["approved"][0]["rows"] = [[*NORTH, "0"]]
                old = self.run_at(MAY, self.first)["previous"]
                self.assertEqual(old["standing"], "stale")
                self.assertEqual(
                    sorted(set(old["changed"]) - ({"the source entries"} if len(parts) > 1 else set())),
                    sorted(set(parts) - ({"the source entries"} if len(parts) > 1 else set())),
                )
                self.assertEqual({tuple(f["grain"]): f["is"] for f in old["figures"]}.get(NORTH), figure)

    def test_an_entry_rewritten_so_that_its_cutoff_cannot_be_calculated(self):
        self.raw["approved"][0] = {"cutoff": MAY, "basis": "By hand", "rows": [[*NORTH, "1.23"], [*SOUTH, "1.00"]]}
        self.deliveries(
            *DELIVERIES,
            entry("d9-1", "d9", "north", "1.00", "0", "TON"),
            entry("d9-2", "d9", "west", "1.00", "1", recorded="2026-04-20T08:00:00Z"),
        )
        old = self.judged()
        self.assertEqual(old["standing"], "stale")
        self.assertIn("cannot be calculated again", old["changed"][0])

    def test_a_record_that_does_not_fit_is_refused(self):
        other = json.loads(json.dumps(self.first))
        other["basis"]["measure"] = B + "sugarCost"
        other["calculation"] = measure.identifier(other["basis"])
        edited = json.loads(json.dumps(self.first))
        edited["basis"]["lines"][B + "d1-1"]["inputs"]["cost"]["value"] = "1"
        edited["sha256"] = measure.seal(edited)
        converted = json.loads(json.dumps(self.first))
        converted["converted"][B + "d1-1"]["cost"] = "1"
        for record, cutoff, text in (
            (other, MAY, "of another measure"),
            (self.first, "2026-03-31T00:00:00Z", "not before it"),
        ):
            with self.subTest(text=text), self.assertRaises(BadInput) as caught:
                self.run_at(cutoff, record)
            self.assertIn(text, str(caught.exception))
        for content, text in (
            (json.dumps(edited), "changed after it was written"),
            (json.dumps(converted), "changed after it was written"),
            ("[]", "is no derived"),
            ("{", "is not JSON"),
        ):
            self.write("old.json", content)
            with self.subTest(text=text), self.assertRaises(BadInput) as caught:
                measure.read_previous(self.dir / "old.json")
            self.assertIn(text, str(caught.exception))

    def test_figures_edited_in_the_record_do_not_pass_as_current(self):
        self.first["figures"][0]["figure"] = "1.99"
        self.assertEqual(self.judged()["changed"], ["the figures themselves"])


class Session:
    """A stand-in for the graph that returns the same rows for any query."""

    def __init__(self, *rows, columns=("bakery", "month", "value", "unit")):
        self.rows = [dict(zip(columns, r)) for r in rows]
        self.columns = columns

    def run(self, _query, **_values):
        return Rows(list(self.columns), self.rows)


NODE = {name: Node(uri=B + name) for name in ("north", "south")}


class InGraph(Case):
    UNIT = U + "EUR-PER-KiloGM"

    def found(self, *rows, cutoff=APRIL, **more):
        record = self.run_at(cutoff, session=Session(*rows, **more))
        graph = record["graph"]
        self.assertEqual(record["passed"], graph == {"differences": []})
        return (
            {tuple(d["grain"]): " ".join(d["how"]) for d in graph["differences"]}
            if "differences" in graph
            else graph["no_answer"]
        )

    def test_the_right_figures_pass(self):
        self.assertEqual(
            self.found((NODE["north"], "2026-03", 1.23, self.UNIT), (NODE["south"], "2026-03", 1.0, self.UNIT)), {}
        )
        self.assertEqual(
            self.found((NODE["south"], "2026-03", 1, self.UNIT), (NODE["north"], "2026-03", 1.23, self.UNIT)), {}
        )

    def test_each_kind_of_difference_is_named(self):
        south = (NODE["south"], "2026-03", 1.0, self.UNIT)
        for rows, wanted in (
            ([(NODE["north"], "2026-03", 1.24, self.UNIT)], "rounded-differently"),
            ([(NODE["north"], "2026-03", 1.2333, self.UNIT)], "rounded-differently"),
            ([(NODE["north"], "2026-03", 1.03, self.UNIT)], "another-figure"),
            ([(NODE["north"], "2026-03", 1.28, self.UNIT)], "another-figure"),
            ([], "missing"),
            ([(NODE["north"], "2026-03", 1.23, U + "EUR-PER-LB")], "another-unit"),
            ([(NODE["north"], "2026-03", 1.23, None)], "another-unit"),
            ([(NODE["north"], "2026-03", "1.23", self.UNIT)], "no-number"),
            ([(NODE["north"], "2026-03", None, self.UNIT)], "no-number"),
            ([(NODE["north"], "2026-03", 1.23, self.UNIT)] * 2, "more-than-one-figure"),
        ):
            with self.subTest(wanted=wanted, rows=rows):
                self.assertEqual(self.found(south, *rows), {NORTH: wanted})
        self.assertEqual(
            self.found(
                south, (NODE["north"], "2026-03", 1.23, self.UNIT), (NODE["north"], "2026-02", 1.23, self.UNIT)
            ),
            {(NORTH[0], '"2026-02"'): "unexpected"},
        )

    def test_every_difference_of_a_figure_is_named(self):
        columns = ("bakery", "month", "value", "unit", "calculation")
        south = (NODE["south"], "2026-03", 1.0, self.UNIT, self.run_at()["calculation"])
        rows = (NODE["north"], "2026-03", 9.9, "EUR", "old"), (NODE["north"], "2026-02", None, "EUR", "old")
        self.assertEqual(
            self.found(south, *rows, columns=columns),
            {
                NORTH: "another-calculation another-figure another-unit",
                (NORTH[0], '"2026-02"'): "another-calculation another-unit no-number unexpected",
            },
        )

    def test_the_grain_keeps_its_datatype_as_far_as_the_graph_can(self):
        def grain(day):
            self.write(
                "lines.rq", LINES.replace("  BIND(SUBSTR(STR(?day), 1, 7) AS ?month)\n", "").replace("?day", "?month")
            )
            self.deliveries(entry("d1-1", "d1", "north", "123", "100").replace('"2026-03-04"^^xsd:date', day))
            self.raw["approved"][0]["rows"] = [[NORTH[0], day.replace("xsd:", "<" + XSD) + ">", "1.23"]]

        grain('"2026-03-04"^^xsd:date')
        self.assertEqual(self.found((NODE["north"], Date("2026-03-04"), 1.23, self.UNIT)), {})
        self.assertEqual(
            sorted(self.found((NODE["north"], "2026-03-04", 1.23, self.UNIT)).values()), ["missing", "unexpected"]
        )
        grain('"2026-03"^^xsd:gYearMonth')
        self.assertEqual(self.found((NODE["north"], "2026-03", 1.23, self.UNIT)), {})
        grain('"7.50"^^xsd:decimal')
        self.assertEqual(self.found((NODE["north"], 7.5, 1.23, self.UNIT)), {})
        grain('"2026-03"^^xsd:gYearMonth')
        with (self.dir / "deliveries.ttl").open("a", encoding="utf-8", newline="\n") as f:
            f.write(entry("d2-1", "d2", "north", "123", "100").replace('"2026-03-04"^^xsd:date', '"2026-03"'))
        self.raw["approved"][0]["rows"].append([*NORTH, "1.23"])
        self.assertIn("cannot tell two", self.found((NODE["north"], "2026-03", 1.23, self.UNIT)))

    def test_a_figure_that_is_stale_after_a_credit(self):
        self.deliveries(*DELIVERIES, CREDIT)
        rows = (NODE["north"], "2026-03", 1.23, self.UNIT), (NODE["south"], "2026-03", 1.0, self.UNIT)
        self.assertEqual(self.found(*rows), {})
        self.assertEqual(self.found(*rows, cutoff=MAY), {NORTH: "another-figure"})

    def test_a_figure_that_is_right_by_chance(self):
        now = self.run_at()["calculation"]
        columns = ("bakery", "month", "value", "unit", "calculation")
        south = (NODE["south"], "2026-03", 1.0, self.UNIT, now)
        self.assertEqual(self.found((NODE["north"], "2026-03", 1.23, self.UNIT, now), south, columns=columns), {})
        for other in ("0" * 64, None):
            self.assertEqual(
                self.found((NODE["north"], "2026-03", 1.23, self.UNIT, other), south, columns=columns),
                {NORTH: "another-calculation"},
            )

    def test_an_answer_that_cannot_be_judged(self):
        self.assertIn("must return the variables", self.found((NODE["north"], 1.23), columns=("bakery", "value")))
        self.assertIn("about nothing", self.found((None, "2026-03", 1.23, self.UNIT)))


class Input(Case):
    def test_the_template_is_a_measure_file_that_works(self):
        template = (Path(measure.__file__).parents[1] / "templates" / "derived-measure.toml").read_text(encoding="utf-8")
        for name, text in (
            ("flour-lines.rq", LINES),
            ("flour-counted.rq", COUNTED),
            ("flour-cost.cypher", CYPHER),
            ("measure.toml", template),
        ):
            self.write(name, text)
        self.assertTrue(measure.run(measure.Measure(self.dir / "measure.toml"), APRIL)["passed"])

    def test_input_that_cannot_be_used_is_refused(self):
        whole = json.dumps(self.raw)

        def top(**change):
            return lambda: self.raw.update(change)

        for change, text in (
            (top(measure="derived-measure/2"), "measure must be"),
            (top(more="x"), "unknown field"),
            (top(owner=" "), "owner must be"),
            (lambda: self.raw.pop("approved"), "lacks approved"),
            (top(entry="bakery"), "need different names"),
            (top(grain=["value"]), "need different names"),
            (top(rounding={"places": 31, "mode": "down", "reason": "x"}), "places from 0 to 30"),
            (top(rounding={"places": True, "mode": "down", "reason": "x"}), "places from 0 to 30"),
            (top(rounding={"places": 2, "mode": "up", "reason": "x"}), "places from 0 to 30"),
            (top(rounding={"places": 2, "mode": "down"}), "rounding lacks reason"),
            (lambda: self.raw["conversions"].append(self.raw["conversions"][0]), "same units"),
            (lambda: self.raw["conversions"][0].update(factor="0"), "more than 0"),
            (lambda: self.raw["conversions"][0].update(factor="1/0"), "written as text"),
            (lambda: self.raw["approved"].append(self.raw["approved"][0]), "have one cutoff"),
            (lambda: self.raw["approved"][0]["rows"].append(self.raw["approved"][0]["rows"][0]), "same thing"),
            (lambda: self.raw["approved"][0]["rows"][0].pop(), "a term for each variable"),
            (lambda: self.raw["approved"][0]["rows"][0].__setitem__(0, "north"), "N-Triples"),
            (lambda: self.raw["approved"][0]["rows"][0].__setitem__(0, "_:north"), "N-Triples"),
            (lambda: self.raw["approved"][0]["rows"][0].__setitem__(0, NORTH[0] + " .\n#"), "N-Triples"),
            (lambda: self.raw["approved"][0].update(cutoff="April"), "must be a date"),
            (lambda: self.raw["sources"][0].update(file="none.ttl"), "cannot read none.ttl"),
        ):
            with self.subTest(text=text):
                self.raw = json.loads(whole)
                change()
                self.refused(text)

    def test_dates_and_times_do_not_mix(self):
        self.refused("must both be dates", "2026-04-01")
        self.deliveries(*(d.replace("T08:00:00Z", "").replace("dateTime", "date") for d in (*DELIVERIES, CREDIT)))
        self.raw["approved"][0]["cutoff"] = "2026-04-01"
        self.assertEqual(self.figures(self.run_at("2026-04-09"))[NORTH], "1.23")
        self.assertEqual(self.figures(self.run_at("2026-04-10"))[NORTH], "1.03")


class Command(Case):
    def main(self, *more, cutoff=APRIL):
        self.save()
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            code = measure.main([str(self.dir / "measure.toml"), "--cutoff", cutoff, *map(str, more)])
        return code, out.getvalue()

    def test_exit_codes_and_a_record_for_its_owner_only(self):
        first = self.dir / "first.json"
        self.assertEqual(self.main("--record", first)[0], 0)
        if os.name == "posix":
            self.assertEqual(first.stat().st_mode & 0o777, 0o600)
        self.assertEqual(self.main("--record", first)[0], 2)
        self.assertEqual(self.main("--previous", first, cutoff=MAY)[0], 0)
        self.deliveries(*DELIVERIES, CREDIT)
        code, out = self.main("--previous", first, cutoff=MAY)
        self.assertEqual((code, "superseded" in out), (1, True))
        self.deliveries(*DELIVERIES, CREDIT, CREDIT.replace("d1-2", "d1-3"))
        code, out = self.main("--record", self.dir / "none.json", cutoff=MAY)
        self.assertEqual(
            (code, "no figure can be trusted" in out, (self.dir / "none.json").exists()), (1, True, False)
        )
        self.assertEqual(self.main(cutoff="soon")[0], 2)
        self.assertEqual(self.main("--else", "x")[0], 2)

    def test_the_output_holds_no_figure_and_no_term(self):
        self.raw["approved"][0]["rows"][0][-1] = "1.99"
        self.main("--record", self.dir / "first.json")
        self.deliveries(*DELIVERIES, CREDIT)
        outputs = [self.main("--previous", self.dir / "first.json", cutoff=MAY)[1]]
        self.write("bakery.ttl", ONTOLOGY.replace("Cost of", "Secret cost of"))
        outputs.append(self.main()[1])
        self.write("bakery.ttl", ONTOLOGY)
        self.write("deliveries.ttl", "b:north 1.23 [")
        outputs.append(self.main()[1])
        for out in outputs:
            for word in ("1.99", "1.23", "1.03", "north", "flourCost", "Secret", "KiloGM", B):
                self.assertNotIn(word, out)

    def test_a_record_stays_out_of_repositories(self):
        (self.dir / ".git").mkdir()
        self.assertEqual(self.main("--record", self.dir / "first.json")[0], 2)

    def test_the_graph_is_read_in_a_read_only_session(self):
        self.write("db.env", "NEO4J_URI=bolt://127.0.0.1:1\nNEO4J_USERNAME=neo4j\nNEO4J_PASSWORD=hidden-word\n")
        unit = U + "EUR-PER-KiloGM"
        session, driver, module = mock.MagicMock(), mock.MagicMock(), mock.MagicMock()
        session.__enter__.return_value = Session(
            (NODE["north"], "2026-03", 1.23, unit), (NODE["south"], "2026-03", 1.0, unit)
        )
        driver.__enter__.return_value = driver
        driver.session.return_value = session
        module.GraphDatabase.driver.return_value = driver
        module.exceptions.Neo4jError = KeyError
        with mock.patch.dict("sys.modules", {"neo4j": module, "neo4j.exceptions": module.exceptions}):
            code, out = self.main("--env", self.dir / "db.env")
            self.assertEqual(code, 0, out)
            self.assertEqual(driver.session.call_args.kwargs["default_access_mode"], "READ")
            module.GraphDatabase.driver.side_effect = OSError("hidden-word north")
            code, out = self.main("--env", self.dir / "db.env")
            self.assertEqual((code, "hidden-word" in out), (2, False))
            del self.raw["cypher"]
            code, out = self.main("--env", self.dir / "db.env")
            self.assertEqual((code, "needs cypher" in out), (2, True), out)


@unittest.skipUnless(os.environ.get("LPG_REPLAY_LIVE_ENV"), "set LPG_REPLAY_LIVE_ENV to run on a real Neo4j")
class LiveNeo4j(Case):
    """The stored figures in a real database, asked with real Cypher."""

    LIVE = (
        "MATCH (r:b__Result)-[:b__forBakery]->(k), (r)-[:b__valueUnit]->(u) RETURN k AS bakery, r.b__month AS month, "
        "r.b__value AS value, u AS unit"
    )

    def setUp(self):
        from neo4j import GraphDatabase
        from copy_graph import read_env_file

        super().setUp()
        self.env = os.environ["LPG_REPLAY_LIVE_ENV"]
        v = read_env_file(self.env)
        driver = GraphDatabase.driver(v["NEO4J_URI"], auth=(v["NEO4J_USERNAME"], v["NEO4J_PASSWORD"]))
        self.addCleanup(driver.close)
        self.session = driver.session(database=v.get("NEO4J_DATABASE"))
        self.addCleanup(self.session.close)
        if self.session.run("MATCH (n) RETURN count(n) AS n").single()["n"]:
            self.fail("the live database is not empty; this test fills and empties its database")
        self.addCleanup(lambda: self.session.run("MATCH (n) DETACH DELETE n").consume())
        self.store(1.23)
        self.write("cost.cypher", self.LIVE)

    def store(self, north, unit="EUR-PER-KiloGM"):
        self.session.run("MATCH (n) DETACH DELETE n").consume()
        self.session.run(
            "MERGE (u:Resource {uri: $unit}) WITH u UNWIND $rows AS row "
            "CREATE (:Resource:b__Result {uri: row[0] + '-result', b__month: '2026-03', b__value: row[1]})"
            "-[:b__forBakery]->(:Resource:b__Bakery {uri: row[0]}) WITH DISTINCT u MATCH (r:b__Result) "
            "CREATE (r)-[:b__valueUnit]->(u)",
            unit=U + unit,
            rows=[[B + "north", north], [B + "south", 1.0]],
        ).consume()

    def main(self, cutoff):
        self.save()
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            return measure.main(
                [str(self.dir / "measure.toml"), "--cutoff", cutoff, "--env", self.env]
            ), out.getvalue()

    def test_a_stored_figure_until_a_credit_and_after_its_correction(self):
        self.assertEqual(self.main(APRIL)[0], 0)
        self.deliveries(*DELIVERIES, CREDIT)
        self.assertEqual(self.main(APRIL)[0], 0)
        code, out = self.main(MAY)
        self.assertEqual((code, "another-figure" in out), (1, True), out)
        self.store(1.03)
        self.assertEqual(self.main(MAY)[0], 0)

    def test_a_stored_unit_that_is_another_one(self):
        self.store(1.23, "EUR-PER-LB")
        code, out = self.main(APRIL)
        self.assertEqual((code, "another-unit" in out), (1, True), out)

    def test_cypher_that_writes_or_does_not_parse(self):
        for cypher in ("CREATE (k:X) RETURN k AS bakery, '' AS month, 1 AS value, '' AS unit", "MATCH (north RETURN"):
            self.write("cost.cypher", cypher)
            code, out = self.main(APRIL)
            self.assertEqual((code, "refused or stopped" in out, "north" in out), (1, True, False), out)
        self.assertEqual(self.session.run("MATCH (n:X) RETURN count(n) AS n").single()["n"], 0)


if __name__ == "__main__":
    unittest.main()
