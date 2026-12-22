"""Tests for qualifiers.py through its command line, and for its pure rules. It needs no spaCy: the candidate reports
here are written by hand in the form extract.py gives, and one test makes a real one when spaCy is installed.

Run from this folder: uv run --no-project python -m unittest test_qualifiers
"""
import datetime
import json
import subprocess
import sys
import tomllib
import unittest
from pathlib import Path

import extract as ex
import qualifiers
from test_extract import NEEDS_SPACY, WRAPPER, Project, sha

HERE = Path(__file__).resolve().parent
TEMPLATE = HERE.parent / "templates/cues.toml"
RULE = "A loan above 1 million dollars needs two approvals."


class Desk(Project):
    """A document whose lines the test gives, and the claims it marks: the lines that start with "> "."""

    def __init__(self, case, *lines, name="policy.md", sid="S1", **extra):
        super().__init__(case)
        self.add(*lines, name=name, sid=sid, **extra)
        (self.dir / "cues.toml").write_bytes(TEMPLATE.read_bytes())

    def add(self, *lines, name, sid, end="\n", **extra):
        text = end.join(line.removeprefix("> ") for line in lines) + end
        self.source(sid, name, text, **extra)
        items, at = [], 0
        for n, line in enumerate(lines, 1):
            body = line.removeprefix("> ")
            if body != line:
                b = len(text[:at].encode())
                items.append({"label": "claim", "text": body, "chars": [at, at + len(body)],
                              "bytes": [b, b + len(body.encode())], "lines": [n, n], "patterns": ["p"],
                              "status": "candidate", "n": len(items) + 1})
            at += len(body) + len(end)
        self.file(f"{sid}.json", json.dumps({
            "candidates": ex.CANDIDATES_VERSION, "extraction": "done", "items": items,
            "source": {"id": sid, "sha256": sha(text.encode())}}))

    def tool(self, *args, env=None):
        self.write_sources()
        self.stamp()
        code, out = self.run_tool(*args, env=env)
        self.case.assertNotIn("Traceback", out)
        return code, out

    def stamp(self):
        """Say in each new candidates report what could be read at that moment, as extract.py does."""
        for path in self.dir.glob("S*.json"):
            report = json.loads(path.read_text(encoding="utf-8"))
            if "candidates" in report and "read_sha256" not in report["source"]:
                sources = ex.tc.read_sources(str(self.dir / "sources.toml"))
                source = sources[report["source"]["id"]]
                doc = ex.Text(source)
                report["source"]["read_sha256"] = ex.read_sha256(doc, ex.screened(doc, source, sources)[0])
                path.write_text(json.dumps(report), encoding="utf-8")

    def run_tool(self, *args, env=None):
        r = subprocess.run([sys.executable, "-c", WRAPPER, str(HERE / "qualifiers.py"), *map(str, args)],
                           capture_output=True, text=True, cwd=self.dir,
                           env={"PATH": "/usr/bin:/bin", "PYTHONDONTWRITEBYTECODE": "1", **(env or {})})
        self.case.assertNotIn("NETWORK ATTEMPT", r.stderr)
        return r.returncode, r.stdout + r.stderr

    def read(self, *more, sid="S1", report=None):
        report = report or f"q{len(list(self.dir.iterdir()))}.json"
        more = more or ("--candidates", f"{sid}.json")
        code, out = self.tool("--sources", "sources.toml", "--cues", "cues.toml", "--source", sid, "--report", report,
                              *more)
        path = self.dir / report
        self.case.assertEqual(path.exists(), code != 2, out)
        return code, out, json.loads(path.read_text(encoding="utf-8")) if code != 2 else None

    def compare(self, first, n, second, m, *more):
        return self.tool("--sources", "sources.toml", "--compare", first, n, second, m, *more)

    def claim(self, statement, words, lines, report=None, **more):
        body = f'claim = "ontology-claim/1"\nid = "C1"\nstatement = {json.dumps(statement)}\ndisposition = "open"\n'
        body += f'[[basis]]\nsource = "S1"\nlines = {list(lines)}\nquote = {json.dumps(words)}\n'
        if more:
            body += (f'[exception]\nstatement = {json.dumps(more["exception"])}\n[[exception.basis]]\nsource = "S1"\n'
                     f'lines = {list(lines)}\nquote = {json.dumps(more["quote"])}\n')
        self.file("claim.toml", body)
        return self.read("--claim", "claim.toml", report=report)


class Base(unittest.TestCase):
    def one(self, line, *before):
        """The entry of one claim, alone in its document."""
        _, out, report = Desk(self, *before, f"> {line}").read()
        self.assertIsNotNone(report, out)
        return report["claims"][0]

    def kinds(self, entry):
        return [(q["kind"], q["means"], q["text"]) for q in entry["qualifiers"]]

    def open(self, entry):
        return [(u["what"], u["settled_by"]) for u in entry["unresolved"]]


class Variants(Base):
    def setUp(self):
        self.desk = Desk(self, f"> {RULE}", "> A loan above 1 million dollars does not need two approvals.",
                         f"> Until 31 December 2025, a {RULE[2:]}", f"> {RULE[:-1]}, unless the board waives it.",
                         f"> If the loan is new, a {RULE[2:]}")
        self.code, _, self.report = self.desk.read(report="q.json")

    def differs(self, n, *more):
        return self.desk.compare("q.json", 1, "q.json", n, *more)

    def test_each_variant_keeps_what_limits_it(self):
        self.assertEqual((self.code, [e["reading"] for e in self.report["claims"]]), (0, ["qualified"] * 5))
        self.assertIn("DIFFERS modality: first \"obligation\"; second \"no obligation\"", self.differs(2)[1])
        self.assertIn("DIFFERS date, effective until: first none; second \"2025-12-31\"", self.differs(3)[1])
        self.assertIn("DIFFERS exception: first none; second \"unless the board waives it.\"", self.differs(4)[1])
        self.assertIn("DIFFERS condition: first none; second \"if the loan is new\"", self.differs(5)[1])

    def test_an_expired_variant_is_named_on_a_day(self):
        code, out = self.differs(3, "--on", "2026-01-01")
        self.assertEqual(code, 1)
        self.assertIn("FIRST on 2026-01-01, by its own dates: no dates given", out)
        self.assertIn("SECOND on 2026-01-01, by its own dates: ended", out)
        self.assertIn("SECOND on 2025-12-31, by its own dates: covered", self.differs(3, "--on", "2025-12-31")[1])

    def test_no_difference_is_not_the_same_meaning(self):
        code, out = self.differs(1)
        self.assertEqual(code, 0)
        self.assertIn("does not show that the two mean the same", out)

    def test_exceptions_outside_the_two_claims_are_compared(self):
        desk = Desk(self, "# Rule A", "> A clerk must pay.", "Unless the board waives it.", "", "# Rule B",
                    "> A clerk must pay.", "Unless the director waives it.")
        desk.read(report="q.json")
        out = desk.compare("q.json", 1, "q.json", 2)[1]
        self.assertIn('DIFFERS exception, outside the claim: first "unless the board waives it."; second "unless the '
                      'director waives it."', out)
        self.assertNotIn("No difference", out)
        desk = Desk(self, "# Not for retail customers", "> A clerk must pay.", "# Not for private customers",
                    "> A clerk must pay.")
        desk.read(report="q.json")
        self.assertIn('first "# not for retail customers"; second "# not for private customers"',
                      desk.compare("q.json", 1, "q.json", 2)[1])

    def test_an_effective_date_outside_the_two_claims_is_compared(self):
        old, new = ((f"It takes effect on 1 {month} 2026.", "> The clerk must sign.")
                    for month in ("January", "February"))
        desk = Desk(self, *old)
        desk.add(*new, name="new.md", sid="S2")
        for sid in ("S1", "S2"):
            desk.read(sid=sid, report=f"{sid}-q.json")
        self.assertIn('DIFFERS date, effective from, outside the claim: first "2026-01-01"; second "2026-02-01"',
                      desk.compare("S1-q.json", 1, "S2-q.json", 1)[1])

    def test_effective_dates_that_give_no_period_are_unresolved(self):
        why = ("which period the effective dates give", "a person")
        for line, want in (("from 1 May 2026 until 1 March 2026", [why]), ("from 1 March 2026 until 1 May 2026", []),
                           ("effective 1 March 2026, from 2 March 2026", [why])):
            self.assertEqual(self.open(self.one(f"The clerk must sign {line}.")), want)

    def test_a_date_with_two_roles_covers_no_day(self):
        desk = Desk(self, "> The clerk must sign effective 1 March 2026.")
        cues = TEMPLATE.read_text(encoding="utf-8")
        desk.file("cues.toml", cues.replace("recorded = [", "recorded = ['effective {date}', "))
        desk.read(report="q.json")
        self.assertIn("FIRST on 2026-03-01, by its own dates: unresolved",
                      desk.compare("q.json", 1, "q.json", 1, "--on", "2026-03-01")[1])

    def test_two_versions_in_two_documents_are_compared(self):
        self.desk.add(f"> {RULE[:-1]}, except for a city.", name="new.md", sid="S2")
        self.desk.read(sid="S2", report="new.json")
        self.assertIn("DIFFERS exception", self.desk.compare("q.json", 1, "new.json", 1)[1])

    def test_reports_with_different_cues_say_so(self):
        self.assertNotIn("different cues", self.differs(1)[1])
        cues = self.desk.dir / "cues.toml"
        cues.write_text(cues.read_text(encoding="utf-8").replace("'unless', ", ""), encoding="utf-8")
        self.desk.read(report="fewer.json")
        code, out = self.desk.compare("q.json", 1, "fewer.json", 1)
        self.assertEqual(code, 1)
        self.assertIn("The two reports used different cues files", out)

    def test_a_lost_exception_shows_until_it_is_restored(self):
        whole = f"{RULE[:-1]}, unless the board waives it."
        code, out, _ = self.desk.claim(RULE, RULE[:-1], (4, 4))
        self.assertEqual(code, 1)
        self.assertIn("the claim's own words leave out what its source says in claim 1: exception: \"unless the board "
                      "waives it.\"", out)
        self.assertNotIn("leave out", self.desk.claim(whole, whole, (4, 4))[1])
        self.assertNotIn("leave out", self.desk.claim(RULE, RULE[:-1], (4, 4), exception="The board can waive it.",
                                                      quote="unless the board waives it")[1])

    def test_one_condition_does_not_stand_for_two(self):
        line = "If the vendor is approved, the clerk must pay provided that the invoice is valid."
        desk = Desk(self, f"> {line}", "> A clerk must pay except for a city, unless the board objects.")
        out = desk.claim("If the vendor is approved, the clerk must pay.", line, (1, 1))[1]
        self.assertIn("words give 1 of the 2 here: in claim 1: condition: \"If the vendor is approved\"; "
                      "in claim 1: condition: \"provided that the invoice is valid.\"",
                      out)
        self.assertNotIn("leave out", desk.claim(line, line, (1, 1))[1])
        quote = "A clerk must pay except for a city"
        for exception, lost in (("A city is not paid.", True), ("except for a city, unless the board objects", False)):
            with self.subTest(exception):
                out = desk.claim("A clerk must pay.", quote, (2, 2), exception=exception, quote="unless the board")[1]
                self.assertEqual("give 1 of the 2 here" in out, lost, out)

    def test_conditions_of_two_passages_are_counted_together(self):
        desk = Desk(self, "A clerk must pay if the vendor is approved.", "A clerk must sign if the invoice is valid.")
        both = "A clerk must pay and sign if {}."
        for words, lost in (("the vendor is approved", True), ("the vendor is approved and if it is valid", False)):
            desk.file("claim.toml", 'claim = "ontology-claim/1"\nid = "C1"\ndisposition = "open"\nstatement = '
                      + json.dumps(both.format(words)) + "".join(
                          f'\n[[basis]]\nsource = "S1"\nlines = [{n}, {n}]\nquote = "A clerk must {verb}"'
                          for n, verb in ((1, "pay"), (2, "sign"))))
            self.assertEqual("give 1 of the 2 here" in desk.read("--claim", "claim.toml")[1], lost)

    def test_the_same_condition_in_two_places_counts_twice(self):
        desk = Desk(self, "The clerk must sign if approved.", "The manager must pay if approved.")
        body = 'claim = "ontology-claim/1"\nid = "C1"\ndisposition = "open"\nstatement = "{}"\n' + "".join(
            f'[[basis]]\nsource = "S1"\nlines = [{n}, {n}]\nquote = "{q}"\n'
            for n, q in ((1, "The clerk must sign"), (2, "The manager must pay"), (2, "must pay if approved")))
        for statement, lost in (("The clerk must sign if approved. The manager must pay.", True),
                                ("The clerk must sign if approved. The manager must pay if approved.", False)):
            desk.file("claim.toml", body.format(statement))
            self.assertEqual("give 1 of the 2 here" in desk.read("--claim", "claim.toml")[1], lost)

    def test_the_passage_of_an_exception_adds_what_limits_it(self):
        desk = Desk(self, "A clerk must pay except for a city.", "If it is late, it does not apply to a school.")
        basis = 'source = "S1"\nlines = [{0}, {0}]\nquote = "{1}"\n'
        body = 'claim = "ontology-claim/1"\nid = "C1"\ndisposition = "open"\n'
        body += 'statement = "A clerk must pay."\n[[basis]]\n'
        body += basis.format(1, "A clerk must pay") + '[exception]\nstatement = "Not a school."\n[[exception.basis]]\n'
        body += basis.format(2, "does not apply to a school")
        desk.file("claim.toml", body)
        out = desk.read("--claim", "claim.toml")[1]
        self.assertIn("give 1 of the 2 here: in claim 1: exception: \"except for a city.\"; in claim 2: "
                      "exception: \"does not apply to a school.\"", out)
        self.assertIn("claim 2: condition: \"If it is late\"", out)

    def test_an_exception_that_ends_keeps_its_end(self):
        desk = Desk(self, "The clerk must charge the fee.", "", "The board may waive the fee until 1 March 2026.")
        body = ('claim = "ontology-claim/1"\nid = "C1"\ndisposition = "open"\nstatement = "The clerk must charge the '
                'fee."\n[[basis]]\nsource = "S1"\nlines = [1, 1]\nquote = "The clerk must charge the fee"\n'
                '[exception]\nstatement = "The board may waive the fee{}."\n[[exception.basis]]\n'
                'source = "S1"\nlines = [3, 3]\nquote = "The board may waive the fee"\n')
        for more, lost in (("", True), (" until 1 March 2026", False)):
            desk.file("claim.toml", body.format(more))
            self.assertEqual('leave out what its source says in claim 2: date, effective until: "2026-03-01"'
                             in desk.read("--claim", "claim.toml")[1], lost)

    def test_a_conditional_statement_does_not_become_a_policy(self):
        for lost, n in (("condition: \"If the loan is new\"", 5), ("date, effective until: \"2025-12-31\"", 3),
                        ("modality: \"no obligation\"", 2)):
            with self.subTest(lost):
                quote = self.report["claims"][n - 1]["text"]
                self.assertIn(f"in claim 1: {lost}", self.desk.claim(RULE, quote, (n, n))[1])
        self.assertIn("threshold: \"above 1 million dollars\"",
                      self.desk.claim("A loan above 2 million dollars needs two approvals.", RULE, (1, 1))[1])


class Places(Base):
    def test_each_qualifier_is_at_its_place_in_the_file(self):
        for end in ("\n", "\r\n", "\r"):
            with self.subTest(repr(end)):
                desk = Desk(self, "Le cafe\u0301 \U0001f600 opens.", "", "> The cafe\u0301 board must not lend above 5 "
                            "EUR, unless the café agrees.", name="p.md", end=end, sid="S1")
                raw = (desk.dir / "p.md").read_bytes()
                report = desk.read()[2]
                places = [p for e in report["claims"] for q in e["qualifiers"] for p in (q, q.get("clause"), e) if p]
                self.assertEqual(len(report["claims"][0]["qualifiers"]), 3)
                for p in places:
                    self.assertEqual(raw[p["bytes"][0]:p["bytes"][1]].decode(), p["text"])
                    self.assertEqual(raw.decode()[p["chars"][0]:p["chars"][1]], p["text"])
                    self.assertEqual(p["lines"], [3, 3])

    def test_a_cue_with_a_combining_mark_matches_either_form(self):
        desk = Desk(self, "> Sauf si la dette est paye\u0301e, il doit payer.")
        cues = TEMPLATE.read_text(encoding="utf-8").replace("'unless',", "'payée',")
        (desk.dir / "cues.toml").write_text(cues, encoding="utf-8")
        self.assertEqual(self.kinds(desk.read()[2]["claims"][0])[0], ("exception", None, "paye\u0301e"))

    def test_the_whole_sentence_around_a_shortened_quotation_is_read(self):
        desk = Desk(self, "Loans are large. A loan needs two", "approvals, unless the board waives it. Fees apply.")
        report = desk.claim("A loan needs two approvals.", "A loan needs two approvals", (1, 2))[2]
        self.assertEqual(report["claims"][0]["text"], "A loan needs two\napprovals, unless the board waives it.")

    def test_each_sentence_of_a_quotation_is_read_alone(self):
        text = "The clerk must sign if approved. The manager must file."
        desk = Desk(self, f"> {text}")
        body = f'claim = "ontology-claim/1"\nid = "C1"\ndisposition = "open"\nstatement = "{text}"\n' + "".join(
            f'[[basis]]\nsource = "S1"\nlines = [1, 1]\nquote = "{q}"\n' for q in (text, "sign if approved"))
        desk.file("claim.toml", body)
        code, out, report = desk.read("--claim", "claim.toml")
        self.assertEqual((code, [e["text"] for e in report["claims"]]),
                         (0, ["The clerk must sign if approved.", "The manager must file."]), out)
        whole = desk.read()[2]["claims"][0]   # a candidate of two sentences
        self.assertEqual([q["clause"]["text"] for q in whole["qualifiers"] if "clause" in q], ["if approved."])
        dated = "The clerk must sign until 31 Jan. 2026 if approved."
        report = Desk(self, dated).claim("It is so.", "must sign", (1, 1))[2]
        self.assertEqual(report["claims"][0]["text"], dated)

    def test_a_quotation_is_found_as_whole_words(self):
        desk = Desk(self, "The clerk must repay the loan unless approved. The clerk must pay the fee.")
        out, report = desk.claim("The clerk must pay the fee.", "pay", (1, 1))[1:]
        self.assertEqual([e["text"] for e in report["claims"]], ["The clerk must pay the fee."])
        self.assertNotIn("leave out", out)

    def test_a_quotation_that_is_not_there_is_not_read(self):
        code, out, report = Desk(self, RULE, "Other.").claim(RULE, RULE, (2, 2))
        self.assertEqual((code, report["claims"]), (1, []))
        self.assertIn("passage 1 of the claim was not read", out)


    def test_a_quotation_that_fits_two_sentences_reads_both(self):
        quote = "The manager must approve the order"
        desk = Desk(self, f"{quote}. {quote} above 500 dollars.", f"{quote}.")
        code, out, report = desk.claim(f"{quote}.", quote, (1, 1))
        self.assertEqual([e["reading"] for e in report["claims"]], ["no limit found", "qualified"])
        self.assertEqual(code, 1)
        self.assertIn("passage 1 of the claim fits 2 places in its lines, and each was read; a person says", out)
        self.assertIn("in claim 2: threshold: \"above 500 dollars\"", out)
        self.assertNotIn("sentences in its lines", desk.claim(f"{quote}.", quote, (2, 2))[1])
        same = Desk(self, "It must pay if it must pay.")
        self.assertNotIn("sentences in its lines", same.claim("It must pay.", "must pay", (1, 1))[1])


class Dates(Base):
    def day(self, text):
        q = next(q for q in self.one(f"It must hold until {text}.")["qualifiers"] if q["kind"] == "date")
        return q["day"] or q["unresolved"][0]["what"]

    def test_a_date_that_names_one_day_is_read(self):
        for text in ("2026-01-31", "31 January 2026", "January 31, 2026", "31st of January 2026", "31 Jan. 2026",
                     "31/01/2026", "01/31/2026", "31.1.2026"):
            with self.subTest(text):
                self.assertEqual(self.day(text), "2026-01-31")
        self.assertEqual(self.day("4/4/2026"), "2026-04-04")
        self.assertEqual(self.day("1 May 2026"), "2026-05-01")

    def test_any_other_date_stays_unresolved(self):
        for text, why in (("03/04/2026", "it names two possible days"), ("31/01/26", "its year has two digits"),
                          ("31 January", "it names no year"), ("January 2026", "it names no single day"),
                          ("2026", "it names no single day"), ("2026-02-30", "there is no such day"),
                          ("30 February 2026", "there is no such day"), ("45/45/2026", "there is no such day")):
            with self.subTest(text):
                self.assertEqual(self.day(text), f"a date: {why}")

    def test_a_month_or_a_day_alone_keeps_its_role_and_is_unresolved(self):
        for line, means, why in (
                ("Payments are allowed until March.", "effective until", "a date: it names no year"),
                ("The new policy is effective March.", "effective from", "a date: it names no year"),
                ("Payments are permitted until 3/4.", "effective until", "a date that cannot be read: 3/4"),
                ("It must hold from Q1.", "effective from", "a date that cannot be read: Q1"),
                ("It must hold until 31.4.", "effective until", "a date that cannot be read: 31.4")):
            with self.subTest(line):
                entry = self.one(line)
                self.assertEqual([(q["means"], q["day"]) for q in entry["qualifiers"] if q["kind"] == "date"],
                                 [(means, None)])
                self.assertIn((why, "a person"), self.open(entry))
        self.assertEqual(self.kinds(self.one("The clerk may march.")), [("modality", "permission", "may")])
        self.assertIn(("a date whose role no cue gives", "a person"), self.open(self.one("It must stop in March.")))
        for line in ("It must hold from 2.5 percent.", "It must rise from $500 to $700.", "It must rise from 5 days."):
            self.assertNotIn("date", [q["kind"] for q in self.one(line)["qualifiers"]])

    def test_a_number_before_may_is_no_date(self):
        for line in ("A card above US$20 may stop.", "A card above 1,000.50 EUR may stop.", "A fee of 20 may stop."):
            self.assertIn(("modality", "permission", "may"), self.kinds(self.one(line)))
        for text in ("31 march 2026", "march 31, 2026", "31 MARCH 2026"):
            self.assertEqual(self.day(text), "2026-03-31")
        self.assertEqual(self.day("31 march"), "a date: it names no year")
        self.assertEqual(self.kinds(self.one("It must stop on 31 March."))[1], ("date", None, "31 March."))

    def test_four_times_are_kept_apart(self):
        entry = self.one("It must hold from 1 March 2026 until 1 May 2026, issued on 2 March 2026 and received on 4 "
                         "March 2026.")
        self.assertEqual([(q["means"], q["day"]) for q in entry["qualifiers"] if q["kind"] == "date"], [
            ("effective from", "2026-03-01"), ("effective until", "2026-05-01"), ("recorded", "2026-03-02"),
            ("available", "2026-03-04")])

    def test_a_date_without_a_role_or_a_day_is_unresolved(self):
        self.assertEqual(self.open(self.one("On 1 March 2026 it must stop.")),
                         [("a date whose role no cue gives", "a person")])
        self.assertEqual(self.open(self.one("It must stop next month.")), [("a time that names no day", "a person")])

    def test_an_effective_date_outside_every_claim_is_listed_once(self):
        desk = Desk(self, "# Policy", "It takes effect on 1 January 2026.", "", "## Loans", f"> {RULE}",
                    "> A small loan needs one approval.")
        _, out, report = desk.read(report="q.json")
        self.assertEqual(out.count("effective from, stands apart from the claims"), 1)
        self.assertEqual([e["reading"] for e in report["claims"]], ["qualified", "no limit found"])
        near = Desk(self, "# Loans", "It takes effect on 1 January 2026.", "", "> A small loan needs one approval.")
        self.assertEqual(near.read()[2]["claims"][0]["reading"], "no limit found")
        self.assertIn("no dates given; an effective date outside the claim may change this",
                      desk.compare("q.json", 1, "q.json", 2, "--on", "2026-01-01")[1])


class Reach(Base):
    """What the words alone show, and what needs a parser or a person."""

    def test_a_negation_that_no_longer_cue_explains_needs_a_parser(self):
        entry = self.one("A loan not secured by land needs one approval.")
        self.assertEqual((entry["reading"], self.open(entry)),
                         ("unresolved", [("what the negation reaches", "a trained parser, or a person")]))
        self.assertEqual(self.kinds(self.one("A clerk must not sign.")), [("modality", "prohibition", "must not")])

    def test_a_longer_cue_counts_once_and_shows_what_is_inside(self):
        q = self.one("It shall hold for not more than 5 days.")["qualifiers"][1]
        self.assertEqual((q["means"], q["amount"], q["inside"]), ("at most", "5 days", ["not", "more than 5 days"]))

    def test_the_end_of_a_clause_is_given_only_when_the_words_show_it(self):
        def ends(line):
            e = self.one(line)
            return [q["clause"]["text"] for q in e["qualifiers"] if "clause" in q], [w for w, _ in self.open(e)]
        self.assertEqual(ends("If it is new, it needs one approval."), (["If it is new"], []))
        self.assertEqual(ends("It needs one approval if it is new."), (["if it is new."], []))
        self.assertEqual(ends("If it is new, big or odd, it needs one approval.")[1],
                         ["where the condition ends", "which statement the condition limits"])
        self.assertEqual(ends("If it is new it needs one approval.")[1], ["where the condition ends"])
        self.assertEqual(ends("If it is new, it needs one approval, unless it is small."),
                         (["If it is new", "unless it is small."], []))
        self.assertEqual(ends("If it starts on March 15, 2026, it needs one approval.")[0],
                         ["If it starts on March 15, 2026"])
        self.assertEqual(ends("It needs one approval, unless it is small, and a form.")[0],
                         ["unless it is small, and a form."])
        for line, what in (("It needs one approval, unless it is small, and a form.", "exception"),
                           ("It needs one approval if it is new unless it is small.", "condition"),
                           ("If it is new, unless it is small, it needs one approval.", "condition")):
            self.assertIn(f"where the {what} ends", ends(line)[1])

    def test_an_exception_after_two_statements_is_unresolved(self):
        for line in ("A loan needs two approvals and a card must have one, unless the board waives it.",
                     "A loan has two approvals; a card needs one unless the board waives it."):
            with self.subTest(line):
                self.assertIn(("which statement the exception limits", "a trained parser, or a person"),
                              self.open(self.one(line)))

    def test_a_joining_word_leaves_the_end_and_the_reach_open(self):
        end, reach = "where the {} ends", "which statement the {} limits"
        for line, kind, want in (
                ("The clerk must sign if approved and submit the form.", "condition", [end]),
                ("The clerk may approve and the manager signs unless the account is blocked.", "exception", [reach]),
                ("If it is new or big, the clerk must sign.", "condition", []),
                ("The clerk must sign for 500 dollars or more unless it is small.", "exception", []),
                ("If it is new, the clerk must sign and file it.", "condition", [reach]),
                ("The clerk must sign, the manager approves if it is valid.", "condition", [reach]),
                ("The clerk must sign (in ink) if it is valid.", "condition", [reach]),
                ("The clerk must sign if it is valid \u2013 in ink.", "condition", [end]),
                ("The clerk must sign if approved\u2013the manager files.", "condition", [end]),
                ("The clerk must sign if approved--the manager files.", "condition", [end]),
                ("The clerk must sign if it is self-employed.", "condition", []),
                ("From 1 May 2026, the clerk must sign if it is valid.", "condition", []),
                ("The clerk must sign from 1 May 2026, the manager approves if it is valid.", "condition", [reach]),
                ("If it is new or big, the clerk must sign, unless it is small.", "exception", [])):
            with self.subTest(line):
                self.assertEqual([w for w, _ in self.open(self.one(line))], [w.format(kind) for w in want])

    def test_an_exception_that_is_itself_a_claim_limits_its_neighbours(self):
        desk = Desk(self, "# Payments", "> The clerk must pay the invoice.",
                    "> This rule does not apply to vendors who need emergency approval.", "", "# Cards",
                    "> A card needs one approval.", "> A card must be new, unless it is small.",
                    "> This does not apply to a city.")
        _, out, report = desk.read()
        self.assertEqual([(e["reading"], e["near"]) for e in report["claims"]],
                         [("unresolved", [1]), ("qualified", []), ("unresolved", [2]), ("unresolved", [2]),
                          ("qualified", [])])
        self.assertNotIn("stands apart", out)
        alone = Desk(self, "> This does not apply to a city.").read()
        self.assertEqual((alone[0], alone[2]["outside"]), (0, []))

    def test_an_effective_date_that_is_itself_a_claim_is_listed(self):
        desk = Desk(self, "> It takes effect on 1 January 2026.", f"> {RULE}", "> It must end from 1 May 2026.")
        _, out, report = desk.read(report="q.json")
        self.assertEqual([q["day"] for q in report["outside"]], ["2026-01-01"])
        for n, says in ((1, False), (2, True)):
            out = desk.compare("q.json", n, "q.json", n, "--on", "2026-01-01")[1]
            self.assertEqual("an effective date outside the claim may change this" in out, says)

    def test_two_different_forces_are_unresolved(self):
        self.assertIn(("which of these the claim states", "a trained parser, or a person"),
                      self.open(self.one("A clerk may sign and a manager must check.")))

    def test_an_exception_in_the_next_sentence_is_unresolved(self):
        desk = Desk(self, "## Loans", f"> {RULE}", "This does not apply to a city.", "", "## Cards",
                    "> A card needs one approval.")
        _, out, report = desk.read()
        first, second = report["claims"]
        self.assertEqual((first["reading"], first["near"]), ("unresolved", [1]))
        self.assertNotIn("stands apart from the claims", out)
        self.assertEqual(second["reading"], "no limit found")
        self.assertEqual(report["outside"][0]["sentence"]["text"], "This does not apply to a city.")
        self.assertIn("whether this exception outside the claim (outside 1) limits it; settled by a person", out)

    def test_a_limit_in_a_section_without_claims_is_listed(self):
        code, out, _ = Desk(self, "# Scope", "This does not apply to a city.", "", "# Loans", "> A card needs one "
                            "approval.").read()
        self.assertEqual(code, 1)
        self.assertIn("(lines 2-2), exception, stands apart from the claims; a person says which ones it limits", out)

    def test_a_heading_limits_the_claims_under_it(self):
        desk = Desk(self, "# Loans above 5 million dollars", "## Approvals", "> A loan needs two approvals.", "# Cards",
                    "> A card needs one approval.")
        first, second = desk.read()[2]["claims"]
        self.assertEqual((first["reading"], first["headings"]),
                         ("unresolved", ["# Loans above 5 million dollars", "## Approvals"]))
        self.assertEqual((second["reading"], second["headings"]), ("no limit found", ["# Cards"]))
        desk = Desk(self, "> # Invoices must be paid unless the board waives them", "> A clerk must approve it.")
        first, second = desk.read()[2]["claims"]
        self.assertEqual((first["near"], second["near"], second["reading"]), ([], [1], "unresolved"))
        for heading in ("> # Not for retail customers", "# Loans of 5 million dollars",
                        "# Retail customers never need a form"):
            entry = Desk(self, heading, "> A clerk must approve it.").read()[2]["claims"][-1]
            self.assertEqual((entry["near"], entry["reading"]), ([1], "unresolved"))

    def test_a_sentence_without_a_force_may_say_what_its_neighbours_cover(self):
        for line, near in (("This is not for retail customers.", [1]),
                           ("This covers loans above 5 million dollars.", [1]),
                           ("The clerk must sign with no delay.", [])):
            for mark in ("", "> "):
                with self.subTest(mark + line):
                    entry = Desk(self, "> A clerk must approve it.", mark + line).read()[2]["claims"][0]
                    self.assertEqual(entry["near"], near)
        apart = Desk(self, "# A", "> A clerk must approve it.", "# B", "This is not a form.").read()[2]
        self.assertEqual(apart["outside"], [])

    def test_a_cue_in_two_lists_has_two_readings(self):
        desk = Desk(self, "> A loan needs one approval, unless it is small.")
        cues = TEMPLATE.read_text(encoding="utf-8").replace("condition = ['if',", "condition = ['if', 'unless',")
        (desk.dir / "cues.toml").write_text(cues, encoding="utf-8")
        entry = desk.read()[2]["claims"][0]
        self.assertEqual([w for w, _ in self.open(entry)].count("a cue with two readings"), 2)

    def test_an_amount_keeps_its_words_and_a_missing_part_is_listed(self):
        for line, amount, why in (("above $1,000.50", "$1,000.50", []), ("above 1.000 EUR", "1.000 EUR", []),
                                  ("above 5 %", "5 %", []), ("above 7", "7", ["an amount without a unit"]),
                                  ("above the limit", None, ["a limit without its amount"]),
                                  ("above one million dollars", "one million dollars", []),
                                  ("below -500 dollars", "-500 dollars", []), ("above USD 500", "USD 500", []),
                                  ("above -$500", "-$500", []), ("above $-500", "$-500", []),
                                  ("above USD 500-1000", "USD 500-1000", ["an amount that is not one plain number"]),
                                  ("above five-ten days", "five-ten days", ["an amount that is not one plain number"]),
                                  ("above 5-day", "5-day", []),
                                  ("above 5 10 days", "5 10 days", ["an amount that is not one plain number"]),
                                  ("above 1,000.00.50 dollars", "1,000.00.50 dollars",
                                   ["an amount that is not one plain number"]),
                                  ("above 1.000.000,50 EUR", "1.000.000,50 EUR", []),
                                  ("above 2.5 million dollars", "2.5 million dollars", []),
                                  ("above US$500", None, ["an amount that cannot be read: US$500"]),
                                  ("above 500k", None, ["an amount that cannot be read: 500k"]),
                                  ("above (500) dollars", None, ["an amount that cannot be read: (500"])):
            with self.subTest(line):
                entry = self.one(f"It must stop {line}.")
                self.assertEqual((entry["qualifiers"][1]["amount"], [w for w, _ in self.open(entry)]), (amount, why))

    def test_a_plain_amount_is_no_year(self):
        for text in ("2000 dollars", "$2000", "2000 %"):
            entry = self.one(f"It must pay {text}.")
            self.assertEqual((self.kinds(entry)[1:], entry["qualifiers"][1]["inside"]), ([("amount", None, text)], []))

    def test_another_number_is_another_claim(self):
        desk = Desk(self, "> A loan needs two approvals.", "> A loan needs one approval.", "> Chapter 3 needs a page.")
        code, out, report = desk.read(report="q.json")
        self.assertEqual([[q["amount"] for q in e["qualifiers"] if q["kind"] == "amount"] for e in report["claims"]],
                         [["two approvals"], ["one approval"], []])
        self.assertEqual((code, {e["reading"] for e in report["claims"]}), (0, {"no limit found"}))
        self.assertIn('DIFFERS amount: first "two approvals"; second "one approval"',
                      desk.compare("q.json", 1, "q.json", 2)[1])
        self.assertIn('leave out what its source says in claim 1: amount: "two approvals"', desk.claim(
            "A loan needs one approval.", "A loan needs two approvals", (1, 1))[1])

    def test_a_value_that_the_text_does_not_give_keeps_its_cue(self):
        for line, kind, means, why in (
                ("effective TBD", "date", "effective from", "a date: it names no single day"),
                ("effective immediately", "date", "effective from", "a date: it names no single day"),
                ("above TBD", "threshold", "above", "an amount without a number"),
                ("above USD", "threshold", "above", "an amount without a number")):
            with self.subTest(line):
                entry = self.one(f"The clerk must sign {line}.")
                self.assertEqual(self.kinds(entry)[1:], [(kind, means, line)])
                self.assertEqual(self.open(entry), [(why, "a person")])

    def test_what_stands_beside_a_value_may_belong_to_it(self):
        beside = "what stands beside it may belong to the {}: {}"
        for line, what, more in (
                ("above $500\u2013$1,000", "amount", "\u2013$1,000."), ("above 5 days - 9 days", "amount", "- 9"),
                ("above 500 dollars to 1,000 dollars", "amount", "to 1,000"),
                ("for $500\u20131,000 dollars or more", "amount", "$500\u2013"),
                ("above five dollars to ten dollars", "amount", "to ten"),
                ("between 500 and 1,000 dollars", "amount", "500 and"), ("for two to five days", "amount", "two to"),
                ("between $300 and $400", "amount", "and $400."),
                ("from 1 March 2026/2 March 2026", "date", "/2")):
            with self.subTest(line):
                self.assertIn((beside.format(what, more), "a person"), self.open(self.one(f"It must stop {line}.")))
        for line in ("above 500 dollars.", "from 1 March 2026 until 31 March 2026.", "above 5 days, 3 clerks agree.",
                     "after two sign above 5 days.",
                     "for at least 3 days before 1 May 2026"):
            self.assertNotIn("beside", str(self.open(self.one(f"It must stop {line}"))))

    def test_no_limit_is_not_called_unconditional(self):
        desk = Desk(self, "> A card needs one approval.")
        code, out, report = desk.read()
        self.assertEqual((code, report["claims"][0]["reading"], report["parser"]), (0, "no limit found",
                                                                                "none was run"))
        self.assertIn("No cue does not show that a claim holds without conditions", out)


class Protected(Base):
    SECRET = "The chairman alone signs every secured loan for his own projects unless he is away."

    def test_restricted_lines_are_never_read_or_shown(self):
        desk = Desk(self, "# Loans", f"> {RULE}", "", self.SECRET, restricted_lines=[[4, 4]])
        code, out, report = desk.read()
        self.assertEqual((code, report["outside"], len(report["skipped"])), (0, [], 1))
        self.assertNotIn("chairman", out + json.dumps(report))

    def test_a_line_that_repeats_another_restricted_source_is_withheld(self):
        desk = Desk(self, f"> {RULE}", "", self.SECRET)
        desk.source("S2", "secret.md", self.SECRET + "\n", access="restricted")
        code, out, report = desk.read()
        self.assertEqual((code, report["outside"]), (1, []))
        self.assertNotIn("chairman", out + json.dumps(report))

    def test_a_restricted_source_and_a_restricted_cue_are_refused(self):
        desk = Desk(self, f"> {RULE}", access="restricted")
        self.assertEqual(desk.read()[0], 2)
        desk = Desk(self, f"> {RULE}")
        desk.source("S2", "secret.md", self.SECRET + "\n", access="restricted")
        cues = TEMPLATE.read_text(encoding="utf-8").replace("'unless',", f"{json.dumps(self.SECRET[:-1])},")
        (desk.dir / "cues.toml").write_text(cues, encoding="utf-8")
        code, out, _ = desk.read()
        self.assertEqual((code, "chairman" in out), (2, False), out)
        cues = TEMPLATE.read_text(encoding="utf-8").replace("'the credit policy steward'", json.dumps(self.SECRET))
        (desk.dir / "cues.toml").write_text(cues, encoding="utf-8")
        code, out, _ = desk.read()
        self.assertEqual((code, "chairman" in out), (2, False), out)

    def test_withheld_text_next_to_a_claim_is_mentioned_without_its_place(self):
        lines = ("> A card needs one approval", self.SECRET, "Fees apply.")
        code, out, _ = Desk(self, *lines, restricted_lines=[[2, 2]]).read()
        self.assertEqual(code, 1)
        self.assertIn("TO REVIEW withheld text stands next to a claim that was read, and may limit it", out)
        self.assertNotIn("lines 2", out)
        self.assertNotIn("next to a claim", Desk(self, *lines[:1], "", *lines[1:], restricted_lines=[[3, 3]]).read()[1])

    def test_a_quotation_from_withheld_lines_is_not_read(self):
        code, out, report = Desk(self, RULE, "x", restricted_lines=[[1, 1]]).claim("A claim.", "A loan above", (1, 1))
        self.assertEqual((code, report["claims"]), (1, []), out)
        self.assertNotIn("million", out + json.dumps(report))

    def test_a_claim_is_not_compared_once_its_lines_are_restricted(self):
        desk = Desk(self, f"> {RULE}", "Other.")
        desk.read(report="q.json")
        desk.sources[0]["restricted_lines"] = [[1, 1]]
        code, out = desk.compare("q.json", 1, "q.json", 1)
        self.assertEqual((code, "million" in out), (2, False), out)


    def test_a_report_is_not_compared_once_what_may_be_read_has_changed(self):
        desk = Desk(self, "# Payments", "> The clerk must pay the invoice.", "", "Unless the board waives this.", "",
                    "Fees apply.")
        desk.read(report="open.json")
        self.assertEqual(desk.compare("open.json", 1, "open.json", 1)[0], 1)
        desk.sources[0]["restricted_lines"] = [[4, 4]]
        code, out = desk.compare("open.json", 1, "open.json", 1)
        self.assertEqual((code, "nless" in out), (2, False), out)
        self.assertIn("what may be read of the source has changed since the first report", out)
        code, out, _ = desk.read()
        self.assertIn("what may be read of the source has changed since the candidates report", out)
        report = desk.claim("The clerk must pay the invoice.", "The clerk must pay", (2, 2), report="closed.json")[2]
        self.assertEqual(report["claims"][0]["reading"], "no limit found")
        self.assertEqual(desk.compare("closed.json", 1, "closed.json", 1)[0], 0)
        for lines in ([[6, 6]], []):
            desk.sources[0]["restricted_lines"] = lines
            self.assertEqual(desk.compare("closed.json", 1, "closed.json", 1)[0], 2)


class Input(Base):
    def test_a_cues_file_that_does_not_fit_is_refused(self):
        good = TEMPLATE.read_text(encoding="utf-8")
        for old, new in (("ontology-cues/1'\nlang", "x'\nlang"), ("'en'", "'english'"),
                         ("negation = [", "negation = [' ', "),
                         ("negation = [", "negation = ['...', "), ("'until {date}'", "'until'"),
                         ("'from {date}'", "'from {date} to {date}'"), ("'must',", "'must {amount}',"),
                         ("['May'],", ""), ("['May']", "['June']"), ("['May']", "[]"),
                         ("[threshold]", "[threshold]\nx = ['y']"),
                         ("units = [", "units = 5 #"), ("above = [", "above = 'over' #")):
            with self.subTest(new):
                self.assertIn(old, good)
                desk = Desk(self, f"> {RULE}")
                (desk.dir / "cues.toml").write_text(good.replace(old, new, 1), encoding="utf-8")
                code, out, _ = desk.read()
                self.assertEqual((code, out.count("\n")), (2, 1), out)

    def test_an_edited_or_foreign_report_is_refused(self):
        desk = Desk(self, f"> {RULE}")
        desk.read(report="q.json")
        report = json.loads((desk.dir / "q.json").read_text(encoding="utf-8"))
        report["claims"][0]["qualifiers"] = []
        desk.file("edited.json", json.dumps(report))
        report = json.loads((desk.dir / "q.json").read_text(encoding="utf-8"))
        del report["digest"]
        report["claims"][0]["text"] = "A loan needs nothing."
        desk.file("signed.json", json.dumps({**report, "digest": qualifiers.digest(report)}))
        for name in ("edited.json", "signed.json", "S1.json", "none.json"):
            self.assertEqual(desk.compare("q.json", 1, name, 1)[0], 2)
        self.assertEqual(desk.compare("q.json", 1, "q.json", 9)[0], 2)
        self.assertEqual(desk.compare("q.json", 1, "q.json", 1, "--on", "soon")[0], 2)
        self.assertEqual(desk.compare("q.json", 1, "q.json", 1, "--on", "2026-02-31")[0], 2)
        self.assertEqual(desk.compare("q.json", 1, "q.json", 1, "--on", "20260131")[0], 2)

    def test_a_candidate_that_does_not_replay_is_refused(self):
        desk = Desk(self, f"> {RULE}")
        text = (desk.dir / "S1.json").read_text(encoding="utf-8").replace("needs two", "needs ten")
        (desk.dir / "S1.json").write_text(text, encoding="utf-8")
        self.assertEqual(desk.read()[0], 2)

    def test_candidates_from_before_a_restriction_was_lifted_are_refused(self):
        desk = Desk(self, "> The clerk must sign.", "", "A manager must approve.", restricted_lines=[[3, 3]])
        self.assertEqual(desk.read()[0], 0)
        desk.sources[0]["restricted_lines"] = []
        code, out, _ = desk.read()
        self.assertEqual(code, 2)
        self.assertIn("has changed since the candidates report; run extract.py again", out)
        report = json.loads((desk.dir / "S1.json").read_text(encoding="utf-8"))
        report["source"]["read_sha256"] = None   # a report of an earlier extract.py
        desk.file("S1.json", json.dumps(report))
        self.assertIn("does not say what could be read then", desk.run_tool(
            "--sources", "sources.toml", "--cues", "cues.toml", "--source", "S1", "--candidates", "S1.json",
            "--report", "old.json")[1])

    def test_the_candidates_of_another_source_are_refused(self):
        desk = Desk(self, f"> {RULE}")
        desk.add(f"> {RULE}", name="new.md", sid="S2")
        self.assertEqual(desk.read("--candidates", "S2.json")[0], 2)

    def test_a_document_without_a_claim_says_so(self):
        code, out, _ = Desk(self, RULE).read()
        self.assertEqual(code, 1)
        self.assertIn("no claim was read; this does not show that the source makes none", out)

    def test_a_candidates_report_that_skipped_extraction_reads_no_claim(self):
        desk = Desk(self, RULE)
        text = (desk.dir / "S1.json").read_text(encoding="utf-8").replace("\"done\"", "\"skipped\"")
        (desk.dir / "S1.json").write_text(text, encoding="utf-8")
        code, out, _ = desk.read()
        self.assertEqual(code, 1)
        self.assertIn("extraction was skipped in the candidates report", out)
        (desk.dir / "policy.md").write_text("Another text.\n", encoding="utf-8")
        desk.sources[0]["sha256"] = sha(b"Another text.\n")
        self.assertEqual(desk.read()[0], 2)

    def test_an_existing_report_is_kept_and_a_mode_is_needed(self):
        desk = Desk(self, f"> {RULE}")
        desk.file("mine.json", "mine")
        base = ("--sources", "sources.toml", "--cues", "cues.toml", "--source", "S1", "--report")
        self.assertEqual(desk.tool(*base, "mine.json", "--candidates", "S1.json")[0], 2)
        self.assertEqual((desk.dir / "mine.json").read_text(encoding="utf-8"), "mine")
        self.assertEqual(desk.tool(*base, "new.json")[0], 2)

    def test_the_template_is_sound(self):
        self.assertEqual(tomllib.loads(TEMPLATE.read_text(encoding="utf-8"))["cues"], qualifiers.CUES_VERSION)
        self.assertGreater(len(qualifiers.read_cues(TEMPLATE)["matchers"]), 60)

    @NEEDS_SPACY
    def test_a_real_extraction_is_read(self):
        desk = Desk(self, "# Credit policy", f"{RULE[:-1]}, unless the board waives it.")
        desk.patterns([("claim-needs", "claim", "needs")])
        desk.extract(report="real.json")
        report = desk.read("--candidates", "real.json")[2]
        self.assertEqual(self.kinds(report["claims"][0])[-1], ("exception", None, "unless"))


def days_rule(first: int, second: int, year: int, digits: int) -> list:
    """
    pre: 0 <= first <= 99 and 0 <= second <= 99 and 1 <= year <= 9999 and 0 <= digits <= 4
    post: len(__return__) <= 2
    post: digits == 4 or not __return__
    post: all((m, d) in ((first, second), (second, first)) for m, d in __return__)
    post: len(__return__) < 2 or (first != second and first <= 12 and second <= 12)
    """
    return qualifiers.days(first, second, year, digits)


def reading_rule(unresolved: int, limits: int) -> str:
    """
    pre: unresolved >= 0 and limits >= 0
    post: (__return__ == "no limit found") == (unresolved == 0 and limits == 0)
    post: (__return__ == "unresolved") == (unresolved > 0)
    """
    return qualifiers.reading(unresolved, limits)


class Rules(unittest.TestCase):
    def test_each_pair_of_numbers(self):
        for first in range(0, 35):
            for second in range(0, 35):
                real = set()
                for m, d in ((first, second), (second, first)):
                    try:
                        real.add(datetime.date(2026, m, d))
                    except ValueError:
                        pass
                self.assertEqual({datetime.date(2026, m, d) for m, d in days_rule(first, second, 2026, 4)}, real)

    def test_the_dates_of_a_claim(self):
        a, b = "2026-01-10", "2026-01-20"
        for starts, ends, day, unsure, want in (
                ([a], [b], a, False, "covered"), ([a], [b], b, False, "covered"),
                ([a], [], "2026-01-09", False, "not started"), ([], [b], "2026-01-21", False, "ended"),
                ([], [], a, False, "no dates given"), ([a], [b], a, True, "unresolved"),
                ([a, b], [], b, False, "unresolved"), ([], [a, b], a, False, "unresolved"),
                ([b], [a], a, False, "unresolved")):
            self.assertEqual(qualifiers.coverage(starts, ends, day, unsure), want)
        self.assertEqual(reading_rule(0, 0), "no limit found")


if __name__ == "__main__":
    unittest.main()
