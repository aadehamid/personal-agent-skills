"""Tests for qualifiers.py through its command line, and for its pure rules. It needs no spaCy: the candidate reports
here are written by hand in the form extract.py gives, and one test makes a real one when spaCy is installed.

Run from this folder: uv run --no-project --python=">=3.11" python -m unittest test_qualifiers
"""
import datetime
import json
import re
import subprocess
import sys
import time
import tomllib
import unittest
import unittest.mock
from pathlib import Path

import extract as ex
import qualifiers
from test_extract import NEEDS_SPACY, WRAPPER, Project, sha

HERE = Path(__file__).resolve().parent
TEMPLATE = HERE.parent / "templates/cues.toml"
CUES = TEMPLATE.read_text(encoding="utf-8").replace("# approved_by = ", "approved_by = ", 1)   # as a steward signs it
RULE = "A loan above 1 million dollars needs two approvals."


class Desk(Project):
    """A document whose lines the test gives, and the claims it marks: the lines that start with "> "."""

    def __init__(self, case, *lines, name="policy.md", sid="S1", **extra):
        super().__init__(case)
        self.add(*lines, name=name, sid=sid, **extra)
        self.file("cues.toml", CUES)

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
                path.write_text(json.dumps(report), encoding="utf-8", newline="\n")

    def run_tool(self, *args, env=None):
        tool, args = ("extract.py", args[1:]) if args[0] == "extract.py" else ("qualifiers.py", args)
        r = subprocess.run([sys.executable, "-c", WRAPPER, str(HERE / tool), *map(str, args)],
                           capture_output=True, text=True, cwd=self.dir,
                           env={"PATH": "/usr/bin:/bin", "PYTHONDONTWRITEBYTECODE": "1", **(env or {})}, encoding="utf-8")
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

    def near(self, *lines, claim=1):
        """The reading of one claim, and the sentences with a limit that stand beside it."""
        report = Desk(self, *lines).read()[2]
        entry = report["claims"][claim - 1]
        return entry["reading"], [s["text"] for s in qualifiers.beside(entry, report["sentences"])]


class Variants(Base):
    def setUp(self):
        self.desk = Desk(self, f"> {RULE}", "> A loan above 1 million dollars does not need two approvals.",
                         f"> Until 31 December 2025, a {RULE[2:]}", f"> {RULE[:-1]}, unless the board waives it.",
                         f"> If the loan is new, a {RULE[2:]}")
        self.code, _, self.report = self.desk.read(report="q.json")

    def differs(self, n, *more):
        return self.desk.compare("q.json", 1, "q.json", n, *more)

    def test_the_template_knows_every_number_word_to_twenty_the_tens_and_nobody(self):
        words = ("one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen "
                 "eighteen nineteen twenty thirty forty fifty sixty seventy eighty ninety").split()
        report = Desk(self, *(f"> Volunteers may keep a tool for {w} days." for w in words)).read()[2]
        self.assertEqual([[q["text"] for q in c["qualifiers"] if q["kind"] == "amount"] for c in report["claims"]],
                         [[f"{w} days"] for w in words])
        for line, word in (("Nobody else may borrow one.", "Nobody"), ("No one else may borrow it.", "No one")):
            self.assertIn(("negation", None, word), self.kinds(self.one(line)))

    def test_each_variant_keeps_what_limits_it(self):
        self.assertEqual((self.code, [e["reading"] for e in self.report["claims"]]), (1, ["to confirm"] * 5))
        self.assertIn("DIFFERS modality: first \"obligation\"; second \"no obligation\"", self.differs(2)[1])
        self.assertIn("DIFFERS date, effective until: first none; second \"2025-12-31\"", self.differs(3)[1])
        self.assertIn("DIFFERS exception: first none; second \"unless the board waives it.\"", self.differs(4)[1])
        self.assertIn("DIFFERS condition: first none; second \"if the loan is new, a loan above", self.differs(5)[1])

    def test_an_expired_variant_is_named_on_a_day(self):
        code, out = self.differs(3, "--on", "2026-01-01")
        self.assertEqual(code, 1)
        self.assertIn("FIRST on 2026-01-01, by the dates found in it: no dates found; a person confirms", out)
        self.assertIn("SECOND on 2026-01-01, by the dates found in it: ended", out)
        self.assertIn("SECOND on 2025-12-31, by the dates found in it: inside the dates found",
                      self.differs(3, "--on", "2025-12-31")[1])

    def test_no_difference_is_not_the_same_meaning(self):
        self.assertIn("does not show that the two mean the same", self.differs(1)[1])
        desk = Desk(self, "> The clerk must sign.", "> The clerk must file.",
                    "> It must hold effective 1 March 2026.", "> It must hold effective 1 March 2026 or later.")
        desk.read(report="q.json")
        for n, m in ((1, 2), (3, 4)):
            out = desk.compare("q.json", n, "q.json", m)[1]
            self.assertIn("DIFFERS words: the cues show no difference", out)
            self.assertNotIn("No difference was found", out)
        desk = Desk(self, "> The clerk must sign.", "> The clerk must sign.")
        desk.read(report="q.json")
        self.assertEqual(desk.compare("q.json", 1, "q.json", 2)[0], 0)

    def test_exceptions_outside_the_two_claims_are_compared(self):
        desk = Desk(self, "# Rule A", "> A clerk must pay.", "Unless the board waives it.", "", "# Rule B",
                    "> A clerk must pay.", "Unless the director waives it.")
        desk.read(report="q.json")
        out = desk.compare("q.json", 1, "q.json", 2)[1]
        self.assertIn('DIFFERS beside the claim: first "unless the board waives it."; second "unless the '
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
        self.assertIn('DIFFERS beside the claim: first "it takes effect on 1 january 2026."; second "it takes '
                      'effect on 1 february 2026."', desk.compare("S1-q.json", 1, "S2-q.json", 1)[1])

    def test_limits_of_two_documents_are_compared_wherever_they_stand(self):
        for one, two, says in (
                (("# A", "> The clerk must sign.", "# B", "It expires on 1 May 2026."),
                 ("# A", "> The clerk must sign.", "# B", "It expires on 1 May 2027."),
                 'first "it expires on 1 may 2026."; second "it expires on 1 may 2027."'),
                (("> The clerk must sign.",), ("It is not for a city.", "> The clerk must sign."),
                 'first none; second "it is not for a city."')):   # at the place where the first has its claim
            desk = Desk(self, *one)
            desk.add(*two, name="new.md", sid="S2")
            for sid in ("S1", "S2"):
                desk.read(sid=sid, report=f"{sid}-q.json")
            self.assertIn(f"DIFFERS beside the claim: {says}", desk.compare("S1-q.json", 1, "S2-q.json", 1)[1])

    def test_dates_that_cannot_be_read_are_compared_too(self):
        desk = Desk(self, "# A", "> The clerk must sign.", "# Validity", "Effective upon approval.")
        desk.add("# A", "> The clerk must sign.", "# Validity", "Effective immediately.", name="new.md", sid="S2")
        for sid in ("S1", "S2"):
            desk.read(sid=sid, report=f"{sid}-q.json")
        self.assertIn('first "effective upon approval."; second "effective immediately."',
                      desk.compare("S1-q.json", 1, "S2-q.json", 1)[1])

    def test_a_comparison_repeats_what_the_reports_leave_to_a_person(self):
        desk = Desk(self, "# Rule", "> The clerk must sign.", "It expires on 31 Jan. 2026.", "This one is secret.",
                    "", "# Dates", "It takes effect on 1 May 2025.", "", "# Cards", "This is not for a city.",
                    restricted_lines=[[4, 4]])
        desk.read(report="q.json")
        code, out = desk.compare("q.json", 1, "q.json", 1)
        self.assertEqual((code, "secret" in out), (1, False))
        for part in ('beside it: "It expires on 31 Jan. 2026."', "note: text of this document was withheld",
                     'elsewhere, with an effective date: "It takes effect on 1 May 2025."',
                     "its document holds 1 more sentence with a limit; the report lists them"):
            self.assertEqual(out.count(part), 2, out)
        self.assertIn("a person confirms, with the effective date outside the claim",
                      desk.compare("q.json", 1, "q.json", 1, "--on", "2026-01-01")[1])

    def test_a_date_with_two_roles_covers_no_day(self):
        desk = Desk(self, "> The clerk must sign effective 1 March 2026.")
        cues = CUES
        desk.file("cues.toml", cues.replace("recorded = [", "recorded = ['effective {date}', "))
        desk.read(report="q.json")
        self.assertIn("FIRST on 2026-03-01, by the dates found in it: cannot be said",
                      desk.compare("q.json", 1, "q.json", 1, "--on", "2026-03-01")[1])

    def test_two_versions_in_two_documents_are_compared(self):
        self.desk.add(f"> {RULE[:-1]}, except for a city.", name="new.md", sid="S2")
        self.desk.read(sid="S2", report="new.json")
        self.assertIn("DIFFERS exception", self.desk.compare("q.json", 1, "new.json", 1)[1])

    def test_reports_with_different_cues_say_so(self):
        self.assertNotIn("different cues", self.differs(1)[1])
        cues = self.desk.dir / "cues.toml"
        cues.write_text(cues.read_text(encoding="utf-8").replace("'unless', ", ""), encoding="utf-8", newline="\n")
        self.desk.read(report="fewer.json")
        code, out = self.desk.compare("q.json", 1, "fewer.json", 1)
        self.assertEqual(code, 1)
        self.assertIn("The two reports used different cues files", out)

    def test_a_lost_exception_shows_until_it_is_restored(self):
        whole = f"{RULE[:-1]}, unless the board waives it."
        code, out, _ = self.desk.claim(RULE, RULE[:-1], (4, 4))
        self.assertEqual(code, 1)
        self.assertIn("the claim: beside its quotation, but not found in its own words: in claim 1: exception: \"unless the board "
                      "waives it.\"", out)
        self.assertNotIn("own words", self.desk.claim(whole, whole, (4, 4))[1])
        self.assertNotIn("own words", self.desk.claim(RULE, RULE[:-1], (4, 4), exception="The board can waive it.",
                                                      quote="unless the board waives it")[1])

    def test_what_the_claim_quotes_itself_comes_first(self):
        whole = f"{RULE[:-1]}, unless the board waives it."
        for quote, held in ((whole, True), (RULE[:-1], False), (f"{RULE[:-1]}, unless the", True)):
            with self.subTest(quote):
                lines = [x for x in self.desk.claim("A loan needs approval.", quote, (4, 4))[2]["to_review"] if "own words" in x]
                kinds = [x.split(", but")[0].removeprefix("the claim: ") for x in lines]
                self.assertEqual(kinds, sorted(kinds, reverse=True))
                self.assertEqual(next(k for k, x in zip(kinds, lines) if "exception" in x), "quoted" if held else "beside its quotation")

    def test_every_quotation_of_a_claim_counts_and_an_unclear_loss_comes_first(self):
        line = "The clerk must sign if approved and if insured."
        for statement in ("The clerk must sign if insured.", "The clerk must sign if approved."):
            with self.subTest(statement):
                lines = [x for x in Desk(self, line).claim(statement, "The clerk must sign if approved", (1, 1))[2]["to_review"] if "own words" in x]
                self.assertEqual(len(lines), 1)
                self.assertTrue(lines[0].startswith("the claim: quoted, but its own words give 1 of the 2 here: "), lines[0])
        # Of two equal amounts too, nobody can tell which one the claim kept.
        line = "Pay 5 days after 5 days."
        for quote in ("Pay 5 days", "after 5 days"):
            found = Desk(self, line).claim("Pay 5 days.", quote, (1, 1))[2]["to_review"]
            self.assertTrue(any(x.startswith("the claim: quoted, but its own words give 1 of the 2") for x in found), found)
        # What the claim quotes for its exception is quoted too.
        found = Desk(self, "Pay. Refund 5 days.").claim("Pay.", "Pay", (1, 1), exception="Refund.", quote="Refund 5 days")[2]["to_review"]
        self.assertTrue(any(x.startswith("the claim: quoted, but not found") and '"5 days"' in x for x in found), found)

    def test_a_limit_that_is_quoted_in_part_stands_beside_the_quotation(self):
        line = "Pay at least 5 days after approval."
        for quote in ("Pay at least", "days after approval."):
            with self.subTest(quote):
                lines = Desk(self, line).claim("Pay.", quote, (1, 1))[2]["to_review"]
                self.assertTrue(any(x.startswith("the claim: beside its quotation, but not found") and "at least 5 days" in x for x in lines), lines)

    def test_a_date_word_without_a_date_is_nothing_that_a_claim_lost(self):
        line = "The clerk takes the form from the desk."
        out, report = Desk(self, line).claim("The clerk takes the form.", line, (1, 1))[1:]
        self.assertNotIn("own words", out)
        self.assertTrue(any("effective from: \"from\" (no date could be read beside it)" in x for x in report["to_review"]))
        line = "The clerk takes the form from 1 March 2026."
        self.assertIn("quoted, but not found in its own words", Desk(self, line).claim("The clerk takes the form.", line, (1, 1))[1])

    def test_a_web_page_is_told_by_its_name_and_stops_nothing(self):
        for name, told in (("page.html", True), ("page.md", False)):
            with self.subTest(name):
                desk = Desk(self, "<html>", "The clerk must sign.", name=name)
                code, out, report = desk.claim("The clerk must sign.", "The clerk must sign.", (2, 2))
                self.assertEqual((code, "NOTICE S1: a web page" in out), (1 if report["to_review"] else 0, told))
                self.assertNotIn("web page", json.dumps(report))
                desk.source("R1", "closed.md", "Says count as words; record a copy of it.\n", access="restricted")
                code, out, again = desk.claim("The clerk must sign.", "The clerk must sign.", (2, 2))
                self.assertEqual(("NOTICE" in out, again["claims"]), (False, report["claims"]))
                desk = Desk(self, "Words.", "The clerk must sign.", name=name)
                self.assertEqual("NOTICE S1: a web page" in desk.claim("The clerk must sign.", "The clerk must sign.", (2, 2))[1], told)
                desk = Desk(self, "Pay effective upon approval.", name=name)
                code, out, report = desk.claim("Pay.", "Pay effective upon approval.", (1, 1))
                self.assertEqual((code, bool(report["to_review"]), "NOTICE" in out), (1, True, told))

    def test_one_condition_does_not_stand_for_two(self):
        line = "If the vendor is approved, the clerk must pay provided that the invoice is valid."
        desk = Desk(self, f"> {line}", "> A clerk must pay except for a city, unless the board objects.")
        out = desk.claim("If the vendor is approved, the clerk must pay.", line, (1, 1))[1]
        self.assertIn("words give 1 of the 2 here: in claim 1: condition: \"If the vendor is approved, the clerk must "
                      "pay provided that the invoice is valid.\"; in claim 1: condition: \"provided that the invoice "
                      "is valid.\"", out)
        self.assertNotIn("own words", desk.claim(line, line, (1, 1))[1])
        quote = "A clerk must pay except for a city"
        for exception, lost in (("A city is not paid.", True), ("except for a city, unless the board objects", False)):
            with self.subTest(exception):
                out = desk.claim("A clerk must pay.", quote, (2, 2), exception=exception, quote="unless the board")[1]
                self.assertEqual("give 1 of the 2 here" in out, lost, out)

    def test_one_amount_or_date_does_not_stand_for_two(self):
        for limit in ("at least 500 dollars", "from 1 March 2026", "two approvals"):
            line = f"The clerk may pay {limit} and the manager may refund {limit}."
            desk = Desk(self, line)
            self.assertIn("give 1 of the 2 here", desk.claim(line.replace(f" {limit}.", "."), line, (1, 1))[1])
            for statement, quote in ((line, line), (line.lower(), line)):
                out = desk.claim(statement, quote, (1, 1))[1]
                self.assertNotIn("own words", out)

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
        self.assertIn("claim 2: condition: \"If it is late, it does", out)

    def test_an_exception_that_ends_keeps_its_end(self):
        desk = Desk(self, "The clerk must charge the fee.", "", "The board may waive the fee until 1 March 2026.")
        body = ('claim = "ontology-claim/1"\nid = "C1"\ndisposition = "open"\nstatement = "The clerk must charge the '
                'fee."\n[[basis]]\nsource = "S1"\nlines = [1, 1]\nquote = "The clerk must charge the fee"\n'
                '[exception]\nstatement = "The board may waive the fee{}."\n[[exception.basis]]\n'
                'source = "S1"\nlines = [3, 3]\nquote = "The board may waive the fee"\n')
        for more, lost in (("", True), (" until 1 March 2026", False)):
            desk.file("claim.toml", body.format(more))
            self.assertEqual('not found in its own words: in claim 2: date, effective until: "2026-03-01"'
                             in desk.read("--claim", "claim.toml")[1], lost)

    def test_a_conditional_statement_does_not_become_a_policy(self):
        for lost, n in (("condition: \"If the loan is new, a loan above", 5),
                        ("date, effective until: \"2025-12-31\"", 3),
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
                places = [p for e in report["claims"] for q in e["qualifiers"] for p in (q, e)]
                self.assertEqual(len(report["claims"][0]["qualifiers"]), 3)
                for p in places:
                    self.assertEqual(raw[p["bytes"][0]:p["bytes"][1]].decode(), p["text"])
                    self.assertEqual(raw.decode()[p["chars"][0]:p["chars"][1]], p["text"])
                    self.assertEqual(p["lines"], [3, 3])

    def test_a_cue_with_a_combining_mark_matches_either_form(self):
        desk = Desk(self, "> Sauf si la dette est paye\u0301e, il doit payer.")
        cues = CUES.replace("'unless',", "'payée',")
        (desk.dir / "cues.toml").write_text(cues, encoding="utf-8", newline="\n")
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
                         (1, ["The clerk must sign if approved.", "The manager must file."]), out)
        self.assertEqual([e["reading"] for e in report["claims"]], ["to confirm", "limits beside it"])
        self.assertEqual([(e["text"], e["from"]) for e in desk.read()[2]["claims"]],   # a candidate of two sentences
                         [(e["text"], ["candidate 1"]) for e in report["claims"]])
        first = report["claims"][0]["qualifiers"]
        self.assertEqual([q["rest"] for q in first if "rest" in q], ["if approved."])
        both = Desk(self, f"> {text}").claim("It must sign.", text, (1, 1))[1]
        self.assertIn('condition: "if approved."', both)
        dated = "The clerk must sign until 31 Jan. 2026 if approved."
        report = Desk(self, dated).claim("It is so.", "must sign", (1, 1))[2]
        self.assertEqual(report["claims"][0]["text"], dated)

    def test_a_candidate_that_stops_early_is_read_to_the_end_of_its_sentence(self):
        desk = Desk(self, "> The clerk must sign unless the board waives it.")
        report = json.loads((desk.dir / "S1.json").read_text(encoding="utf-8"))
        report["items"][0].update(text="The clerk must sign", chars=[0, 19], bytes=[0, 19])
        desk.file("S1.json", json.dumps(report))
        entry = desk.read()[2]["claims"][0]
        self.assertEqual((entry["text"], entry["reading"]),
                         ("The clerk must sign unless the board waives it.", "to confirm"))

    def test_a_quotation_is_found_as_whole_words(self):
        desk = Desk(self, "The clerk must repay the loan unless approved. The clerk must pay the fee.")
        out, report = desk.claim("The clerk must pay the fee.", "pay", (1, 1))[1:]
        self.assertEqual([e["text"] for e in report["claims"]], ["The clerk must pay the fee."])
        self.assertNotIn("own words", out)

    def test_a_quotation_that_is_not_there_is_not_read(self):
        code, out, report = Desk(self, RULE, "Other.").claim(RULE, RULE, (2, 2))
        self.assertEqual((code, report["claims"]), (1, []))
        self.assertIn("passage 1 of the claim was not read", out)

    def test_a_row_of_a_table_is_no_part_of_the_next_row(self):
        rows = ("id,what", "one,File when due", "two,Require a receipt", "three,Must be signed")
        for end in ("\n", "\r\n", "\r"):
            desk = Desk(self, *rows, name="rules.CSV", end=end)
            code, out, report = desk.claim("File when due.", "one,File when due", (2, 2))
            self.assertEqual([e["text"] for e in report["claims"]], ["one,File when due"], out)
            self.assertNotIn("own words", out)
            self.assertEqual(report["claims"][0]["reading"], "to confirm")
        self.assertIn("not found in its own words: in claim 1: modality", Desk(self, *rows).claim(
            "File when due.", "one,File when due", (2, 2))[1])      # running text still joins its lines
        both = Desk(self, *rows, name="rules.csv").claim("File when due.", "one,File when due two,Require a receipt", (2, 3))
        self.assertEqual([e["text"] for e in both[2]["claims"]], ["one,File when due", "two,Require a receipt"])
        self.assertIn("in claim 2: modality: \"obligation\"", both[1])

    def test_a_quoted_field_keeps_its_lines_in_one_record(self):
        for name, sep in (("rules.csv", ","), ("rules.csv", ";"), ("rules.tsv", "\t")):
            desk = Desk(self, f'one{sep}"File ""now""', f'unless{sep} waived"{sep}x', f"two{sep}Require a receipt{sep}y", name=name)
            report = desk.claim("File.", 'File ""now""', (1, 1))[2]
            self.assertEqual([e["lines"] for e in report["claims"]], [[1, 2]])
            self.assertEqual([q["kind"] for q in report["claims"][0]["qualifiers"]], ["exception"])

    def test_a_table_whose_quotation_marks_do_not_pair_up_is_read_as_text(self):
        for bad in ('one,"File when due', 'one,"File" when due'):
            desk = Desk(self, bad, "two,Require a receipt", 'three,"Must be signed"', name="rules.csv")
            code, out, report = desk.claim("File when due.", "when due", (1, 1))
            self.assertEqual([e["lines"] for e in report["claims"]], [[1, 3]], out)
            self.assertIn("the end of a record is not certain", out)
        for plain in ('one,5" pipe,"a, b"', 'one, "a pipe" x, "now'):       # these marks open no quoted field
            desk = Desk(self, plain, "two,Must sign", name="rules.csv")
            self.assertEqual(desk.claim("A pipe.", "pipe", (1, 1))[2]["claims"][0]["lines"], [1, 1])
            self.assertNotIn("the end of a record is not certain", desk.claim("A pipe.", "pipe", (1, 1))[1])

    def test_one_character_separates_the_fields_of_a_table(self):
        for name, sep, other in (("rules.csv", ",", "; "), ("rules.tsv", "\t", ","), ("rules.csv", ";", ", ")):
            desk = Desk(self, sep.join(("id", "what", "by")), f'one{sep}File when due{other}"now', f'two{sep}Must sign"{sep}ok', name=name)
            code, out, report = desk.claim("File when due.", "when due", (2, 2))
            self.assertEqual([e["lines"] for e in report["claims"]], [[2, 2]])
            self.assertNotIn("own words", out)

    def test_where_a_record_ends_is_never_guessed(self):
        """Rows that may belong together are read together, with a warning: no limit is lost, and none is joined in silence."""
        for lines, quote, at, limit in (
                (['id;code;size,5" pipe,tag,status', '1,x,y,File when due;"open', '2,x,y,Must sign;"', '3,"File provided', 'that a clerk signs",x,y'],
                 "File", (4, 4), "provided"),
                (['1,File ;"open', '2,Must sign ;"', "3,Review ;done,extra"], "1,File", (1, 1), "Must"),
                (["id,rule,agent", '1,"Pay as', 'long as approved"', "2,a;b,c"], "Pay", (2, 2), "as long as"),
                (["id,rule", '1,"Pay as', 'long as approved'], "Pay", (2, 2), "as long as")):
            code, out, report = Desk(self, *lines, name="rules.csv").claim("File.", quote, at)
            self.assertIn(limit.lower(), json.dumps(report["claims"][0]).lower(), lines)
            if limit != "as long as" or "a;b" not in lines[-1]:
                self.assertIn("the end of a record is not certain", out, lines)

    def test_lines_after_a_withheld_one_may_stand_in_a_quoted_field(self):
        desk = Desk(self, '1,"secret zebra seven', 'File;"', '2,Must sign;"', name="rules.csv", restricted_lines=[[1, 1]])
        self.assertIn("the end of a record is not certain", desk.claim("File.", "File", (2, 2))[1])

    def test_a_separator_beyond_a_withheld_line_counts_too(self):
        desk = Desk(self, 'Pay,"open', 'Must sign,"', "secret zebra", "3;File", name="rules.csv", restricted_lines=[[3, 3]])
        self.assertIn("the end of a record is not certain", desk.claim("Pay.", "Pay", (1, 1))[1])

    def test_a_quoted_field_with_a_blank_line_keeps_its_condition_when_records_are_not_certain(self):
        for last in ("3;File", "3,File"):
            desk = Desk(self, 'Pay,"provided', "", 'that a clerk signs"', "secret zebra", last, name="rules.csv", restricted_lines=[[4, 4]])
            code, out, report = desk.claim("Pay.", "Pay", (1, 1))
            self.assertEqual([(e["lines"], e["reading"]) for e in report["claims"]], [([1, 3], "to confirm")])
            self.assertIn("provided", out)
            self.assertNotIn("zebra", out)
        around = Desk(self, "", "Pay;now", '1,"x', "", "y", "", name="rules.csv")       # blank lines around it are no part of it
        self.assertEqual([e["lines"] for e in around.claim("Pay.", "Pay", (2, 2))[2]["claims"]], [[2, 5]])

    def test_records(self):
        for lines, want in ((["a,b", '1,"x', 'y"'], [(1, 1), (2, 3)]), (["a", '"x', 'y"'], [(1, 1), (2, 3)]), (["a,b,c", "1,x"], [(1, 1), (2, 2)]),
                            (["a", "b"], [(1, 1), (2, 2)]), (['1,2;"a', 'b";3,4'], None), (["a,b", '1,"x'], None), (["a;b", '1,"x', 'y"'], None)):
            self.assertEqual(ex.records(lines, [s for s in ",;" if s in "".join(lines)] or ","), want, lines)
        self.assertEqual(ex.records(["a\tb;c", '1\t"x', 'y"'], "\t"), [(1, 1), (2, 3)])

    def test_a_withheld_word_does_not_change_what_is_found(self):
        for word in ("File", "Pay"):
            desk = Desk(self, f"secret note for this row ends with {word}", "File", "File", name="rules.csv", restricted_lines=[[1, 1]])
            self.assertEqual([e["lines"] for e in desk.claim("File.", "File File", (1, 3))[2]["claims"]], [[2, 2], [3, 3]])

    def test_a_quoted_field_may_hold_a_blank_line_or_a_number_sign(self):
        for middle in ("", "# Explanation"):
            desk = Desk(self, "#,what", 'one,"File when due', middle, 'unless waived"', "", "two,Must sign", name="rules.csv")
            code, out, report = desk.claim("File when due.", "when due", (2, 2))
            self.assertEqual([(e["lines"], e["headings"]) for e in report["claims"]], [([2, 4], [])])
            self.assertIn("not found in its own words: in claim 1: exception", out)

    def test_what_is_said_of_a_table_does_not_depend_on_a_withheld_line(self):
        for hidden in ("X,secret", 'X,"secret', 'X;Y;Z;"secret"'):
            for at in (1, 2):
                lines = ["one,File when due", "two,Must sign"]
                lines.insert(at - 1, hidden)
                out = Desk(self, *lines, name="rules.csv", restricted_lines=[[at, at]]).claim("File when due.", "when due", (3 - at, 3 - at))[1]
                self.assertNotIn("the end of a record is not certain", out)
                self.assertNotIn("own words", out)

    def test_a_large_table_is_read_in_time(self):
        began = time.monotonic()
        for row in ("a" + "\t" * 1000000 + "b", '"' * 1000000, 'a,"' + "x" * 200000 + '"'):
            self.assertTrue(ex.records([row, "c"], "\t"))
        self.assertLess(time.monotonic() - began, 20)
        self.assertEqual(ex.records(['a,"' + "x" * 200000, 'y"', "b"], ","), [(1, 2), (3, 3)])

    def test_a_quotation_over_several_blocks_is_read_block_by_block(self):
        lines = ("The clerk must sign", "the form", "", "if the loan is new. Fees apply.")
        quote = "sign the form if the loan is new"
        desk = Desk(self, *lines)
        code, out, report = desk.claim("The clerk must sign the form.", quote, (1, 4))
        self.assertEqual([(e["text"], e["lines"]) for e in report["claims"]],
                         [("The clerk must sign\nthe form", [1, 2]), ("if the loan is new.", [4, 4])])
        self.assertIn("passage 1 of the claim runs over several blocks of text", out)
        self.assertIn("not found in its own words: in claim 2: condition", out)
        self.assertNotIn("was not read", out)
        self.assertNotIn("several blocks", desk.claim("The clerk must sign.", "must sign the form", (1, 2))[1])

    def test_a_quotation_over_several_blocks_with_a_withheld_line_is_not_read(self):
        lines = ("The clerk must sign the form", "", "code zebra seven", "", "if the loan is new.")
        for hidden in ([[3, 3]], [[5, 5]], [[1, 1]]):
            code, out, report = Desk(self, *lines, restricted_lines=hidden).claim(
                "The clerk must sign.", "sign the form code zebra seven if the loan", (1, 5))
            self.assertEqual(report["claims"], [], out)
            self.assertIn("passage 1 of the claim was not read", out)
            self.assertNotIn("several blocks", out)

    def test_a_quotation_that_fits_two_sentences_reads_both(self):
        quote = "The manager must approve the order"
        desk = Desk(self, f"{quote}. {quote} above 500 dollars.", f"{quote}.")
        code, out, report = desk.claim(f"{quote}.", quote, (1, 1))
        self.assertEqual([e["reading"] for e in report["claims"]], ["limits beside it", "to confirm"])
        self.assertEqual(code, 1)
        self.assertIn("passage 1 of the claim fits 2 places in its lines, and each was read; a person says", out)
        self.assertIn("in claim 2: threshold: \"above 500 dollars\"", out)
        self.assertNotIn("places in its lines", desk.claim(f"{quote}.", quote, (2, 2))[1])
        same = Desk(self, "It must pay if it must pay.")
        self.assertIn("fits 2 places in its lines", same.claim("It must pay.", "must pay", (1, 1))[1])


class Many(Base):
    """Many claims about one document in one run."""

    LINES = ("# Loans", "The clerk must sign the form.", "The form is blue unless the loan is new.", "# Fees",
             "A fee is due within 30 days.", "Nobody may waive a fee.")

    def desk(self, *lines, **extra):
        desk = Desk(self, *(lines or self.LINES), **extra)
        self.put(desk, "C1", "The clerk signs.", "clerk must sign", 2)
        self.put(desk, "C2", "The form is blue.", "form is blue", 3)
        self.put(desk, "C3", "The clerk signs a blue form.", "The clerk must sign the form. The form is blue", 2, 3)
        return desk

    def put(self, desk, cid, statement, words, first, last=None, source="S1", more=""):
        (desk.dir / "claims").mkdir(exist_ok=True)
        desk.file(f"claims/{cid}.toml", f'claim = "ontology-claim/1"\nid = "{cid}"\nstatement = "{statement}"\ndisposition = "open"\n{more}'
                  f'[[basis]]\nsource = "{source}"\nlines = [{first}, {last or first}]\nquote = "{words}"\n')

    def test_a_quoted_date_word_without_a_date_is_counted(self):
        desk = Desk(self, "Pay effective upon approval.", "Pay from the desk.")
        self.put(desk, "C1", "Pay.", "Pay effective upon approval.", 1)
        self.put(desk, "C2", "Pay.", "Pay", 2)
        out, report = desk.read("--claims", "claims")[1:]
        self.assertEqual({c: (n["quoted"], n["undated"]) for c, n in report["counts"].items()}, {"C1": (0, 1), "C2": (0, 0)})
        self.assertIn("C1: not found in its own words: 0 quoted, 0 beside its quotation; date words without a date: 1 quoted; ", out)

    def test_the_document_is_listed_once_and_no_prompt_of_a_claim_is_lost(self):
        desk = self.desk()
        code, out, many = desk.read("--claims", "claims")
        self.assertEqual((code, many["origin"]), (1, {"claims": ["C1", "C2", "C3"]}))
        self.assertEqual([(e["lines"][0], e["quoted_by"], e["from"]) for e in many["claims"]], [
            (2, ["C1", "C3"], ["claim C1 passage 1", "claim C3 passage 1"]), (3, ["C2", "C3"], ["claim C2 passage 1", "claim C3 passage 1"])])
        self.assertEqual([line for line in out.splitlines() if re.match(r"C\d: |TO REVIEW|TOTAL", line)], [
            "C1: not found in its own words: 1 quoted, 0 beside its quotation; date words without a date: 0 quoted; sentences it quotes from: 0 with limits to confirm, 1 with limits beside them",
            "C2: not found in its own words: 0 quoted, 1 beside its quotation; date words without a date: 0 quoted; sentences it quotes from: 1 with limits to confirm, 0 with limits beside them",
            "C3: not found in its own words: 1 quoted, 1 beside its quotation; date words without a date: 0 quoted; sentences it quotes from: 1 with limits to confirm, 1 with limits beside them",
            "TO REVIEW the claim C1: quoted, but not found in its own words: in claim 1: modality: \"obligation\"",
            "TO REVIEW the claim C3: quoted, but not found in its own words: in claim 1: modality: \"obligation\"",
            "TOTAL 3 claims: 9 lines to review in the report, 2 of them above"])
        for line in many["to_review"]:
            self.assertEqual(f"TO REVIEW {line}" in out, line in many["first"] or line in many["notes"], line)
        for cid in ("C1", "C2", "C3"):
            alone = desk.read("--claim", f"claims/{cid}.toml")[2]
            self.assertEqual(alone["sentences"], many["sentences"])
            entries = {tuple(e["chars"]): e for e in many["claims"] if cid in e["quoted_by"]}
            self.assertEqual({k: {x: v for x, v in e.items() if x not in ("n", "from", "quoted_by")} for k, e in entries.items()},
                             {tuple(e["chars"]): {x: v for x, v in e.items() if x not in ("n", "from")} for e in alone["claims"]})
            for line in alone["to_review"]:
                if ", in no claim that was read: " in line:
                    at, text = line.split(", in no claim that was read: ")
                    text = text.split("; a person says")[0]
                    told = [x for x in many["to_review"] if x.startswith(f"{at}, ") and text in x]
                    self.assertEqual(len(told), 1, line)
                    self.assertNotIn(cid, told[0].split(": ")[0])
                elif "own words" in line:
                    start = line.replace("the claim: ", f"the claim {cid}: ").split("in claim ")[0]
                    self.assertTrue(any(x.startswith(start) for x in many["to_review"]), line)
        told = [x for x in many["to_review"] if x.startswith("line ")]
        self.assertEqual([x.split(": ")[0] for x in told], [
            "line 3, in a sentence that C2, C3 quote without all its limits", "line 5, in no claim that was read",
            "line 6, in no claim that was read"])

    def test_a_limit_counts_as_quoted_only_when_the_quotation_holds_it(self):
        desk = self.desk()
        told = lambda *names: [x.split(": ")[0] for x in desk.read("--claims", *(f"claims/{n}.toml" for n in names))[2]["to_review"]
                               if x.startswith("line 3")]
        self.assertEqual(told("C2", "C3"), ["line 3, in a sentence that C2, C3 quote without all its limits"])
        self.put(desk, "C4", "The form is blue.", "is blue unless the loan", 3)
        self.assertEqual(told("C4"), ["line 3, in a sentence that C4 quotes without all its limits"])
        self.put(desk, "C5", "The form is blue.", "blue unless the loan is new", 3)
        self.put(desk, "C6", "The form is blue.", "form is blue unless the loan is new.", 3)
        self.assertEqual(told("C5", "C6"), [])
        self.assertEqual(told("C5", "C2"), ["line 3, in a sentence whose limits are quoted by C5 and by no other claim that was read"])

    def test_the_marks_that_close_a_sentence_are_no_part_of_its_limit(self):
        for mark in (".", ".\"", ".\u201d", ".\u2019", ".]", ".)", "?!\u201d)"):
            desk = self.desk("Pay unless exempt" + mark)
            self.put(desk, "C1", "Pay.", "Pay unless exempt", 1)
            with self.subTest(mark):
                self.assertEqual([x for x in desk.read("--claims", "claims/C1.toml")[2]["to_review"] if x.startswith("line 1")], [])

    def test_a_note_names_its_claim_and_stays_with_it(self):
        desk = self.desk()
        self.put(desk, "C4", "Fees.", "not there", 5, more='open_points = ["Who pays?"]\n')
        self.put(desk, "C5", "Fees are due.", "A fee is due", 5, more='open_points = ["Which fee?"]\n')
        code, out, report = desk.read("--claims", "claims", report="many.json")
        self.assertIn("the claim C4's open point 1: Who pays?", report["to_review"])
        self.assertIn("passage 1 of the claim C4 was not read", out)
        n = next(e["n"] for e in report["claims"] if e["quoted_by"] == ["C5"])
        code, out = desk.compare("many.json", n, "many.json", n)
        self.assertIn("Which fee?", out)
        self.assertIn("the claim C4's open point 1: Who pays?", out)       # it stands behind no sentence, so nothing else shows it
        n = next(e["n"] for e in report["claims"] if e["quoted_by"] == ["C2", "C3"])
        self.assertNotIn("Which fee?", desk.compare("many.json", n, "many.json", n)[1])

    def test_a_claim_about_another_source_is_named_and_not_read(self):
        desk = self.desk()
        desk.add("A note.", name="note.md", sid="S2")
        self.put(desk, "C9", "A note.", "A note", 1, source="S2")
        report = desk.read("--claims", "claims")[2]
        self.assertEqual((report["origin"]["claims"], report["skipped"][-1]),
                         (["C1", "C2", "C3"], "the claim C9 rests on nothing from this source, so it was not read"))
        code, out, _ = desk.read("--claims", "claims/C9.toml")
        self.assertEqual((code, out), (2, "ERROR no claim rests on anything from this source\n"))

    def test_every_claim_that_is_wrong_is_told_and_nothing_is_written(self):
        desk = self.desk()
        desk.file("claims/C2.toml", "claim = 1\n")
        desk.file("claims/C4.toml", (desk.dir / "claims" / "C1.toml").read_text(encoding="utf-8"))
        code, out, _ = desk.read("--claims", "claims")
        self.assertEqual([line.split(":")[0] for line in out.splitlines()][:2], ["ERROR claim 2 of 4", "ERROR claim 4 of 4"])
        self.assertIn("nothing was written", out)
        for args in (("--claims", "claims", "--claim", "claims/C1.toml"), ("--claim", "claims/C1.toml", "--claim", "claims/C3.toml")):
            self.assertEqual(desk.read(*args)[0], 2)

    def test_a_restricted_text_in_one_claim_stops_the_run(self):
        desk = self.desk()
        desk.source("R1", "closed.md", "The zebra tariff applies to seven named partner banks only.\n", access="restricted")
        self.put(desk, "C4", "The zebra tariff applies to seven named partner banks only.", "A fee is due", 5, more='open_points = ["The zebra tariff applies to seven named partner banks only."]\n')
        code, out, _ = desk.read("--claims", "claims")
        self.assertEqual(code, 2)
        self.assertNotIn("zebra", out)
        self.assertIn("ERROR claim 4 of 4: the claim's statement repeats restricted text", out)
        secret = "The zebra tariff applies to seven named partner banks only."
        for statement, more, field in ((secret, "", "statement"), ("Fees.", f'inference = "{secret}"\n', "inference"),
                                       ("Fees.", f'open_points = ["Who?", "{secret}"]\n', "open point 2")):
            self.put(desk, "C4", statement, "A fee is due", 5, more=more)
            for args, who in ((("--claims", "claims"), "claim 4 of 4: "), (("--claim", "claims/C4.toml"), "")):
                with self.subTest(field, args=args):
                    code, out, _ = desk.read(*args)
                    self.assertEqual((code, out.splitlines()[0]), (2, f"ERROR {who}the claim's {field} repeats restricted text; rewrite it without the restricted material"))

    def test_a_comparison_repeats_nothing_that_was_restricted_later(self):
        desk = self.desk()
        self.put(desk, "C2", "The form is blue.", "form is blue", 3, more='open_points = ["Zebra tariffs apply to seven overseas partner banks."]\n')
        desk.read("--claims", "claims", report="many.json")
        self.assertIn("Zebra", desk.compare("many.json", "2", "many.json", "2")[1])
        desk.source("R1", "closed.md", "Zebra tariffs apply to seven overseas partner banks.\n", access="restricted")
        code, out = desk.compare("many.json", "2", "many.json", "2")
        self.assertEqual((code, out), (2, "ERROR the part of the comparison on the first report would repeat restricted text; nothing was written\n"))
        code, out = desk.compare("many.json", "1", "many.json", "2")
        self.assertIn("on the second report would repeat", out)

    def test_a_comparison_keeps_the_notes_of_a_claim_that_could_not_be_read(self):
        desk = self.desk("> The form is blue.")
        self.put(desk, "C1", "The form is blue.", "not here", 1, more='open_points = ["Which form?"]\n')
        for flag, name in (("--claim", "one.json"), ("--claims", "many.json")):
            desk.read(flag, "claims/C1.toml", "--candidates", "S1.json", report=name)
            code, out = desk.compare(name, "1", name, "1")
            self.assertEqual((code, out.count("Which form?"), out.count("was not read")), (1, 2, 2), flag)
        self.put(desk, "C2", "The form is blue.", "form is blue", 1)
        desk.read("--claims", "claims/C1.toml", "claims/C2.toml", "--candidates", "S1.json", report="both.json")
        code, out = desk.compare("both.json", "1", "both.json", "1")
        self.assertEqual((code, out.count("Which form?"), out.count("was not read")), (1, 2, 2))

    def test_places_of_a_quotation_that_overlap_are_all_read(self):
        desk = self.desk("Pay unless exempt. Pay unless exempt. Pay unless exempt.")
        self.put(desk, "C1", "Pay unless exempt.", "Pay unless exempt. Pay unless exempt.", 1)
        report = desk.read("--claims", "claims/C1.toml")[2]
        self.assertEqual([e["quoted_by"] for e in report["claims"]], [["C1"]] * 3)
        self.assertTrue(any("passage 1 of the claim C1 fits 2 places" in line for line in report["to_review"]))

    def test_a_comparison_takes_no_claims(self):
        desk = self.desk()
        desk.read("--claims", "claims", report="many.json")
        for more in (("--claims", "claims"), ("--claim", "claims/C1.toml"), ("--report", "new.json"), ("--report", ""), ("--cues", "")):
            code, out = desk.compare("many.json", "1", "many.json", "1", *more)
            self.assertEqual((code, out), (2, "ERROR --compare reads two reports; besides --sources and --on, give nothing else with it\n"))

    def test_a_comparison_is_searched_as_it_would_be_printed(self):
        for points, secret in (('["Zebra tariffs apply", "seven overseas partner banks"]', "Zebra tariffs apply\n   note: the claim"),
                               ('["Zebra\\u200b tariff"]', "Zebra\\u200b tariff")):
            with self.subTest(points):
                desk = self.desk()
                self.put(desk, "C2", "The form is blue.", "form is blue", 3, more=f"open_points = {points}\n")
                self.assertEqual(desk.read("--claims", "claims", report="many.json")[0], 1)
                desk.source("R1", "closed.md", secret + "\n", access="restricted")
                code, out = desk.compare("many.json", "2", "many.json", "2")
                self.assertEqual((code, out), (2, "ERROR the comparison would repeat restricted text; nothing was written\n"))

    def test_a_candidate_is_read_with_the_claims(self):
        desk = self.desk("# Loans", "> The clerk must sign the form.", *self.LINES[2:])
        report = desk.read("--claims", "claims/C1.toml", "claims/C2.toml", "--candidates", "S1.json")[2]
        self.assertEqual(report["claims"][0]["from"], ["candidate 1", "claim C1 passage 1"])
        self.assertEqual([x.split(": ")[0] for x in report["to_review"] if x.startswith("line ")], [
            "line 3, in a sentence that C2 quotes without all its limits", "line 5, in no claim that was read", "line 6, in no claim that was read"])

    def test_a_limit_that_a_candidate_holds_is_still_asked_for_the_other_claims(self):
        desk = self.desk(*self.LINES[:2], "> " + self.LINES[2], *self.LINES[3:])
        report = desk.read("--claims", "claims/C1.toml", "claims/C2.toml", "--candidates", "S1.json")[2]
        self.assertEqual(next(e["from"] for e in report["claims"] if e["lines"][0] == 3), ["candidate 1", "claim C2 passage 1"])
        self.assertTrue(any(x.startswith("line 3, in a sentence that C2 quotes without all its limits") for x in report["to_review"]))
        desk = self.desk(*self.LINES[:4], "> " + self.LINES[4], self.LINES[5])
        report = desk.read("--claims", "claims", "--candidates", "S1.json")[2]
        self.assertTrue(any(x.startswith("line 5, in a candidate, and quoted by no claim that was read") for x in report["to_review"]))


class Dates(Base):
    def day(self, text):
        q = next(q for q in self.one(f"It must hold until {text}.")["qualifiers"] if q["kind"] == "date")
        return q["day"] or q["why"]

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
                self.assertEqual(self.day(text), why)

    def test_a_cue_whose_value_cannot_be_read_is_listed(self):
        none = "no date could be read beside it"
        for line, means, why in (
                ("Payments are allowed until March.", "effective until", "it names no year"),
                ("The new policy is effective March.", "effective from", "it names no year"),
                ("Payments are permitted until 3/4.", "effective until", none),
                ("It must hold from Q1.", "effective from", none),
                ("It must hold until 31.4.", "effective until", none),
                ("The clerk must sign effective upon approval.", "effective from", none),
                ("The clerk must sign effective immediately.", "effective from", none)):
            with self.subTest(line):
                entry = self.one(line)
                self.assertEqual([(q["means"], q["day"], q["why"]) for q in entry["qualifiers"] if q["kind"] == "date"],
                                 [(means, None, why)])
                self.assertEqual(entry["reading"], "to confirm")
        self.assertEqual(self.kinds(self.one("The clerk may march.")), [("modality", "permission", "may")])
        self.assertIn(("date", None, "March"), self.kinds(self.one("It must stop in March.")))
        for line, value in (("above the statutory maximum", None), ("above US$500", None), ("above TBD", None),
                            ("above 7", "7"), ("above the limit", None), ("above 500k", None)):
            with self.subTest(line):
                entry = self.one(f"It must stop {line}.")
                self.assertEqual([q["value"] for q in entry["qualifiers"] if q["kind"] == "threshold"], [value])
                self.assertEqual(entry["reading"], "to confirm")

    def test_a_number_before_may_is_no_date(self):
        for line in ("A card above US$20 may stop.", "A card above 1,000.50 EUR may stop.", "A fee of 20 may stop."):
            self.assertIn(("modality", "permission", "may"), self.kinds(self.one(line)))
        for text in ("31 march 2026", "march 31, 2026", "31 MARCH 2026"):
            self.assertEqual(self.day(text), "2026-03-31")
        self.assertEqual(self.day("31 march"), "it names no year")
        self.assertEqual(self.kinds(self.one("It must stop on 31 March."))[1], ("date", None, "31 March."))

    def test_four_times_are_kept_apart(self):
        entry = self.one("It must hold from 1 March 2026 until 1 May 2026, issued on 2 March 2026 and received on 4 "
                         "March 2026.")
        self.assertEqual([(q["means"], q["day"]) for q in entry["qualifiers"] if q["kind"] == "date"], [
            ("effective from", "2026-03-01"), ("effective until", "2026-05-01"), ("recorded", "2026-03-02"),
            ("available", "2026-03-04")])

    def test_a_date_without_a_role_or_a_day_is_left_to_a_person(self):
        out = Desk(self, "> On 1 March 2026 it must stop.", "> It must stop next month.").read()[1]
        self.assertIn('date: "1 March 2026" = 2026-03-01 (no cue gives its role)', out)
        self.assertIn('claim 2: a person confirms vague date: "next month"', out)
        desk = Desk(self, "> It must stop until 3/4/2026.", "> It must stop above the maximum.")
        out = desk.read(report="q.json")[1]
        self.assertIn('date, effective until: "until 3/4/2026" (it names two possible days)', out)
        self.assertIn('threshold, above: "above" (no amount could be read beside it)', out)
        self.assertIn("FIRST on 2026-01-01, by the dates found in it: cannot be said",
                      desk.compare("q.json", 1, "q.json", 2, "--on", "2026-01-01")[1])

    def test_an_effective_date_outside_every_claim_is_listed_once(self):
        desk = Desk(self, "# Policy", "It takes effect on 1 January 2026.", "", "# Loans", "> A clerk must sign.",
                    "> A clerk must file.")
        _, out, report = desk.read(report="q.json")
        self.assertEqual(out.count('line 2, in no claim that was read: "It takes effect on 1 January 2026."'), 1)
        self.assertEqual([e["reading"] for e in report["claims"]], ["no limit found"] * 2)
        self.assertIn("no dates found; a person confirms, with the effective date outside the claim",
                      desk.compare("q.json", 1, "q.json", 2, "--on", "2026-01-01")[1])


class Reach(Base):
    """Which words count as a limit, and which claims they stand beside."""

    def test_every_limit_is_left_to_a_person(self):
        parser = "a person; a trained parser may propose an answer"
        for line, kind, by in (("A loan not secured by land must stop.", "negation", parser),
                               ("The clerk must sign if approved.", "condition", parser),
                               ("The clerk must sign except for a city.", "exception", parser),
                               ("The clerk must sign above 500 dollars.", "threshold", "a person"),
                               ("The clerk must sign from 1 March 2026.", "date", "a person"),
                               ("The clerk must sign next month.", "vague_date", "a person"),
                               ("The clerk must sign two approvals.", "amount", "a person")):
            with self.subTest(line):
                entry = self.one(line)
                self.assertEqual([(q["kind"], q["settled_by"]) for q in entry["qualifiers"] if q["kind"] != "modality"],
                                 [(kind, by)])
                self.assertEqual(entry["reading"], "to confirm")
        for line, reading in (("A clerk must not sign.", "to confirm"), ("A clerk need not sign.", "to confirm"),
                              ("A clerk should sign.", "no limit found"), ("A clerk may sign.", "no limit found")):
            self.assertEqual(self.one(line)["reading"], reading)
        self.assertNotIn("in no claim", Desk(self, "> A clerk must sign if approved.").read()[1])
        for means, words in (("prohibition", "must not"), ("no obligation", "need not")):
            self.assertEqual(self.kinds(self.one(f"A clerk {words} sign.")), [("modality", means, words)])

    def test_a_longer_cue_counts_once_and_shows_what_is_inside(self):
        q = self.one("It shall hold for not more than 5 days.")["qualifiers"][1]
        self.assertEqual((q["means"], q["value"], q["inside"]), ("at most", "5 days", ["not", "more than 5 days"]))

    def test_a_plain_force_does_not_hide_the_limit_in_it(self):
        desk = Desk(self, "> The clerk may only sign on paper.")
        cues = CUES.replace("permission = [", "permission = ['may only', ")
        desk.file("cues.toml", cues)
        entry = desk.read()[2]["claims"][0]
        self.assertEqual((entry["reading"], self.kinds(entry)),
                         ("to confirm", [("modality", "permission", "may only"), ("condition", None, "only")]))
        desk = Desk(self, "The vendor requires two approvals.")
        desk.file("cues.toml", CUES.replace(
            "obligation = [", "obligation = ['requires two approvals', ", 1))
        out, report = desk.claim("The vendor requires approval.", "The vendor requires", (1, 1))[1:]
        self.assertEqual(report["claims"][0]["reading"], "to confirm")
        self.assertIn('not found in its own words: in claim 1: amount: "two approvals"', out)

    def test_case_is_ignored_where_a_letter_becomes_two(self):
        for cue, text in (("au\u00dfer", "AUSSER"), ("ausser", "au\u00dfer"), ("au\u00dfer", "AU\u1e9eER"),
                          ("first of", "\ufb01rst of"), ("off duty", "o\ufb00 duty"), ("office", "o\ufb03ce")):
            with self.subTest(cue + text):
                desk = Desk(self, f"> Der Antrag gilt {text} bei Barzahlung.")
                cues = CUES.replace("exception = [", f"exception = ['{cue}', ")
                desk.file("cues.toml", cues)
                self.assertEqual(self.kinds(desk.read()[2]["claims"][0]), [("exception", None, text)])

    def test_every_spelling_of_a_joined_letter_is_found_at_its_place(self):
        """The same cue however its joined letters are written, with the dotted capital I in the phrase as well."""
        cues = CUES.replace(
            "condition = [", "condition = ['office copies', 'F\u0130YAT 100 TL', 'stra\u00dfe', ")
        for word in ("office copies", "o\ufb03ce copies", "o\ufb00ice copies", "of\ufb01ce copies", "OFFICE COPIES",
                     "F\u0130YAT 100 TL", "fiyat 100 tl", "stra\u00dfe", "STRASSE", "STRA\u1e9eE", "stra\u017fse",
                     "\ufb06rasse"):
            with self.subTest(word):
                desk = Desk(self, f"> \ufb01x \u00df: sign {word} now.")
                desk.file("cues.toml", cues)
                q = next(q for q in desk.read()[2]["claims"][0]["qualifiers"] if q["kind"] == "condition")
                raw = (desk.dir / "policy.md").read_bytes()
                self.assertEqual((q["text"], raw[q["bytes"][0]:q["bytes"][1]].decode()), (word, word))
        desk = Desk(self, "> It must stop above 5 o\ufb03ces.")
        desk.file("cues.toml", cues.replace("units = [", "units = ['offices', "))
        self.assertEqual(desk.read()[2]["claims"][0]["qualifiers"][1]["value"], "5 o\ufb03ces")
        for n in range(sys.maxunicode + 1):
            if len(chr(n).casefold()) > 1 and n != 0x130:
                self.assertEqual(qualifiers.expanded(f"a{chr(n)}b")[0], f"a{chr(n).casefold()}b")

    def test_a_condition_is_shown_with_the_rest_of_its_sentence(self):
        for line in ("If it is new, big or odd, it must stop.", "If it is new \u2013 it must stop.",
                     "If it is new -- it must stop.", "If it is new it must stop."):
            self.assertEqual([q["rest"] for q in self.one(line)["qualifiers"] if "rest" in q], [line])
        out = Desk(self, "> It must stop if it is new, and file.").read()[1]
        self.assertIn('claim 1: a person confirms condition: "if it is new, and file."', out)

    def test_two_different_forces_are_left_to_a_person(self):
        self.assertIn("claim 1: a person confirms which it states: obligation, permission",
                      Desk(self, "> A clerk may sign and a manager must check.").read()[1])

    def test_a_limit_beside_a_claim_reaches_it(self):
        """In a heading above, in the same section, under a heading above, or before the first heading."""
        for line in ("Unless the board waives it.", "This is not for retail customers.", "Above 500 dollars.",
                     "Retail customers must not be billed.", "It expires on 1 May 2026.", "Two approvals.",
                     "A manager may sign if approved."):
            for mark in ("", "> "):
                with self.subTest(mark + line):
                    self.assertEqual(self.near("> A clerk must sign.", mark + line), ("limits beside it", [line]))
                    self.assertEqual(self.near("# " + line, "## Rules", "> A clerk must sign."),
                                     ("limits beside it", ["# " + line]))
                    self.assertEqual(self.near("# All", mark + line, "## Rules", "> A clerk must sign.", 
                                               claim=2 if mark else 1), ("limits beside it", [line]))
                    self.assertEqual(self.near(mark + line, "# Rules", "> A clerk must sign.", claim=2 if mark else 1),
                                     ("limits beside it", [line]))
                    self.assertEqual(self.near("# Rules", "> A clerk must sign.", "# Other", mark + line),
                                     ("no limit found", []))
        self.assertEqual(self.near("> A clerk must sign.", "> A manager may file."), ("no limit found", []))

    def test_a_heading_that_is_itself_a_claim_limits_the_claims_under_it(self):
        lines = "> # Invoices must be paid unless the board waives them", "> A clerk must approve it."
        self.assertEqual(self.near(*lines), ("to confirm", []))
        self.assertEqual(self.near(*lines, claim=2), ("limits beside it", [lines[0][2:]]))

    def test_a_limit_in_no_claim_is_listed_wherever_it_stands(self):
        code, out, report = Desk(self, "# Scope", "Above 500 dollars.", "", "# Loans", "> A clerk must sign.").read()
        self.assertEqual((code, report["claims"][0]["reading"]), (1, "no limit found"))
        self.assertIn('line 2, in no claim that was read: "Above 500 dollars."; a person says which claims it limits',
                      out)

    def test_a_long_section_is_split_once(self):
        desk = Desk(self, *["> A clerk must sign."] * 40)
        sources = (desk.write_sources(), ex.tc.read_sources(str(desk.dir / "sources.toml")))[1]
        page = qualifiers.Page(sources["S1"], sources, qualifiers.read_cues(TEMPLATE))
        with unittest.mock.patch.object(qualifiers, "sentences", wraps=qualifiers.sentences) as split:
            for n in range(40):
                page.around(n * 21, n * 21 + 5)
            self.assertEqual(split.call_count, 1)

    def test_many_sentences_beside_a_claim_are_counted(self):
        out = Desk(self, *["> A clerk must sign if approved."] * 8).read()[1]
        self.assertIn("claim 1: a person says whether what stands beside it limits it: line 2, line 3, line 4, line 5, "
                      "line 6 and 2 more sentences", out)

    def test_a_cue_in_two_lists_is_listed_twice(self):
        desk = Desk(self, "> A loan must stop, unless it is small.")
        cues = CUES.replace("condition = ['if',", "condition = ['if', 'unless',")
        (desk.dir / "cues.toml").write_text(cues, encoding="utf-8", newline="\n")
        self.assertEqual({k for k, _, text in self.kinds(desk.read()[2]["claims"][0]) if text == "unless"},
                         {"condition", "exception"})

    def test_an_amount_keeps_its_words(self):
        for amount in ("$1,000.50", "1.000 EUR", "5 %", "one million dollars", "-500 dollars", "USD 500", "-$500",
                       "USD 500-1000", "five-ten days", "two days three years", "1,000.00.50 dollars"):
            with self.subTest(amount):
                self.assertEqual(self.one(f"It must stop above {amount}.")["qualifiers"][1]["value"], amount)
        entry = self.one("It must stop above 500 dollars to 1,000 dollars.")
        self.assertEqual([q["value"] for q in entry["qualifiers"][1:]], ["500 dollars", "1,000 dollars"])

    def test_long_codes_and_rows_of_numbers_are_read_in_time(self):
        desk = Desk(self, "> A loan needs a form.")
        cues = qualifiers.read_cues(desk.dir / "cues.toml")
        for text in ("Account " + "7" * 5000, "7 " * 20000, "1.1" * 10000, "10-" * 10000, "1 one " * 5000, "7" * 40 + " dollars", "not " * 20000, "above " * 20000):
            with self.subTest(text[:12]):
                began = time.process_time()
                found = qualifiers.cues_in(text + " is open.", cues)
                self.assertLess(time.process_time() - began, 20)
                self.assertEqual([c["value"] for c in found if c["kind"] == "amount"],
                                 ["7" * 40 + " dollars"] if "dollars" in text else [])

    def test_a_long_row_of_numbers_keeps_its_unit(self):
        row = "1 " * 60 + "dollars"
        self.assertIn(("amount", None, row), self.kinds(self.one(f"It must stop at {row}.")))
        self.assertIn(("amount", None, row), self.kinds(self.one(f"It must stop above {row}.")) + [
            ("amount", None, q["text"]) for q in self.one(f"It must stop above {row}.")["qualifiers"] if row in q["text"]])

    def test_a_plain_amount_is_no_year(self):
        for text in ("2000 dollars", "$2000", "2000 %"):
            entry = self.one(f"It must pay {text}.")
            self.assertEqual((self.kinds(entry)[1:], entry["qualifiers"][1]["inside"]), ([("amount", None, text)], []))

    def test_another_number_is_another_claim(self):
        desk = Desk(self, "> A loan needs two approvals.", "> A loan needs one approval.", "> Chapter 3 needs a page.")
        report = desk.read(report="q.json")[2]
        self.assertEqual([[q["value"] for q in e["qualifiers"] if q["kind"] == "amount"] for e in report["claims"]],
                         [["two approvals"], ["one approval"], []])
        self.assertIn('DIFFERS amount: first "two approvals"; second "one approval"',
                      desk.compare("q.json", 1, "q.json", 2)[1])
        self.assertIn('not found in its own words: in claim 1: amount: "two approvals"', desk.claim(
            "A loan needs one approval.", "A loan needs two approvals", (1, 1))[1])

    def test_no_limit_is_not_called_unconditional(self):
        code, out, report = Desk(self, "> A card needs a form.").read()
        self.assertEqual((code, report["claims"][0]["reading"], report["parser"]), (0, "no limit found",
                                                                                "none was run"))
        self.assertIn("No cue does not show that a claim holds without conditions", out)


class Protected(Base):
    SECRET = "The chairman alone signs every secured loan for his own projects unless he is away."

    def test_restricted_lines_are_never_read_or_shown(self):
        desk = Desk(self, "# Loans", f"> {RULE}", "", self.SECRET, restricted_lines=[[4, 4]])
        code, out, report = desk.read()
        self.assertEqual((code, len(report["sentences"]), len(report["skipped"])), (1, 1, 1))
        self.assertNotIn("chairman", out + json.dumps(report))

    def test_a_line_that_repeats_another_restricted_source_is_withheld(self):
        desk = Desk(self, f"> {RULE}", "", self.SECRET)
        desk.source("S2", "secret.md", self.SECRET + "\n", access="restricted")
        code, out, report = desk.read()
        self.assertEqual((code, len(report["sentences"])), (1, 1))
        self.assertNotIn("chairman", out + json.dumps(report))

    def test_a_restricted_source_and_a_restricted_cue_are_refused(self):
        desk = Desk(self, f"> {RULE}", access="restricted")
        self.assertEqual(desk.read()[0], 2)
        desk = Desk(self, f"> {RULE}")
        desk.source("S2", "secret.md", self.SECRET + "\n", access="restricted")
        cues = CUES.replace("'unless',", f"{json.dumps(self.SECRET[:-1])},")
        (desk.dir / "cues.toml").write_text(cues, encoding="utf-8", newline="\n")
        code, out, _ = desk.read()
        self.assertEqual((code, "chairman" in out), (2, False), out)
        cues = CUES.replace("'credit-policy-steward'", json.dumps(self.SECRET))
        (desk.dir / "cues.toml").write_text(cues, encoding="utf-8", newline="\n")
        code, out, _ = desk.read()
        self.assertEqual((code, "chairman" in out), (2, False), out)

    def test_withheld_text_is_mentioned_without_its_place(self):
        lines = "> A card needs a form.", self.SECRET, "Fees apply."
        code, out, report = Desk(self, *lines, restricted_lines=[[2, 2]]).read()
        self.assertEqual((code, report["claims"][0]["reading"]), (1, "no limit found"))
        self.assertIn("TO REVIEW text of this document was withheld, and may limit a claim", out)
        self.assertNotIn("line 2", out)
        self.assertNotIn("was withheld", Desk(self, lines[0], lines[2]).read()[1])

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
        self.assertEqual(desk.compare("closed.json", 1, "closed.json", 1)[0], 1)
        for lines in ([[6, 6]], []):
            desk.sources[0]["restricted_lines"] = lines
            self.assertEqual(desk.compare("closed.json", 1, "closed.json", 1)[0], 2)


class Input(Base):
    def test_a_cues_file_that_does_not_fit_is_refused(self):
        good = CUES
        for old, new in (("ontology-cues/1'\nlang", "x'\nlang"), ("'en'", "'english'"),
                         ("negation = [", "negation = [' ', "),
                         ("negation = [", "negation = ['...', "), ("'until {date}'", "'until'"),
                         ("'from {date}'", "'from {date} to {date}'"), ("'must',", "'must {amount}',"),
                         ("['May'],", ""), ("['May']", "['June']"), ("['May']", "[]"),
                         ("[threshold]", "[threshold]\nx = ['y']"),
                         ("'from {date}'", "'{date}'"), ("negation = [", "joining = ['and']\nnegation = ["),
                         ("units = [", "units = 5 #"), ("above = [", "above = 'over' #")):
            with self.subTest(new):
                self.assertIn(old, good)
                desk = Desk(self, f"> {RULE}")
                (desk.dir / "cues.toml").write_text(good.replace(old, new, 1), encoding="utf-8", newline="\n")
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
        (desk.dir / "S1.json").write_text(text, encoding="utf-8", newline="\n")
        self.assertEqual(desk.read()[0], 2)

    def test_candidates_from_before_a_restriction_was_lifted_are_refused(self):
        desk = Desk(self, "> The clerk must sign.", "", "A manager must approve.", restricted_lines=[[3, 3]])
        self.assertEqual(desk.read()[0], 1)
        replay = "extract.py", "--sources", "sources.toml", "--replay", "S1.json"
        self.assertIn("OK item 1", desk.run_tool(*replay)[1])
        desk.sources[0]["restricted_lines"] = []
        code, out, _ = desk.read()
        self.assertEqual(code, 2)
        self.assertIn("has changed since the candidates report", out)
        code, out = desk.run_tool(*replay)
        self.assertEqual((code, "OK item" in out), (1, False))
        self.assertIn("what may be read of the source has changed since the report; run extract.py again", out)
        report = json.loads((desk.dir / "S1.json").read_text(encoding="utf-8"))
        report["source"]["read_sha256"] = None   # a report of an earlier extract.py
        desk.file("S1.json", json.dumps(report))
        self.assertIn("an earlier extract.py wrote it; run extract.py again", desk.run_tool(
            "--sources", "sources.toml", "--cues", "cues.toml", "--source", "S1", "--candidates", "S1.json",
            "--report", "old.json")[1])
        code, out = desk.run_tool(*replay)
        self.assertEqual(code, 1)
        self.assertIn("UNCHECKED an earlier extract.py wrote this report", out)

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
        (desk.dir / "S1.json").write_text(text, encoding="utf-8", newline="\n")
        code, out, _ = desk.read()
        self.assertEqual(code, 1)
        self.assertIn("extraction was skipped in the candidates report", out)
        (desk.dir / "policy.md").write_text("Another text.\n", encoding="utf-8", newline="\n")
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


def reading_rule(own: int, beside: int) -> str:
    """
    pre: own >= 0 and beside >= 0
    post: (__return__ == "no limit found") == (own == 0 and beside == 0)
    post: (__return__ == "to confirm") == (own > 0)
    """
    return qualifiers.reading(own, beside)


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
                ([a], [b], a, False, "inside the dates found"), ([a], [b], b, False, "inside the dates found"),
                ([a], [], "2026-01-09", False, "not started"), ([], [b], "2026-01-21", False, "ended"),
                ([], [], a, False, "no dates found"), ([a], [b], a, True, "cannot be said"),
                ([a, b], [], b, False, "cannot be said"), ([], [a, b], a, False, "cannot be said"),
                ([b], [a], a, False, "cannot be said")):
            self.assertEqual(qualifiers.coverage(starts, ends, day, unsure), want)
        self.assertEqual(reading_rule(0, 0), "no limit found")


class Approval(Base):
    """Words that nobody approved, or that the wrong person signed, never count as approved."""

    def setUp(self):
        self.desk = Desk(self, f"> {RULE}", "> A loan is a contract.")
        self.desk.file("authority.toml", "authority = 'ontology-authority/1'\n[[holder]]\nwho = 'steward'\n"
                  "may_grant = ['read', 'approve']\n[[holder]]\nwho = 'reader'\nmay_grant = ['read', 'draft']\n"
                  "[[holder]]\nwho = 'other-steward'\nmay_grant = ['approve']\ntargets = ['other/']\n")

    def signed(self, by, *more, first="q.json"):
        """The run with this person in approved_by, or with nobody."""
        words = re.sub(r"(?m)^approved_by = .*\n", f"approved_by = '{by}'\n" if by else "",
                       CUES)
        self.desk.file("cues.toml", words)
        (self.desk.dir / first).unlink(missing_ok=True)
        return self.desk.read("--candidates", "S1.json", *more, report=first)

    def test_words_that_nobody_approved_give_a_draft(self):
        for more in ((), ("--authority", "authority.toml")):
            code, out, report = self.signed(None, *more)
            self.assertEqual((code, report["cues"]["approved_by"], report["cues"]["approval"]), (1, None, "none"))
            self.assertIn("nobody has approved the cues file", report["to_review"][0])
            self.assertIn("TO REVIEW a draft", out)
            self.assertEqual(report["claims"][0]["reading"], "to confirm")

    def test_only_a_person_whom_the_roster_lets_approve_counts_as_approver(self):
        for name in ("PENDING", "reader", "other-steward"):
            with self.subTest(name):
                code, out, _ = self.signed(name, "--authority", "authority.toml")
                self.assertEqual(code, 2)
                self.assertIn("does not let the person in the cues file's approved_by approve", out)
                self.assertNotIn(name, out)
        code, out, report = self.signed("steward", "--authority", "authority.toml")
        self.assertEqual((code, report["cues"]["approval"]), (1, "checked"))
        self.assertIn("a person confirms", " ".join(report["to_review"]))   # approved words confirm no limit

    def test_a_name_without_a_roster_is_not_checked(self):
        code, out, report = self.signed("PENDING")
        self.assertEqual(report["cues"]["approval"], "not checked")
        self.assertIn("APPROVAL not checked", out)

    def test_a_roster_that_is_not_valid_is_refused_also_for_a_draft(self):
        self.desk.file("authority.toml", "authority = 'x'\n")
        for by in (None, "steward"):
            self.assertEqual(self.signed(by, "--authority", "authority.toml")[0], 2)

    def test_a_comparison_says_which_report_is_a_draft(self):
        self.signed("steward", "--authority", "authority.toml", first="a.json")
        self.signed(None, first="b.json")
        code, out = self.desk.compare("b.json", 2, "b.json", 2)
        self.assertEqual(code, 1)
        self.assertIn("nobody has approved the cues", out)
        self.assertNotIn("nobody has approved", self.desk.compare("a.json", 2, "a.json", 2)[1])

    def test_candidates_from_a_draft_are_named(self):
        path = self.desk.dir / "S1.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        path.write_text(json.dumps({**data, "profile": {"patterns": {"approved_by": None, "approval": "none"}}}), encoding="utf-8")
        report = self.signed("steward", "--authority", "authority.toml")[2]
        self.assertIn("nobody has approved the patterns", " ".join(report["to_review"]))

    def test_an_edited_candidates_report_is_no_way_around_the_draft(self):
        path = self.desk.dir / "S1.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        roster = ("--authority", "authority.toml")
        for edit in ({"approval": "none"}, {"approval": "signed"}, {"approval": None}, {"profile": {"patterns": {"approved_by": None}}},
                     {"approval": "checked", "profile": {"patterns": {"approved_by": None}}}):
            with self.subTest(edit):
                path.write_text(json.dumps({**data, **edit}), encoding="utf-8")
                self.assertIn("nobody has approved the patterns", " ".join(self.signed("steward", *roster)[2]["to_review"]))
        for edit in ({}, {"profile": "x"}, {"profile": {"patterns": ["x"]}}, {"profile": {"patterns": {"approved_by": "A"}}}):
            with self.subTest(edit):   # another tool's report, or one from before the state was kept
                path.write_text(json.dumps({**data, **edit}), encoding="utf-8")
                self.assertNotIn("nobody has approved", " ".join(self.signed("steward", *roster)[2]["to_review"]))

    def test_the_open_points_of_a_claim_are_carried(self):
        self.signed("steward")
        self.desk.file("plain.md", "A loan is a contract.\n")
        _, _, report = self.desk.claim("A loan is a contract.", "A loan is a contract.", (2, 2))
        self.assertNotIn("open point", " ".join(report["to_review"]))
        path = self.desk.dir / "claim.toml"
        path.write_text(path.read_text(encoding="utf-8").replace("disposition", 'open_points = ["the steward has not signed"]\n'
                                                                 "disposition"), encoding="utf-8")
        code, _, report = self.desk.read("--claim", "claim.toml")
        self.assertEqual(code, 1)
        self.assertIn("the claim's open point 1: the steward has not signed", report["to_review"])

    def test_the_template_names_nobody(self):
        self.assertIsNone(qualifiers.read_cues(TEMPLATE)["approved_by"])

    def test_the_digest_is_of_the_words_that_were_read(self):
        path, real = self.desk.file("cues.toml", CUES), ex.tc.read_regular

        def once(name, limit):   # the file is gone after its first reading
            raw = real(name, limit)
            path.unlink()
            return raw
        with unittest.mock.patch.object(ex.tc, "read_regular", once):
            cues = qualifiers.read_cues(path)
        self.assertEqual((cues["approved_by"], cues["sha256"]), ("credit-policy-steward", sha(CUES.encode())))

    def test_an_empty_roster_path_is_no_way_around_the_check(self):
        for by in (None, "reader", "steward"):
            code, out, _ = self.signed(by, "--authority", "")
            self.assertEqual(code, 2, out)
            self.assertIn("authority roster", out)


if __name__ == "__main__":
    unittest.main()
