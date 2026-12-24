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
from decimal import Decimal
from pathlib import Path
from typing import Optional

import oracle_fusion_26d as fusion
import receipts

HERE = Path(__file__).resolve().parent
POLICY = """# Paying for lamps

An invoice is paid when the goods are received.
A difference of one lamp is accepted.

Lamps on the opening order may be paid before all of them arrive.
The shop manager decides about a hold.
"""
ORDER = {"LINE_LOCATION_ID": "1", "QUANTITY": "10", "QUANTITY_RECEIVED": "", "QUANTITY_BILLED": "", "UOM_CODE": "EA"}
BILL = {"INVOICE_ID": "I1", "LINE_NUMBER": "1", "LINE_TYPE_LOOKUP_CODE": "ITEM", "QUANTITY_INVOICED": "10",
        "UNIT_MEAS_LOOKUP_CODE": "EA", "PO_LINE_LOCATION_ID": "1", "RCV_TRANSACTION_ID": "", "DISCARDED_FLAG": "N",
        "CANCELLED_FLAG": "N"}
HOLD = {"HOLD_ID": "H1", "INVOICE_ID": "I1", "LINE_LOCATION_ID": "1", "HOLD_LOOKUP_CODE": "QTY REC", "HOLD_DATE": "2026-11-21",
        "RELEASE_LOOKUP_CODE": ""}


def came(i, kind, quantity, parent="", unit="EA", **more):
    return {"TRANSACTION_ID": str(i), "PARENT_TRANSACTION_ID": str(parent), "TRANSACTION_TYPE": kind,
            "TRANSACTION_DATE": "2026-11-03", "QUANTITY": str(quantity), "UOM_CODE": unit, "SOURCE_DOC_QUANTITY": "",
            "SOURCE_DOC_UOM_CODE": "", "PO_LINE_LOCATION_ID": "1"} | more


def sha(data):
    return hashlib.sha256(data).hexdigest()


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
        for name, rows in self.tables.items():
            text += f"[[file]]\ntable = '{name}'\n" + self.file(f"{name}.csv", rows if isinstance(rows, bytes) else self.csv(name, rows))
        text += "[policy]\ntitle = 'Paying for lamps'\n" + self.file("policy.md", self.policy.encode()) + self.extra
        (self.dir / "setup.toml").write_text(text, encoding="utf-8", newline="\n")
        report, out = self.dir / f"r{next(self.count)}.json", io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            got = receipts.main([str(self.dir / "setup.toml"), "--report", str(report)])
        if code is not None:
            self.assertEqual(got, code, out.getvalue())
        return got, json.loads(report.read_text(encoding="utf-8")) if report.exists() else None, out.getvalue()

    def one(self, code=None):
        (_, report, out) = self.run_(code)
        self.assertIsNotNone(report, out)
        self.assertEqual(len(report["results"]), 1)
        return report["results"][0]

    def expect(self, answer, received, short, why=""):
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

    def test_a_receipt_that_was_matched_to_its_order_later_counts(self):
        self.receipts(came(1, "RECEIVE", 8), came(2, "MATCH", 2))
        self.expect("enough", "10", "0")

    def test_an_order_line_that_is_there_twice(self):
        self.tables[fusion.ORDERS] = [ORDER, ORDER | {"QUANTITY": "20"}]
        self.expect("unknown", None, None, "order line 1 is there 2 times")

    def test_all_received_and_more_than_ordered(self):
        for n in (10, 12):
            self.receipts(came(1, "RECEIVE", n))
            self.expect("enough", str(n), "0")

    def test_no_receipts_are_unknown_until_the_records_say_they_are_complete(self):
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
                      came(8, "RETURN TO VENDOR", 2, 6), came(9, "CORRECT", -1, 8))
        self.expect("not enough", "9", "1")

    def test_what_the_tool_does_not_know_is_unknown(self):
        for kind in ("CANCEL", "SHIP", "RECEIPT ADVICE", "UNORDERED", "RETURN TO CUSTOMER", "RETURN TO ORGANIZATION", "receive", ""):
            with self.subTest(kind):
                self.receipts(came(1, "RECEIVE", 10), came(2, kind, 1))
                self.expect("unknown", None, None, "is not a kind of receipt record")

    def test_records_that_contradict_each_other_are_unknown(self):
        self.receipts(came(1, "RECEIVE", 8), QUANTITY_RECEIVED="10")
        self.expect("unknown", None, None, "the order says 10 received, and the receipts add up to 8")
        self.receipts(QUANTITY_RECEIVED="8")
        self.expect("unknown", None, None, "receipt records are missing")
        self.receipts(came(1, "RECEIVE", 10), QUANTITY_BILLED="12")
        self.expect("unknown", None, None, "the order says 12 billed, and the invoice lines here add up to 10")
        self.receipts(came(1, "RECEIVE", 8), came(1, "RECEIVE", 8))
        self.expect("unknown", None, None, "is there twice")
        self.receipts(came(1, "RECEIVE", 10), came(2, "CORRECT", -1, 9))
        self.expect("unknown", None, None, "corrects a record that is not among these")
        self.receipts(came(1, "RECEIVE", 10), came(2, "CORRECT", -1, 3), came(3, "CORRECT", -1, 2))
        self.expect("unknown", None, None, "corrects a record that is not among these")
        self.receipts(came(1, "RECEIVE", -8))
        self.expect("unknown", None, None, "below zero")

    def test_more_goes_back_than_came(self):
        self.receipts(came(1, "RECEIVE", 2), came(2, "RETURN TO VENDOR", 5, 1))
        self.expect("unknown", None, None, "add up to less than zero")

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
        self.receipts(came(1, "RECEIVE", 10))
        self.tables[fusion.BILLS] = [BILL | {"UNIT_MEAS_LOOKUP_CODE": ""}]
        self.expect("unknown", None, None, "the units differ")
        self.tables[fusion.BILLS] = [BILL | {"UNIT_MEAS_LOOKUP_CODE": "Each"}]
        self.expect("unknown", None, None, "EA, Each")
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
        self.tables[fusion.BILLS] = [BILL | {"DISCARDED_FLAG": "Y"}]
        self.expect("nothing billed", None, "0")
        self.tables[fusion.BILLS] = [BILL | {"DISCARDED_FLAG": "maybe"}]
        self.expect("unknown", None, None, "not Y or N")
        self.tables[fusion.BILLS] = [BILL, BILL]
        self.expect("unknown", None, None, "invoice line is there twice")
        self.tables[fusion.BILLS] = [BILL | {"CORRECTED_INV_ID": "I0"}]
        self.expect("unknown", None, None, "corrects another invoice")

    def test_a_line_without_an_order_line_is_listed_as_unknown(self):
        self.receipts(came(1, "RECEIVE", 10))
        for change, words in (({"PO_LINE_LOCATION_ID": ""}, "names no order line"), ({"PO_LINE_LOCATION_ID": "7"}, "order line 7 is not among"),
                              ({"LINE_TYPE_LOOKUP_CODE": "FREIGHT"}, "line of type FREIGHT")):
            self.tables[fusion.BILLS] = [BILL, BILL | {"LINE_NUMBER": "2"} | change]
            _, report, out = self.run_(1)
            self.assertEqual(report["results"][0]["answer"], "enough")
            self.assertIn(words, report["invoice_lines_without_an_order_line"][0]["why"])
            self.assertIn("UNKNOWN invoice I1 line 2", out)

    def test_a_receipt_that_the_invoice_names_and_nobody_has(self):
        self.tables[fusion.BILLS] = [BILL | {"RCV_TRANSACTION_ID": "77"}]
        self.assertIn("names receipt 77", " ".join(self.expect("not enough", "8", "2")["notes"]))


class HoldsAndPolicy(Base):
    def test_a_hold_is_stated_only_from_its_record(self):
        self.assertEqual(self.one()["hold"], "none on record")
        self.tables[fusion.HOLDS] = [HOLD]
        r = self.one()
        self.assertEqual((r["hold"], r["holds"][0]["id"], r["holds"][0]["source"], r["holds"][0]["on"]),
                         ("on record", "H1", "AP_HOLDS_ALL row 2", "this order line"))
        self.tables[fusion.HOLDS] = [HOLD | {"RELEASE_LOOKUP_CODE": "MATCHED"}]
        self.assertEqual(self.one()["hold"], "released")
        self.tables[fusion.HOLDS] = [HOLD | {"LINE_LOCATION_ID": ""}]
        self.assertEqual((self.one()["hold"], self.one()["holds"][0]["on"]), ("on record", "the whole invoice"))
        self.tables[fusion.HOLDS] = [HOLD | {"LINE_LOCATION_ID": "", "INVOICE_ID": "I2"}]
        self.assertEqual(self.one()["hold"], "none on record")

    def test_an_exception_is_quoted_and_changes_no_answer(self):
        before = self.one()
        self.extra = ("[[policy.passage]]\nkind = 'exception'\nquote = 'Lamps on the opening order may be paid before all of them arrive.'\n"
                      "by = 'the shop manager'\norders = ['1']\n[[policy.passage]]\nkind = 'threshold'\n"
                      "quote = 'A difference of one lamp is accepted.'\nby = 'the shop manager'\n")
        after = self.expect("not enough", "8", "2")
        self.assertEqual([(p["kind"], p["lines"]) for p in after["passages"]], [("exception", [6, 6]), ("threshold", [4, 4])])
        self.assertEqual({k: v for k, v in after.items() if k != "passages"}, {k: v for k, v in before.items() if k != "passages"})

    def test_a_passage_stands_only_with_the_order_lines_it_is_about(self):
        self.tables[fusion.ORDERS] = [ORDER, ORDER | {"LINE_LOCATION_ID": "2"}]
        self.tables[fusion.BILLS] = [BILL, BILL | {"LINE_NUMBER": "2", "PO_LINE_LOCATION_ID": "2"}]
        self.extra = "[[policy.passage]]\nkind = 'threshold'\nquote = 'A difference of one lamp is accepted.'\nby = 'x'\norders = ['2']\n"
        self.assertEqual([len(r["passages"]) for r in self.run_(1)[1]["results"]], [0, 1])

    def test_a_passage_that_is_not_the_policys(self):
        for changes, words in ((("quote", "A difference of two lamps is accepted."), "0 times"), (("quote", "paid"), "2 times"),
                               (("kind", "wish"), "kind must be one of"), (("orders", ["9"]), "names order line 9"), (("orders", []), "list of ids")):
            p = {"kind": "threshold", "quote": "A difference of one lamp is accepted.", "by": "x"} | dict([changes])
            self.extra = "[[policy.passage]]\n" + "".join(f"{k} = {json.dumps(v)}\n" for k, v in p.items())
            self.assertIn(words, self.run_(2)[2])

    def mentions(self, items, source=None, matching="done", kinds="'urn:t:tolerance' = 'threshold'\n'urn:t:hold' = 'hold'\n"):
        data = json.dumps({"terms": "ontology-terms-report/1", "source": {"sha256": source or sha(self.policy.encode())},
                           "matching": matching, "items": items}).encode()
        self.extra = "[mentions]\n" + self.file("terms.json", data) + "[mentions.kinds]\n" + kinds

    def item(self, text, concept):
        a = self.policy.encode().index(text.encode())
        return {"text": text, "bytes": [a, a + len(text.encode())], "candidates": [{"concept": concept}]}

    def test_words_of_the_vocabulary_are_looked_up_again(self):
        self.policy = "# Größe\n" + POLICY   # bytes and characters differ
        self.mentions([self.item("difference", "urn:t:tolerance"), self.item("lamp", "urn:t:other")])
        _, report, out = self.run_(1)
        self.assertEqual(report["mentions"], {"threshold": [{"text": "difference", "lines": [5, 5]}], "hold": []})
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
        self.assertEqual(self.run_(1)[1]["mentions"], {"threshold": [{"text": "difference", "lines": [4, 4]}], "hold": [{"text": "hold", "lines": [7, 7]}]})


class Inputs(Base):
    def test_a_setup_that_cannot_be_used(self):
        for change, words in (({"release": "26C"}, "is for Oracle Fusion Cloud, release 26D"), ({"product": "Oracle E-Business Suite"}, "not for the product"),
                              ({"layout": "sap"}, "layout must be one of"), ({"reviewer": None}, "reviewer is missing"),
                              ({"permitted_by": " "}, "permitted_by must be a text"), ({"check": "receipt-evidence/2"}, "check must be"), ({"colour": "red"}, "unknown key")):
            with self.subTest(change):
                self.setup = change
                self.assertIn(words, self.run_(2)[2])

    def test_every_table_but_completeness_is_needed(self):
        for name in fusion.REQUIRED:
            with self.subTest(name):
                self.setUp()
                del self.tables[name]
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

    def test_a_file_that_changed_or_lies_elsewhere(self):
        self.run_(1)
        setup = (self.dir / "setup.toml").read_text(encoding="utf-8")
        (self.dir / "policy.md").write_text("other", encoding="utf-8", newline="\n")
        self.assertEqual(receipts_exit(self.dir), (2, "ERROR policy: policy.md is not the file that the setup names (sha256)\n"))
        for path in ("../policy.md", "/etc/hosts", *(("C:policy.md",) if os.name == "nt" else ())):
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

    def test_an_existing_report_is_kept(self):
        self.run_(1)
        (self.dir / "new.json").write_text("mine", encoding="utf-8", newline="\n")
        code, out = receipts_exit(self.dir)
        self.assertEqual((code, (self.dir / "new.json").read_text(encoding="utf-8")), (2, "mine"), out)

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


def settle_rule(billed: int, received: int, problems: int, rows: int, complete: bool, stated: Optional[int]) -> str:
    """
    pre: rows >= 0 and problems >= 0
    post: __return__ != "enough" or (problems == 0 and received >= billed > 0)
    post: __return__ != "not enough" or (problems == 0 and received < billed)
    post: __return__ == "unknown" or problems == 0
    post: __return__ == "unknown" or billed <= 0 or rows > 0 or complete
    post: __return__ == "unknown" or billed <= 0 or stated is None or stated == received
    post: __return__ != "unknown" or problems > 0 or (rows == 0 and not complete) or (stated is not None and stated != received)
    """
    answer, shown, short = receipts.settle(billed, received, problems, rows, complete, stated)
    assert (short is None) == (answer == "unknown") and (shown is None) == (answer in ("unknown", "nothing billed"))
    assert answer != "not enough" or short == billed - received > 0
    return answer


class Rules(unittest.TestCase):
    def test_every_small_case_of_the_answer(self):
        for case in itertools.product(range(-1, 4), range(-1, 4), (0, 1), (0, 1), (False, True), (None, 0, 1, 2)):
            settle_rule(*case)

    def test_every_short_history_of_receipts(self):
        """Up to four records after a first receipt, each about any earlier one, against a count that works backwards:
        each correction is added to the record it corrects, and then only receipts and returns to the supplier are left."""
        kinds, seen = ("RECEIVE", "RETURN TO VENDOR", "DELIVER", "CORRECT", "SHIP"), 0
        for size in range(4):
            for story in itertools.product(*[itertools.product(kinds, range(n + 1)) for n in range(size)]):
                rows = [("RECEIVE", None, 16)] + [(k, p, 2 ** n) for n, (k, p) in enumerate(story)]
                left = [q for _, _, q in rows]
                for n in range(len(rows) - 1, 0, -1):
                    if rows[n][0] == "CORRECT":
                        left[rows[n][1]] += left[n]
                want = sum({"RECEIVE": q, "RETURN TO VENDOR": -q}.get(k, 0) for (k, _, _), q in zip(rows, left))
                got, problems = receipts.net({str(n): {"parent": str(p), "effect": fusion.EFFECT.get(k), "quantity": Decimal(q), "kind": k, "at": "x"}
                                              for n, (k, p, q) in enumerate(rows)})
                seen += 1
                self.assertEqual(bool(problems), any(k == "SHIP" for k, _, _ in rows), rows)
                if not problems:
                    self.assertEqual(got, want, rows)
        self.assertGreater(seen, 700)


if __name__ == "__main__":
    unittest.main()
