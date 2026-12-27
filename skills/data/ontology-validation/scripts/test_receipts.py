"""receipts.py with the tables of oracle_fusion_26d.py: made-up orders for a shop that sells lamps."""
import contextlib
import hashlib
import importlib.util
import io
import itertools
import json
import os
import subprocess
import sys
import tempfile
import unittest
from decimal import Decimal, localcontext
from pathlib import Path
from typing import Optional, Tuple
from unittest import mock

import oracle_fusion_26d as fusion
import receipts

HERE = Path(__file__).resolve().parent
POLICY = """# Paying for lamps

An invoice is paid when the goods are received.
A difference of one lamp is accepted.

Lamps on the opening order may be paid before all of them arrive.
The shop manager decides about a hold.
"""
ORDER = {"LINE_LOCATION_ID": "1", "QUANTITY": "10", "QUANTITY_RECEIVED": "", "QUANTITY_BILLED": None, "UOM_CODE": "EA",
         "MATCHING_BASIS": "QUANTITY", "CONSIGNED_FLAG": ""}
BILL = {"INVOICE_ID": "I1", "LINE_NUMBER": "1", "LINE_TYPE_LOOKUP_CODE": "ITEM", "QUANTITY_INVOICED": "10",
        "UNIT_MEAS_LOOKUP_CODE": "Each", "PO_LINE_LOCATION_ID": "1", "RCV_TRANSACTION_ID": "", "DISCARDED_FLAG": "N",
        "CANCELLED_FLAG": "N", "CORRECTED_INV_ID": "", "PREPAY_INVOICE_ID": ""}
HOLD = {"HOLD_ID": "H1", "INVOICE_ID": "I1", "LINE_LOCATION_ID": "1", "LINE_NUMBER": "", "RCV_TRANSACTION_ID": "",
        "HOLD_LOOKUP_CODE": "QTY REC", "HOLD_DATE": "2026-11-21", "RELEASE_LOOKUP_CODE": ""}


def came(i, kind, quantity, parent="", unit="EA", **more):
    return {"TRANSACTION_ID": str(i), "PARENT_TRANSACTION_ID": str(parent), "TRANSACTION_TYPE": kind,
            "TRANSACTION_DATE": "2026-11-03", "QUANTITY": str(quantity), "UOM_CODE": unit, "SOURCE_DOC_QUANTITY": "",
            "SOURCE_DOC_UOM_CODE": "", "PRIMARY_QUANTITY": "", "PRIMARY_UOM_CODE": "",
            "SECONDARY_QUANTITY": "", "SECONDARY_UOM_CODE": "", "PO_LINE_LOCATION_ID": "1", "CONSIGNED_FLAG": ""} | more


UNITS = [{"UOM_CODE": "EA", "UNIT_OF_MEASURE": "Each"}, {"UOM_CODE": "BX", "UNIT_OF_MEASURE": "Box"}, {"UOM_CODE": "BOX", "UNIT_OF_MEASURE": "Carton"}]


def head(i="I1", kind="STANDARD", cancelled=""):
    return {"INVOICE_ID": i, "INVOICE_TYPE_LOOKUP_CODE": kind, "CANCELLED_DATE": cancelled}


def sha(data):
    return hashlib.sha256(data).hexdigest()


def added(bills, order):
    """The total billed that Oracle would show at an order line for these invoice lines."""
    live = [b["QUANTITY_INVOICED"] for b in bills if isinstance(b, dict) and b["PO_LINE_LOCATION_ID"] == order and b["LINE_TYPE_LOOKUP_CODE"] == "ITEM" and "Y" not in (b["DISCARDED_FLAG"], b["CANCELLED_FLAG"])]
    with localcontext(receipts.EXACT):
        try:
            return format(sum(map(Decimal, live), Decimal(0)), "f")
        except ArithmeticError:
            return "10"


class Base(unittest.TestCase):
    def setUp(self):
        self.dir = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.count = itertools.count()
        self.policy, self.extra, self.setup = POLICY, "", {}
        self.tables = {fusion.ORDERS: [ORDER], fusion.RECEIPTS: [came(1, "RECEIVE", 8)], fusion.BILLS: [BILL], fusion.HOLDS: []}

    def file(self, name, data):
        (self.dir / name).write_bytes(data)
        return f"path = '{name}'\nsha256 = '{sha(data)}'\n"

    def csv(self, name, rows):
        head = list(fusion.TABLES[name]) + [k for r in rows for k in r if k not in fusion.TABLES[name]]
        return "".join(",".join(f'"{r.get(c, "")}"' for c in head) + "\n" for r in [dict(zip(head, head)), *rows]).encode()

    def run_(self, code=None):
        """(exit code, report or None, what was printed)."""
        values = {"check": "receipt-evidence/1", "layout": "oracle-fusion-26d", "product": "Oracle Fusion Cloud", "release": "26D",
                  "permitted_by": "the shop", "reviewer": "the shop manager"} | self.setup
        text = "".join(f"{k} = '{v}'\n" for k, v in values.items() if v is not None)
        bills = self.tables.get(fusion.BILLS, [])
        heads = [] if bills is None or isinstance(bills, bytes) else [head(i) for i in dict.fromkeys(b["INVOICE_ID"] for b in bills)]
        whole = [{"PO_LINE_LOCATION_ID": i, "RECEIPTS_COMPLETE_TO": "2026-12-31"} for i in ("1", "2")]
        for name, rows in ({fusion.INVOICES: heads, fusion.UNITS: UNITS, fusion.COMPLETE: whole} | self.tables).items():
            if rows is None:
                continue
            if name == fusion.ORDERS and isinstance(rows, list):   # None: what the invoice lines here add up to
                rows = [o | {"QUANTITY_BILLED": added(bills or [], o["LINE_LOCATION_ID"])} if o["QUANTITY_BILLED"] is None else o for o in rows]
            text += f"[[file]]\ntable = '{name}'\n" + self.file(f"{name}.csv", rows if isinstance(rows, bytes) else self.csv(name, rows))
        text += "[policy]\ntitle = 'Paying for lamps'\n" + self.file("policy.md", self.policy.encode()) + self.extra
        (self.dir / "setup.toml").write_text(text, encoding="utf-8", newline="\n")
        report, out = self.dir / f"r{next(self.count)}.json", io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            got = receipts.main([str(self.dir / "setup.toml"), "--report", str(report)])
        if code is not None:
            self.assertEqual(got, code, out.getvalue())
        return got, json.loads(report.read_text(encoding="utf-8")) if report.exists() else None, out.getvalue()

    def two_orders(self, *rows, **bill):
        """Order lines 1 and 2, each ordered and billed with ten, and receipts for both. The two results."""
        order = ORDER | {"QUANTITY_RECEIVED": "10"}
        self.tables[fusion.ORDERS] = [order, order | {"LINE_LOCATION_ID": "2"}]
        self.tables[fusion.BILLS] = [BILL | bill, BILL | {"LINE_NUMBER": "2", "PO_LINE_LOCATION_ID": "2"}]
        self.tables[fusion.RECEIPTS] = list(rows)
        return self.run_()[1]["results"]

    def one(self, code=None):
        (_, report, out) = self.run_(code)
        self.assertIsNotNone(report, out)
        self.assertEqual(len(report["results"]), 1)
        return report["results"][0]

    def expect(self, answer, received, short, why=""):
        """Run and compare. Where a number is expected and the order gives no total received, the order gets that number."""
        if received is not None:
            self.tables[fusion.ORDERS] = [o | {"QUANTITY_RECEIVED": o["QUANTITY_RECEIVED"] or received} for o in self.tables[fusion.ORDERS]]
        r = self.one(0 if answer in ("enough", "nothing billed") else 1)
        self.assertEqual((r["answer"], r["received"], r["short"]), (answer, received, short), r)
        self.assertIn(why, " | ".join(r["why"]))
        self.assertEqual(bool(r["why"]), answer == "unknown")
        return r

    def receipts(self, *rows, **order):
        self.tables[fusion.RECEIPTS] = list(rows)
        self.tables[fusion.ORDERS] = [ORDER | order]


class Answers(Base):
    def test_ten_billed_and_eight_received_are_short_by_two_with_their_sources(self):
        r = self.expect("not enough", "8", "2")
        self.assertEqual((r["ordered"], r["billed"], r["hold"], r["holds"]), ("10", "10", "none on record", []))
        self.assertEqual([r["source"], r["receipts"][0]["source"], r["invoice_lines"][0]["source"]],
                         ["PO_LINE_LOCATIONS_ALL row 2", "RCV_TRANSACTIONS row 2", "AP_INVOICE_LINES_ALL row 2"])

    def test_the_report_names_every_file_that_was_read(self):
        report = self.run_(1)[1]
        found = {f["table"]: (f["path"], f["sha256"], f["rows"]) for f in report["files"]}
        self.assertEqual({t: v[2] for t, v in found.items()},
                         {fusion.ORDERS: 1, fusion.RECEIPTS: 1, fusion.BILLS: 1, fusion.HOLDS: 0, fusion.INVOICES: 1,
                          fusion.UNITS: len(UNITS), fusion.COMPLETE: 2})
        for path, digest, _ in found.values():
            self.assertEqual(digest, sha((self.dir / path).read_bytes()), path)

    def test_a_receipt_that_was_matched_to_its_order_later_counts(self):
        self.receipts(came(1, "RECEIVE", 8), came(2, "UNORDERED", 3, PO_LINE_LOCATION_ID=""), came(3, "MATCH", 2, 2))
        self.expect("enough", "10", "0")

    def test_no_more_is_matched_than_came_without_an_order(self):
        blank = {"PO_LINE_LOCATION_ID": ""}
        for rows, why in (([came(1, "MATCH", 10)], "a MATCH has to name the record"), ([came(1, "RECEIVE", 10), came(2, "MATCH", 10, 1)], "has to be about an UNORDERED record"),
                          ([came(1, "UNORDERED", 4, **blank), came(2, "MATCH", 10, 1)], "10 EA was matched to orders, and only 4 EA came"),
                          ([came(1, "UNORDERED", 10, **blank), came(2, "CORRECT", -6, 1, **blank), came(3, "MATCH", 10, 1)], "10 EA was matched to orders, and only 4 EA came"),
                          ([came(1, "UNORDERED", 10, **blank), came(2, "MATCH", 6, 1), came(3, "MATCH", 6, 1)], "12 EA was matched"),
                          ([came(1, "UNORDERED", 1, unit="BOX", PRIMARY_QUANTITY="8", PRIMARY_UOM_CODE="EA", **blank),
                            came(2, "MATCH", 1, 1, unit="BOX", PRIMARY_QUANTITY="10", PRIMARY_UOM_CODE="EA")], "10 EA was matched to orders, and only 8 EA came"),
                          ([came(1, "UNORDERED", 10, PRIMARY_QUANTITY="8", PRIMARY_UOM_CODE="EA", **blank), came(2, "MATCH", 10, 1)], "contradict each other"),
                          ([came(1, "UNORDERED", 1, unit="BOX", **blank), came(2, "MATCH", 10, 1)], "have no unit in common"),
                          ([came(1, "UNORDERED", 1, **blank), came(2, "CORRECT", -2, 1, **blank), came(3, "MATCH", 10, 1)], "10 EA was matched to orders, and only -1 EA came"),
                          ([came(1, "UNORDERED", "", **blank), came(2, "MATCH", 10, 1)], "QUANTITY is empty"),
                          ([came(1, "RECEIVE", 8), came(2, "UNORDERED", 2)], "no record matches them to this order line")):
            with self.subTest(why):
                self.receipts(*rows)
                self.expect("unknown", None, None, why)
        self.receipts(came(1, "UNORDERED", 1, unit="BOX", PRIMARY_QUANTITY="10", PRIMARY_UOM_CODE="EA", **blank), came(2, "MATCH", 10, 1))
        self.expect("enough", "10", "0")
        self.receipts(came(1, "UNORDERED", 1, unit="BOX", **blank), came(2, "MATCH", 1, 1, unit="BOX", SOURCE_DOC_QUANTITY="10", SOURCE_DOC_UOM_CODE="EA"))
        self.expect("enough", "10", "0")
        self.receipts(came(1, "UNORDERED", 1, unit="BOX", PRIMARY_QUANTITY="20", PRIMARY_UOM_CODE="EA", **blank),
                      came(2, "CORRECT", "-0.5", 1, unit="BOX", PRIMARY_QUANTITY="-10", PRIMARY_UOM_CODE="EA", **blank),
                      came(3, "MATCH", "0.5", 1, unit="BOX", PRIMARY_QUANTITY="10", PRIMARY_UOM_CODE="EA"))
        self.expect("enough", "10", "0")   # half a box is left, and half a box is matched
        for weight, answer in (("8", "enough"), ("10", "unknown")):
            self.receipts(came(1, "UNORDERED", 10, SECONDARY_QUANTITY="8", SECONDARY_UOM_CODE="KG", **blank), came(2, "MATCH", 10, 1, SECONDARY_QUANTITY=weight, SECONDARY_UOM_CODE="KG"), QUANTITY_RECEIVED="10")
            self.assertEqual(self.one()["answer"], answer)
        self.assertIn("10 KG was matched to orders, and only 8 KG came", self.one()["why"][0])
        self.receipts(came(1, "UNORDERED", 10, SECONDARY_QUANTITY="8", SECONDARY_UOM_CODE="KG", **blank),   # one match gives no weight
                      came(2, "MATCH", 9, 1, SECONDARY_QUANTITY="10", SECONDARY_UOM_CODE="KG"), came(3, "MATCH", 1, 1), QUANTITY_RECEIVED="10")
        self.expect("unknown", None, None, "10 KG was matched to orders, and only 8 KG came")
        weight = {"SECONDARY_QUANTITY": "8", "SECONDARY_UOM_CODE": "KG"}   # the blank weight can hide that 10 KG were matched, and fewer were left
        self.receipts(came(1, "UNORDERED", 11, **weight, **blank), came(2, "CORRECT", -1, 1, **blank), came(3, "MATCH", 10, 1, **weight))
        self.expect("unknown", None, None, "only some of the records about these goods give a quantity in KG")
        self.receipts(came(1, "UNORDERED", 10, **blank), came(2, "MATCH", 12, 1), came(3, "CORRECT", -2, 2))
        self.expect("enough", "10", "0")

    def test_moves_that_lead_round_in_a_circle(self):
        self.receipts(came(1, "RECEIVE", 10), came(2, "DELIVER", 10, 3), came(3, "TRANSFER", 10, 2))
        self.expect("unknown", None, None, "leads round in a circle")

    def test_a_parent_of_zero_or_minus_one_is_none(self):
        for none in ("0", "-1"):
            self.receipts(came(1, "RECEIVE", 10, none))
            self.expect("enough", "10", "0")

    def test_an_order_line_that_is_there_twice(self):
        self.tables[fusion.ORDERS] = [ORDER, ORDER | {"QUANTITY": "20"}]
        self.expect("unknown", None, None, "order line 1 is there 2 times")

    def test_all_received_and_more_than_ordered(self):
        for n in (10, 12):
            self.receipts(came(1, "RECEIVE", n))
            self.expect("enough", str(n), "0")

    def test_no_receipts_are_unknown_until_the_records_say_they_are_complete(self):
        self.tables[fusion.COMPLETE] = None
        self.receipts(QUANTITY_RECEIVED="0")
        self.expect("unknown", None, None, "receipt records are missing")
        self.receipts()
        r = self.expect("unknown", None, None, "receipt records are missing")
        self.assertIn("does not show that nothing was delivered", r["why"][0])
        self.tables[fusion.COMPLETE] = [{"PO_LINE_LOCATION_ID": "1", "RECEIPTS_COMPLETE_TO": ""}]
        self.expect("unknown", None, None, "receipt records are missing")
        self.tables[fusion.COMPLETE][0]["RECEIPTS_COMPLETE_TO"] = "2026-11-30"
        self.assertIn("2026-11-30", self.expect("not enough", "0", "10")["notes"][0])
        self.tables[fusion.COMPLETE][0]["RECEIPTS_COMPLETE_TO"] = "soon"
        self.expect("unknown", None, None, "not a date")

    def test_moves_inside_the_company_change_nothing(self):
        self.receipts(came(1, "RECEIVE", 10), came(2, "ACCEPT", 9, 1), came(3, "REJECT", 1, 1), came(4, "DELIVER", 9, 2),
                      came(5, "TRANSFER", 3, 2), came(6, "RETURN TO RECEIVING", 2, 4), came(7, "CORRECT", -1, 4),
                      came(8, "RETURN TO VENDOR", 2, 6), came(9, "CORRECT", -1, 8), came(10, "CORRECT", 5, 2, unit="BOX"))
        self.expect("not enough", "9", "1")

    def test_what_the_tool_does_not_know_is_unknown(self):
        for kind in ("CANCEL", "SHIP", "RECEIPT ADVICE", "RETURN TO CUSTOMER", "RETURN TO ORGANIZATION", "receive", ""):
            with self.subTest(kind):
                self.receipts(came(1, "RECEIVE", 10), came(2, kind, 1))
                self.expect("unknown", None, None, "is not a kind of receipt record")

    def test_records_that_contradict_each_other_are_unknown(self):
        self.receipts(came(1, "RECEIVE", 8), QUANTITY_RECEIVED="10")
        self.expect("unknown", None, None, "the order says 10 received, and the receipts add up to 8")
        self.receipts(QUANTITY_RECEIVED="8")
        self.expect("unknown", None, None, "the order says 8 received, and the receipts add up to 0")
        self.receipts(came(1, "RECEIVE", 10), QUANTITY_BILLED="12")
        self.expect("unknown", None, None, "the order says 12 billed, and the invoice lines here add up to 10")
        self.receipts(came(1, "RECEIVE", 8), came(1, "RECEIVE", 8))
        self.expect("unknown", None, None, "is there twice")
        self.receipts(came(1, "RECEIVE", 10), came(2, "CORRECT", -1, 9))
        self.expect("unknown", None, None, "is about receipt record 9, which is not among these")
        self.receipts(came(1, "RECEIVE", 10), came(2, "CORRECT", -1, 3), came(3, "CORRECT", -1, 2))
        self.expect("unknown", None, None, "leads round in a circle")
        self.receipts(came(1, "RECEIVE", -8))
        self.expect("unknown", None, None, "below zero")

    def test_more_goes_back_than_came(self):
        self.receipts(came(1, "RECEIVE", 2), came(2, "RETURN TO VENDOR", 5, 1))
        self.expect("unknown", None, None, "more went back than came (-3)")

    def test_a_correction_of_a_correction_follows_the_first_record(self):
        self.receipts(came(1, "RECEIVE", 10), came(2, "RETURN TO VENDOR", 3, 1), came(3, "CORRECT", -2, 2), came(4, "CORRECT", 1, 3))
        self.expect("not enough", "8", "2")

    def test_values_that_are_no_plain_number(self):
        for value in ("", "ten", "1e3", "NaN", "Infinity", "1,000", "\u0661\u0660", "0x10"):
            with self.subTest(value):
                self.receipts(came(1, "RECEIVE", value))
                self.expect("unknown", None, None, "QUANTITY")
        self.receipts(came(1, "RECEIVE", "0.1"), came(2, "RECEIVE", "0.2"), came(3, "RECEIVE", "9.70"))
        self.expect("enough", "10", "0")

    def test_units(self):
        self.receipts(came(1, "RECEIVE", 8, unit="BOX"))
        self.expect("unknown", None, None, "no conversion is on record: BOX, EA")
        self.receipts(came(1, "RECEIVE", 2, unit="BOX", SOURCE_DOC_QUANTITY="10", SOURCE_DOC_UOM_CODE="EA"))
        self.expect("enough", "10", "0")
        for doc, unit, words in (("-2", "EA", "contradict each other"), ("0", "EA", "contradict each other"), ("10", "CRATE", "gives CRATE as the order's unit"),
                                 ("10", "", "no number or no unit"), ("", "EA", "no number or no unit"), ("ten", "EA", "SOURCE_DOC_QUANTITY is not a plain number")):
            self.receipts(came(1, "RECEIVE", 10), came(2, "RETURN TO VENDOR", 1, 1, unit="BOX", SOURCE_DOC_QUANTITY=doc, SOURCE_DOC_UOM_CODE=unit))
            self.expect("unknown", None, None, words)
        self.receipts(came(1, "RECEIVE", 10, SOURCE_DOC_QUANTITY="8", SOURCE_DOC_UOM_CODE="EA"))
        self.expect("unknown", None, None, "contradict each other: 10 EA and 8 EA")
        for own, unit, words in (("5", "EA", "contradict each other: 1 BOX and 10 EA and 5 EA"), ("-10", "KG", "contradict"), ("5", "", "no number or no unit")):
            self.receipts(came(1, "RECEIVE", 1, unit="BOX", SOURCE_DOC_QUANTITY="10", SOURCE_DOC_UOM_CODE="EA", PRIMARY_QUANTITY=own, PRIMARY_UOM_CODE=unit))
            self.expect("unknown", None, None, words)
        self.receipts(came(1, "RECEIVE", 1, unit="BOX", PRIMARY_QUANTITY="10", PRIMARY_UOM_CODE="EA"))
        self.expect("enough", "10", "0")
        self.receipts(came(1, "RECEIVE", 10), came(2, "RETURN TO VENDOR", 2, 1, unit="BOX", SOURCE_DOC_QUANTITY="6", SOURCE_DOC_UOM_CODE="EA"),
                      came(3, "CORRECT", -1, 2, unit="BOX", SOURCE_DOC_QUANTITY="-3", SOURCE_DOC_UOM_CODE="EA"))
        self.expect("not enough", "7", "3")
        self.receipts(came(1, "RECEIVE", 10))
        self.tables[fusion.BILLS] = [BILL | {"UNIT_MEAS_LOOKUP_CODE": ""}]
        self.expect("unknown", None, None, "the units differ")
        self.receipts(came(1, "RECEIVE", 10), came(2, "DELIVER", 1, 1, unit="BOX"))
        self.tables[fusion.BILLS] = [BILL]
        self.expect("enough", "10", "0")

    def test_two_invoice_lines_are_compared_together(self):
        self.tables[fusion.BILLS] = [BILL | {"QUANTITY_INVOICED": "5"}, BILL | {"LINE_NUMBER": "2", "QUANTITY_INVOICED": "5"}]
        r = self.expect("not enough", "8", "2")
        self.assertEqual([b["quantity"] for b in r["invoice_lines"]], ["5", "5"])

    def test_a_line_that_was_taken_back_is_shown_and_not_counted(self):
        for column in ("DISCARDED_FLAG", "CANCELLED_FLAG"):
            self.tables[fusion.BILLS] = [BILL | {"QUANTITY_INVOICED": "8"}, BILL | {"LINE_NUMBER": "2", column: "Y", "QUANTITY_INVOICED": "2"}]
            r = self.expect("enough", "8", "0")
            self.assertEqual([b["counted"] for b in r["invoice_lines"]], [True, False])
        self.tables[fusion.BILLS] = [BILL | {"DISCARDED_FLAG": "Y", "QUANTITY_INVOICED": ""}]
        self.expect("nothing billed", None, "0")
        self.tables[fusion.BILLS] = [BILL | {"DISCARDED_FLAG": "maybe"}]
        self.expect("unknown", None, None, "not Y or N")
        self.tables[fusion.BILLS] = [BILL, BILL]
        self.expect("unknown", None, None, "invoice line is there 2 times")
        self.tables[fusion.BILLS] = [BILL | {"CORRECTED_INV_ID": "I0"}]
        self.expect("unknown", None, None, "corrects another invoice")
        self.tables[fusion.BILLS] = [BILL | {"PREPAY_INVOICE_ID": "I9"}]
        self.expect("unknown", None, None, "applies a prepayment")

    def test_a_line_without_an_order_line_is_listed_as_unknown(self):
        self.receipts(came(1, "RECEIVE", 10), QUANTITY_RECEIVED="10")
        for change, words in (({"PO_LINE_LOCATION_ID": ""}, "names no order line"), ({"PO_LINE_LOCATION_ID": "7"}, "order line 7 is not among"),
                              ({"LINE_TYPE_LOOKUP_CODE": "FREIGHT"}, "line of type FREIGHT")):
            self.tables[fusion.BILLS] = [BILL, BILL | {"LINE_NUMBER": "2"} | change]
            _, report, out = self.run_(1)
            self.assertEqual(report["results"][0]["answer"], "enough")
            self.assertIn(words, report["invoice_lines_not_compared"][0]["why"])
            self.assertIn("UNKNOWN invoice I1 line 2", out)

    def test_a_receipt_that_the_invoice_names_and_nobody_has(self):
        self.tables[fusion.BILLS] = [BILL | {"RCV_TRANSACTION_ID": "77"}]
        self.expect("unknown", None, None, "names receipt record 77, which is not among these, so receipts are missing")

    def test_records_that_belong_together_on_two_order_lines(self):
        """A record on another order line is seen, wherever the contradiction stands and whichever row comes first."""
        two = {"PO_LINE_LOCATION_ID": "2"}
        for why, rows, bill in (("name different order lines: 1, 2", [came(1, "RECEIVE", 10), came(2, "RETURN TO VENDOR", 10, 1, **two)], {}),
                                ("name different order lines: 1, 2", [came(1, "RECEIVE", 10), came(2, "CORRECT", -10, 1, **two)], {}),
                                ("receipt record 1 is there twice", [came(1, "RECEIVE", 10), came(1, "RECEIVE", 10, **two)], {}),
                                ("is on another order line", [came(1, "RECEIVE", 10), came(2, "RECEIVE", 10, **two)], {"RCV_TRANSACTION_ID": "2"})):
            for order in (rows, rows[::-1]):
                with self.subTest(why, first=order[0]["PO_LINE_LOCATION_ID"]):
                    first, second = self.two_orders(*order, **bill)
                    self.assertEqual(first["answer"], "unknown")
                    self.assertIn(why, " ".join(first["why"]))
                    self.assertEqual(second["answer"], "unknown")
                    if bill:
                        self.assertIn("names receipt record 2 of this order line, and is billed to order line 1", " ".join(second["why"]))
        self.two_orders(came(1, "RECEIVE", 10), came(2, "RECEIVE", 10, **two), RCV_TRANSACTION_ID="2", PO_LINE_LOCATION_ID="")
        self.assertIn("and is billed to none", " ".join(self.one(1)["why"]))
        self.two_orders(came(1, "RECEIVE", 10), came(2, "RECEIVE", 10, **two), RCV_TRANSACTION_ID="2", PO_LINE_LOCATION_ID="", LINE_TYPE_LOOKUP_CODE="FREIGHT")
        self.assertEqual(self.one(1)["answer"], "enough")

    def test_an_invoice_that_is_not_an_ordinary_one(self):
        self.receipts(came(1, "RECEIVE", 10))
        for heads, why in (([head(kind="PREPAYMENT")], "the invoice is of type PREPAYMENT"), ([head(kind="")], "of type unknown"), ([], "its invoice I1 is there 0 times"),
                           ([head(), head()], "its invoice I1 is there 2 times"), ([head(cancelled="2026-11-30")], "the invoice is cancelled, and a line of it is not")):
            with self.subTest(why):
                self.tables[fusion.INVOICES] = heads
                self.assertIsNone(self.expect("unknown", None, None, why)["billed"])

    def test_the_name_of_the_unit_on_the_invoice(self):
        self.receipts(came(1, "RECEIVE", 10))
        for name, why in (("Box", "the units differ and no conversion is on record: BX, EA"), ("Carton", "BOX, EA"), ("Pair", "gives 0 codes for a unit with the name Pair"),
                          ("EA", "gives 0 codes for a unit with the name EA"), ("", "EA, none")):
            with self.subTest(name):
                self.tables[fusion.BILLS] = [BILL | {"UNIT_MEAS_LOOKUP_CODE": name}]
                self.assertIsNone(self.expect("unknown", None, None, why)["billed"])
        self.tables[fusion.BILLS] = [BILL, BILL | {"LINE_NUMBER": "2", "UNIT_MEAS_LOOKUP_CODE": "Box"}]
        self.receipts(came(1, "RECEIVE", 10), QUANTITY_BILLED="15", QUANTITY_RECEIVED="10")
        r = self.expect("unknown", None, None, "BX, EA")
        self.assertEqual((r["billed"], len(r["why"])), (None, 1))   # no sum of lamps and boxes, in the reason neither
        self.receipts(came(1, "RECEIVE", 10))
        self.tables[fusion.BILLS] = [BILL, BILL | {"LINE_NUMBER": "2", "UNIT_MEAS_LOOKUP_CODE": "Pair", "DISCARDED_FLAG": "Y"}]
        self.expect("enough", "10", "0")   # a line that no longer counts
        self.tables[fusion.BILLS] = [BILL]
        self.tables[fusion.UNITS] = UNITS + [{"UOM_CODE": "PC", "UNIT_OF_MEASURE": "Each"}]
        self.expect("unknown", None, None, "gives 2 codes for a unit with the name Each")

    def test_an_invoice_line_that_stands_on_two_order_lines(self):
        first, second = self.two_orders(came(1, "RECEIVE", 10), came(2, "RECEIVE", 10, PO_LINE_LOCATION_ID="2"), LINE_NUMBER="2")
        self.assertEqual([first["answer"], second["answer"]], ["unknown", "unknown"])
        self.tables[fusion.BILLS] = [BILL, BILL | {"PO_LINE_LOCATION_ID": "7"}]
        self.assertEqual(self.run_(1)[1]["results"][0]["answer"], "unknown")

    def test_a_record_without_the_one_it_is_about(self):
        self.tables[fusion.COMPLETE] = None
        self.receipts(came(1, "DELIVER", 10, 5))
        r = self.expect("unknown", None, None, "is about receipt record 5, which is not among these")
        self.assertIn("receipt records are missing", " ".join(r["why"]))
        self.receipts(came(1, "RECEIVE", 10), came(2, "RETURN TO VENDOR", 1))
        self.expect("unknown", None, None, "has to name the record that it is about")
        self.receipts(came(1, "RECEIVE", 10), came("", "RECEIVE", 1))
        self.expect("unknown", None, None, "the record has no id")

    def test_a_correction_that_leaves_less_than_nothing(self):
        self.receipts(came(1, "RECEIVE", 9), came(2, "RETURN TO VENDOR", 1, 1), came(3, "CORRECT", -2, 2))
        self.expect("unknown", None, None, "less than nothing is left of this RETURN TO VENDOR")
        self.receipts(came(1, "RECEIVE", 2), came(2, "CORRECT", -3, 1), came(3, "RECEIVE", 20))
        self.expect("unknown", None, None, "less than nothing is left of this RECEIVE")

    def test_an_unordered_receipt_counts_from_its_match(self):
        self.receipts(came(1, "UNORDERED", 10, PO_LINE_LOCATION_ID=""), came(2, "MATCH", 10, 1))
        self.expect("enough", "10", "0")
        self.receipts(came(1, "RECEIVE", 10, PO_LINE_LOCATION_ID=""), came(2, "RETURN TO VENDOR", 1, 1), came(3, "RECEIVE", 11))
        self.expect("unknown", None, None, "names no order line")

    def test_sums_are_exact(self):
        most = "999999999999999999.999999999999"
        self.tables[fusion.BILLS] = [BILL | {"QUANTITY_INVOICED": most}]
        self.receipts(came(1, "RECEIVE", most[:-1] + "8"), QUANTITY_RECEIVED=most[:-1] + "8")
        self.assertEqual(self.one(1)["short"], "0.000000000001")
        half = "499999999999999999.999999999999"
        self.receipts(came(1, "RECEIVE", half), came(2, "RECEIVE", half), QUANTITY_RECEIVED="999999999999999999.999999999998")
        self.assertEqual((self.one(1)["received"], self.one(1)["short"]), ("999999999999999999.999999999998", "0.000000000001"))

    def test_records_later_than_the_date_of_completeness(self):
        self.tables[fusion.COMPLETE] = [{"PO_LINE_LOCATION_ID": "1", "RECEIPTS_COMPLETE_TO": "2026-11-30"}]
        self.receipts(came(1, "RECEIVE", 10, TRANSACTION_DATE="2026-12-01T08:30:00"))
        self.expect("unknown", None, None, "nothing confirms the count of the receipts")   # a later return can be missing
        self.receipts(came(1, "RECEIVE", 10, TRANSACTION_DATE="2026-12-01T08:30:00"), QUANTITY_RECEIVED="8")
        self.expect("unknown", None, None, "the order says 8 received, and the receipts add up to 10")
        self.receipts(came(1, "RECEIVE", 10, TRANSACTION_DATE="2026-12-01T08:30:00"), QUANTITY_RECEIVED="10")
        self.assertEqual(self.expect("enough", "10", "0")["notes"], [])
        self.receipts(came(1, "RECEIVE", 10, TRANSACTION_DATE=""))
        self.expect("unknown", None, None, "TRANSACTION_DATE is empty")
        self.receipts(came(1, "RECEIVE", 10, TRANSACTION_DATE="2026-13-01"))
        self.expect("unknown", None, None, "TRANSACTION_DATE is not a date")
        self.receipts()
        self.tables[fusion.COMPLETE] *= 2
        self.expect("not enough", "0", "10")
        self.tables[fusion.COMPLETE][1] = {"PO_LINE_LOCATION_ID": "1", "RECEIPTS_COMPLETE_TO": "2026-10-31"}
        self.expect("unknown", None, None, "a second date")

    def test_goods_that_are_not_billed_by_quantity(self):
        for column, value, words in (("MATCHING_BASIS", "AMOUNT", "MATCHING_BASIS is AMOUNT"), ("MATCHING_BASIS", "", "MATCHING_BASIS is empty"),
                                     ("CONSIGNED_FLAG", "Y", "consigned")):
            self.receipts(came(1, "RECEIVE", 10), **{column: value})
            self.expect("unknown", None, None, words)
        self.receipts(came(1, "RECEIVE", 10, CONSIGNED_FLAG="Y"))
        self.expect("unknown", None, None, "consigned")

    def test_an_invoice_line_that_credits(self):
        self.receipts(came(1, "RECEIVE", 10))
        for quantity in ("-10", "0"):
            self.tables[fusion.BILLS] = [BILL, BILL | {"LINE_NUMBER": "2", "QUANTITY_INVOICED": quantity}]
            self.assertIsNone(self.expect("unknown", None, None, f"it bills {quantity}")["billed"])

    def test_what_is_billed_is_not_shown_as_zero_when_it_is_not_known(self):
        self.tables[fusion.BILLS] = [BILL | {"QUANTITY_INVOICED": ""}]
        self.assertIsNone(self.expect("unknown", None, None, "QUANTITY_INVOICED is empty")["billed"])

    def test_an_invoice_line_without_its_name(self):
        for column in ("INVOICE_ID", "LINE_NUMBER"):
            self.receipts(came(1, "RECEIVE", 10))
            self.tables[fusion.BILLS] = [BILL | {column: ""}]
            self.expect("unknown", None, None, "has no invoice or no number")
        self.tables[fusion.BILLS] = [BILL | {"INVOICE_ID": ""}]
        self.tables[fusion.HOLDS] = [HOLD | {"INVOICE_ID": ""}]
        self.assertEqual(self.one()["hold"], "none on record")

    def test_a_total_on_the_order_that_is_no_number(self):
        for column in ("QUANTITY_BILLED", "QUANTITY_RECEIVED", "QUANTITY"):
            self.receipts(came(1, "RECEIVE", 10), **{column: "ten"})
            self.expect("unknown", None, None, f"{column} is not a plain number")

    def test_no_record_gives_a_unit(self):
        self.receipts(came(1, "RECEIVE", 10, unit=""), UOM_CODE="")
        self.tables[fusion.BILLS] = [BILL | {"UNIT_MEAS_LOOKUP_CODE": ""}]
        self.expect("unknown", None, None, "no record gives a unit")

    def test_receipts_that_may_not_be_all_are_unknown(self):
        self.tables[fusion.COMPLETE] = None
        for quantity in (8, 10):
            self.receipts(came(1, "RECEIVE", quantity))
            self.expect("unknown", None, None, "nothing confirms the count of the receipts")
        self.receipts(came(1, "RECEIVE", 10), QUANTITY_RECEIVED="10")
        self.assertEqual(self.expect("enough", "10", "0")["notes"], [])
        self.receipts(came(1, "RECEIVE", 8), QUANTITY_RECEIVED="8")
        self.expect("not enough", "8", "2")
        self.receipts(came(1, "RECEIVE", 8), QUANTITY_RECEIVED="10")
        self.assertEqual(self.expect("unknown", None, None)["why"], ["the order and the receipts disagree: the order says 10 received, and the receipts add up to 8"])

    def test_a_receipt_that_names_no_order_line_is_shown(self):
        self.receipts(came(1, "RECEIVE", 10, PO_LINE_LOCATION_ID=""), came(2, "DELIVER", 10, 1, PO_LINE_LOCATION_ID=""))
        self.expect("unknown", None, None, "receipt record 1 names no order line, so it may belong to this one")
        self.receipts(came(1, "RECEIVE", 10, PO_LINE_LOCATION_ID=""), came(2, "DELIVER", 10, 1, PO_LINE_LOCATION_ID=""), QUANTITY_RECEIVED="10")
        _, report, out = self.run_(1)
        self.assertEqual((report["results"][0]["answer"], report["receipts_not_placed"]), ("unknown", [{"id": "1", "kind": "RECEIVE", "source": "RCV_TRANSACTIONS row 2"}]))
        self.assertIn("RECEIPT NOT PLACED 1, RECEIVE (RCV_TRANSACTIONS row 2)", out)
        self.receipts(came(1, "RECEIVE", 10), came(2, "RECEIVE", 3, PO_LINE_LOCATION_ID="7"))
        self.assertEqual(self.run_()[1]["receipts_not_placed"], [])
        self.receipts(came(1, "RECEIVE", 10), came(2, "RECEIVE", 3, PO_LINE_LOCATION_ID=""))   # two counts agree without it
        self.expect("enough", "10", "0")

    def test_no_shortage_is_stated_while_goods_here_name_no_order_line(self):
        nowhere, may = {"PO_LINE_LOCATION_ID": ""}, "names no order line, so it may belong to this one"
        self.receipts(came(1, "RECEIVE", 10, **nowhere), QUANTITY_RECEIVED="0")   # both counts say zero, and ten came
        self.expect("unknown", None, None, "receipt record 1 " + may)
        self.receipts(came(1, "RECEIVE", 6), came(2, "UNORDERED", 4, **nowhere), QUANTITY_RECEIVED="6")
        self.expect("unknown", None, None, "receipt record 2 " + may)
        for lost in ([came(2, "DELIVER", 4, 9, **nowhere)], [came(2, "DELIVER", 4, **nowhere)], [came(2, "DELIVER", 4, 3, **nowhere), came(3, "TRANSFER", 4, 2, **nowhere)]):
            with self.subTest(lost):   # somebody delivered them, and the record that they came is not here
                self.receipts(came(1, "RECEIVE", 6), *lost, QUANTITY_RECEIVED="6")
                self.expect("unknown", None, None, "receipt record 2 " + may)

    def test_goods_that_went_to_another_order_line_leave_a_shortage_as_it_is(self):
        self.tables[fusion.ORDERS] = [ORDER | {"QUANTITY_RECEIVED": "6"}, ORDER | {"LINE_LOCATION_ID": "2", "QUANTITY_RECEIVED": "4", "QUANTITY_BILLED": "0"}]
        rows = [came(1, "RECEIVE", 6), came(2, "UNORDERED", 4, PO_LINE_LOCATION_ID=""), came(3, "DELIVER", 4, 2, PO_LINE_LOCATION_ID="")]
        for matched, others, answer in (("4", [], "not enough"), ("3", [], "unknown"), ("3", [came(5, "MATCH", 1, 2, PO_LINE_LOCATION_ID="")], "unknown"),
                                        ("4", [came(5, "CORRECT", 1, 2, PO_LINE_LOCATION_ID="")], "unknown"), ("4", [rows[1]], "unknown"),
                                        ("4", [came(5, "MATCH", "", 2, PO_LINE_LOCATION_ID="2")], "unknown"), ("3", [came(5, "CORRECT", -1, 2, PO_LINE_LOCATION_ID="")], "not enough")):
            with self.subTest((matched, others)):
                self.tables[fusion.RECEIPTS] = [*rows, came(4, "MATCH", matched, 2, PO_LINE_LOCATION_ID="2"), *others]
                self.expect(answer, *(("6", "4") if answer == "not enough" else (None, None)))

    def test_goods_count_as_placed_only_when_their_records_show_it(self):
        self.tables[fusion.ORDERS] = [ORDER | {"QUANTITY_RECEIVED": "6"}, ORDER | {"LINE_LOCATION_ID": "2", "QUANTITY_RECEIVED": "4", "QUANTITY_BILLED": "0"}]
        nowhere, there = {"PO_LINE_LOCATION_ID": ""}, {"PO_LINE_LOCATION_ID": "2"}
        kg = lambda n: {"SECONDARY_QUANTITY": n, "SECONDARY_UOM_CODE": "KG"}
        came_4, match = came(2, "UNORDERED", 4, **nowhere, **kg("4")), lambda i, n, parent=2, **more: came(i, "MATCH", n, parent, **there | more)
        for name, rows, answer in (
            ("in both units", [came_4, match(3, 4, **kg("4"))], "not enough"),
            ("in both units, by two", [came_4, match(3, 1, **kg("3")), match(4, 3, **kg("1"))], "not enough"),
            ("a unit that only the match gives", [came(2, "UNORDERED", 4, **nowhere), match(3, 4, **kg("4"))], "not enough"),
            ("one kilogram is left", [came_4, match(3, 4, **kg("3"))], "unknown"),
            ("the match gives no weight", [came_4, match(3, 4)], "unknown"),
            ("one of two matches gives no weight", [came_4, match(3, 1, **kg("4")), match(4, 3)], "unknown"),
            ("a correction gives no weight", [came_4, came(5, "CORRECT", 0, 2, **nowhere), match(3, 4, **kg("4"))], "unknown"),
            ("a weight without a number", [came(2, "UNORDERED", 4, **nowhere, **kg("")), match(3, 4)], "unknown"),
            ("a weight without a unit", [came(2, "UNORDERED", 4, **nowhere, SECONDARY_QUANTITY="4"), match(3, 4)], "unknown"),
            ("one match, there twice", [came_4, match(3, 2, **kg("2")), match(3, 2, **kg("2"))], "unknown"),
            ("a match without an id", [came_4, match("", 4, **kg("4"))], "unknown"),
            ("a match about a delivery", [came_4, came(5, "DELIVER", 4, 2, **nowhere, **kg("4")), match(3, 4, 5, **kg("4"))], "unknown"),
            ("a receipt without any amount", [came(2, "UNORDERED", "", **nowhere, unit=""), match(3, 4)], "unknown"),
            ("a receipt below zero", [came(2, "UNORDERED", -4, **nowhere), match(3, 4)], "unknown"),
        ):
            with self.subTest(name):
                self.tables[fusion.RECEIPTS] = [came(1, "RECEIVE", 6), *rows]
                self.expect(answer, *(("6", "4") if answer == "not enough" else (None, None)))

    def test_receipts_in_two_units_are_not_added_up(self):
        blank = {"PO_LINE_LOCATION_ID": ""}
        self.receipts(came(1, "UNORDERED", 8, **blank), came(2, "MATCH", 8, 1), came(3, "UNORDERED", 1, unit="BOX", **blank),
                      came(4, "MATCH", 1, 3, unit="BOX"), QUANTITY_RECEIVED="18")
        self.assertNotIn("add up", " ".join(self.expect("unknown", None, None, "the units differ")["why"]))

    def test_small_things_that_a_reader_sees(self):
        self.tables[fusion.BILLS] = [BILL | {"QUANTITY_INVOICED": "1"}]
        self.receipts(came(1, "RECEIVE", 1, unit="EA", PRIMARY_QUANTITY="0.5", PRIMARY_UOM_CODE="PR"))
        shown = self.expect("enough", "1", "0")["receipts"][0]
        self.assertEqual((shown["quantity"], shown["unit"]), ("1", "EA"))   # as recorded, not as converted
        gone = BILL | {"LINE_NUMBER": "2", "PO_LINE_LOCATION_ID": "2", "RCV_TRANSACTION_ID": "1", "DISCARDED_FLAG": "Y"}
        first, _ = self.two_orders(came(1, "RECEIVE", 10), came(2, "RECEIVE", 10, PO_LINE_LOCATION_ID="2"))
        self.tables[fusion.BILLS] += [gone | {"LINE_NUMBER": "3"}]   # it no longer counts, so what it names does not matter
        self.assertEqual([first["answer"], self.run_()[1]["results"][0]["answer"]], ["enough", "enough"])

    def test_every_reason_is_given(self):
        self.tables[fusion.COMPLETE] = None
        self.receipts(QUANTITY_BILLED="11")
        why = " ".join(self.expect("unknown", None, None)["why"])
        self.assertIn("the order says 11 billed", why)
        self.receipts(QUANTITY_RECEIVED="7")
        why = " ".join(self.expect("unknown", None, None, "receipt records are missing")["why"])
        self.assertIn("the order says 7 received, and the receipts add up to 0", why)
        self.assertIn("receipt records are missing", why)

    def test_an_invoice_that_is_not_among_the_records(self):
        one, two = BILL | {"QUANTITY_INVOICED": "8"}, BILL | {"INVOICE_ID": "I2", "QUANTITY_INVOICED": "4"}
        self.receipts(came(1, "RECEIVE", 10), QUANTITY_RECEIVED="10", QUANTITY_BILLED="12")
        self.tables[fusion.BILLS] = [one, two]
        self.expect("not enough", "10", "2")
        self.tables[fusion.BILLS] = [one]
        self.expect("unknown", None, None, "the order says 12 billed, and the invoice lines here add up to 8")
        self.receipts(came(1, "RECEIVE", 10), QUANTITY_RECEIVED="10", QUANTITY_BILLED="")
        self.expect("unknown", None, None, "nothing confirms that every invoice line is here")

    def test_an_order_line_that_says_billed_is_never_left_out(self):
        self.receipts(came(1, "RECEIVE", 10), came(2, "RECEIVE", 2, PO_LINE_LOCATION_ID="2"), came(3, "RETURN TO VENDOR", 2, 2, PO_LINE_LOCATION_ID="2"))
        for billed, results in (("4", ["enough", "unknown"]), ("four", ["enough", "unknown"]), ("0", ["enough"]), ("", ["enough"])):
            with self.subTest(billed):
                self.tables[fusion.ORDERS] = [ORDER | {"QUANTITY_RECEIVED": "10"}, ORDER | {"LINE_LOCATION_ID": "2", "QUANTITY_RECEIVED": "0", "QUANTITY_BILLED": billed}]
                _, report, out = self.run_(len(results) - 1)
                self.assertEqual([r["answer"] for r in report["results"]], results, out)

    def test_a_match_without_an_order_line_or_its_receipt_makes_zero_unclear(self):
        self.receipts(came(1, "MATCH", 10, 9, PO_LINE_LOCATION_ID=""))
        self.expect("unknown", None, None, "receipt record 1 names no order line, so it may belong to this one")
        self.assertEqual([r["id"] for r in self.run_(1)[1]["receipts_not_placed"]], ["1"])
        self.receipts(came(1, "CORRECT", 5, 2, PO_LINE_LOCATION_ID=""), came(2, "CORRECT", 5, 1, PO_LINE_LOCATION_ID=""))
        self.expect("unknown", None, None, "receipt record 1 names no order line")   # the two are about each other

    def test_a_match_that_names_no_order_line_beside_one_that_does(self):
        self.tables[fusion.ORDERS] = [ORDER, ORDER | {"LINE_LOCATION_ID": "2", "QUANTITY_RECEIVED": "10"}]
        self.tables[fusion.BILLS] = [BILL, BILL | {"LINE_NUMBER": "2", "PO_LINE_LOCATION_ID": "2"}]
        nowhere = {"PO_LINE_LOCATION_ID": ""}
        self.tables[fusion.RECEIPTS] = [came(1, "UNORDERED", 20, **nowhere), came(2, "MATCH", 10, 1, **nowhere), came(3, "MATCH", 10, 1, PO_LINE_LOCATION_ID="2")]
        _, report, out = self.run_(1)
        self.assertEqual([r["answer"] for r in report["results"]], ["unknown", "unknown"], out)
        self.assertEqual([r["id"] for r in report["receipts_not_placed"]], ["2"])
        self.tables[fusion.RECEIPTS].pop(1)   # goods that are left over may belong to line 1 too
        self.assertEqual([r["answer"] for r in self.run_(1)[1]["results"]], ["unknown", "enough"])
        for kind in ("RECEIVE", "RETURN TO VENDOR"):   # any record that should name an order line is listed
            self.tables[fusion.RECEIPTS] = [came(1, "RECEIVE", 20, PO_LINE_LOCATION_ID="2"), came(2, kind, 10, 1, **nowhere)]
            self.assertEqual([r["id"] for r in self.run_(1)[1]["receipts_not_placed"]], ["2"], kind)

    def test_goods_without_an_order_need_a_date_up_to_which_their_records_are_complete(self):
        rows = [came(1, "UNORDERED", 10, PO_LINE_LOCATION_ID=""), came(2, "MATCH", 10, 1, TRANSACTION_DATE="2026-11-05")]
        for to, answer in ((None, "unknown"), ("", "unknown"), ("2026-11-04", "unknown"), ("2026-11-05", "enough")):
            with self.subTest(to):
                self.receipts(*rows, QUANTITY_RECEIVED="10")
                self.tables[fusion.COMPLETE] = None if to is None else [{"PO_LINE_LOCATION_ID": "1", "RECEIPTS_COMPLETE_TO": to}]
                r = self.one()
                self.assertEqual(r["answer"], answer, r)
                self.assertEqual("nothing confirms how much came" in " ".join(r["why"]), answer == "unknown")

    def test_a_billed_total_is_not_compared_with_another_unit(self):
        self.receipts(came(1, "RECEIVE", 10), QUANTITY_RECEIVED="10", QUANTITY_BILLED="10")
        self.tables[fusion.BILLS] = [BILL | {"QUANTITY_INVOICED": n, "LINE_NUMBER": n, "UNIT_MEAS_LOOKUP_CODE": "Box"} for n in ("2", "3")]
        self.assertEqual(self.expect("unknown", None, None)["why"], ["the units differ and no conversion is on record: BX, EA"])

    def test_all_lines_taken_back_while_the_order_says_billed(self):
        self.tables[fusion.BILLS] = [BILL | {"CANCELLED_FLAG": "Y"}]
        self.receipts(came(1, "RECEIVE", 10), QUANTITY_BILLED="10")
        self.assertIsNone(self.expect("unknown", None, None, "the order says 10 billed, and the invoice lines here add up to 0")["billed"])

    def test_the_order_of_the_rows_changes_no_answer(self):
        rows = [came(1, "RECEIVE", 10), came(2, "DELIVER", 9, 1), came(3, "RETURN TO RECEIVING", 3, 2), came(4, "RETURN TO VENDOR", 3, 3), came(5, "CORRECT", -1, 4)]
        for order in itertools.permutations(rows):
            self.receipts(*order)
            self.expect("not enough", "8", "2")


class HoldsAndPolicy(Base):
    def test_a_hold_is_stated_only_from_its_record(self):
        self.assertEqual(self.one()["hold"], "none on record")
        self.tables[fusion.HOLDS] = [HOLD]
        r = self.one()
        self.assertEqual((r["hold"], r["holds"][0]["id"], r["holds"][0]["source"], r["holds"][0]["on"]),
                         ("on record", "H1", "AP_HOLDS_ALL row 2", "order line 1"))
        self.tables[fusion.HOLDS] = [HOLD | {"RELEASE_LOOKUP_CODE": "MATCHED"}]
        self.assertEqual(self.one()["hold"], "released")
        self.tables[fusion.HOLDS] = [HOLD | {"LINE_LOCATION_ID": ""}]
        self.assertEqual((self.one()["hold"], self.one()["holds"][0]["on"]), ("on record", "the whole invoice"))
        for second, said in ({"HOLD_ID": "H2"}, "on record"), ({}, "unclear"):
            for rows in itertools.permutations([HOLD, HOLD | {"RELEASE_LOOKUP_CODE": "MATCHED"} | second]):
                self.tables[fusion.HOLDS] = list(rows)
                self.assertEqual(self.one()["hold"], said)

    def test_a_hold_on_one_invoice_line_or_one_receipt(self):
        two = {"PO_LINE_LOCATION_ID": "2"}
        for receipt in ("", "1"):   # whether the invoice names its receipts or only its order lines
            for change, on in (({"LINE_NUMBER": "2"}, "invoice line 2"), ({"RCV_TRANSACTION_ID": "2"}, "receipt record 2"),
                               ({"LINE_NUMBER": "2", "LINE_LOCATION_ID": "2"}, "order line 2, invoice line 2")):
                with self.subTest(on, receipt=receipt):
                    self.tables[fusion.HOLDS] = [HOLD | {"LINE_LOCATION_ID": ""} | change]
                    first, second = self.two_orders(came(1, "RECEIVE", 10), came(2, "RECEIVE", 10, **two), RCV_TRANSACTION_ID=receipt)
                    self.assertEqual((first["hold"], second["hold"], second["holds"][0]["on"]), ("none on record", "on record", on))
        self.receipts(came(1, "RECEIVE", 5), came(2, "RECEIVE", 5))
        self.tables[fusion.BILLS] = [BILL | {"RCV_TRANSACTION_ID": "1"}]
        self.tables[fusion.HOLDS] = [HOLD | {"LINE_LOCATION_ID": "", "RCV_TRANSACTION_ID": "2"}]
        self.assertEqual(self.one()["hold"], "none on record")   # the hold is on the other receipt of the same order line
        self.assertIn("receipt record 2", self.run_()[1]["holds_not_placed"][0]["why"])
        self.tables[fusion.BILLS] = [BILL]
        for on, said in (({"LINE_NUMBER": "1"}, "on record"), ({"LINE_LOCATION_ID": "1"}, "on record"), ({}, "none on record")):   # receipt 12 is not in the extract
            self.tables[fusion.HOLDS] = [HOLD | {"LINE_LOCATION_ID": "", "RCV_TRANSACTION_ID": "12"} | on]
            self.assertEqual(self.one()["hold"], said, on)
        self.tables[fusion.BILLS] = [BILL | {"RCV_TRANSACTION_ID": "1"}]
        for receipt in ("2", "12"):   # it names the order line, so it stands there, whichever receipt the invoice names
            self.tables[fusion.HOLDS] = [HOLD | {"RCV_TRANSACTION_ID": receipt}]
            self.assertEqual(self.one()["hold"], "on record", receipt)

    def test_a_hold_of_another_invoice_is_not_borrowed_and_none_is_lost(self):
        for change, why in (({"INVOICE_ID": "I2"}, "no invoice line here is of invoice I2, order line 1"), ({"INVOICE_ID": ""}, "it names no invoice"),
                            ({"INVOICE_ID": "I2", "LINE_LOCATION_ID": ""}, "no invoice line here is of invoice I2"),
                            ({"LINE_LOCATION_ID": "2"}, "no invoice line here is of invoice I1, order line 2")):
            with self.subTest(change):
                self.tables[fusion.HOLDS] = [HOLD | change]
                _, report, out = self.run_(1)
                self.assertEqual((report["results"][0]["hold"], [h["why"] for h in report["holds_not_placed"]]), ("none on record", [why]))
                self.assertIn(f"HOLD NOT PLACED H1 (AP_HOLDS_ALL row 2): {why}", out)
                self.assertEqual(any("hold H1 names this order line" in n for n in report["results"][0]["notes"]), change.get("LINE_LOCATION_ID", "1") == "1")

    def test_a_hold_on_an_invoice_line_that_is_not_compared(self):
        self.tables[fusion.BILLS] = [BILL | {"PO_LINE_LOCATION_ID": ""}]
        self.tables[fusion.HOLDS] = [HOLD | {"LINE_LOCATION_ID": ""}]
        _, report, out = self.run_(1)
        self.assertEqual((report["results"], report["invoice_lines_not_compared"][0]["hold"], report["holds_not_placed"]), ([], "on record", []))
        self.assertIn("it names no order line; hold: on record", out)

    def test_an_exception_is_quoted_and_changes_no_answer(self):
        before = self.expect("not enough", "8", "2")
        self.extra = ("[[policy.passage]]\nkind = 'exception'\nquote = 'Lamps on the opening order may be paid before all of them arrive.'\n"
                      "by = 'the shop manager'\norders = ['1']\n[[policy.passage]]\nkind = 'threshold'\n"
                      "quote = 'A difference of one lamp is accepted.'\nby = 'the shop manager'\n")
        after = self.expect("not enough", "8", "2")
        self.assertEqual([(p["kind"], p["lines"]) for p in after["passages"]], [("exception", [6, 6]), ("threshold", [4, 4])])
        self.assertEqual({k: v for k, v in after.items() if k != "passages"}, {k: v for k, v in before.items() if k != "passages"})

    def test_the_lines_of_a_passage_with_any_line_ending(self):
        quote = "A difference of one lamp is accepted."
        for end in ("\n", "\r\n", "\r"):
            self.policy = POLICY.replace("\n", end)
            for tail, last in (("", 4), (end, 4), (end + end + "Lamps", 6)):
                with self.subTest(repr(end + tail)):
                    self.extra = f"[[policy.passage]]\nkind = 'threshold'\nquote = {json.dumps(quote + tail)}\nby = 'x'\n"
                    self.assertEqual(self.one(1)["passages"][0]["lines"], [4, last])

    def test_a_passage_stands_only_with_the_order_lines_it_is_about(self):
        self.tables[fusion.ORDERS] = [ORDER, ORDER | {"LINE_LOCATION_ID": "2"}]
        self.tables[fusion.BILLS] = [BILL, BILL | {"LINE_NUMBER": "2", "PO_LINE_LOCATION_ID": "2"}]
        self.extra = "[[policy.passage]]\nkind = 'threshold'\nquote = 'A difference of one lamp is accepted.'\nby = 'x'\norders = ['2']\n"
        self.assertEqual([len(r["passages"]) for r in self.run_(1)[1]["results"]], [0, 1])

    def test_a_passage_that_is_not_the_policys(self):
        for changes, words in ((("quote", "A difference of two lamps is accepted."), "0 times"), (("quote", "paid"), "2 times"),
                               (("kind", "wish"), "kind must be one of"), (("order", ["1"]), "order"), (("orders", ["9"]), "names order line 9"), (("orders", []), "list of ids")):
            p = {"kind": "threshold", "quote": "A difference of one lamp is accepted.", "by": "x"} | dict([changes])
            self.extra = "[[policy.passage]]\n" + "".join(f"{k} = {json.dumps(v)}\n" for k, v in p.items())
            self.assertIn(words, self.run_(2)[2])

    def mentions(self, items, source=None, matching="done", skipped=(), more={}, kinds="'urn:t:tolerance' = 'threshold'\n'urn:t:hold' = 'hold'\n"):
        data = json.dumps({"terms": "ontology-terms-report/1", "source": {"sha256": source or sha(self.policy.encode())},
                           "matching": matching, "items": items, "skipped": list(skipped),
                           "matcher": {"version": "1", "sha256": "0" * 64, "vocabularies": [{"id": "V"}]}} | more).encode()
        self.extra = "[mentions]\n" + self.file("terms.json", data) + "[mentions.kinds]\n" + kinds

    def item(self, text, concept):
        a = self.policy.encode().index(text.encode())
        return {"text": text, "bytes": [a, a + len(text.encode())], "candidates": [{"concept": concept}]}

    def test_words_of_the_vocabulary_are_looked_up_again(self):
        self.policy = "# Größe\n" + POLICY   # bytes and characters differ
        self.mentions([self.item("difference", "urn:t:tolerance"), self.item("lamp", "urn:t:other")])
        _, report, out = self.run_(1)
        self.assertEqual(report["mentions"]["found"], {"threshold": [{"text": "difference", "lines": [5, 5]}], "hold": []})
        self.assertEqual(report["mentions"]["matcher"]["vocabularies"], [{"id": "V"}])
        self.assertIn("NOT FOUND in the policy by the vocabulary: hold. This does not show that the policy has none.", out)

    def test_a_report_about_something_else(self):
        self.mentions([self.item("difference", "urn:t:tolerance") | {"text": "deference!"}])
        self.assertIn("does not stand where", self.run_(2)[2])
        self.mentions([], source="0" * 64)
        self.assertIn("not a report of terms.py on this policy", self.run_(2)[2])
        self.mentions([], matching="spaCy is missing")
        self.assertIn("did not finish", self.run_(2)[2])
        self.mentions([{"text": "x"}])
        self.assertIn("cannot be used", self.run_(2)[2])
        for more in ({"items": {}}, {"items": [self.item("lamp", "urn:t:other") | {"candidates": {}}]}, {"matcher": None}, {"matcher": {}}, {"skipped": None}, {"skipped": [1]}, {"skipped": ["\ud800"]}, {"note": float("nan")}, {"note": float("inf")},
                     *({"matcher": {"version": "1", "sha256": "0" * 64, "vocabularies": []} | x} for x in ({"sha256": None}, {"sha256": "0"}, {"version": 1}, {"vocabularies": [1]}))):
            with self.subTest(more):
                self.mentions([], more=more)
                self.assertIn("cannot be used", self.run_(2)[2])
        self.mentions([], skipped=["lines 2-2"])
        self.assertIn("the policy has none. 1 parts of the policy were not searched.", self.run_(1)[2])
        self.mentions([], kinds="'urn:t:x' = 'wish'\n")
        self.assertIn("one of the kinds", self.run_(2)[2])


    @unittest.skipUnless(importlib.util.find_spec("spacy") and importlib.util.find_spec("rdflib") or os.environ.get("REQUIRE_SPACY"), "needs spaCy")
    def test_a_report_that_terms_py_wrote(self):
        """From the approved words to the policy's lines, with no hand-made report between them."""
        (self.dir / "words.ttl").write_text("""@prefix skos: <http://www.w3.org/2004/02/skos/core#> . @prefix t: <urn:t:> .
            t:s a skos:ConceptScheme . t:tolerance a skos:Concept ; skos:inScheme t:s ; skos:prefLabel "difference"@en .
            t:hold a skos:Concept ; skos:inScheme t:s ; skos:prefLabel "hold"@en .""", encoding="utf-8", newline="\n")
        for name, text in (
            ("terms.toml", "terms = 'ontology-terms/1'\nversion = '1'\nlanguage = 'en'\napproved_by = 'steward'\n[[vocabulary]]\nid = 'V'\n"
             f"path = 'words.ttl'\nsha256 = '{sha((self.dir / 'words.ttl').read_bytes())}'\nscheme = 'urn:t:s'\nscope = 'lamps'\napproval = 'whole vocabulary'\n"),
            ("authority.toml", "authority = 'ontology-authority/1'\n[[holder]]\nwho = 'steward'\nmay_grant = ['approve']\n"),
            ("sources.toml", "sources = 'ontology-sources/1'\n[[source]]\nid = 'P'\npath = 'policy.md'\nversion = '1'\ntitle = 'Policy'\nkind = 'original'\n"
             f"access = 'permitted'\nsha256 = '{sha(POLICY.encode())}'\n"), ("policy.md", POLICY)):
            (self.dir / name).write_text(text, encoding="utf-8", newline="\n")
        for args in (["build", "--profile", "terms.toml", "--authority", "authority.toml", "--matcher", "m.json"],
                     ["match", "--profile", "terms.toml", "--matcher", "m.json", "--sources", "sources.toml", "--source", "P", "--report", "found.json"]):
            r = subprocess.run([sys.executable, "-B", str(HERE.parents[1] / "ontology-discovery/scripts/terms.py"), *args], cwd=self.dir,
                               capture_output=True, encoding="utf-8")
            self.assertIn(r.returncode, (0, 1), r.stdout + r.stderr)
        self.extra = "[mentions]\n" + self.file("terms.json", (self.dir / "found.json").read_bytes()) + "[mentions.kinds]\n'urn:t:tolerance' = 'threshold'\n'urn:t:hold' = 'hold'\n"
        self.assertEqual(self.run_(1)[1]["mentions"]["found"], {"threshold": [{"text": "difference", "lines": [4, 4]}], "hold": [{"text": "hold", "lines": [7, 7]}]})


class Inputs(Base):
    def test_a_setup_that_cannot_be_used(self):
        for change, words in (({"release": "26C"}, "is for Oracle Fusion Cloud, release 26D"), ({"product": "Oracle E-Business Suite"}, "not for the product"),
                              ({"layout": "sap"}, "layout must be one of"), ({"reviewer": None}, "reviewer is missing"),
                              ({"permitted_by": " "}, "permitted_by must be a text"), ({"check": "receipt-evidence/2"}, "check must be"), ({"colour": "red"}, "unknown key")):
            with self.subTest(change):
                self.setup = change
                self.assertIn(words, self.run_(2)[2])

    def test_every_table_but_completeness_is_needed(self):
        self.assertEqual(set(fusion.TABLES) - set(fusion.REQUIRED), {fusion.COMPLETE})
        for name in fusion.REQUIRED:
            with self.subTest(name):
                self.setUp()
                self.tables[name] = None
                self.assertIn(f"no file for the table {name}", self.run_(2)[2])
        self.setUp()
        self.tables["GL_LINES"] = []
        with self.assertRaises(KeyError):
            self.run_()

    def test_a_table_that_cannot_be_read(self):
        good = self.csv(fusion.RECEIPTS, [came(1, "RECEIVE", 8)])
        for data, words in ((good.replace(b'"UOM_CODE"', b'"UNIT"'), "no column UOM_CODE"), (good.replace(b'"UOM_CODE"', b'"UOM_CODE","UOM_CODE"'), "stands there twice"),
                            (good + b"1,2\n", "row 3 has 2 values"), (b"\xff\xfe" + good, "not UTF-8"), (b"", "no column"), (good + b'"a', "not a CSV table")):
            with self.subTest(words):
                self.tables[fusion.RECEIPTS] = data
                self.assertIn(words, self.run_(2)[2])
        self.tables[fusion.RECEIPTS] = b"\xef\xbb\xbf" + good.replace(b"\n", b"\r\n")   # as a spreadsheet saves it
        self.expect("not enough", "8", "2")

    def test_no_invoice_line_is_no_good_result(self):
        self.tables[fusion.BILLS] = []
        self.assertIn("nothing to check", self.run_(2)[2])
        self.receipts(came(1, "RECEIVE", 10), QUANTITY_RECEIVED="10", QUANTITY_BILLED="10")
        self.expect("unknown", None, None, "the order says 10 billed, and the invoice lines here add up to 0")

    def test_a_file_that_changed_or_lies_elsewhere(self):
        self.run_(1)
        setup = (self.dir / "setup.toml").read_text(encoding="utf-8")
        (self.dir / "policy.md").write_text("other", encoding="utf-8", newline="\n")
        self.assertEqual(receipts_exit(self.dir), (2, "ERROR policy: policy.md is not the file that the setup names (sha256)\n"))
        for path in ("../policy.md", "/etc/hosts", "C:policy.md", "C:/policy.md", "1:policy.md", "..\\policy.md", "docs\\policy.md"):
            (self.dir / "setup.toml").write_text(setup.replace("'policy.md'", f"'{path}'"), encoding="utf-8", newline="\n")
            self.assertIn("must stay in the setup's folder", receipts_exit(self.dir)[1])

    def test_a_value_of_the_wrong_kind_is_refused_and_not_a_crash(self):
        self.run_(1)
        setup = (self.dir / "setup.toml").read_text(encoding="utf-8")
        for a, b, words in (("layout = 'oracle-fusion-26d'", "layout = ['oracle-fusion-26d']", "layout must be a text"),
                            ("path = 'policy.md'", 'path = "policy\\u0000.md"', "cannot read"), ("path = 'policy.md'", "path = 7", "path must be a text")):
            with self.subTest(b):
                self.assertEqual(setup.count(a), 1)
                (self.dir / "setup.toml").write_text(setup.replace(a, b), encoding="utf-8", newline="\n")
                code, out = receipts_exit(self.dir)
                self.assertEqual(code, 2)
                self.assertIn(words, out)

    def test_a_table_that_is_named_twice_or_unknown(self):
        self.run_(1)
        setup = (self.dir / "setup.toml").read_text(encoding="utf-8")
        name = f"table = '{fusion.HOLDS}'"
        for other, words in ((fusion.RECEIPTS, "is there twice"), ("LAMPS", "is no table of this layout")):
            with self.subTest(other):
                self.assertEqual(setup.count(name), 1)
                (self.dir / "setup.toml").write_text(setup.replace(name, f"table = '{other}'"), encoding="utf-8", newline="\n")
                code, out = receipts_exit(self.dir)
                self.assertEqual(code, 2)
                self.assertIn(f"{other} {words}", out)

    def test_the_printed_line_gives_the_same_numbers_as_the_report(self):
        for stated, line in (("8", "NOT ENOUGH order line 1: billed 10, received 8, short by 2; hold: none on record"),
                             ("", "UNKNOWN order line 1: billed 10; hold: none on record")):
            with self.subTest(line):
                self.receipts(came(1, "RECEIVE", 8), QUANTITY_RECEIVED=stated)
                self.assertEqual(self.run_(1)[2].splitlines()[0], line)
        self.receipts(came(1, "RECEIVE", 10), QUANTITY_RECEIVED="10")
        self.assertEqual(self.run_(0)[2].splitlines()[0], "ENOUGH order line 1: billed 10, received 10; hold: none on record")

    def test_a_link_that_leads_to_itself_and_a_setup_nested_too_deep(self):
        self.run_(1)
        setup = self.dir / "setup.toml"
        text = setup.read_text(encoding="utf-8")
        setup.write_text("deep = " + "[" * 5000 + "]" * 5000 + "\n" + text, encoding="utf-8", newline="\n")
        self.assertEqual(receipts_exit(self.dir)[0], 2)
        (self.dir / "policy.md").unlink()
        try:
            os.symlink("policy.md", self.dir / "policy.md")
        except OSError as exc:
            self.skipTest(f"this account cannot make a symbolic link: {exc}")
        setup.write_text(text, encoding="utf-8", newline="\n")
        self.assertIn("cannot read", receipts_exit(self.dir)[1])

    def test_an_existing_report_is_kept(self):
        self.run_(1)
        (self.dir / "new.json").write_text("mine", encoding="utf-8", newline="\n")
        code, out = receipts_exit(self.dir)
        self.assertEqual((code, (self.dir / "new.json").read_text(encoding="utf-8")), (2, "mine"), out)

    def test_a_report_that_cannot_be_written_in_full_is_closed_and_then_removed(self):
        self.run_(1)
        report, seen = self.dir / "new.json", []

        def full(number):
            seen.append(number)
            raise OSError("disk full")

        def remove(path, missing_ok=False):
            with self.assertRaises(OSError):   # Windows deletes no file that is still open
                os.fstat(seen[0])
            os.unlink(path)

        report.unlink(missing_ok=True)
        with mock.patch.object(receipts.os, "fsync", full), mock.patch.object(Path, "unlink", remove):
            code, out = receipts_exit(self.dir)
        self.assertEqual((code, report.exists(), len(seen)), (2, False, 1), out)
        self.assertIn("cannot write the report", out)

    def test_the_template_names_the_tables_and_keys_that_the_tool_reads(self):
        import tomllib
        setup = tomllib.loads((HERE.parent / "templates/receipt-evidence.toml").read_text(encoding="utf-8"))
        self.assertEqual({f["table"] for f in setup["file"]}, set(fusion.TABLES))
        self.assertEqual((setup["product"], setup["release"]), (fusion.PRODUCT, fusion.RELEASE))
        self.assertLessEqual({p["kind"] for p in setup["policy"]["passage"]} | set(setup["mentions"]["kinds"].values()), set(receipts.KINDS))


def receipts_exit(folder):
    out = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
        code = receipts.main([str(folder / "setup.toml"), "--report", str(folder / "new.json")])
    return code, out.getvalue()


def settle_rule(live: int, billed: int, received: int, billing: int, receiving: int, rows: int, complete: bool,
                stated: Optional[int], said: Optional[int]) -> Tuple[str, Optional[int], Optional[int]]:
    """
    pre: live >= 0 and billing >= 0 and receiving >= 0 and rows >= 0
    post: len(__return__) == 3
    post: (__return__[0] == "nothing billed") == (billing == 0 and said == billed and live == 0)
    post: (__return__[0] == "enough") == (billing == 0 and said == billed and live > 0 and receiving == 0 and (rows > 0 and stated == received or rows == 0 and complete and stated in (None, received)) and received >= billed)
    post: (__return__[0] == "not enough") == (billing == 0 and said == billed and live > 0 and receiving == 0 and (rows > 0 and stated == received or rows == 0 and complete and stated in (None, received)) and received < billed)
    post: __return__[0] in ("nothing billed", "enough", "not enough", "unknown")
    post: __return__[1] == (received if __return__[0] in ("enough", "not enough") else None)
    post: __return__[2] == {"unknown": None, "not enough": billed - received}.get(__return__[0], 0)
    """
    return receipts.settle(live, billed, received, billing, receiving, rows, complete, stated, said)


def by_hand(rows):
    """What a family of records says, counted another way than receipts.tally: fold the corrections into the record they
    change, from the last to the first, and only then sort by kind. None when it is unclear. rows: (kind, place of the
    record it is about, quantity, order line)."""
    parent = {n: p for n, (_, p, _, _) in enumerate(rows)}
    if len({line for *_, line in rows} - {""}) > 1 or any(k == "SHIP" for k, *_ in rows):
        return None
    if any(k == "MATCH" and rows[p][0] != "UNORDERED" for k, p, *_ in rows):
        return None
    ends = set()   # the records from which the way up ends
    while more := {n for n, p in parent.items() if n not in ends and (p is None or p in ends)}:
        ends |= more
    if len(ends) < len(rows):
        return None
    for n in (n for n, (*_, line) in enumerate(rows) if not line):   # only what came without an order names none
        while rows[n][0] == "CORRECT":
            n = parent[n]
        if rows[n][0] != "UNORDERED":
            return None
    left, open_ = [q for _, _, q, _ in rows], {n for n, (k, *_) in enumerate(rows) if k == "CORRECT"}
    while open_:   # fold the corrections that no other correction still waits on
        for n in [n for n in open_ if not any(parent[m] == n for m in open_)]:
            left[parent[n]] += left[n]
            open_.discard(n)
    kept = {n: (k, left[n]) for n, (k, *_) in enumerate(rows) if k in ("RECEIVE", "RETURN TO VENDOR", "MATCH", "UNORDERED")}
    if any(k == "UNORDERED" and q < sum(left[m] for m in kept if kept[m][0] == "MATCH" and parent[m] == n) for n, (k, q) in kept.items()):
        return None
    if any(k == "UNORDERED" and not any(kept[m][0] == "MATCH" and parent[m] == n for m in kept) for n, (k, _) in kept.items()):
        return None
    total = sum(-q if k == "RETURN TO VENDOR" else q for k, q in kept.values() if k != "UNORDERED")
    return None if total < 0 or any(q < 0 for _, q in kept.values()) else total


class Rules(unittest.TestCase):
    def test_every_small_case_of_the_answer(self):
        lines = [x.strip().removeprefix("post: ") for x in settle_rule.__doc__.splitlines() if "post:" in x]
        self.assertEqual(len(lines), 7)
        names = ("live", "billed", "received", "billing", "receiving", "rows", "complete", "stated", "said")
        for case in itertools.product((0, 1), range(-1, 4), range(-1, 4), (0, 1), (0, 1), (0, 1), (False, True), (None, 0, 1, 2), (None, 0, 1, 2)):
            known = dict(zip(names, case)) | {"__return__": settle_rule(*case)}
            for line in lines:
                self.assertTrue(eval(line, {}, known), (line, known))

    def test_every_short_history_of_receipts(self):
        """A first receipt and up to three records, each about any record (also a later one or itself), on either of two order lines
        or on none, with corrections of both signs: receipts.join gives what by_hand gives, and no total where by_hand finds none."""
        kinds, seen, clear = (("RECEIVE", 1), ("UNORDERED", 1), ("MATCH", 1), ("RETURN TO VENDOR", 1), ("DELIVER", 1), ("CORRECT", 1), ("CORRECT", -1), ("SHIP", 1)), 0, 0
        for size in range(4):
            steps = [(k, p, line) for k in kinds for p in range(size + 1) for line in ("1", "2", "") if size < 3 or line == "1" or not line and k[0] in ("UNORDERED", "CORRECT")]
            for first, *story in itertools.product((("RECEIVE", None, 4, "1"), ("UNORDERED", None, 4, "")), *[steps] * size):
                rows = [first] + [(k, None if k in fusion.FIRST else p, sign * 2 ** n, line) for n, ((k, sign), p, line) in enumerate(story)]
                want, got = by_hand_family(rows), self.joined(rows)
                seen, clear = seen + 1, clear + (want is not None)
                self.assertEqual(got, want, rows)
        self.assertGreater(seen, 170000)
        self.assertGreater(clear, 1000)

    def joined(self, rows):
        known = [{"id": str(n), "parent": "" if p is None else str(p), "kind": k, "effect": fusion.EFFECT[k], "first": k in fusion.FIRST,
                  "about": fusion.ABOUT.get(k), "order": line, "date": "2026-11-03",
                  "amounts": [(Decimal(q), "EA"), (None, ""), (None, ""), (None, "")], "at": f"row {n}", "doubts": [], "amount_doubts": []} for n, (k, p, q, line) in enumerate(rows)]
        order = {"unit": "EA", "ordered": Decimal(1), "received": Decimal(0), "billed": None, "at": "order", "doubts": [], "billing_doubts": []}
        bill = {"invoice": "I", "line": "1", "order": "1", "receipt": "", "quantity": Decimal(1), "unit": "EA", "live": True, "other": None, "at": "bill", "doubts": []}
        lines, *_ = receipts.join({"orders": [order | {"id": "1"}, order | {"id": "2"}], "receipts": known, "invoices": [{"id": "I", "doubts": []}], "bills": [bill], "holds": [], "complete": []})
        return None if lines[0]["receiving"] else lines[0]["total"]


    def test_what_is_missing_never_changes_an_answer(self):
        """Complete records of seven order lines, with the answers worked out by hand. Then every row is left out, every value is
        left blank, and every two of these together. Each order line keeps its answer and its numbers, or is unknown. One that
        is unknown from the start stays so: 5, matched with more than came, and 6 and 7, whose goods came together. None is lost
        while its own record is there and says that something was billed, or an invoice line names it."""
        weight = lambda q: {"SECONDARY_QUANTITY": q, "SECONDARY_UOM_CODE": "KG"}
        nowhere, line = {"PO_LINE_LOCATION_ID": ""}, lambda n: {"PO_LINE_LOCATION_ID": n}
        whole = {
            fusion.ORDERS: [ORDER | {"LINE_LOCATION_ID": n, "QUANTITY_RECEIVED": got, "QUANTITY_BILLED": billed} for n, got, billed in
                            (("1", "8", "10"), ("2", "7", "7"), ("3", "0", "5"), ("4", "3", "3"), ("5", "9", "9"), ("6", "10", "10"), ("7", "10", "10"))],
            fusion.RECEIPTS: [came(1, "RECEIVE", 10), came(2, "RETURN TO VENDOR", 3, 1), came(3, "CORRECT", -1, 2),
                              came(4, "UNORDERED", 12, **weight("8"), **nowhere), came(5, "CORRECT", -5, 4, **weight("-3"), **nowhere), came(6, "MATCH", 7, 4, **weight("5"), **line("2")),
                              came(11, "UNORDERED", 9, **nowhere), came(12, "CORRECT", -1, 11, **nowhere), came(13, "MATCH", 9, 11, **line("5")),
                              came(14, "UNORDERED", 20, **nowhere), came(15, "MATCH", 10, 14, **line("6")), came(16, "MATCH", 10, 14, **line("7")), came(8, "RECEIVE", 1, **line("4")), came(9, "RECEIVE", 2, **line("4")), came(10, "DELIVER", 2, 9, **line("4"))],
            fusion.INVOICES: [head("I1"), head("I2")],
            fusion.BILLS: [BILL | {"QUANTITY_INVOICED": "6"}, BILL | {"INVOICE_ID": "I2", "QUANTITY_INVOICED": "4"}, BILL | {"LINE_NUMBER": "2", "QUANTITY_INVOICED": "7", **line("2")},
                           BILL | {"LINE_NUMBER": "3", "QUANTITY_INVOICED": "5", **line("3")}, BILL | {"LINE_NUMBER": "4", "QUANTITY_INVOICED": "3", **line("4")},
                           BILL | {"LINE_NUMBER": "5", "QUANTITY_INVOICED": "9", "DISCARDED_FLAG": "Y", **line("4")},
                           *(BILL | {"LINE_NUMBER": n, "QUANTITY_INVOICED": q, **line(n)} for n, q in (("6", "10"), ("7", "10"))), BILL | {"LINE_NUMBER": "8", "QUANTITY_INVOICED": "9", **line("5")}],
            fusion.UNITS: UNITS[:1], fusion.HOLDS: [], fusion.COMPLETE: [{"PO_LINE_LOCATION_ID": n, "RECEIPTS_COMPLETE_TO": "2026-12-31"} for n in ("2", "3")]}
        unknown = lambda billed: ("unknown", billed, None, None)
        truth = {"1": ("not enough", "10", "8", "2"), "2": ("enough", "7", "7", "0"), "3": ("not enough", "5", "0", "5"), "4": ("enough", "3", "3", "0"),
                 "5": unknown("9"), "6": unknown("10"), "7": unknown("10")}

        plain = {t: [row for row in rows if (row.get("PO_LINE_LOCATION_ID") or row.get("LINE_LOCATION_ID", "1")) in ("1", "3", "4") and row.get("TRANSACTION_TYPE") != "UNORDERED"
                     and row.get("TRANSACTION_ID") not in ("5", "12")] for t, rows in whole.items()}
        plain[fusion.ORDERS] = [o | {"QUANTITY_RECEIVED": ""} if o["LINE_LOCATION_ID"] == "3" else o for o in plain[fusion.ORDERS]]
        self.left_out(whole, truth)
        self.left_out(plain, {n: truth[n] for n in ("1", "3", "4")})   # nothing came without an order, and line 3 gives no total received

    def left_out(self, whole, truth):
        def judged(gone):
            tables = {t: [receipts.Row({c: "" if (t, n, c) in gone else v for c, v in row.items()}, f"{t} row {n}") for n, row in enumerate(rows) if (t, n, None) not in gone]
                      for t, rows in whole.items()}
            lines, loose, _, _ = receipts.join(fusion.read(tables, receipts.number, receipts.day))
            return tables, {x["order_line"]: (x["answer"], x["billed"], x["received"], x["short"]) for x in map(receipts.compare, lines)}, loose

        self.assertEqual(judged(())[1], truth)
        steps = [(t, n, c) for t, rows in whole.items() for n, row in enumerate(rows) for c in (None, *(k for k, v in row.items() if v))]
        kept = 0
        for gone in itertools.chain(((x,) for x in steps), itertools.combinations(steps, 2)):
            tables, found, loose = judged(gone)
            for n, answer in found.items():
                if answer[0] != "unknown":
                    kept += 1
                    self.assertEqual(answer, truth.get(n), (n, gone))
            here = {o["LINE_LOCATION_ID"] for o in tables[fusion.ORDERS]}
            goods = [b for b in tables[fusion.BILLS] if b["LINE_TYPE_LOOKUP_CODE"] == "ITEM" and b["PO_LINE_LOCATION_ID"] in here - {""}]
            named = {o["LINE_LOCATION_ID"] for o in tables[fusion.ORDERS] if o["QUANTITY_BILLED"]} | {b["PO_LINE_LOCATION_ID"] for b in goods}
            self.assertEqual((named - found.keys(), len(loose)), (set(), len(tables[fusion.BILLS]) - len(goods)), gone)
        self.assertGreater(kept, 5000)


def by_hand_family(rows):
    """by_hand for the records that hang together with the first order line's, family by family."""
    near = {n: {n} | ({p} if p is not None else set()) | {m for m, r in enumerate(rows) if r[1] == n} for n, (_, p, _, _) in enumerate(rows)}
    todo, total = set(range(len(rows))), 0
    while todo:
        family = {min(todo)}
        while (more := set().union(*(near[n] for n in family))) != family:
            family = more
        todo -= family
        place = {n: i for i, n in enumerate(sorted(family))}
        part = [(k, None if p is None else place[p], q, line) for n, (k, p, q, line) in enumerate(rows) if n in family]
        if any(line == "1" for *_, line in part):
            found = by_hand(part)
            if found is None:
                return None
            total += found
    return total


if __name__ == "__main__":
    unittest.main()
