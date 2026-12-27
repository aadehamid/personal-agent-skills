"""Tests for extract.py: local extraction with spaCy's blank pipeline and rules, and its replay.

Run from this folder. With spaCy (the pinned version in ../SOURCES.md):
    uv run --no-project --python=">=3.11" --with spacy==3.8.21 python -m unittest test_extract
Without it, the tests that need spaCy skip and the rest run; REQUIRE_SPACY=1 turns that skip into a failure.
"""
import hashlib
import importlib.util
import itertools
import json
import os
import shutil
import subprocess
import sys
import tempfile
import tomllib
import unicodedata
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import extract  # noqa: E402

HAVE_SPACY = importlib.util.find_spec("spacy") is not None
NEEDS_SPACY = unittest.skipUnless(HAVE_SPACY or os.environ.get("REQUIRE_SPACY") == "1",
                                  "spaCy is not installed (set REQUIRE_SPACY=1 to fail instead)")

SECRET = "The chairman alone signs every secured loan for his own projects."
POLICY = "\n".join([
    "# Credit policy, issue 7",
    "A secured loan needs two approvals, unless the café board waives it.",
    "A secured loan to a public body needs one approval.",
    "",
    SECRET,
    "The cafe\u0301 board meets monthly.",
]) + "\n"
PATTERNS = [("term-secured-loan", "term", "secured loan"), ("term-cafe-board", "term", "café board"),
            ("term-chairman", "term", "chairman"), ("claim-needs", "claim", "needs"),
            ("exception-unless", "exception", "unless")]

# Each run of extract.py goes through this wrapper: it makes every network attempt fail and says so on stderr,
# and, when SPY is set, writes each text spaCy is given to that file.
WRAPPER = r"""
import os, runpy, socket, sys
def refuse(*args, **kwargs):
    sys.stderr.write("NETWORK ATTEMPT\n")
    raise OSError("network denied by the test")
socket.socket.connect = refuse
socket.create_connection = refuse
socket.getaddrinfo = refuse
if os.environ.get("FAIL_UNLINK"):
    def denied(*args, **kwargs):
        raise PermissionError("unlink denied by the test")
    os.unlink = denied
if os.environ.get("BLOCK_SPACY"):
    sys.modules["spacy"] = None
if os.environ.get("SPY"):
    import spacy.language
    original = spacy.language.Language.__call__
    def spy(self, text, *args, **kwargs):
        with open(os.environ["SPY"], "a", encoding="utf-8") as f:
            f.write(text + "\n<<END>>\n")
        return original(self, text, *args, **kwargs)
    spacy.language.Language.__call__ = spy
script = sys.argv[1]
sys.argv = sys.argv[1:]
sys.path.insert(0, os.path.dirname(script))
runpy.run_path(script, run_name="__main__")
"""


def sha(data):
    return hashlib.sha256(data).hexdigest()


def toml_value(v):
    if isinstance(v, str):
        return json.dumps(v, ensure_ascii=False)
    if isinstance(v, list):
        return "[" + ", ".join(toml_value(x) for x in v) + "]"
    return str(v)


class Project:
    """A temporary folder with documents, a sources record and a patterns file."""

    def __init__(self, case):
        self.case = case
        self.dir = Path(tempfile.mkdtemp())
        case.addCleanup(shutil.rmtree, self.dir, ignore_errors=True)
        self.sources = []

    def file(self, name, data):
        path = self.dir / name
        path.write_bytes(data.encode("utf-8") if isinstance(data, str) else data)
        return path

    def source(self, sid, name, data, **extra):
        path = self.file(name, data)
        entry = {"id": sid, "path": name, "sha256": sha(path.read_bytes()), "version": f"{sid} issue 7",
                 "title": f"{sid} credit policy", "kind": "original", "access": "permitted", **extra}
        self.sources.append({k: v for k, v in entry.items() if v is not None})
        return entry

    def write_sources(self):
        body = 'sources = "ontology-sources/1"\n'
        for s in self.sources:
            body += "\n[[source]]\n" + "".join(f"{k} = {toml_value(v)}\n" for k, v in s.items())
        return self.file("sources.toml", body)

    def patterns(self, patterns=PATTERNS, language="en", extra=""):
        body = f'patterns = "ontology-patterns/1"\nlanguage = "{language}"\napproved_by = "credit steward"\n{extra}'
        for pid, label, phrase in patterns:
            body += f"\n[[pattern]]\nid = {toml_value(pid)}\nlabel = {toml_value(label)}\nphrase = {toml_value(phrase)}\n"
        return self.file("patterns.toml", body)

    def run(self, *args, env=None, file_limit=None):
        if file_limit:
            if sys.platform == "win32":
                self.case.skipTest("needs a limit on file size")
            import resource
        limit = (lambda: resource.setrlimit(resource.RLIMIT_FSIZE, (file_limit, file_limit))) if file_limit else None
        r = subprocess.run([sys.executable, "-c", WRAPPER, str(HERE / "extract.py"), *map(str, args)],
                           capture_output=True, text=True, cwd=self.dir, preexec_fn=limit,
                           env={"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "PYTHONDONTWRITEBYTECODE": "1",
                                **(env or {})}, encoding="utf-8")
        self.case.assertNotIn("NETWORK ATTEMPT", r.stderr)
        return r.returncode, r.stdout + r.stderr

    def extract(self, source="S1", report="candidates.json", draft=None, env=None, file_limit=None):
        args = ["--sources", self.write_sources(), "--patterns", self.dir / "patterns.toml", "--source", source,
                "--report", self.dir / report]
        if draft:
            args += ["--draft-claim", self.dir / draft]
        code, out = self.run(*args, env=env, file_limit=file_limit)
        path = self.dir / report
        report_data = json.loads(path.read_text(encoding="utf-8")) if code != 2 and path.exists() else None
        return code, out, report_data

    def replay(self, report="candidates.json"):
        return self.run("--replay", self.dir / report, "--sources", self.dir / "sources.toml")


def policy_project(case, **extra):
    p = Project(case)
    p.source("S1", "policy.md", POLICY, restricted_lines=[[5, 5]], **extra)
    p.patterns()
    return p


def items(report, label):
    return [i for i in report["items"] if i["label"] == label]


@NEEDS_SPACY
class Approval(unittest.TestCase):
    """Patterns that nobody approved, or that the wrong person signed, never count as approved."""

    def setUp(self):
        self.p = policy_project(self)
        self.p.file("authority.toml", "authority = 'ontology-authority/1'\n[[holder]]\nwho = 'steward'\n"
                  "may_grant = ['read', 'approve']\n[[holder]]\nwho = 'reader'\nmay_grant = ['read', 'draft']\n"
                  "[[holder]]\nwho = 'other-steward'\nmay_grant = ['approve']\ntargets = ['other/']\n")

    def signed(self, by, *more):
        path = self.p.dir / "patterns.toml"
        self.p.patterns()
        line = 'approved_by = "credit steward"\n'
        path.write_text(path.read_text(encoding="utf-8").replace(line, f'approved_by = "{by}"\n' if by else ""), encoding="utf-8")
        for name in ("c.json", "claim.toml"):
            (self.p.dir / name).unlink(missing_ok=True)
        code, out = self.p.run("--sources", self.p.write_sources(), "--patterns", path, "--source", "S1", "--report",
                               self.p.dir / "c.json", "--draft-claim", self.p.dir / "claim.toml", *more)
        return code, out, json.loads((self.p.dir / "c.json").read_text(encoding="utf-8")) if code != 2 else None

    def test_patterns_that_nobody_approved_give_a_draft_and_the_claim_says_so(self):
        code, out, report = self.signed(None)
        patterns = report["profile"]["patterns"]
        self.assertEqual((code, patterns["approved_by"], report["approval"]), (1, None, "none"))
        self.assertIn("nobody has approved the patterns file", report["to_review"][0])
        self.assertEqual(self.p.replay("c.json")[0], 0)
        claim = tomllib.loads((self.p.dir / "claim.toml").read_text(encoding="utf-8"))
        self.assertEqual(claim["open_points"], ["nobody has approved the patterns that found this claim"])
        done = subprocess.run([sys.executable, str(HERE / "trace_claim.py"), "--sources", str(self.p.dir / "sources.toml"),
                               "--claim", str(self.p.dir / "claim.toml"), "--report", str(self.p.dir / "t.json")],
                              capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(done.returncode, 1, done.stderr)
        self.assertIn("TO REVIEW open point 1: nobody has approved the patterns", done.stdout)

    def test_only_a_person_whom_the_roster_lets_approve_counts_as_approver(self):
        roster = ("--authority", self.p.dir / "authority.toml")
        for name in ("PENDING", "reader", "other-steward"):
            with self.subTest(name):
                code, out, _ = self.signed(name, *roster)
                self.assertEqual(code, 2)
                self.assertIn("does not let the person in the patterns file's approved_by approve", out)
        code, out, report = self.signed("steward", *roster)
        self.assertEqual((code, report["approval"]), (0, "checked"), out)
        self.assertNotIn("open_points", (self.p.dir / "claim.toml").read_text(encoding="utf-8"))
        code, out, report = self.signed("PENDING")
        self.assertEqual(report["approval"], "not checked")
        self.assertIn("APPROVAL not checked", out)

    def test_a_skipped_extraction_keeps_the_draft(self):
        self.p.patterns(language="xxx")
        path = self.p.dir / "patterns.toml"
        path.write_text(path.read_text(encoding="utf-8").replace('approved_by = "credit steward"\n', ""), encoding="utf-8")
        code, out, report = self.p.extract()
        self.assertEqual((code, report["extraction"], report["approval"]), (3, "skipped", "none"))
        self.assertIn("nobody has approved the patterns file", report["to_review"][0])
        self.assertIn("local extraction was skipped", report["to_review"][1])
        self.assertIn("APPROVAL none", out)

    def test_an_empty_roster_path_is_no_way_around_the_check(self):
        for by in (None, "reader", "steward"):
            code, out, _ = self.signed(by, "--authority", "")
            self.assertEqual(code, 2, out)
            self.assertIn("authority roster", out)


@NEEDS_SPACY
class Extraction(unittest.TestCase):
    def test_a_term_a_claim_and_an_exception_come_with_original_offsets(self):
        p = policy_project(self)
        code, out, report = p.extract()
        self.assertEqual(code, 0, out)
        self.assertEqual(report["extraction"], "done")
        raw = (p.dir / "policy.md").read_bytes()
        text = raw.decode("utf-8")
        for item in report["items"]:
            a, b = item["chars"]
            self.assertEqual(text[a:b], item["text"], item)
            a, b = item["bytes"]
            self.assertEqual(raw[a:b].decode("utf-8"), item["text"], item)
            self.assertEqual(item["status"], "candidate")
        self.assertEqual([i["text"] for i in items(report, "claim")],
                         ["A secured loan needs two approvals, unless the café board waives it.",
                          "A secured loan to a public body needs one approval."])
        self.assertEqual([i["text"] for i in items(report, "exception")], ["unless the café board waives it."])
        self.assertEqual([i["lines"] for i in items(report, "claim")], [[2, 2], [3, 3]])
        self.assertEqual(items(report, "exception")[0]["patterns"], ["exception-unless"])

    def test_a_repeated_mention_keeps_each_place(self):
        p = policy_project(self)
        code, out, report = p.extract()
        loans = [i for i in items(report, "term") if i["patterns"] == ["term-secured-loan"]]
        self.assertEqual([i["lines"] for i in loans], [[2, 2], [3, 3]])
        self.assertNotEqual(loans[0]["chars"], loans[1]["chars"])
        self.assertEqual(p.replay()[0], 0)

    def test_a_block_too_long_for_spacy_is_reported_and_the_rest_is_read(self):
        long_line = "filler " * 160000
        p = Project(self)
        p.source("S1", "long.md", "# Notes\n" + long_line + "\n\nA secured loan needs two approvals.\n")
        p.patterns()
        code, out, report = p.extract()
        self.assertEqual(code, 1, out)
        self.assertEqual([i["text"] for i in items(report, "claim")], ["A secured loan needs two approvals."])
        self.assertIn("lines 2-2 were not read: the block is longer than spaCy reads at once "
                      "(1000000 characters); a person must check them", report["to_review"])

    def test_a_byte_order_mark_does_not_join_a_heading_to_the_next_line(self):
        for heading in ("# Rules", ""):
            found = []
            for mark in ("", "\ufeff"):
                p = Project(self)
                p.source("S1", "policy.md", mark + heading + "\nA secured loan needs two approvals.\n")
                p.patterns()
                code, out, report = p.extract(draft="claim.toml")
                self.assertEqual(code, 0, out)
                self.assertEqual(p.replay()[0], 0)
                found.append([(i["label"], i["text"], i["lines"], [n - len(mark) for n in i["chars"]])
                              for i in report["items"]])
            self.assertEqual(found[0], found[1])
            self.assertIn("A secured loan needs two approvals.", [i[1] for i in found[1]])

    def test_a_row_of_a_table_is_a_block_of_its_own(self):
        project = Project(self)
        project.source("S1", "rules.csv", 'one,File when due\ntwo,"Members must\npay"\nthree,A fee\n')
        project.patterns([("P1", "claim", "must")])
        report = project.extract()[2]
        self.assertEqual([(i["text"], i["lines"]) for i in report["items"]], [('two,"Members must\npay"', [2, 3])])
        self.assertEqual(project.replay(), (0, "OK item 1\n"))

    def test_a_byte_order_mark_is_not_part_of_the_first_sentence(self):
        p = Project(self)
        p.source("S1", "policy.md", "\ufeffA secured loan needs two approvals.\n")
        p.patterns()
        code, out, report = p.extract(draft="claim.toml")
        claim = items(report, "claim")[0]
        self.assertEqual((claim["text"], claim["chars"], claim["bytes"]),
                         ("A secured loan needs two approvals.", [1, 36], [3, 38]))
        self.assertEqual(p.replay()[0], 0)
        subprocess.run([sys.executable, str(HERE / "trace_claim.py"), "--sources", str(p.dir / "sources.toml"),
                        "--claim", str(p.dir / "claim.toml"), "--report", str(p.dir / "packet.json")],
                       capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(json.loads((p.dir / "packet.json").read_text(encoding="utf-8"))["basis"][0]["status"], "verified")

    def test_a_lone_carriage_return_ends_a_line_as_the_tracer_counts_it(self):
        p = Project(self)
        p.source("S1", "policy.txt", "# Rules\rA secured loan needs two approvals.\rSECRET LINE kept out.\r",
                 restricted_lines=[[3, 3]])
        p.patterns()
        code, out, report = p.extract(draft="claim.toml")
        self.assertEqual(code, 0, out)
        claim = items(report, "claim")[0]
        self.assertEqual((claim["text"], claim["lines"]), ("A secured loan needs two approvals.", [2, 2]))
        self.assertNotIn("SECRET", json.dumps(report) + out)
        code, out = p.replay()
        self.assertEqual(code, 0, out)
        traced = subprocess.run([sys.executable, str(HERE / "trace_claim.py"), "--sources", str(p.dir / "sources.toml"),
                                 "--claim", str(p.dir / "claim.toml"), "--report", str(p.dir / "packet.json")],
                                capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(json.loads((p.dir / "packet.json").read_text(encoding="utf-8"))["basis"][0]["status"], "verified",
                         traced.stdout + traced.stderr)

    def test_a_phrase_matches_whatever_its_case(self):
        p = Project(self)
        p.source("S1", "policy.md", "# Rules\nEvery SECURED LOAN Needs two approvals.\n")
        p.patterns([("term-secured-loan", "term", "Secured Loan"), ("claim-needs", "claim", "needs")])
        code, out, report = p.extract()
        self.assertEqual(code, 0, out)
        self.assertEqual([i["text"] for i in items(report, "term")], ["SECURED LOAN"])
        self.assertEqual([i["text"] for i in items(report, "claim")], ["Every SECURED LOAN Needs two approvals."])

    def test_a_decomposed_accent_matches_and_the_offsets_stay_original(self):
        p = policy_project(self)
        code, out, report = p.extract()
        boards = [i for i in items(report, "term") if i["patterns"] == ["term-cafe-board"]]
        self.assertEqual([i["lines"] for i in boards], [[2, 2], [6, 6]])
        self.assertEqual(boards[0]["text"], "café board")
        self.assertNotIn("normalized", boards[0])
        self.assertEqual(boards[1]["text"], "cafe\u0301 board")
        self.assertEqual(boards[1]["normalized"], "café board")
        self.assertEqual(boards[1]["chars"][1] - boards[1]["chars"][0], 11)
        self.assertEqual(boards[1]["bytes"][1] - boards[1]["bytes"][0], 12)
        code, out = p.replay()
        self.assertEqual(code, 0, out)

    def test_restricted_lines_never_reach_spacy_or_the_report(self):
        p = policy_project(self)
        spy = p.dir / "spy.txt"
        code, out, report = p.extract(env={"SPY": str(spy)})
        self.assertEqual(code, 0, out)
        seen = spy.read_text(encoding="utf-8")
        self.assertIn("A secured loan needs two approvals", seen)
        self.assertNotIn("chairman", seen)
        written = (p.dir / "candidates.json").read_text(encoding="utf-8") + out
        self.assertNotIn("chairman", written)
        self.assertNotIn("for his own projects", written)
        self.assertEqual(report["skipped"], ["1 restricted passage was withheld before processing"])
        self.assertNotIn("5", json.dumps(report["skipped"]))

    def test_a_restricted_source_is_refused_unread(self):
        p = Project(self)
        p.source("S1", "policy.md", POLICY)
        p.source("Board", "minutes.md", SECRET + "\n", access="restricted", title="Board minutes")
        p.patterns()
        spy = p.dir / "spy.txt"
        code, out, report = p.extract(source="Board", env={"SPY": str(spy)})
        self.assertEqual(code, 2, out)
        self.assertIsNone(report)
        self.assertFalse(spy.exists())
        self.assertIn("the chosen source is restricted", out)
        self.assertNotIn("Board minutes", out)
        self.assertFalse((p.dir / "candidates.json").exists())

    def test_a_line_that_repeats_another_restricted_source_is_withheld_before_processing(self):
        for memo in ("Memo\nWe heard that " + SECRET + "\nA secured loan needs two approvals.\n",
                     # the restricted words wrapped across two lines
                     "Memo\nWe heard that The chairman alone signs\nevery secured loan for his own projects.\n"
                     "A secured loan needs two approvals.\n"):
            with self.subTest(memo=memo):
                p = Project(self)
                p.source("S1", "memo.md", memo)
                p.source("S9", "minutes.md", "Minutes\n" + SECRET + "\n", access="restricted")
                p.patterns()
                spy = p.dir / "spy.txt"
                code, out, report = p.extract(env={"SPY": str(spy)})
                self.assertEqual(code, 1, out)
                self.assertNotIn("chairman", spy.read_text(encoding="utf-8"))
                written = (p.dir / "candidates.json").read_text(encoding="utf-8") + out
                self.assertNotIn("chairman", written)
                lines = memo.count("\n") - 2
                verb = "lines were withheld before processing: they repeat" if lines > 1 else \
                    "line was withheld before processing: it repeats"
                self.assertIn(f"{lines} {verb} restricted material; a person with access must check it",
                              report["to_review"])
                self.assertEqual([i["text"] for i in items(report, "claim")], ["A secured loan needs two approvals."])

    def test_a_line_naming_a_restricted_source_never_reaches_spacy(self):
        for memo in ("Memo\nAudit minutes needs approval.\nA secured loan needs two approvals.\n",
                     # the name wrapped across two lines
                     "Memo\nWe read the audit\nminutes today.\nA secured loan needs two approvals.\n"):
            with self.subTest(memo=memo):
                p = Project(self)
                p.source("S1", "memo.md", memo)
                p.source("S9", "minutes.md", "Minutes\n" + SECRET + "\n", access="restricted",
                         title="Audit minutes")
                p.patterns(PATTERNS + [("claim-approval", "claim", "approval")])
                spy = p.dir / "spy.txt"
                code, out, report = p.extract(env={"SPY": str(spy)})
                self.assertEqual(code, 1, out)
                self.assertNotIn("audit", spy.read_text(encoding="utf-8").casefold())
                written = (p.dir / "candidates.json").read_text(encoding="utf-8") + out
                self.assertNotIn("audit", written.casefold())
                self.assertEqual([i["text"] for i in items(report, "claim")], ["A secured loan needs two approvals."])

    def test_a_line_holding_a_restricted_name_without_words_never_reaches_spacy(self):
        # Apart from the words around it, and joined to them.
        for line in ("A loan needs approval. !!!", "A loan needs approval!!!"):
            with self.subTest(line=line):
                p = Project(self)
                p.source("S1", "memo.md", f"Memo\n{line}\nA secured loan needs two approvals.\n")
                p.source("S9", "minutes.md", "Minutes\n" + SECRET + "\n", access="restricted", title="!!!")
                p.patterns()
                spy = p.dir / "spy.txt"
                code, out, report = p.extract(env={"SPY": str(spy)})
                self.assertEqual(code, 1, out)
                self.assertNotIn("!!!", spy.read_text(encoding="utf-8"))
                self.assertNotIn("!!!", (p.dir / "candidates.json").read_text(encoding="utf-8") + out)
                self.assertIn("1 line was withheld before processing: it repeats restricted material; a person with "
                              "access must check it", report["to_review"])

    def test_a_pattern_too_long_for_spacy_is_an_input_error(self):
        p = policy_project(self)
        p.patterns(PATTERNS + [("term-long", "term", "a" * 1_000_001)])
        code, out, report = p.extract()
        self.assertEqual(code, 2, out)
        self.assertIn("pattern 6: the phrase is longer than", out)
        self.assertNotIn("Traceback", out)
        self.assertFalse((p.dir / "candidates.json").exists())

    def test_other_restricted_material_asks_a_person_with_access_to_check(self):
        note = extract.SCREEN_NOTE
        p = policy_project(self)
        code, out, report = p.extract()
        self.assertEqual(code, 0, out)
        self.assertNotIn(note, report["to_review"])
        p = Project(self)
        p.source("S1", "memo.md", "Memo\nA secured loan needs two approvals.\n")
        p.source("S9", "minutes.md", "Minutes\n" + SECRET + "\n", access="restricted", title="Board minutes")
        p.patterns()
        code, out, report = p.extract()
        self.assertEqual(code, 1, out)
        self.assertIn(note, report["to_review"])

    def test_a_report_that_would_repeat_restricted_material_is_refused(self):
        # The chosen document's own title is the title of a restricted source, so the report would repeat it.
        p = Project(self)
        p.source("S1", "memo.md", "Memo\nA secured loan needs two approvals.\n", title="Audit minutes")
        p.source("S9", "minutes.md", "Minutes\n" + SECRET + "\n", access="restricted", title="Audit minutes")
        p.patterns()
        code, out, report = p.extract()
        self.assertEqual(code, 2, out)
        self.assertIn("the report would repeat a restricted source's title; nothing was written", out)
        self.assertNotIn("audit minutes", out.casefold())
        self.assertFalse((p.dir / "candidates.json").exists())
        self.assertFalse((p.dir / "candidates.json").exists())

    def test_an_ambiguous_match_is_listed_and_not_merged(self):
        p = Project(self)
        p.source("S1", "policy.md", "Holds\nA loan on hold needs a second review.\n")
        p.patterns([("term-hold", "term", "hold"), ("exception-hold", "exception", "on hold"),
                    ("claim-needs", "claim", "needs")])
        code, out, report = p.extract()
        self.assertEqual(code, 1, out)
        self.assertEqual(sorted(i["label"] for i in report["items"]), ["claim", "exception", "term"])
        ambiguous = [line for line in report["to_review"] if "ambiguous" in line]
        self.assertEqual(len(ambiguous), 1, report["to_review"])
        self.assertIn("term", ambiguous[0])
        self.assertIn("exception", ambiguous[0])

    def test_no_claim_found_is_not_a_finding_of_absence(self):
        p = Project(self)
        p.source("S1", "policy.md", "Glossary\nA secured loan is a loan backed by collateral.\n")
        p.patterns()
        code, out, report = p.extract()
        self.assertEqual(code, 1, out)
        self.assertEqual(items(report, "claim"), [])
        self.assertIn("no claim candidate was found; this does not show the source makes no claim",
                      report["to_review"])

    def test_the_draft_claim_is_checked_by_the_tracer(self):
        p = policy_project(self)
        code, out, report = p.extract(draft="claim.toml")
        self.assertEqual(code, 0, out)
        draft = (p.dir / "claim.toml").read_text(encoding="utf-8")
        self.assertIn('disposition = "open"', draft)
        trace = subprocess.run([sys.executable, str(HERE / "trace_claim.py"), "--sources", p.dir / "sources.toml",
                                "--claim", p.dir / "claim.toml", "--report", p.dir / "packet.json"],
                               capture_output=True, text=True,
                               env={"PATH": "/usr/bin:/bin", "PYTHONDONTWRITEBYTECODE": "1"}, encoding="utf-8")
        self.assertEqual(trace.returncode, 0, trace.stdout + trace.stderr)
        packet = json.loads((p.dir / "packet.json").read_text(encoding="utf-8"))
        self.assertEqual(packet["basis"][0]["status"], "verified")
        self.assertEqual(packet["exception"]["basis"][0]["status"], "verified")
        self.assertEqual(packet["claim"]["statement_is"], "proposed wording, not a quotation")

    def test_replay_fails_on_a_changed_file_or_a_moved_offset(self):
        p = policy_project(self)
        p.extract()
        self.assertEqual(p.replay()[0], 0)
        report_path = p.dir / "candidates.json"
        report = json.loads(report_path.read_text(encoding="utf-8"))
        report["items"][0]["chars"] = [report["items"][0]["chars"][0] + 1, report["items"][0]["chars"][1] + 1]
        p.file("moved.json", json.dumps(report, ensure_ascii=False))
        code, out = p.replay("moved.json")
        self.assertEqual(code, 1, out)
        self.assertIn("FAILED item 1", out)
        p.file("policy.md", POLICY.replace("two approvals", "three approvals"))
        code, out = p.replay()
        self.assertEqual(code, 1, out)
        self.assertIn("not the version", out)

    def test_the_profile_names_the_pipeline_and_no_trained_component(self):
        import spacy
        p = policy_project(self)
        code, out, report = p.extract()
        profile = report["profile"]
        self.assertEqual(profile["tool"], "spaCy")
        self.assertEqual(profile["version"], spacy.__version__)
        self.assertEqual(profile["language"], "en")
        self.assertEqual(profile["pipeline"], ["sentencizer", "span_ruler"])
        self.assertEqual(profile["trained_components"], [])
        self.assertEqual(profile["patterns"]["sha256"], sha((p.dir / "patterns.toml").read_bytes()))
        self.assertEqual(profile["patterns"]["approved_by"], "credit steward")
        self.assertEqual(report["source"], {"id": "S1", "title": "S1 credit policy", "version": "S1 issue 7",
                                            "sha256": sha((p.dir / "policy.md").read_bytes()),
                                            "read_sha256": report["source"]["read_sha256"]})
        self.assertRegex(report["source"]["read_sha256"], "^[0-9a-f]{64}$")

    def test_a_language_spacy_does_not_have_is_skipped_and_reported(self):
        p = policy_project(self)
        p.patterns(language="zz")
        code, out, report = p.extract()
        self.assertEqual(code, 3, out)
        self.assertEqual(report["extraction"], "skipped")
        self.assertIn("zz", report["reason"])
        self.assertEqual(report["items"], [])

    def test_a_draft_that_cannot_be_written_leaves_no_report(self):
        p = policy_project(self)
        code, out, report = p.extract(draft="missing/claim.toml")
        self.assertEqual(code, 2, out)
        self.assertIn("cannot create the draft claim", out)
        self.assertFalse((p.dir / "candidates.json").exists())

    def test_a_report_that_cannot_be_written_in_full_is_removed(self):
        p = policy_project(self)
        code, out, report = p.extract(file_limit=128)
        self.assertEqual(code, 2, out)
        self.assertIn("cannot write the report in full; nothing was kept", out)
        self.assertFalse((p.dir / "candidates.json").exists())

    def test_a_file_that_cannot_be_removed_is_named_as_left_without_a_traceback(self):
        for case in ("draft", "partial"):
            with self.subTest(case=case):
                p = policy_project(self)
                if case == "draft":
                    code, out, _ = p.extract(report=f"{MARKER}.json", draft="missing/claim.toml",
                                             env={"FAIL_UNLINK": "1"})
                else:
                    code, out, _ = p.extract(report=f"{MARKER}.json", file_limit=128, env={"FAIL_UNLINK": "1"})
                self.assertEqual(code, 2, out)
                self.assertIn("could not be removed", out)
                self.assertNotIn("Traceback", out)
                self.assertNotIn(MARKER, out)

    def test_a_withheld_speaker_asks_a_person_with_access_to_check(self):
        p = Project(self)
        p.source("S1", "memo.md", "Memo\nA secured loan needs two approvals.\n")
        p.source("I1", "interview.txt", "Q: Who signs?\nA: The board.\n", kind="interview", speaker="Dana Credit",
                 attribution="withheld", date="2026-12-01", scope="retail lending only")
        p.patterns()
        code, out, report = p.extract()
        self.assertEqual(code, 1, out)
        self.assertIn(extract.SCREEN_NOTE, report["to_review"])

    def test_replay_fails_when_the_record_names_another_version_or_the_lines_are_restricted_now(self):
        p = Project(self)
        p.source("S1", "memo.md", "Memo\nA secured loan needs two approvals.\n")
        p.patterns()
        p.extract()
        self.assertEqual(p.replay()[0], 0)
        p.sources[0]["sha256"] = "0" * 64
        p.write_sources()
        code, out = p.replay()
        self.assertEqual(code, 1, out)
        self.assertIn("FAILED the sources record names another version of the file", out)
        p.sources[0]["sha256"] = sha((p.dir / "memo.md").read_bytes())
        p.sources[0]["restricted_lines"] = [[2, 2]]
        p.write_sources()
        code, out = p.replay()
        self.assertEqual(code, 1, out)
        self.assertIn("its lines are restricted now", out)

    def test_replay_fails_when_another_source_restricts_a_line_since_then(self):
        p = Project(self)
        p.source("S1", "memo.md", "Memo\n\nA secured loan needs two approvals.\n")
        p.patterns()
        p.extract()
        self.assertEqual(p.replay()[0], 0)
        p.source("S2", "board.md", "A secured loan needs two approvals.\n", access="restricted")
        p.write_sources()
        code, out = p.replay()
        self.assertEqual(code, 1, out)
        self.assertIn("its lines are restricted now", out)
        self.assertNotIn("secured", out)

    def test_an_existing_report_is_not_replaced(self):
        p = policy_project(self)
        p.file("candidates.json", "keep me")
        code, out, report = p.extract()
        self.assertEqual(code, 2, out)
        self.assertEqual((p.dir / "candidates.json").read_text(encoding="utf-8"), "keep me")


@NEEDS_SPACY
class Template(unittest.TestCase):
    def test_the_patterns_template_finds_a_term_a_claim_and_an_exception(self):
        p = Project(self)
        p.source("S1", "policy.md", POLICY, restricted_lines=[[5, 5]])
        shutil.copy(HERE.parent / "templates" / "patterns.toml", p.dir / "patterns.toml")
        code, out, report = p.extract()
        self.assertEqual(code, 1, out)   # a draft: the template names nobody
        self.assertEqual(sorted({i["label"] for i in report["items"]}), ["claim", "exception", "term"])
        self.assertEqual((report["profile"]["patterns"]["approved_by"], report["approval"]), (None, "none"))


class WithoutSpacy(unittest.TestCase):
    """The optional component missing: blocked even where it is installed."""

    def test_extraction_is_skipped_reported_and_the_manual_route_given(self):
        p = policy_project(self)
        code, out, report = p.extract(env={"BLOCK_SPACY": "1"})
        self.assertEqual(code, 3, out)
        self.assertEqual(report["extraction"], "skipped")
        self.assertEqual(report["items"], [])
        self.assertIn("spaCy is not installed", report["reason"])
        self.assertIn("trace_claim.py", " ".join(report["to_review"]))
        self.assertEqual(report["skipped"], ["1 restricted passage was withheld before processing"])
        self.assertNotIn("chairman", (p.dir / "candidates.json").read_text(encoding="utf-8") + out)

    def test_inputs_are_checked_before_spacy_is_needed(self):
        cases = {
            "an unknown label": ([("p1", "approved", "loan")], 'label must be one of'),
            "a repeated pattern id": ([("p1", "term", "loan"), ("p1", "term", "bank")],
                                      "its id is given to an earlier pattern too"),
            "an empty phrase": ([("p1", "term", "  ")], "phrase"),
        }
        for name, (patterns, message) in cases.items():
            with self.subTest(name):
                p = policy_project(self)
                p.patterns(patterns)
                code, out, report = p.extract(env={"BLOCK_SPACY": "1"})
                self.assertEqual(code, 2, out)
                self.assertIn(message, out)
                self.assertFalse((p.dir / "candidates.json").exists())

    def test_a_file_that_is_not_the_recorded_version_is_refused(self):
        # The chosen source is read, and its version checked, before anything else; with or without restricted lines.
        for ranges in (None, ((5, 5),)):
            message = "the chosen source is not the version recorded (sha256)"
            with self.subTest(ranges=ranges):
                p = Project(self)
                p.source("S1", "policy.md", POLICY, restricted_lines=[list(r) for r in ranges] if ranges else None)
                p.patterns()
                p.file("policy.md", POLICY + "Added later.\n")
                code, out, report = p.extract(env={"BLOCK_SPACY": "1"})
                self.assertEqual(code, 2, out)
                self.assertIn(message, out)

    def test_a_file_that_is_not_text_is_refused(self):
        for tail in (b"caf\xe9\n", "caf\ufffd\n".encode()):
            with self.subTest(tail=tail):
                p = Project(self)
                p.source("S1", "scan.txt", POLICY.encode() + tail)
                p.patterns()
                code, out, report = p.extract(env={"BLOCK_SPACY": "1"})
                self.assertEqual(code, 2, out)
                self.assertIn("not UTF-8 text", out)

    def test_only_an_original_document_is_read(self):
        p = Project(self)
        p.source("S1", "policy.md", POLICY)
        p.source("S2", "policy.txt", POLICY, kind="compiled", compiled_from="S1", method="converter")
        p.patterns()
        code, out, report = p.extract(source="S2", env={"BLOCK_SPACY": "1"})
        self.assertEqual(code, 2, out)
        self.assertIn("extract from an original document", out)

    def test_a_compiled_copy_of_restricted_material_elsewhere_in_the_record_is_protected(self):
        p = Project(self)
        p.source("S1", "memo.md", "Memo\nA secured loan needs two approvals.\n")
        p.source("S9", "minutes.md", "Minutes\n" + SECRET + "\n", access="restricted", title="Board minutes")
        p.source("S10", "minutes.txt", "Minutes, scanned\nThe treasurer keeps the vault keys at home.\n",
                 kind="compiled", compiled_from="S9", method="converter", title="Scanned board minutes")
        p.patterns()
        code, out, report = p.extract(env={"BLOCK_SPACY": "1"})
        self.assertEqual(code, 3, out)
        self.assertNotIn("Traceback", out)
        self.assertNotIn("S10", out)
        self.assertNotIn("vault keys", (p.dir / "candidates.json").read_text(encoding="utf-8"))

    def test_replay_checks_that_chars_and_bytes_name_the_same_place(self):
        p = Project(self)
        p.source("S1", "memo.md", "Memo\nloan loan\n")
        p.write_sources()
        report = {"candidates": extract.CANDIDATES_VERSION,
                  "source": {"id": "S1", "sha256": sha((p.dir / "memo.md").read_bytes()),
                             "read_sha256": sha(b"Memo\nloan loan")},
                  "items": [{"n": 1, "text": "loan", "chars": [5, 9], "bytes": [10, 14]}]}
        p.file("candidates.json", json.dumps(report))
        code, out = p.replay()
        self.assertEqual(code, 1, out)
        self.assertIn("FAILED item 1", out)
        report["items"][0]["bytes"] = [5, 9]
        p.file("candidates.json", json.dumps(report))
        self.assertEqual(p.replay()[0], 0)
        report["items"][0]["chars"] = [5, 10]
        p.file("candidates.json", json.dumps(report))
        code, out = p.replay()
        self.assertEqual(code, 1, out)
        self.assertIn("FAILED item 1: the characters at its offsets are not its text", out)

    def test_a_pattern_that_repeats_restricted_material_is_refused_before_spacy(self):
        p = Project(self)
        p.source("S1", "memo.md", "Memo\nA loan needs approval.\n")
        p.source("S9", "vault.md", "Vault\n" + SECRET + "\n", access="restricted", title="Secret vault")
        p.patterns([("claim-needs", "claim", "needs"), (MARKER, "term", "Secret vault")])
        # With spaCy blocked, a check made after the pipeline would skip with exit 3: exit 2 shows it comes first.
        code, out, report = p.extract(env={"BLOCK_SPACY": "1"})
        self.assertEqual(code, 2, out)
        self.assertIn("pattern 2 repeats restricted material", out)
        self.assertNotIn("secret", out.casefold())
        self.assertNotIn(MARKER, out)
        self.assertFalse((p.dir / "candidates.json").exists())

    def test_a_pattern_that_writes_a_restricted_name_another_way_is_refused(self):
        long = "one, two three four five six seven"
        for title, phrase in (("Secret, vault", "secret vault"), ("Secret  vault", "secret vault"),
                              (long, long.replace(",", ""))):
            p = Project(self)
            p.source("S1", "memo.md", "Memo\nA loan needs approval.\n")
            p.source("S9", "vault.md", "Vault\n" + SECRET + "\n", access="restricted", title=title)
            p.patterns([("claim-needs", "claim", "needs"), ("term-name", "term", phrase)])
            code, out, report = p.extract(env={"BLOCK_SPACY": "1"})
            self.assertEqual(code, 2, out)
            self.assertIn("pattern 2 repeats restricted material", out)

    def test_a_pattern_id_that_is_a_restricted_name_is_refused(self):
        for pid, code in (("secret-vault", 2), ("secret-vault-2", 3)):
            p = Project(self)
            p.source("S1", "memo.md", "Memo\nA loan needs approval.\n")
            p.source("S9", "vault.md", "Vault\n" + SECRET + "\n", access="restricted", title="Secret, vault")
            p.patterns([(pid, "claim", "needs")])
            self.assertEqual(p.extract(env={"BLOCK_SPACY": "1"})[0], code, pid)

    def test_a_screened_text_may_be_spaced_in_any_way(self):
        hit = extract.screen([("a title", "!!! ???"), ("an id", "S1")], set())
        self.assertEqual([hit(v) for v in ("so !!!\n ??? now", "see (S1)", "S10 !!! ?")], ["a title", "an id", None])

    def test_a_pattern_joining_a_restricted_name_to_a_word_is_refused(self):
        p = Project(self)
        p.source("S1", "memo.md", "Memo\nA loan needs approval.\n")
        p.source("S9", "vault.md", "Vault\n" + SECRET + "\n", access="restricted", title="!!!")
        p.patterns([("claim-needs", "claim", "needs"), ("term-approval", "term", "approval!!!")])
        code, out, report = p.extract(env={"BLOCK_SPACY": "1"})
        self.assertEqual(code, 2, out)
        self.assertIn("pattern 2 repeats restricted material", out)

    def test_a_byte_copy_of_a_restricted_compiled_copy_is_refused(self):
        p = Project(self)
        p.source("S9", "minutes.md", "Minutes\n" + SECRET + "\n", access="restricted", title="Board minutes")
        p.source("S10", "minutes.txt", "Minutes, scanned\nThe treasurer keeps the vault keys at home.\n",
                 kind="compiled", compiled_from="S9", method="converter")
        shutil.copyfile(p.dir / "minutes.txt", p.dir / "memo.md")
        p.source("S1", "memo.md", (p.dir / "minutes.txt").read_text(encoding="utf-8"))
        p.patterns()
        code, out, report = p.extract(env={"BLOCK_SPACY": "1"})
        self.assertEqual(code, 2, out)
        self.assertIn("holds the same bytes as source", out)
        self.assertFalse((p.dir / "candidates.json").exists())

    def test_replay_refuses_a_hard_link_to_a_restricted_file_with_a_stale_digest(self):
        p = Project(self)
        p.source("S1", "memo.md", "Secret loan\n")
        os.link(p.dir / "memo.md", p.dir / "private.md")
        p.source("S9", "private.md", "Secret loan\n", access="restricted")
        p.sources[-1]["sha256"] = "0" * 64   # a stale digest
        p.write_sources()
        p.file("r.json", json.dumps({"candidates": extract.CANDIDATES_VERSION,
                                     "source": {"id": "S1", "sha256": sha(b"Secret loan\n")},
                                     "items": [{"text": "Secret loan", "chars": [0, 11], "bytes": [0, 11]}]}))
        code, out = p.replay("r.json")
        self.assertEqual(code, 2, out)
        self.assertIn("records the same file as source", out)
        self.assertNotIn("OK item", out)

    def test_cells_this_tool_cannot_read_ask_a_person_with_access_to_check(self):
        p = Project(self)
        p.source("S1", "policy.md", POLICY)
        p.source("W1", "limits.xlsx", b"PK\xff\xfe a workbook", kind="workbook", protected_columns=["E"])
        p.patterns()
        code, out, report = p.extract(env={"BLOCK_SPACY": "1"})
        self.assertEqual(code, 3, out)
        self.assertIn(extract.tc.WORKBOOK_NOTE, report["to_review"])

    def test_a_workbook_is_not_a_document_to_extract_from(self):
        p = Project(self)
        p.source("W1", "limits.xlsx", "PK a workbook", kind="workbook")
        p.patterns()
        code, out, _ = p.extract("W1", env={"BLOCK_SPACY": "1"})
        self.assertEqual(code, 2, out)

    def test_replay_refuses_a_field_given_twice(self):
        p = Project(self)
        p.source("S1", "memo.md", "Memo\nloan loan\n")
        p.write_sources()
        digest = sha((p.dir / "memo.md").read_bytes())
        p.file("candidates.json", '{"candidates": "%s", "source": {"id": "S1", "sha256": "%s"}, "items": '
               '[{"text": "loan", "chars": [5, 9], "bytes": [10, 14], "chars": [10, 14]}]}'
               % (extract.CANDIDATES_VERSION, digest))
        code, out = p.replay()
        self.assertEqual(code, 2, out)
        self.assertIn("gives a field twice", out)

    def test_a_report_too_large_for_replay_is_not_written(self):
        folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, folder, ignore_errors=True)
        path = folder / "candidates.json"
        report = {"candidates": extract.CANDIDATES_VERSION, "items": [], "skipped": [], "to_review": [],
                  "extraction": "done", "source": {"id": "S1", "title": "t", "version": "v", "sha256": "0" * 64},
                  "padding": "x" * 400}
        original = extract.REPORT_LIMIT
        extract.REPORT_LIMIT = 300
        self.addCleanup(setattr, extract, "REPORT_LIMIT", original)
        with self.assertRaises(extract.Invalid) as raised:
            extract.write_report(report, path)
        self.assertIn("larger than replay reads", str(raised.exception))
        self.assertFalse(path.exists())

    def test_replay_reads_only_an_original_that_is_text(self):
        p = Project(self)
        p.source("S1", "memo.md", "Memo\nloan\n")
        p.source("S2", "memo.txt", "Other\n", kind="compiled", compiled_from="S1", method="converter")
        p.source("S3", "bad.md", b"\xffloan\n")
        p.write_sources()
        compiled = {"candidates": extract.CANDIDATES_VERSION,
                    "source": {"id": "S2", "sha256": sha((p.dir / "memo.txt").read_bytes())},
                    "items": [{"n": 1, "text": "Other", "chars": [0, 5], "bytes": [0, 5]}]}
        p.file("candidates.json", json.dumps(compiled))
        code, out = p.replay()
        self.assertEqual(code, 2, out)
        self.assertIn("the report's source is not an original document", out)
        not_text = {"candidates": extract.CANDIDATES_VERSION,
                    "source": {"id": "S3", "sha256": sha((p.dir / "bad.md").read_bytes())},
                    "items": [{"n": 1, "text": "loan", "chars": [1, 5], "bytes": [1, 5]}]}
        p.file("candidates.json", json.dumps(not_text))
        code, out = p.replay()
        self.assertEqual(code, 1, out)
        self.assertIn("FAILED the file is not text", out)

    def test_replay_needs_no_spacy(self):
        p = policy_project(self)
        p.extract(env={"BLOCK_SPACY": "1"})
        code, out = p.run("--replay", p.dir / "candidates.json", "--sources", p.dir / "sources.toml",
                          env={"BLOCK_SPACY": "1"})
        self.assertEqual(code, 0, out)


# The pure rules, over every small case.

MARKER = "Zanzibar-Quill"


class ErrorsNeverEcho(unittest.TestCase):
    """An error names the field and the position, never a value, path or name the person supplied."""

    def test_no_error_repeats_a_value_from_the_inputs(self):
        def unknown_source(p):
            return {"source": MARKER}
        def existing_report(p):
            p.file(f"{MARKER}.json", "keep me")
            return {"report": f"{MARKER}.json"}
        def existing_draft(p):
            p.file(f"{MARKER}.toml", "keep me")
            return {"draft": f"{MARKER}.toml"}
        def repeated_pattern_id(p):
            p.patterns([(MARKER, "term", "loan"), (MARKER, "term", "bank")])
        def missing_patterns(p):
            (p.dir / "patterns.toml").unlink()
        for mistake in (unknown_source, existing_report, existing_draft, repeated_pattern_id, missing_patterns):
            with self.subTest(mistake.__name__):
                p = policy_project(self)
                code, out, _ = p.extract(**(mistake(p) or {}), env={"BLOCK_SPACY": "1"})
                self.assertEqual(code, 2, out)
                self.assertTrue(out.startswith("ERROR "), out)
                self.assertNotIn(MARKER.casefold(), out.casefold())

    def test_replay_never_repeats_a_value_from_the_report(self):
        p = Project(self)
        p.source("S1", "memo.md", "Memo\nloan loan\n")
        p.write_sources()
        for chars in ([5, 9], [6, 10]):
            with self.subTest(chars=chars):
                report = {"candidates": extract.CANDIDATES_VERSION,
                          "source": {"id": "S1", "sha256": sha((p.dir / "memo.md").read_bytes())},
                          "items": [{"n": MARKER, "text": "loan", "chars": chars, "bytes": [5, 9]}]}
                p.file("candidates.json", json.dumps(report))
                code, out = p.replay()
                self.assertIn("item 1", out)
                self.assertNotIn(MARKER, out)

    def test_replay_and_command_line_errors_never_repeat_an_argument(self):
        p = policy_project(self)
        p.write_sources()
        code, out = p.replay(report=f"{MARKER}.json")
        self.assertEqual(code, 2, out)
        self.assertNotIn(MARKER, out)
        code, out = p.run("--sources", p.dir / "sources.toml", "--replay", "x.json", f"{MARKER}.json")
        self.assertEqual(code, 2, out)
        self.assertNotIn(MARKER, out)
        self.assertIn("ERROR the command line is not valid", out)


class Rules(unittest.TestCase):
    def test_permitted_runs_cover_every_line_but_the_restricted_ones(self):
        spans = [(a, b) for a in range(1, 8) for b in range(a, 8)]
        for n in range(0, 7):
            for ranges in itertools.chain([[]], ([r] for r in spans), itertools.combinations(spans, 2)):
                runs = extract.permitted_runs(n, list(ranges))
                covered = [line for first, last in runs for line in range(first, last + 1)]
                blocked = {line for a, b in ranges for line in range(a, b + 1)}
                self.assertEqual(covered, [line for line in range(1, n + 1) if line not in blocked], (n, ranges))
                for (f1, l1), (f2, l2) in zip(runs, runs[1:]):
                    self.assertLess(l1 + 1, f2, (n, ranges, runs))

    def test_the_normalization_map_points_back_to_the_original(self):
        alphabet = ["e", "\u0301", "é", "c", "\u0327", " ", "A"]
        for length in range(0, 5):
            for chars in itertools.product(alphabet, repeat=length):
                original = "".join(chars)
                normalized, starts, ends = extract.normalize(original)
                self.assertEqual(normalized, unicodedata.normalize("NFC", original))
                # A unit is a character with its combining marks. A span on unit boundaries maps back exactly;
                # one that cuts a unit maps to the whole units it touches, which hold it.
                edges = {0, len(normalized)} | {k for k in range(1, len(normalized)) if starts[k] != starts[k - 1]}
                for a in range(len(normalized)):
                    for b in range(a + 1, len(normalized) + 1):
                        piece = unicodedata.normalize("NFC", original[starts[a]:ends[b - 1]])
                        if a in edges and b in edges:
                            self.assertEqual(piece, normalized[a:b], (original, a, b))
                        else:
                            self.assertIn(normalized[a:b], piece, (original, a, b))


# CrossHair contracts, checked by the repository's scripts/check.sh.

def permitted_rule(n: int, a: int, b: int) -> bool:
    """
    pre: 0 <= n <= 6 and 1 <= a <= b <= 8
    post: __return__
    """
    runs = extract.permitted_runs(n, [(a, b)])
    inside = all(1 <= first <= last <= n for first, last in runs)
    apart = all(last < a or first > b for first, last in runs)
    count = sum(last - first + 1 for first, last in runs)
    return inside and apart and count == n - max(0, min(b, n) - a + 1)


if __name__ == "__main__":
    unittest.main()
