"""Tests for reconcile.py: a document's clause beside a workbook's cell, joined by reviewed identifiers.

Run from this folder. With openpyxl (the pinned version in ../SOURCES.md):
    uv run --no-project --with openpyxl==3.1.5 --with et-xmlfile==2.0.0 python -m unittest test_reconcile
Without it, the tests that need it skip and the rest run; REQUIRE_OPENPYXL=1 turns that skip into a failure.
"""
import datetime
import importlib.util
import itertools
import json
import os
import re
import subprocess
import sys
import unittest
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import extract  # noqa: E402
import reconcile  # noqa: E402
import test_workbook as tw  # noqa: E402
import workbook  # noqa: E402

FIRST = "The limit for account 00123 is five thousand dollars."
SECOND = "The limit for account 00456 is nine thousand dollars."
MEMO = f"# Credit policy\n\n{FIRST}\n{SECOND}\n"
TOGETHER = unittest.skipUnless(
    (tw.HAVE_OPENPYXL and importlib.util.find_spec("spacy")) or os.environ.get("REQUIRE_SPACY") == "1",
    "spaCy and openpyxl are not both installed (set REQUIRE_SPACY=1 to fail instead)")


class Project(tw.Project):
    """A workbook, a memo, the candidates found in the memo and a reviewed list of identifiers."""

    def __init__(self, case, memo=MEMO, **book):
        super().__init__(case)
        self.workbook(**book)
        self.document("S1", "memo.md", memo)
        self.links = []

    def set_workbook(self, **book):
        """Replace the workbook with another version."""
        protected = self.sources[0].get("protected_columns", ())
        self.sources.pop(0)
        self.sources.insert(0, self.workbook(protected=book.pop("protected", protected), **book))
        self.sources.pop()

    def candidates(self, *texts, name="candidates.json"):
        """The report extract.py writes, made with its own functions so that no spaCy is needed."""
        source = extract.tc.read_sources(self.write_sources())["S1"]
        doc = extract.Text(source)
        items = []
        for n, text in enumerate(texts or (FIRST, SECOND), 1):
            a = doc.text.index(text)
            items.append({**extract.item(doc, "claim", a, a + len(text), {"P1"}), "n": n})
        report = {"candidates": extract.CANDIDATES_VERSION,
                  "source": {k: source[k] for k in ("id", "title", "version", "sha256")}, "extraction": "done",
                  "items": items, "to_review": []}
        return self.file(name, json.dumps(report, ensure_ascii=False))

    def link(self, text=FIRST, record="00123", column="B", **extra):
        memo = (self.dir / "memo.md").read_bytes().decode("utf-8")
        a = memo.index(text)
        self.links.append({"chars": [a, a + len(text)], "text": text, "record": record, "column": column, **extra})
        return self

    def with_chars(self, chars):
        if chars is not None:
            self.links[-1]["chars"] = chars
        return self

    def identifiers(self, **changed):
        if not (self.dir / "profile.toml").exists():
            self.profile()
        by_id = {s["id"]: s for s in self.sources}
        head = {"identifiers": "ontology-identifiers/1", "reviewed_by": "credit steward",
                "document_sha256": by_id["S1"]["sha256"], "workbook_sha256": by_id["W1"]["sha256"],
                "profile_sha256": workbook.read_profile(self.dir / "profile.toml")["sha256"], **changed}

        def value(v):
            return v.isoformat() if isinstance(v, (datetime.date, datetime.time)) else tw.toml_value(v)
        body = "".join(f"{k} = {value(v)}\n" for k, v in head.items())
        for link in self.links:
            body += "\n[[link]]\n" + "".join(f"{k} = {value(v)}\n" for k, v in link.items())
        return self.file("identifiers.toml", body)

    def reconcile(self, report="reconciled.json", env=None, previous=None, **changed):
        if not (self.dir / "candidates.json").exists():
            self.candidates()
        identifiers = self.identifiers(**changed)
        args = ["--sources", self.write_sources(), "--extraction", self.dir / "candidates.json", "--profile",
                self.dir / "profile.toml", "--identifiers", identifiers, "--report", self.dir / report]
        if previous:
            args += ["--previous", self.dir / previous]
        r = subprocess.run([sys.executable, "-c", tw.WRAPPER, str(HERE / "reconcile.py"), *map(str, args)],
                           capture_output=True, text=True, cwd=self.dir,
                           env={"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "PYTHONDONTWRITEBYTECODE": "1",
                                **(env or {})})
        self.case.assertNotIn("NETWORK ATTEMPT", r.stderr)
        self.case.assertNotIn("Traceback", r.stderr)
        path = self.dir / report
        self.written = path.read_text(encoding="utf-8") if r.returncode != 2 and path.exists() else ""
        return r.returncode, r.stdout + r.stderr, json.loads(self.written) if self.written else None


@tw.NEEDS_OPENPYXL
class Reconcile(unittest.TestCase):

    def one(self, project=None, **link):
        p = project or Project(self)
        code, out, report = p.link(**link).reconcile()
        self.assertIsNotNone(report, out)
        return code, out, report["pairs"][0], report

    # Both accounts, whole.

    def test_a_conflict_shows_both_accounts_whole_and_changes_neither(self):
        code, out, pair, report = self.one(states=4000, unit="USD")
        self.assertEqual((code, pair["outcome"], pair["status"]), (1, "conflicts", "proposed"), out)
        doc, cell = pair["document"], pair["workbook"]["cells"][0]
        self.assertEqual((doc["text"], doc["lines"], doc["labels"]), (FIRST, [3, 3], ["claim"]))
        self.assertEqual(MEMO[doc["chars"][0]:doc["chars"][1]], FIRST)
        self.assertEqual(MEMO.encode()[doc["bytes"][0]:doc["bytes"][1]].decode(), FIRST)
        self.assertEqual(doc["source"]["version"], "S1 issue 7")
        self.assertEqual((cell["cell"], cell["type"], cell["value"], cell["unit"]), ("B2", "number", 5000, "USD"))
        self.assertIn("number_format", cell)
        self.assertEqual((pair["workbook"]["source"]["version"], pair["workbook"]["sheet"]), ("W1 issue 7", "Limits"))
        self.assertEqual(pair["reading"], {"type": "number", "value": 4000, "unit": "USD",
                                           "reviewed_by": "credit steward"})
        self.assertTrue(any(line.startswith("pair 1 conflicts (cell B2)") for line in report["to_review"]), out)
        self.assertIn("Nothing here is approved", out)

    def test_an_agreement_is_still_only_proposed(self):
        p = Project(self, protected=())
        code, out, pair, report = self.one(p, states=5000, unit="USD")
        self.assertEqual((code, pair["outcome"], pair["status"]), (0, "agrees", "proposed"), out)
        self.assertEqual(report["to_review"], [])

    def test_an_empty_cell_is_no_value_and_never_zero(self):
        for states in (0, 9000):
            code, out, pair, _ = self.one(text=SECOND, record="00456", states=states, unit="USD")
            self.assertEqual((code, pair["outcome"]), (1, "no value"), out)
            self.assertEqual((pair["workbook"]["cells"][0]["type"], pair["workbook"]["cells"][0]["value"]),
                             ("empty", None))

    # What is never called agreement.

    def test_without_a_reviewed_reading_nothing_is_compared(self):
        code, out, pair, _ = self.one()
        self.assertEqual((code, pair["outcome"], pair["reading"]), (1, "not compared", None), out)
        self.assertEqual(pair["workbook"]["cells"][0]["value"], 5000)

    def test_different_units_or_types_are_not_compared(self):
        for link in ({"states": 5000, "unit": "EUR"}, {"states": 5000}, {"states": "5000", "unit": "USD"},
                     {"states": True, "unit": "USD"}):
            code, out, pair, _ = self.one(**link)
            self.assertEqual((code, pair["outcome"]), (1, "not compared"), (link, out))
            self.assertTrue(pair["why"], link)

    def test_a_number_shown_scaled_is_not_compared(self):
        # 5000 shown as 500000% or as 5: the unit may be of the number shown, not of the one stored.
        for fmt in ("0%", "0.00%", "#,##0,", "#,##0,.0", '0.0,,"M"'):
            p = Project(self, formats={"B2": fmt})
            _, out, pair, _ = self.one(p, states=5000, unit="USD")
            self.assertEqual(pair["outcome"], "not compared", (fmt, out))

    def test_dates_booleans_and_text_compare_by_their_type(self):
        for column, states, expected in (("C", True, "agrees"), ("C", False, "conflicts"), ("A", "00123", "agrees"),
                                         ("A", "123", "conflicts"), ("D", datetime.date(2026, 3, 1), "agrees"),
                                         ("D", datetime.date(2026, 3, 2), "conflicts"),
                                         ("D", datetime.datetime(2026, 3, 1), "not compared")):
            _, out, pair, _ = self.one(column=column, states=states)
            self.assertEqual(pair["outcome"], expected, (column, states, out))

    def test_a_number_of_any_size_is_compared(self):
        _, out, pair, _ = self.one(states=10 ** 400, unit="USD")
        self.assertEqual(pair["outcome"], "conflicts", out)

    def test_a_time_with_a_zone_is_not_compared_with_one_without(self):
        zoned = '<row r="2"><c r="A2" t="inlineStr"><is><t>00123</t></is></c>' \
                '<c r="D2" t="d"><v>2026-03-01T06:00:00Z</v></c></row>'
        utc = datetime.timezone.utc
        for states, expected in ((datetime.datetime(2026, 3, 1, 6), "not compared"),
                                 (datetime.datetime(2026, 3, 1, 6, tzinfo=utc), "agrees"),
                                 (datetime.datetime(2026, 3, 1, 7, tzinfo=utc), "conflicts")):
            p = Project(self)
            memo = p.sources.pop()
            p.sources.clear()
            p.raw(zoned)
            p.sources.append(memo)
            _, out, pair, _ = self.one(p, column="D", states=states)
            self.assertEqual(pair["outcome"], expected, (states, out))

    # Identifiers.

    def test_leading_zeros_are_part_of_an_identifier(self):
        code, out, pair, _ = self.one(record="123", states=5000, unit="USD")
        self.assertEqual((code, pair["outcome"], pair["workbook"]["cells"]), (1, "missing", []), out)

    def test_an_ambiguous_identifier_shows_every_row_and_joins_none(self):
        rows = [*tw.ROWS, ("00123", 7000, True, None, 1, "again")]
        code, out, pair, report = self.one(Project(self, rows=rows), states=5000, unit="USD")
        self.assertEqual((code, pair["outcome"]), (1, "held"), out)
        self.assertEqual([(c["cell"], c["value"]) for c in pair["workbook"]["cells"]], [("B2", 5000), ("B5", 7000)])
        self.assertTrue(any("B2 and B5" in line for line in report["to_review"]), report["to_review"])

    def test_a_link_must_cite_a_candidate_the_extraction_report_holds(self):
        p = Project(self)
        p.candidates(FIRST)
        code, out, _ = p.link(text=SECOND, record="00456").reconcile()
        self.assertEqual(code, 2, out)
        self.assertIn("link 1", out)
        self.assertNotIn("nine thousand", out)

    def test_a_link_whose_words_are_not_the_clauses_is_refused(self):
        p = Project(self).link()
        p.links[0]["text"] = FIRST.replace("five", "nine")
        code, out, _ = p.reconcile()
        self.assertEqual(code, 2, out)
        self.assertIn("link 1", out)

    def test_one_link_given_twice_is_refused(self):
        code, out, _ = Project(self).link(states=1).link(states=2).reconcile()
        self.assertEqual(code, 2, out)
        self.assertIn("link 2", out)

    # Protected and restricted material.

    def test_a_protected_column_is_denied_without_its_letter_name_or_value(self):
        p = Project(self)
        code, out, pair, _ = self.one(p, column="E", states=91000, unit="USD")
        self.assertEqual((code, pair["outcome"], pair["workbook"]["cells"]), (1, "denied", []), out)
        self.assertIsNone(pair["reading"])
        for hidden in ("91000", "salary", '"E"', "E2"):
            self.assertNotIn(hidden, p.written)
            self.assertNotIn(hidden, out)

    def test_a_denied_column_is_denied_whether_or_not_the_record_exists_or_the_profile_lists_it(self):
        for record, columns in (("99999", tw.COLUMNS), ("00123", tw.COLUMNS[:4])):
            p = Project(self)
            p.profile(columns=columns)
            code, out, pair, _ = self.one(p, record=record, column="E")
            self.assertEqual((code, pair["outcome"]), (1, "denied"), out)

    def test_a_formula_beside_a_protected_column_is_no_value(self):
        p = Project(self, formulas={"B2": "=E2"})
        code, out, pair, _ = self.one(p, states=5000, unit="USD")
        self.assertEqual((code, pair["outcome"]), (1, "no value"), out)
        self.assertEqual(pair["workbook"]["cells"][0]["type"], "withheld")
        self.assertNotIn("=E2", p.written + out)

    def test_restricted_sources_are_refused(self):
        for k in (0, 1):
            p = Project(self).link()
            p.candidates()
            p.sources[k]["access"] = "restricted"
            code, out, _ = p.reconcile()
            self.assertEqual(code, 2, out)
            self.assertNotIn("limits.xlsx", out)
            self.assertFalse((p.dir / "reconciled.json").exists())

    def test_a_clause_restricted_since_it_was_extracted_is_refused(self):
        p = Project(self).link()
        p.candidates()
        p.sources[1]["restricted_lines"] = [[3, 3]]
        code, out, _ = p.reconcile()
        self.assertEqual(code, 2, out)
        self.assertNotIn("five thousand", out)

    def test_another_sources_restricted_words_are_refused_and_a_person_is_asked_to_check(self):
        p = Project(self)
        p.document("S9", "board.md", tw.SECRET + "\n", access="restricted")
        code, out, pair, report = self.one(p, states=5000, unit="USD")
        self.assertEqual((code, pair["outcome"]), (1, "agrees"), out)
        self.assertTrue(any("must check this report" in line for line in report["to_review"]))
        p = Project(self)
        p.document("S9", "board.md", tw.SECRET + "\n", access="restricted")
        code, out, _ = p.link(record=tw.SECRET).reconcile()
        self.assertEqual(code, 2, out)
        self.assertNotIn("chairman", out)

    # Versions.

    def test_a_list_reviewed_against_another_version_is_refused(self):
        for pin in ("document_sha256", "workbook_sha256", "profile_sha256"):
            code, out, _ = Project(self).link().reconcile(**{pin: "0" * 64})
            self.assertEqual(code, 2, out)
            self.assertIn("reviewed against another version", out)

    def test_a_changed_file_is_refused(self):
        for name in ("limits.xlsx", "memo.md"):
            p = Project(self).link()
            p.candidates()
            with open(p.dir / name, "ab") as f:
                f.write(b"\n")
            code, out, _ = p.reconcile()
            self.assertEqual(code, 2, out)

    def test_an_extraction_report_of_another_version_is_refused(self):
        p = Project(self).link()
        path = p.candidates()
        path.write_text(path.read_text().replace(p.sources[1]["sha256"], "0" * 64))
        code, out, _ = p.reconcile()
        self.assertEqual(code, 2, out)

    def test_an_edited_extraction_report_is_refused(self):
        p = Project(self).link()
        path = p.candidates()
        path.write_text(path.read_text().replace("five thousand", "four thousand"))
        code, out, _ = p.reconcile()
        self.assertEqual(code, 2, out)
        self.assertNotIn("four thousand", out)

    def test_the_place_of_a_clause_is_worked_out_again(self):
        p = Project(self).link(states=5000, unit="USD")
        path = p.candidates()
        path.write_text(path.read_text().replace('"lines": [3, 3]', '"lines": [88, 99]'))
        _, out, report = p.reconcile()
        self.assertEqual(report["pairs"][0]["document"]["lines"], [3, 3], out)

    # Running again.

    def test_running_again_adds_nothing(self):
        p = Project(self).link(states=4000, unit="USD")
        p.reconcile("one.json")
        first = p.written
        p.reconcile("two.json")
        self.assertEqual(first, p.written)
        code, out, report = p.reconcile("three.json", previous="one.json")
        self.assertEqual((code, len(report["pairs"]), report["pairs"][0]["since_previous"]), (1, 1, "unchanged"), out)

    def test_a_changed_account_points_to_the_earlier_one_and_leaves_it(self):
        p = Project(self).link(states=5000, unit="USD")
        p.reconcile("one.json")
        first = p.written
        p.set_workbook(rows=[tw.ROWS[0], ("00123", 6000, True, None, 1, "raised")])
        code, out, report = p.reconcile("two.json", previous="one.json")
        pair = report["pairs"][0]
        self.assertEqual((code, pair["outcome"], pair["since_previous"], pair["earlier"]),
                         (1, "conflicts", "changed", [1]), out)
        self.assertEqual(report["previous"], {"sha256": tw.sha(first.encode())})
        self.assertTrue(any("pair 1" in line and "earlier" in line for line in report["to_review"]))
        self.assertEqual((p.dir / "one.json").read_text(), first)

    def test_an_earlier_pair_that_still_stands_is_not_taken_for_a_changed_one(self):
        p = Project(self).link(states=5000, unit="USD").link(text=SECOND, states=5000, unit="USD")
        p.reconcile("one.json")
        p.links[1]["states"] = 9000
        _, out, report = p.reconcile("two.json", previous="one.json")
        self.assertEqual([(e["since_previous"], e["earlier"]) for e in report["pairs"]],
                         [("unchanged", [1]), ("changed", [2])], out)

    def test_a_pair_that_is_gone_is_reported_and_a_new_one_is_new(self):
        p = Project(self).link(states=5000, unit="USD")
        p.reconcile("one.json")
        p.links.clear()
        code, out, report = p.link(text=SECOND, record="00456").reconcile("two.json", previous="one.json")
        self.assertEqual(report["pairs"][0]["since_previous"], "new", out)
        self.assertTrue(any("not in this one" in line for line in report["to_review"]), out)

    def test_nothing_from_the_previous_report_is_shown(self):
        # Its cells may be protected since.
        p = Project(self, protected=())
        p.link(column="E", states=91000, unit="USD").reconcile("one.json")
        self.assertIn("91000", p.written)
        p.sources[0]["protected_columns"] = ["E"]
        code, out, report = p.reconcile("two.json", previous="one.json")
        self.assertEqual((code, report["pairs"][0]["outcome"]), (1, "denied"), out)
        for hidden in ("91000", "salary", "E2"):
            self.assertNotIn(hidden, p.written + out)

    def test_a_previous_report_of_another_kind_is_refused(self):
        p = Project(self).link()
        for body in ("[]", "{", '{"reconciliation": "ontology-reconciliation/1"}', '{"pairs": []}',
                     '{"reconciliation": "ontology-reconciliation/1", "pairs": [{"document": 5}]}'):
            p.file("old.json", body)
            code, out, _ = p.reconcile(previous="old.json")
            self.assertEqual(code, 2, (body, out))

    # Inputs and outputs.

    def test_an_existing_report_is_never_replaced(self):
        p = Project(self).link()
        p.file("reconciled.json", "mine")
        code, out, _ = p.reconcile()
        self.assertEqual((code, (p.dir / "reconciled.json").read_text()), (2, "mine"), out)

    def test_an_identifier_list_that_is_not_clear_is_refused(self):
        for link in ({"unit": "USD"}, {"states": float("nan")}, {"states": [1]}, {"states": ""}, {"column": "b"},
                     {"column": "F"}, {"record": ""}, {"chars": [5, 2]}, {"chars": [0, True]}, {"outcome": "agrees"}):
            code, out, _ = Project(self).link(**{k: v for k, v in link.items() if k != "chars"}) \
                .with_chars(link.get("chars")).reconcile()
            self.assertEqual(code, 2, (link, out))
        for changed in ({}, {"identifiers": "ontology-identifiers/2"}):
            p = Project(self)
            code, out, _ = (p.link() if changed else p).reconcile(**changed)
            self.assertEqual(code, 2, out)

    def test_the_template_is_a_list_the_tool_accepts(self):
        p = Project(self).link()
        p.candidates()
        text = (HERE.parent / "templates" / "identifiers.toml").read_text(encoding="utf-8")
        for pin in ("document", "workbook", "profile"):
            line = next(x for x in p.identifiers().read_text().splitlines() if x.startswith(pin))
            text = re.sub(rf"{pin}_sha256 = '0+'", line, text)
        filled = p.file("filled.toml", text)
        code, out = reconcile.run(p.write_sources(), p.dir / "candidates.json", p.dir / "profile.toml", filled,
                                  p.dir / "out.json")
        self.assertEqual(json.loads((p.dir / "out.json").read_text())["pairs"][0]["outcome"], "agrees", out)

    def test_a_clause_with_two_labels_is_one_account(self):
        p = Project(self).link()
        path = p.candidates(FIRST, FIRST)
        data = json.loads(path.read_text())
        data["items"][1]["label"] = "term"
        path.write_text(json.dumps(data))
        _, out, report = p.reconcile()
        self.assertEqual((len(report["pairs"]), report["pairs"][0]["document"]["labels"]), (1, ["claim", "term"]), out)

    def test_what_the_workbook_leaves_to_settle_is_carried(self):
        p = Project(self, formats={"B2": "000000"})
        _, out, _, report = self.one(p, states=5000, unit="USD")
        self.assertTrue(any("leading zeros" in line for line in report["to_review"]), out)


class WithoutOpenpyxl(unittest.TestCase):
    def test_a_missing_openpyxl_is_reported_and_compares_nothing(self):
        p = tw.Project(self)
        with zipfile.ZipFile(p.dir / "limits.xlsx", "w") as z:
            z.writestr("xl/workbook.xml", "not opened without openpyxl")
        p.entry("W1", "limits.xlsx", "workbook")
        p.document("S1", "memo.md", MEMO)
        p.__class__, p.links = Project, []
        code, out, report = p.link(states=5000, unit="USD").reconcile(env={"BLOCK_OPENPYXL": "1"})
        self.assertEqual((code, report["intake"], report["pairs"]), (3, "skipped", []), out)
        self.assertIn("by hand", out)


@TOGETHER
class FromBothTools(unittest.TestCase):
    def test_a_spacy_candidate_joins_a_cell(self):
        p = Project(self)
        p.file("patterns.toml", 'patterns = "ontology-patterns/1"\nlanguage = "en"\napproved_by = "credit steward"\n'
                                '\n[[pattern]]\nid = "LIMIT"\nlabel = "claim"\nphrase = "limit for account"\n')
        code, out = extract.run(p.write_sources(), p.dir / "patterns.toml", "S1", p.dir / "candidates.json")
        self.assertEqual(code, 1, out)   # the protected column is noted for a person to check
        code, out, report = p.link(states=4000, unit="USD").reconcile()
        self.assertEqual((code, report["pairs"][0]["outcome"]), (1, "conflicts"), out)


# The outcome of a pair, over every combination of its facts.

def outcome_rule(denied: bool, rows: int, has_value: bool, comparable: bool, equal: bool) -> str:
    """Agreement and conflict need one row, a value and a comparison; a denied column says nothing else.

    pre: rows >= 0
    post: (__return__ == "denied") == denied
    post: __return__ not in ("agrees", "conflicts") or (rows == 1 and has_value and comparable)
    post: __return__ != "agrees" or equal
    post: __return__ != "conflicts" or not equal
    post: denied or (__return__ == "held") == (rows > 1)
    post: denied or (__return__ == "missing") == (rows == 0)
    """
    return reconcile.outcome(denied, rows, has_value, comparable, equal)


class Outcome(unittest.TestCase):
    def test_every_combination_keeps_the_rule(self):
        seen = set()
        for denied, rows, value, comparable, equal in itertools.product((False, True), (0, 1, 2), *[(False, True)] * 3):
            got = outcome_rule(denied, rows, value, comparable, equal)
            seen.add(got)
            self.assertEqual(got == "denied", denied)
            if got in ("agrees", "conflicts"):
                self.assertTrue(rows == 1 and value and comparable)
                self.assertEqual(got == "agrees", equal)
        self.assertEqual(seen, set(reconcile.OUTCOMES))


if __name__ == "__main__":
    unittest.main()
