"""Tests for score.py: what an extraction found, missed and added, against a frozen key.

Run from this folder; no package is needed, because the candidates are written by the tests:
    uv run --no-project --python=">=3.11" python -m unittest test_score
With spaCy one more test runs, which scores what extract.py really finds; REQUIRE_SPACY=1 makes its absence a failure.
"""
import itertools
import json
import subprocess
import sys
import tomllib
import unittest
import unittest.mock
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import extract  # noqa: E402
import score  # noqa: E402
import trace_claim as tc  # noqa: E402
from test_extract import NEEDS_SPACY, WRAPPER, Project, sha, toml_value  # noqa: E402

DOCUMENT = "\n".join([
    "# Loans of cargo bikes",
    "A loan needs a deposit, unless the town waives it.",
    "Who wants a loan in May?",
    "",
    "The mayor never pays a deposit.",
    "",
    "Helmets are free, except on trailers.",
]) + "\n"
CLAIM, UNLESS = "A loan needs a deposit, unless the town waives it.", "unless the town waives it."
HELMETS, EXCEPT = "Helmets are free, except on trailers.", "except on trailers."
KEY = [("term", 2, "loan"), ("term", 2, "deposit"), ("claim", 2, CLAIM), ("exception", 2, UNLESS, True), ("term", 3, "loan"),
       ("claim", 7, HELMETS), ("exception", 7, EXCEPT, False)]
ALL = [("term", "loan", 1), ("term", "deposit", 1), ("claim", CLAIM, 1), ("exception", UNLESS, 1), ("term", "loan", 2),
       ("claim", HELMETS, 1), ("exception", EXCEPT, 1)]
COUNTS = ("answers", "candidates", "exact", "covered", "missed", "added")


class Case(unittest.TestCase):
    def setUp(self):
        self.p = Project(self)
        self.p.source("S1", "bikes.md", DOCUMENT)

    def key(self, items=KEY, **more):
        head = {"key": "ontology-key/1", "task": "bikes-1", "domain": "bikes", "source": "S1",
                "sha256": self.p.sources[0]["sha256"], "written_by": "the second reviewer", **more}
        body = "".join(f"{k} = {toml_value(v)}\n" for k, v in head.items())
        for label, line, text, *rest in items:
            row = {"label": label, "line": line, "text": text}
            body += "\n[[item]]\n" + "".join(f"{k} = {toml_value(v)}\n" for k, v in row.items())
            body += f"critical = {str(rest[0]).lower()}\n" if rest else ""
            body += f"nth = {rest[1]}\n" if len(rest) > 1 else ""
        return self.p.file("key.toml", body)

    def candidates(self, found=ALL, **more):
        """A report as extract.py writes it, with the texts given, each at its nth place in the document."""
        sources = tc.read_sources(self.p.write_sources())
        doc = extract.Text(sources["S1"])
        items = []
        for label, text, nth in found:
            at = -1
            for _ in range(nth):
                at = doc.text.index(text, at + 1)
            items.append({**extract.item(doc, label, at, at + len(text), ["p"]), "n": len(items) + 1})
        report = {"candidates": extract.CANDIDATES_VERSION, "extraction": "done",
                  "source": {"id": "S1", "sha256": doc.sha256,
                             "read_sha256": extract.read_sha256(doc, extract.screened(doc, sources["S1"], sources)[0])},
                  "profile": {"patterns": {"sha256": "ab" * 32, "approved_by": "credit steward"}}, "items": items, **more}
        return self.p.file("candidates.json", json.dumps(report))

    def score(self, *more, report="score.json", code=None):
        done = subprocess.run([sys.executable, "-c", WRAPPER, str(HERE / "score.py"), str(self.p.dir / "candidates.json"),
                               "--sources", str(self.p.dir / "sources.toml"), "--key", str(self.p.dir / "key.toml"),
                               "--report", str(self.p.dir / report), *map(str, more)],
                              capture_output=True, text=True, cwd=self.p.dir, encoding="utf-8")
        said = done.stdout + done.stderr
        self.assertNotIn("NETWORK ATTEMPT", said)
        self.assertNotIn("Traceback", said)
        if code is not None:
            self.assertEqual(done.returncode, code, said)
        path = self.p.dir / report
        data = json.loads(path.read_text(encoding="utf-8")) if path.exists() and done.returncode != 2 else None
        path.unlink(missing_ok=True) if done.returncode != 2 else None
        return data, said

    def refused(self, words):
        data, said = self.score(code=2)
        self.assertIn(words, said)
        self.assertFalse((self.p.dir / "score.json").exists())
        return said

    def counts(self, data, label):
        return tuple(data["labels"][label][k] for k in COUNTS)


class Scores(Case):
    def test_a_perfect_extraction(self):
        self.key()
        self.candidates()
        data, said = self.score("--route", "rules", "--cost", 0, "--seconds", 2, "--reviewer-minutes", 1, code=0)
        self.assertEqual(self.counts(data, "term"), (3, 3, 3, 3, 0, 0))
        self.assertEqual(self.counts(data, "exception"), (2, 2, 2, 2, 0, 0))
        self.assertEqual((data["critical_answers"], data["critical_missed"], data["withheld_answers"], data["missed"]), (1, 0, 0, []))
        entry = tomllib.loads(said[said.index("[[attempt]]"):])["attempt"]
        self.assertEqual(entry, [{"route": "rules", "task": "bikes-1", "domain": "bikes", "outcome": "accepted", "cost": 0,
                                  "elapsed_seconds": 2, "reviewer_minutes": 1, "exact": True, "unsupported_claims": 0,
                                  "missed_exceptions": 0}])

    def test_a_missed_critical_exception_is_named_first_and_rejects_the_attempt(self):
        self.key()
        self.candidates([f for f in ALL if f[0] != "exception" and f[1] != "deposit"])
        data, said = self.score("--route", "rules", "--cost", 0, "--seconds", 2, "--reviewer-minutes", 1, code=1)
        self.assertEqual([(m["label"], m["line"], m["critical"]) for m in data["missed"]],
                         [("exception", 2, True), ("term", 2, False), ("exception", 7, False)])
        self.assertEqual(data["critical_missed"], 1)
        self.assertIn("MISSED CRITICAL exception, line 2", said)
        entry = tomllib.loads(said[said.index("[[attempt]]"):])["attempt"][0]
        self.assertEqual((entry["outcome"], entry["exact"], entry["missed_exceptions"]), ("rejected", False, 2))

    def test_another_missed_exception_still_ends_with_1(self):
        self.key()
        self.candidates(ALL[:-1])
        data, said = self.score("--route", "rules", "--cost", 0, "--seconds", 2, "--reviewer-minutes", 1, code=1)
        self.assertIn("outcome = 'accepted'", said)
        self.assertIn("missed_exceptions = 1", said)

    def test_a_missed_term_is_no_missed_exception(self):
        self.key()
        self.candidates(ALL[1:])
        data, said = self.score("--route", "rules", "--cost", 0, "--seconds", 2, "--reviewer-minutes", 1, code=0)
        self.assertEqual(self.counts(data, "term"), (3, 2, 2, 2, 1, 0))
        self.assertIn("exact = false", said)

    def test_a_candidate_cut_short_misses_and_a_wider_one_covers(self):
        self.key()
        self.candidates([("exception", "unless the town", 1), ("exception", "free, except on trailers.", 1)])
        data, said = self.score(code=1)
        self.assertIn("MISSED CRITICAL exception, line 2, a candidate touches it", said)
        self.assertEqual(self.counts(data, "exception"), (2, 2, 0, 1, 1, 0))
        self.assertEqual([(m["line"], m["touched"]) for m in data["missed"] if m["label"] == "exception"], [(2, True)])
        self.assertEqual((data["labels"]["exception"]["precision_percent"], data["labels"]["exception"]["recall_percent"]), (0, 50))

    def test_one_candidate_does_not_stand_for_two_answers(self):
        self.p.sources.clear()
        self.p.source("S1", "bikes.md", "Pay now, unless it rains, except on Monday.\n")
        self.key([("exception", 1, "unless it rains, except on Monday.", True), ("exception", 1, "except on Monday.", True)])
        self.candidates([("exception", "unless it rains, except on Monday.", 1)])
        data, _ = self.score(code=1)
        self.assertEqual(self.counts(data, "exception"), (2, 1, 1, 1, 1, 0))

    def test_an_added_claim_is_an_unsupported_claim(self):
        """The terms " needs" and "a " stand right beside an answer and share no character with it."""
        self.key()
        self.candidates([*ALL, ("claim", "Who wants a loan in May?", 1), ("term", "town", 1), ("term", " needs", 1), ("term", "a ", 1)])
        data, said = self.score("--route", "rules", "--cost", 3, "--seconds", 2, "--reviewer-minutes", 1, code=0)
        self.assertEqual((self.counts(data, "claim"), self.counts(data, "term")), ((2, 3, 2, 2, 0, 1), (3, 6, 3, 3, 0, 3)))
        self.assertIn("unsupported_claims = 1", said)
        self.assertIn("exact = false", said)

    def test_no_percentage_of_nothing(self):
        self.key([("claim", 2, CLAIM)])
        self.candidates([])
        data, said = self.score(code=0)
        self.assertEqual([data["labels"][k][n] for k in ("claim", "term") for n in ("precision_percent", "recall_percent")],
                         [None, 0, None, None])
        self.assertIn("term: 0 answers, 0 candidates, 0 exact, 0 covered, 0 missed, 0 added; precision none, recall none", said)

    def test_a_document_without_answers_shows_what_is_added(self):
        self.key([], item=[])
        self.candidates([("claim", "Who wants a loan in May?", 1)])
        data, _ = self.score(code=0)
        self.assertEqual(self.counts(data, "claim"), (0, 1, 0, 0, 0, 1))

    def test_a_skipped_extraction_failed_whatever_the_report_lists(self):
        self.key([("term", 2, "loan")])
        self.candidates([("term", "loan", 1)], extraction="skipped", profile=None)
        data, said = self.score("--route", "rules", "--cost", 0, "--seconds", 2, "--reviewer-minutes", 1, code=1)
        self.assertEqual((data["extraction"], self.counts(data, "term")), ("skipped", (1, 0, 0, 0, 1, 0)))
        self.assertIn("outcome = 'failed'", said)

    def test_answers_in_restricted_lines_are_only_counted(self):
        self.p.sources[0]["restricted_lines"] = [[5, 5]]
        self.key([*KEY, ("claim", 5, "The mayor never pays a deposit."), ("exception", 5, "never pays a deposit.", True)])
        self.candidates()
        data, said = self.score(code=0)
        self.assertEqual((data["withheld_answers"], data["critical_answers"], data["missed"]), (2, 1, []))
        self.assertNotIn("mayor", said + json.dumps(data))
        self.assertIn("WITHHELD 2 answers", said)

    def test_an_answer_over_two_paragraphs_is_missed_not_withheld(self):
        self.p.sources.clear()
        self.p.source("S1", "policy.md", "Payment is due Friday, unless\n\nthe board waives it.\n")
        self.key([("exception", 1, "unless\n\nthe board waives it.", True)])
        self.candidates([("exception", "unless", 1)])
        data, said = self.score("--route", "rules", "--cost", 0, "--seconds", 2, "--reviewer-minutes", 1, code=1)
        self.assertEqual((self.counts(data, "exception"), data["withheld_answers"]), ((1, 1, 0, 0, 1, 0), 0))
        self.assertIn("outcome = 'rejected'", said)

    def test_an_answer_that_ends_in_a_restricted_line_is_withheld(self):
        self.p.sources.clear()
        self.p.source("S1", "policy.md", "Pay on Friday, unless\nthe secret board\nwaives it.\n", restricted_lines=[[2, 2]])
        self.key([("exception", 1, "unless\nthe secret board\nwaives it.", True), ("claim", 1, "Pay on Friday")])
        self.candidates([("exception", "unless", 1), ("claim", "Pay on Friday", 1)])
        data, said = self.score(code=0)
        self.assertEqual((self.counts(data, "exception"), data["withheld_answers"]), ((0, 1, 0, 0, 0, 0), 1))
        self.assertNotIn("secret", said + json.dumps(data))

    def test_a_line_that_repeats_another_sources_restricted_text_is_withheld(self):
        self.p.source("S2", "minutes.md", "Helmets are free, except on trailers.\n", access="restricted")
        self.key()
        self.candidates(ALL[:5])
        data, said = self.score(code=0)
        self.assertEqual(data["withheld_answers"], 2)
        self.assertNotIn("trailers", said + json.dumps(data))

    def test_a_candidate_listed_twice_counts_twice_and_covers_once(self):
        self.key([("claim", 2, CLAIM), ("claim", 2, "A loan needs a deposit")])
        self.candidates([("claim", CLAIM, 1), ("claim", CLAIM, 1)])
        data, said = self.score("--route", "rules", "--cost", 0, "--seconds", 2, "--reviewer-minutes", 1, code=0)
        self.assertEqual((self.counts(data, "claim"), data["labels"]["claim"]["precision_percent"]), ((2, 2, 1, 1, 1, 0), 50))
        self.assertIn("exact = false", said)

    def test_an_answer_with_windows_line_ends(self):
        self.p.sources.clear()
        self.p.source("S1", "policy.md", "Pay on Friday, unless the board\r\nwaives it.\r\n")
        self.key([("exception", 1, "unless the board\r\nwaives it.", True)])
        self.candidates([("exception", "unless the board\r\nwaives it.", 1)])
        self.assertEqual(self.counts(self.score(code=0)[0], "exception"), (1, 1, 1, 1, 0, 0))


class OneReading(Case):
    def change_after_reading(self, name, new):
        """The score in this process, with the file replaced just after its first reading."""
        read, path = tc.read_regular, self.p.dir / name

        def reading(where, limit):
            raw = read(where, limit)
            if Path(where) == path and path.read_text(encoding="utf-8") != new:
                path.write_text(new, encoding="utf-8", newline="\n")
            return raw
        with unittest.mock.patch.object(tc, "read_regular", reading):
            return score.score(*(self.p.dir / n for n in ("candidates.json", "sources.toml", "key.toml")))

    def test_the_candidates_scored_are_the_ones_replayed(self):
        self.key()
        good = self.candidates([]).read_text(encoding="utf-8")
        path = self.candidates()
        path.write_text(path.read_text(encoding="utf-8").replace('"text": "loan"', '"text": "lean"'), encoding="utf-8", newline="\n")
        with self.assertRaisesRegex(tc.Invalid, "do not replay"):
            self.change_after_reading("candidates.json", good)
        seen = self.candidates().read_bytes()
        result = self.change_after_reading("candidates.json", good)
        self.assertEqual((result["candidates_sha256"], result["labels"]["term"]["candidates"]), (sha(seen), 3))

    def test_a_key_that_changes_while_it_is_read_is_refused(self):
        self.candidates()
        other = self.key([], item=[]).read_text(encoding="utf-8")
        self.key()
        with self.assertRaisesRegex(tc.Invalid, "not the version expected"):
            self.change_after_reading("key.toml", other)


    def test_a_key_that_appears_after_the_first_reading_is_refused(self):
        self.candidates()
        path = self.key()
        read, seen = tc.read_regular, []

        def reading(where, limit):
            if Path(where) == path and not seen:
                seen.append(where)
                raise FileNotFoundError
            return read(where, limit)
        with unittest.mock.patch.object(tc, "read_regular", reading), self.assertRaisesRegex(tc.Invalid, "not there at first"):
            score.read_key(path)


class Refusals(Case):
    def test_a_missing_key(self):
        self.candidates()
        self.refused("cannot read the key: the file is missing")

    def test_a_skipped_extraction_when_a_line_was_restricted_since(self):
        self.key()
        self.candidates([], extraction="skipped", profile=None)
        self.p.sources[0]["restricted_lines"] = [[2, 2]]
        self.p.write_sources()
        self.refused("do not replay")

    def test_a_skipped_extraction_of_another_version(self):
        self.key()
        self.candidates(extraction="skipped", profile=None, source={"id": "S1", "sha256": "0" * 64})
        self.refused("do not name the same version")

    def test_a_task_that_repeats_a_restricted_line(self):
        self.p.sources.clear()
        self.p.source("S1", "bikes.md", DOCUMENT + "\nPROJECT-HERON\n", restricted_lines=[[9, 9]])
        self.candidates()
        self.key(task="PROJECT-HERON")
        self.assertNotIn("HERON", self.refused("would repeat"))
        self.key()
        data, said = self.score("--route", "PROJECT-HERON", "--cost", 0, "--seconds", 0, "--reviewer-minutes", 0, code=2)
        self.assertNotIn("HERON", said)

    def test_candidates_that_do_not_replay_get_no_score(self):
        self.key()
        path = self.candidates()
        report = json.loads(path.read_text(encoding="utf-8"))
        report["items"][0]["text"] = "lean"
        path.write_text(json.dumps(report), encoding="utf-8", newline="\n")
        self.refused("do not replay")

    def test_candidates_from_restricted_lines_get_no_score(self):
        self.key()
        self.candidates()
        self.p.sources[0]["restricted_lines"] = [[2, 2]]
        self.p.write_sources()
        self.assertNotIn("waives", self.refused("do not replay"))

    def test_a_label_the_key_cannot_have(self):
        self.key()
        path = self.candidates()
        path.write_text(path.read_text(encoding="utf-8").replace('"label": "term"', '"label": "note"', 1), encoding="utf-8", newline="\n")
        self.refused("a label that the key cannot have")

    def test_the_writer_of_the_key_is_somebody_else(self):
        self.candidates()
        for name in (" Credit  Steward", "\uff43redit steward"):
            with self.subTest(name):
                self.key(written_by=name)
                self.refused("somebody else has to write it")
        self.candidates(profile={"patterns": {"approved_by": "Jos\u00e9 Rivera"}})
        self.key(written_by="Jose\u0301 Rivera")
        self.refused("somebody else has to write it")

    def test_patterns_that_nobody_approved_get_no_score(self):
        self.key()
        for more in ({"approval": "none"}, {"profile": {"patterns": {"approved_by": None}}}, {"approval": "checked", "profile": {
                "patterns": {"approved_by": None}}}, {"approval": "none", "extraction": "skipped", "profile": None, "items": []}):
            with self.subTest(more):
                self.candidates(**more)
                self.refused("nobody has approved the patterns")

    def test_the_key_names_this_version_of_this_document(self):
        self.candidates()
        for more in ({"sha256": "0" * 64}, {"source": "S2"}):
            with self.subTest(more):
                self.key(**more)
                self.refused("do not name the same version")

    def test_a_key_that_is_not_valid(self):
        self.candidates()
        for items, words in (([("term", 2, "bank")], "item 1: its text does not start on that line"),
                             ([("term", 1, "loan")], "item 1: its text does not start on that line"),
                             ([("term", 2, "loan", False, 2)], "that often"), ([("term", 9, "loan")], "no such line"),
                             ([("term", 0, "loan")], "line must be a whole number"), ([("note", 2, "loan")], "the label must be"),
                             ([("term", 2, " ")], "text must be"), ([("claim", 2, CLAIM, True)], "only an exception can be critical"),
                             ([("term", 2, "loan"), ("term", 2, "loan")], "item 2 repeats an earlier item"), ([], "missing field item")):
            with self.subTest(items):
                self.key(items)
                self.refused(words)
        for more, words in (({"key": "ontology-key/2"}, "ontology-key/1"), ({"sha256": "x"}, "64 lowercase"),
                            ({"task": "a b"}, "task must be an id"), ({"note": "x"}, "does not know")):
            with self.subTest(more):
                self.key(**more)
                self.refused(words)

    def test_an_error_does_not_repeat_the_key(self):
        self.candidates()
        self.key([("term", 2, "secret words")])
        self.assertNotIn("secret", self.refused("item 1"))

    def test_nothing_is_replaced_and_half_an_attempt_is_refused(self):
        self.key()
        self.candidates()
        for more in (("--route", "rules"), ("--cost", 1), ("--route", "rules", "--cost", 1), ("--route", "a b", "--cost", 0, "--seconds", 0, "--reviewer-minutes", 0),
                     ("--route", "rules", "--cost", -1, "--seconds", 0, "--reviewer-minutes", 0)):
            with self.subTest(more):
                self.score(*more, code=2)
                self.assertFalse((self.p.dir / "score.json").exists())
        self.p.file("score.json", "mine")
        self.score(code=2)
        self.assertEqual((self.p.dir / "score.json").read_text(encoding="utf-8"), "mine")


class Rule(unittest.TestCase):
    def test_every_small_case(self):
        """Every choice of up to three answers and three candidates on four characters, against trying every pairing."""
        spans = [(a, b) for a in range(4) for b in range(a + 1, 5)]
        choices = [c for n in range(4) for c in itertools.combinations(spans, n)]
        for answers in choices:
            for candidates in choices:
                pairs = min(len(answers), len(candidates))
                best = max((sum(c[0] <= a[0] and a[1] <= c[1] for a, c in zip(some, order))
                            for some in itertools.combinations(answers, pairs)
                            for order in itertools.permutations(candidates, pairs)), default=0)
                held = score.covering(list(answers), list(candidates))
                self.assertTrue(held <= set(answers))
                self.assertLessEqual(set(answers) & set(candidates), held)
                self.assertEqual(len(held), best, (answers, candidates))


def covering_rule(a: int, b: int, c: int, d: int, e: int, f: int, g: int, h: int) -> int:
    """Two answers (a..b and c..d) and two candidates (e..f and g..h), anywhere in a document of any length: an answer
    is covered exactly when a candidate can be its own.

    pre: 0 <= a < b and 0 <= c < d and 0 <= e < f and 0 <= g < h
    pre: (a, b) != (c, d) and (e, f) != (g, h)
    post: (__return__ == 0) == (not (e <= a and b <= f) and not (g <= a and b <= h) and not (e <= c and d <= f) and not (g <= c and d <= h))
    post: (__return__ == 2) == ((e <= a and b <= f and g <= c and d <= h) or (g <= a and b <= h and e <= c and d <= f))
    """
    return len(score.covering([(a, b), (c, d)], [(e, f), (g, h)]))


class Real(Case):
    @NEEDS_SPACY
    def test_what_extract_finds_can_be_scored(self):
        self.key()
        self.p.patterns([("loan", "term", "loan"), ("deposit", "term", "deposit"), ("needs", "claim", "needs"),
                         ("unless", "exception", "unless")])
        self.assertNotEqual(self.p.extract()[0], 2)
        data, _ = self.score(code=1)
        self.assertEqual((self.counts(data, "claim"), self.counts(data, "exception")), ((2, 1, 1, 1, 1, 0), (2, 1, 1, 1, 1, 0)))


if __name__ == "__main__":
    unittest.main()
