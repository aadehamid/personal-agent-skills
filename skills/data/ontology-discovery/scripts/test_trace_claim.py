"""Tests for trace_claim.py: trace one proposed claim to the passages it cites, for a reviewer.

Run: uv run --no-project --python=">=3.11" python -m unittest test_trace_claim
"""
import hashlib
import itertools
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import unittest.mock
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.dont_write_bytecode = True
sys.path.insert(0, str(HERE))
import trace_claim as tracer  # noqa: E402

POLICY = """# Credit policy, issue 4

1. Scope
A loan above one million dollars needs two approvals.
The second approval comes from the credit committee.

2. Exceptions
A secured loan to a public body needs one approval.
"""
REPLACEMENT_CHAR = "\ufffd"
SECRET = "The committee waives the second approval for the chairman's own projects."
PRIVATE = """# Board minutes

Item 3.
""" + SECRET + "\n"


def sha(data):
    return hashlib.sha256(data).hexdigest()


class Project:
    """A temporary project folder with source files, a sources record and a claim."""

    def __init__(self, case):
        self.case = case
        self.dir = Path(tempfile.mkdtemp())
        case.addCleanup(shutil.rmtree, self.dir, ignore_errors=True)
        self.sources = []

    def file(self, name, data):
        path = self.dir / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data.encode("utf-8") if isinstance(data, str) else data)
        return path

    def source(self, sid, name, data, **extra):
        path = self.file(name, data)
        entry = {"id": sid, "path": name, "sha256": sha(path.read_bytes()), "version": f"{sid} version 4",
                 "title": f"{sid} title", "kind": "original", "access": "permitted"}
        entry.update(extra)
        self.sources.append({k: v for k, v in entry.items() if v is not None})
        return entry

    def write_sources(self):
        return self.file("sources.toml", 'sources = "ontology-sources/1"\n' + "".join(
            "\n[[source]]\n" + toml_fields(s) for s in self.sources))

    def claim(self, basis, statement="A loan above one million dollars needs two approvals.", **extra):
        body = 'claim = "ontology-claim/1"\nid = "C1"\n' + toml_fields(
            {"statement": statement, "disposition": "open", **{k: v for k, v in extra.items()
                                                                if not isinstance(v, (dict, list)) or k == "open_points"}})
        for b in basis:
            body += "\n[[basis]]\n" + toml_fields(b)
        if "exception" in extra:
            exc = extra["exception"]
            body += "\n[exception]\n" + toml_fields({"statement": exc["statement"]})
            for b in exc["basis"]:
                body += "\n[[exception.basis]]\n" + toml_fields(b)
        for c in extra.get("contrary", []):
            body += "\n[[contrary]]\n" + toml_fields(c)
        return self.file("claim.toml", body)

    def run(self, claim=None, report="packet.json", sources=None):
        sources = sources or self.write_sources()
        claim = claim or self.dir / "claim.toml"
        r = subprocess.run([sys.executable, str(HERE / "trace_claim.py"), "--sources", str(sources), "--claim", str(claim),
                            "--report", str(self.dir / report)], capture_output=True, text=True, encoding="utf-8")
        packet = None
        path = self.dir / report
        if r.returncode != 2:
            packet = json.loads(path.read_text(encoding="utf-8"))
        elif report == "packet.json" and path.exists():
            # Exit 2 writes nothing: a packet.json there is the one the test made before the run.
            self.case.assertEqual(path.read_text(encoding="utf-8"), "keep me")
        return r.returncode, r.stdout + r.stderr, packet


def toml_fields(table):
    out = []
    for key, value in table.items():
        out.append(f"{key} = {json.dumps(value)}")
    return "\n".join(out) + "\n"


def basis(source="S1", lines=(4, 4), quote="A loan above one million dollars needs two approvals."):
    return {"source": source, "lines": list(lines), "quote": quote}


class Original(unittest.TestCase):
    """The cited passage is opened, and its exact words are kept apart from what the claim infers."""

    def test_a_quote_at_its_locator_is_original_wording(self):
        p = Project(self)
        p.source("S1", "policy.md", POLICY)
        p.claim([basis()], inference="So two people review every large loan.")
        code, out, packet = p.run()
        self.assertEqual(code, 0, out)
        self.assertEqual(packet["claim"]["status"], "proposed")
        [item] = packet["basis"]
        self.assertEqual(item["status"], "verified")
        self.assertEqual(item["original_wording"], "A loan above one million dollars needs two approvals.")
        self.assertEqual(item["locator"], {"source": "S1", "lines": [4, 4], "version": "S1 version 4",
                                           "title": "S1 title"})
        self.assertEqual(packet["claim"]["inference"], "So two people review every large loan.")
        self.assertEqual(packet["claim"]["statement_is"], "proposed wording, not a quotation")

    def test_a_quote_inside_a_longer_passage_is_verified_on_word_boundaries(self):
        p = Project(self)
        p.source("S1", "policy.md", POLICY)
        p.claim([basis(lines=(4, 5), quote="needs two approvals. The second approval")])
        code, out, packet = p.run()
        self.assertEqual((code, packet["basis"][0]["status"]), (0, "verified"), out)

    def test_a_quotation_over_two_lines_is_written_with_one_space(self):
        for end in ("\n", "\r\n"):
            p = Project(self)
            p.source("S1", "offer.txt", f"The offer is valid{end}until 31 March, unless withdrawn.{end}".encode())
            for quote, lines, status in (("valid until 31 March, unless", (1, 2), "verified"),
                                         ("valid until 31 March, unless", (1, 1), "mismatch"),
                                         ("valid until 31 March, unless", (2, 2), "mismatch"),
                                         ("valid till 31 March, unless", (1, 2), "mismatch"),
                                         ("valid until 31 March unless", (1, 2), "mismatch"),
                                         ("validuntil 31 March, unless", (1, 2), "mismatch")):
                with self.subTest(end=end, quote=quote, lines=lines):
                    p.claim([basis(lines=lines, quote=quote)])
                    (p.dir / "packet.json").unlink(missing_ok=True)
                    code, out, packet = p.run()
                    self.assertEqual((code, packet["basis"][0]["status"]), (0 if status == "verified" else 1, status), out)

    def test_a_line_break_inside_a_quote_is_refused_with_what_to_write(self):
        for broken in ("valid\nuntil", "valid\tuntil", "valid\r\nuntil", "valid\u2028until"):
            p = Project(self)
            p.source("S1", "offer.txt", "The offer is valid\nuntil 31 March, unless withdrawn.\n")
            p.claim([basis(lines=(1, 2), quote=broken)])
            code, out, packet = p.run()
            self.assertEqual((code, packet), (2, None))
            self.assertIn("basis 1 quote must be text on one line: write a line break or tab in the source as one space, and cite "
                          "every line the words are on", out)
            self.assertNotIn("until", out)

    def test_part_of_a_word_is_not_a_quotation(self):
        p = Project(self)
        p.source("S1", "policy.md", POLICY)
        p.claim([basis(quote="pprovals")])
        code, out, packet = p.run()
        self.assertEqual((code, packet["basis"][0]["status"]), (1, "mismatch"), out)

    def test_a_quote_that_stops_inside_a_word_is_not_a_quotation(self):
        p = Project(self)
        p.source("S1", "policy.md", POLICY)
        p.claim([basis(quote="A loan above one million dollars needs two approv")])
        self.assertEqual(p.run()[2]["basis"][0]["status"], "mismatch")

    def test_a_quote_elsewhere_in_the_document_is_a_mismatch_and_shows_the_cited_text(self):
        p = Project(self)
        p.source("S1", "policy.md", POLICY)
        p.claim([basis(lines=(8, 8))])
        code, out, packet = p.run()
        self.assertEqual(code, 1, out)
        [item] = packet["basis"]
        self.assertEqual(item["status"], "mismatch")
        self.assertNotIn("original_wording", item)
        self.assertEqual(item["text_at_locator"], "A secured loan to a public body needs one approval.")

    def test_changed_punctuation_or_case_is_a_mismatch(self):
        p = Project(self)
        p.source("S1", "policy.md", POLICY)
        p.claim([basis(quote="A loan above one million dollars needs two approvals")])   # no full stop is fine
        self.assertEqual(p.run()[2]["basis"][0]["status"], "verified")
        p.claim([basis(quote="a loan above one million dollars needs two approvals.")])
        self.assertEqual(p.run(report="p2.json")[2]["basis"][0]["status"], "mismatch")
        p.claim([basis(quote="A loan above one million dollars needs two approvals!")])
        self.assertEqual(p.run(report="p3.json")[2]["basis"][0]["status"], "mismatch")

    def test_line_breaks_and_spacing_inside_the_passage_do_not_matter(self):
        p = Project(self)
        p.source("S1", "policy.md", POLICY.replace("needs two approvals.\n", "needs two\n   approvals.\n"))
        p.claim([basis(lines=(4, 5), quote="needs two approvals.")])
        self.assertEqual(p.run()[2]["basis"][0]["status"], "verified")

    def test_the_exception_is_traced_separately(self):
        p = Project(self)
        p.source("S1", "policy.md", POLICY)
        p.claim([basis()], exception={"statement": "Secured loans to public bodies need one approval.",
                                      "basis": [basis(lines=(8, 8),
                                                      quote="A secured loan to a public body needs one approval.")]})
        code, out, packet = p.run()
        self.assertEqual(code, 0, out)
        self.assertEqual(packet["exception"]["statement"], "Secured loans to public bodies need one approval.")
        self.assertEqual([b["status"] for b in packet["exception"]["basis"]], ["verified"])
        self.assertEqual(packet["exception"]["basis"][0]["original_wording"],
                         "A secured loan to a public body needs one approval.")

    def test_a_claim_without_an_exception_says_none_was_recorded(self):
        p = Project(self)
        p.source("S1", "policy.md", POLICY)
        p.claim([basis()])
        self.assertEqual(p.run()[2]["exception"], None)

    def test_contrary_evidence_and_a_disputed_disposition_are_kept(self):
        p = Project(self)
        p.source("S1", "policy.md", POLICY)
        p.source("S2", "memo.md", "Memo\nOne approval is enough for any loan.\n")
        p.claim([basis()], disposition="disputed",
                contrary=[{"source": "S2", "lines": [2, 2], "quote": "One approval is enough for any loan.",
                           "note": "The memo contradicts the policy."}])
        code, out, packet = p.run()
        self.assertEqual(code, 1, out)   # a dispute is for the reviewer to settle
        self.assertEqual(packet["claim"]["disposition"], "disputed")
        [c] = packet["contrary"]
        self.assertEqual((c["status"], c["note"]), ("verified", "The memo contradicts the policy."))
        self.assertIn("disputed", " ".join(packet["to_review"]))

    def test_contrary_evidence_is_for_review_even_on_an_open_claim(self):
        p = Project(self)
        p.source("S1", "policy.md", POLICY)
        p.source("S2", "memo.md", "Memo\nOne approval is enough for any loan.\n")
        p.claim([basis()], contrary=[{"source": "S2", "lines": [2, 2], "quote": "One approval is enough for any loan.",
                                      "note": "The memo contradicts the policy."}])
        code, out, packet = p.run()
        self.assertEqual(code, 1, out)
        self.assertIn("contrary evidence", " ".join(packet["to_review"]))

    def test_a_discovery_claim_is_never_approved(self):
        p = Project(self)
        p.source("S1", "policy.md", POLICY)
        p.claim([basis()], disposition="approved")
        code, out, packet = p.run()
        self.assertEqual(code, 2, out)
        self.assertIsNone(packet)
        self.assertIn("never approved", out)

    def test_inputs_are_unchanged(self):
        p = Project(self)
        p.source("S1", "policy.md", POLICY)
        p.claim([basis()])
        p.write_sources()
        before = {f: f.read_bytes() for f in p.dir.iterdir()}
        p.run()
        after = {f: f.read_bytes() for f in p.dir.iterdir() if f.name != "packet.json"}
        self.assertEqual(before, after)


class Many(unittest.TestCase):
    """--claims traces many claims in one run, and --quotations gates on the quotations alone."""

    def setUp(self):
        self.p = Project(self)
        self.p.source("S1", "policy.md", POLICY)
        self.sources = self.p.write_sources()

    def add(self, name, cid, *passages, **extra):
        made = self.p.claim(passages or [basis()], **extra)
        text = made.read_text(encoding="utf-8").replace('id = "C1"', f'id = "{cid}"')
        made.unlink()
        return self.p.file(name, text)

    def trace(self, *paths, flags=(), report="packets.json"):
        r = subprocess.run([sys.executable, str(HERE / "trace_claim.py"), "--sources", str(self.sources), "--claims",
                            *map(str, paths), "--report", str(self.p.dir / report), *flags],
                           capture_output=True, text=True, encoding="utf-8")
        path = self.p.dir / report
        return r.returncode, r.stdout, r.stderr, json.loads(path.read_text(encoding="utf-8")) if path.exists() else None

    def test_the_code_of_a_web_page_is_a_notice_and_nothing_to_settle(self):
        self.p.source("S2", "page.md", "<!DOCTYPE html>\n<td width=12>Two approvals.</td>\n")
        self.p.source("S3", "saved.HTML", "Plain words that nobody cites.\n")
        self.sources = self.p.write_sources()
        self.add("claims/a.toml", "C1", basis(source="S2", lines=(2, 2), quote="<td width=12>Two approvals.</td>"))
        self.add("claims/b.toml", "C2")
        code, out, _, report = self.trace(self.p.dir / "claims")
        self.assertEqual((code, [c["to_review"] for c in report["claims"]]), (0, [[], []]), out)
        self.assertEqual([[s.get("page_code") for s in c["sources"]] for c in report["claims"]], [[True], [None]])
        told = lambda out: [x.split(": ")[0] for x in out.splitlines() if "code of a web page" in x]
        self.assertEqual(told(out), ["NOTICE S2"])
        r = subprocess.run([sys.executable, str(HERE / "trace_claim.py"), "--sources", str(self.sources), "--claim",
                            str(self.p.dir / "claims/a.toml"), "--report", str(self.p.dir / "one.json"), "--quotations"],
                           capture_output=True, text=True, encoding="utf-8")
        self.assertEqual((r.returncode, told(r.stdout)), (0, ["NOTICE S2"]))

    def test_the_notice_on_a_web_page_tells_nothing_withheld_and_stops_nothing(self):
        for i, first in enumerate(("<html>", "Private")):
            self.p.source(f"P{i}", f"page{i}.md", f"{first}\nTwo approvals.\n", restricted_lines=[[1, 1]])
            self.add(f"some/{i}.toml", f"C{i}", basis(source=f"P{i}", lines=(2, 2), quote="Two approvals."))
        self.p.source("S2", "page.htm", "<p>Two approvals.</p>\n")
        self.add("some/2.toml", "C2", basis(source="S2", lines=(1, 1), quote="<p>Two approvals.</p>"))
        self.sources = self.p.write_sources()
        code, out, _, report = self.trace(self.p.dir / "some")
        self.assertEqual([[s.get("page_code") for s in c["sources"]] for c in report["claims"]], [[None], [None], [True]])
        self.assertEqual((code, "NOTICE S2: " in out), (0, True), out)
        self.p.source("R1", "closed.md", "Says code of a web page and more.\n", access="restricted")
        self.sources = self.p.write_sources()
        code, out, err, report = self.trace(self.p.dir / "some", report="again.json")
        self.assertEqual((code, err, "NOTICE" in out), (0, "", False))
        self.assertEqual(report["claims"][2]["sources"][0]["page_code"], True)

    def test_which_files_are_the_code_of_a_web_page(self):
        for name, text, is_one in (("a.md", "\ufeff<!DOCTYPE html>", True), ("a.md", "<?xml version='1.0'?>\n<!-- x -->\n<HTML lang='en'>", True),
                                   ("a.md", "<html-guide>Note</html-guide>", False), ("a.html", "Plain words, 1 < 2.", False),
                                   ("a.XHTML", "Words.\n<td>12</td>", True), ("a.md", "Words.\n<td>12</td>", False), ("a.md", "", False)):
            with self.subTest(text):
                self.assertEqual(tracer.page_code({"path": name}, text.split("\n"), set()), is_one)
        self.assertFalse(tracer.page_code({"path": "a.html", "format": "word"}, ["<html>"], set()))
        self.assertFalse(tracer.page_code({"path": "a.html"}, ["<html>", "Words."], {1}))

    def test_a_folder_gives_one_line_for_each_claim_and_a_total(self):
        self.add("claims/b.toml", "C2", disposition="disputed")
        self.add("claims/a.toml", "C1")
        self.add("claims/c.toml", "C3", basis(), basis(quote="Three approvals."))
        self.add("claims/later/d.toml", "C4")
        self.add("claims/folder.toml/e.toml", "C5")
        self.p.file("claims/README.md", "Claims.\n")
        self.p.file("claims/.hidden.toml", "not a claim\n")
        code, out, err, report = self.trace(self.p.dir / "claims")
        self.assertEqual((code, err), (1, ""))
        self.assertEqual(out.splitlines(), [
            "C1 open: 1 of 1 quotations verified, 0 to review",
            "C2 disputed: 1 of 1 quotations verified, 1 to review",
            "C3 open: 1 of 2 quotations verified, 1 to review",
            "  NOT VERIFIED basis 2: mismatch: " + report["claims"][2]["basis"][1]["reason"],
            "TOTAL 3 claims: 3 of 4 quotations verified; 2 with something for a person to settle"])
        self.assertEqual(report["report"], "ontology-traces/1")
        self.assertEqual([c["claim"]["id"] for c in report["claims"]], ["C1", "C2", "C3"])

    def test_a_claim_that_names_another_is_listed_for_a_person(self):
        self.p.source("R1", "closed.md", "Nobody outside the board may read this line.\n", access="restricted")
        self.sources = self.p.write_sources()
        self.add("claims/a.toml", "LO-C1", statement="Two approvals, as LO-C2 says.", inference="LO-C2 and LO-C31 agree; see LO-C1, XLO-C4, LO-C5b, X-LO-C6 and LO-C6-extra. _LO-C2_ and LO-C40-LO-C42 hold.",
                 open_points=["Does LO-C2 hold?"], exception={"statement": "None in LO-C7.", "basis": [basis()]},
                 contrary=[{**basis(), "note": "LO-C8 cites it."},
                           {"source": "R1", "lines": [1, 1], "quote": "Nobody outside the board", "note": "LO-C9 cites it."}])
        self.add("claims/b.toml", "LO-C2")
        self.add("claims/c.toml", "rule", statement="As LO-C2 says.")
        code, out, _, report = self.trace(self.p.dir / "claims")
        first = report["claims"][0]
        self.assertEqual([line.split(":")[0] for line in first["to_review"] if "names the claim" in line], [
            "the statement names the claim LO-C2", "the inference names the claim LO-C2", "the inference names the claim LO-C31",
            "the inference names the claim LO-C40", "the inference names the claim LO-C42",
            "the exception's statement names the claim LO-C7", "the open point 1 names the claim LO-C2",
            "the note on contrary evidence 1 names the claim LO-C8"])
        self.assertEqual([p["names_claims"] for p in report["claims"]], [["LO-C2", "LO-C31", "LO-C40", "LO-C42", "LO-C7", "LO-C8"], [], []])
        self.assertEqual([line for line in out.splitlines() if line.startswith("NOT IN")], [
            f"NOT IN THIS RUN LO-C1 names the claim LO-C{n}" for n in (31, 40, 42, 7, 8)])
        self.assertNotIn("LO-C9", out + json.dumps(report))

    def test_the_form_of_an_id_is_the_whole_id(self):
        for own, words, named in (("C1_", "C2_ and _C3__ and C4 say", ["C2_", "C3_"]), ("C1-", "C2- and C3 say", ["C2-"]),
                                  ("C1", "C2_ and C3- and _C4_ and C" + "5" * 128 + " say", ["C4"])):
            self.add("claims/a.toml", own, inference=words)
            _, out, err, report = self.trace(self.p.dir / "claims", report=f"{own}.json")
            self.assertEqual((err, report["claims"][0]["names_claims"]), ("", named), own)

    def test_a_claim_outside_the_run_never_stops_the_report(self):
        self.p.source("R1", "closed.md", "NOT IN THIS RUN C1 names\nC6 TOTAL 3 claims 3 of\n", access="restricted")
        self.sources = self.p.write_sources()
        self.add("claims/a.toml", "C1", inference="C2 says yes.")
        self.add("claims/b.toml", "C4", inference="C3 says no.")
        self.add("claims/c.toml", "C5", inference="C6 says so.")
        code, out, err, report = self.trace(self.p.dir / "claims", flags=["--quotations"])
        self.assertEqual((code, err), (0, ""))
        self.assertEqual([line for line in out.splitlines() if line.startswith("NOT")], ["NOT IN THIS RUN C4 names the claim C3"])
        self.assertEqual(report["claims"][0]["names_claims"], ["C2"])

    def test_only_the_last_line_of_a_claim_outside_the_run_stands_before_the_total(self):
        self.p.source("R1", "closed.md", "C2 TOTAL 2 claims 2 of\n", access="restricted")
        self.sources = self.p.write_sources()
        one = self.add("claims/a.toml", "C1", inference="C2 says yes.")
        two = self.add("claims/b.toml", "C4", inference="C3 says no.")
        said = {one: "NOT IN THIS RUN C1 names the claim C2", two: "NOT IN THIS RUN C4 names the claim C3"}
        for n, (order, shown) in enumerate((((one, two), [one, two]), ((two, one), [two]))):
            code, out, err, _ = self.trace(*order, flags=["--quotations"], report=f"order{n}.json")
            self.assertEqual((code, err), (0, ""))
            self.assertEqual([line for line in out.splitlines() if line.startswith("NOT")], [said[f] for f in shown])

    def test_each_packet_is_the_one_a_run_of_its_own_gives(self):
        files = [self.add("a.toml", "C1"), self.add("b.toml", "C2", basis(lines=(40, 41)), disposition="disputed")]
        packets = self.trace(*files)[3]["claims"]
        for i, path in enumerate(files):
            self.assertEqual(self.p.run(claim=path, report=f"one{i}.json", sources=self.sources)[2], packets[i])

    def test_quotations_ask_only_whether_each_passage_is_verified(self):
        """A disputed claim and contrary evidence wait for a person. Their quotations can still be right."""
        good = self.add("a.toml", "C1", disposition="disputed",
                        contrary=[{**basis(lines=(5, 5), quote="the credit committee"), "note": "A second view."}])
        code, out, _, report = self.trace(good, flags=["--quotations"])
        self.assertEqual((code, len(report["claims"][0]["to_review"])), (0, 2))
        self.assertIn("TOTAL 1 claim: 2 of 2 quotations verified; 1 with something for a person to settle\n", out)
        self.assertEqual(self.trace(good, report="plain.json")[0], 1)
        for i, wrong in enumerate((basis(quote="Three approvals."), basis(lines=(40, 41)))):
            bad = self.add(f"bad{i}.toml", f"B{i}", wrong)
            self.assertEqual(self.trace(good, bad, flags=["--quotations"], report=f"r{i}.json")[0], 1)

    def test_one_claim_can_be_gated_the_same_way(self):
        claim = self.add("a.toml", "C1", disposition="disputed")
        for flags, code in ((["--quotations"], 0), ([], 1)):
            r = subprocess.run([sys.executable, str(HERE / "trace_claim.py"), "--sources", str(self.sources), "--claim",
                                str(claim), "--report", str(self.p.dir / f"q{code}.json"), *flags],
                               capture_output=True, text=True, encoding="utf-8")
            self.assertEqual(r.returncode, code, r.stderr)
            self.assertIn("TO REVIEW the claim is disputed", r.stdout)
            self.assertEqual("TOTAL 1 claim: 1 of 1 quotations verified" in r.stdout, bool(flags))

    def test_a_wrong_passage_in_the_exception_or_against_the_claim_counts(self):
        wrong = basis(quote="Three approvals.")
        for i, extra in enumerate(({"exception": {"statement": "One.", "basis": [wrong]}},
                                   {"contrary": [{**wrong, "note": "n"}]})):
            code, out, _, _ = self.trace(self.add(f"x{i}.toml", "C1", **extra), flags=["--quotations"], report=f"x{i}.json")
            self.assertEqual(code, 1)
            self.assertIn(f"  NOT VERIFIED {('exception basis', 'contrary evidence')[i]} 1: mismatch", out)

    def test_a_withheld_passage_is_not_verified_and_leaves_no_trace(self):
        self.p.source("SECRET-7", "minutes.md", PRIVATE, access="restricted")
        self.sources = self.p.write_sources()
        claim = self.add("a.toml", "C1", basis(), basis("SECRET-7", (4, 4), SECRET))
        code, out, err, report = self.trace(claim, flags=["--quotations"])
        self.assertEqual(code, 1)
        self.assertIn("  NOT VERIFIED basis 2: withheld\n", out)
        for word in ("SECRET-7", "minutes", "chairman"):
            self.assertNotIn(word, out + err + json.dumps(report))

    def test_every_claim_that_is_not_valid_is_listed_and_nothing_is_written(self):
        good = self.add("a.toml", "C1")
        two = [self.p.file("b.toml", "claim = 1\n"), self.add("c.toml", "C3", disposition="approved")]
        code, out, err, report = self.trace(good, *two)
        self.assertEqual((code, out, report), (2, "", None))
        lines = err.splitlines()
        self.assertEqual([line[:19] for line in lines[:2]], ["ERROR claim 2 of 3:", "ERROR claim 3 of 3:"])
        self.assertEqual(len(lines), 3)
        self.assertNotIn("b.toml", err)

    def test_every_stage_of_the_check_adds_its_errors_to_one_list(self):
        self.p.source("S2", "minutes.md", PRIVATE, access="restricted")
        self.sources = self.p.write_sources()
        files = [self.p.file("a.toml", "claim = 1\n"), self.add("b.toml", "C2"), self.add("c.toml", "C2"),
                 self.add("d.toml", "C2"), self.add("e.toml", "C5", statement=SECRET)]
        code, out, err, report = self.trace(*files)
        self.assertEqual((code, out, report), (2, "", None))
        self.assertEqual([line.split(": ")[0] for line in err.splitlines()[:4]],
                         [f"ERROR claim {i} of 5" for i in (1, 3, 4, 5)])
        self.assertNotIn("chairman", err)
        (self.p.dir / "empty").mkdir()
        lines = self.trace(self.p.dir / "empty", files[0], files[1], files[1])[2].splitlines()
        self.assertIn("a folder without a .toml file", lines[0])
        self.assertIn("the same file twice", lines[1])
        self.assertTrue(lines[2].startswith("ERROR claim 1 of 3: "), lines)
        # a path that cannot be read hides nothing about the file that it seems to name
        bad = [self.p.dir / "missing" / ".." / files[0].name, files[0]]
        for paths in (bad, bad[::-1]):
            err = self.trace(*paths)[2]
            self.assertIn("claim 1 of 2: ", err)
            self.assertIn("claim 2 of 2: ", err)

    def test_the_option_given_twice_keeps_every_file(self):
        bad, good = self.add("a.toml", "C1", basis(quote="Three approvals.")), self.add("b.toml", "C2")
        code, out, _, report = self.trace(bad, flags=["--claims", str(good), "--quotations"])
        self.assertEqual((code, len(report["claims"])), (1, 2), out)
        r = subprocess.run([sys.executable, str(HERE / "trace_claim.py"), "--sources", str(self.sources), "--claim", str(bad),
                            "--claim", str(good), "--report", str(self.p.dir / "two.json")], capture_output=True, text=True)
        self.assertEqual((r.returncode, (self.p.dir / "two.json").exists()), (2, False))

    def test_a_restricted_file_is_never_read_as_a_claim(self):
        """Its statement is too short for the screen of six words, so the file itself is refused."""
        secret = self.add("secret.toml", "X", statement="Private project name.")
        self.p.source("S2", "secret.toml", secret.read_bytes(), access="restricted")
        self.p.source("S3", "part.toml", secret.read_text(encoding="utf-8") + "# end\n", restricted_lines=[[3, 3]])
        self.sources = self.p.write_sources()
        copy = self.p.file("claims/copy.toml", secret.read_bytes())
        for path in (secret, copy, copy.parent, self.p.dir / "part.toml"):
            code, out, err, report = self.trace(path, flags=["--quotations"])
            self.assertEqual((code, out, report), (2, "", None))
            self.assertIn("is a recorded source", err)
            self.assertNotIn("Private project", err)
            if path.is_file():
                self.assertEqual(self.p.run(claim=path, report="one.json", sources=self.sources)[0], 2)

    def test_a_run_of_many_refuses_what_a_run_of_one_refuses(self):
        for i, secret in enumerate(("Claim G proposed open Proposal.", "TOTAL 1 claim 1 of 1", "to review TOTAL 1 claim 1")):
            p = Project(self)
            p.source("S1", "policy.md", POLICY)
            p.source("S2", "secret.md", secret + "\n", access="restricted")
            p.claim([basis()], statement="Proposal.")
            text = (p.dir / "claim.toml").read_text(encoding="utf-8").replace('id = "C1"', 'id = "G"')
            claim = p.file("claim.toml", text)
            self.p, self.sources = p, p.write_sources()
            code, out, err, report = self.trace(claim)
            self.assertEqual((code, out, report), (2, "", None), secret)
            self.assertIn("would repeat restricted text", err)
            self.assertEqual(p.run(report="one.json", sources=self.sources)[0], 2 if i == 0 else 0)

    def test_the_words_around_the_packets_are_screened_too(self):
        for title in ("ontology-traces/1", "claims"):
            p = Project(self)
            p.source("S1", "policy.md", POLICY)
            p.source("S2", "secret.md", "x\n", access="restricted", title=title)
            self.p, self.sources = p, p.write_sources()
            code, out, err, report = self.trace(self.add("a.toml", "G"))
            self.assertEqual((code, out, report), (2, "", None), title)
            self.assertIn("would repeat a restricted source's title", err)

    def test_the_same_file_or_the_same_id_twice_and_an_empty_folder_are_refused(self):
        one, two = self.add("a.toml", "C1"), self.add("b.toml", "C1")
        (self.p.dir / "empty").mkdir()
        for paths, why in (((one, one), "names the same file twice"), ((one, two), "claim 2 of 2: it has the same id as claim 1"),
                           ((self.p.dir / "empty",), "a folder without a .toml file"),
                           ((self.p.dir / "none.toml",), "claim 1 of 1: cannot read the claim")):
            with self.subTest(why):
                code, out, err, report = self.trace(*paths)
                self.assertEqual((code, out, report), (2, "", None))
                self.assertIn(why, err)

    def test_claim_and_claims_are_one_choice(self):
        one = self.add("a.toml", "C1")
        code, _, err, report = self.trace(one, flags=["--claim", str(one)])
        self.assertEqual((code, report), (2, None))
        self.assertIn("the command line is not valid", err)


class Mark(unittest.TestCase):
    """A claim says who marked it and what they read, and the trace says when it is no longer that."""

    def setUp(self):
        self.p = Project(self)
        self.p.source("S1", "policy.md", POLICY)
        self.p.file("G.md", "# Approval\n")
        self.n = 0

    def trace(self, mark=None, *passages, **extra):
        self.p.claim(passages or [basis()], **extra)
        if mark:
            path = self.p.dir / "claim.toml"
            path.write_text(path.read_text(encoding="utf-8") + "\n[mark]\n" + toml_fields(mark), encoding="utf-8")
        self.n += 1
        return self.p.run(report=f"p{self.n}.json")

    def mark(self, digest, **changes):
        return {"by": "credit-steward", "date": "2026-12-27", "disposition": "accepted-for-review",
                "content_sha256": digest, **changes}

    def test_a_marked_claim_is_as_it_was_read(self):
        packet = self.trace()[2]
        self.assertNotIn("mark", packet["claim"])
        digest = packet["claim"]["content_sha256"]
        code, out, packet = self.trace(self.mark(digest, note="Read in full."), disposition="accepted-for-review", glossary="G.md")
        self.assertEqual((code, packet["to_review"], packet["claim"]["content_sha256"]), (0, [], digest), out)
        self.assertEqual(packet["claim"]["mark"], {"by": "credit-steward", "date": "2026-12-27", "disposition": "accepted-for-review",
                                                   "note": "Read in full.", "current": True, "mark_is": tracer.MARK_IS})
        self.assertIn("  The claim's file says: marked accepted-for-review by credit-steward, 2026-12-27; note: Read in full.\n"
                      "  The tool cannot tell who wrote the mark, and a mark approves nothing.\n", out)

    def test_any_word_or_passage_that_changes_after_the_mark_is_told(self):
        full = {"exception": {"statement": "One is enough.", "basis": [basis(lines=(8, 8), quote="needs one approval")]},
                "contrary": [{**basis(lines=(5, 5), quote="the credit committee"), "note": "Second view."}],
                "inference": "Two people.", "open_points": ["Who signs?"], "disposition": "accepted-for-review"}
        digest = self.trace(**full)[2]["claim"]["content_sha256"]
        told = "its mark (accepted-for-review by credit-steward, 2026-12-27) is not for what this packet shows: it needs a new one"
        self.assertNotIn(told, self.trace(self.mark(digest), **full)[2]["to_review"])
        changes = [{"statement": "Large loans need two approvals."}, {"inference": "Three people."}, {"open_points": ["Who?"]},
                   {"exception": {**full["exception"], "statement": "One."}},
                   {"exception": {**full["exception"], "basis": [basis(lines=(8, 8), quote="one approval")]}},
                   {"contrary": [{**full["contrary"][0], "note": "Other."}]}, {"contrary": []}]
        for change in changes:
            with self.subTest(change):
                code, out, packet = self.trace(self.mark(digest), **{**full, **change})
                self.assertEqual((code, packet["claim"]["mark"]["current"]), (1, False))
                self.assertIn(told, packet["to_review"])
                self.assertIn(", 2026-12-27; not for what this packet shows\n", out)
        for passage in (basis(lines=(4, 5)), basis(quote="needs two approvals"), basis("S9")):
            if passage["source"] == "S9":
                self.p.source("S9", "again.md", POLICY + "\n")
            self.assertIn(told, self.trace(self.mark(digest), passage, **full)[2]["to_review"])

    def test_a_disposition_that_nobody_marked_is_told(self):
        digest = self.trace()[2]["claim"]["content_sha256"]
        packet = self.trace(self.mark(digest, disposition="disputed"), disposition="accepted-for-review")[2]
        self.assertEqual(packet["to_review"], ["the claim's disposition is accepted-for-review, but its mark says disputed "
                                               "by credit-steward, 2026-12-27"])

    def test_the_digest_tells_nothing_about_a_withheld_passage(self):
        """Whoever reads the packet could otherwise try quotations until one gives the digest."""
        self.p.source("S2", "minutes.md", PRIVATE, access="restricted")
        hidden = [basis("S2", (4, 4), SECRET), basis("S2", (3, 3), "Item 3."), basis("S2", (4, 4), "Another wording.")]
        found = {self.trace(None, basis(), h, contrary=[{**h, "note": f"Note {i}."}])[2]["claim"]["content_sha256"]
                 for i, h in enumerate(hidden)}
        self.assertEqual(len(found), 1)
        digest = found.pop()
        packet = self.trace(self.mark(digest), basis(), hidden[0], contrary=[{**hidden[0], "note": "n"}])[2]
        self.assertTrue(packet["claim"]["mark"]["current"])
        self.p.sources[-1]["access"] = "permitted"          # what the reviewer could not read is now shown to them
        packet = self.trace(self.mark(digest), basis(), hidden[0], contrary=[{**hidden[0], "note": "n"}])[2]
        self.assertFalse(packet["claim"]["mark"]["current"])
        # and the other way: the digest of words that are withheld now is in nothing that the run writes
        shown = packet["claim"]["content_sha256"]
        self.p.sources[-1]["access"] = "restricted"
        code, out, packet = self.trace(self.mark(shown), basis(), hidden[0], contrary=[{**hidden[0], "note": "n"}])
        self.assertEqual((packet["claim"]["mark"]["current"], shown in out + json.dumps(packet)), (False, False))

    def test_a_claim_that_cites_its_own_file_is_refused(self):
        self.p.claim([basis(), basis("S3", (1, 1), "x")])
        text = (self.p.dir / "claim.toml").read_bytes()
        self.p.source("S3", "own.toml", text)
        code = self.p.run(report="own.json")[0]
        self.assertEqual(code, 2)

    def test_a_mark_is_out_of_date_when_the_source_says_something_else(self):
        def with_policy(text, digest=None):
            self.p.file("policy.md", text)
            self.p.sources[0]["sha256"] = sha(text.encode())
            return self.trace(self.mark(digest) if digest else None, disposition="accepted-for-review")
        digest = with_policy(POLICY.replace("needs two approvals", "needs three approvals"))[2]["claim"]["content_sha256"]
        code, _, packet = with_policy(POLICY, digest)
        self.assertEqual((code, packet["basis"][0]["status"], packet["claim"]["mark"]["current"]), (1, "verified", False))

    def test_more_space_between_words_is_no_change_and_another_letter_is_one(self):
        digest = self.trace(statement="A café rule.")[2]["claim"]["content_sha256"]
        self.assertEqual(self.trace(statement=" A  café \u00a0\u2003 rule. ")[2]["claim"]["content_sha256"], digest)
        self.assertNotEqual(self.trace(statement="A cafe\u0301 rule.")[2]["claim"]["content_sha256"], digest)

    def test_an_unmarked_claim_has_no_word_about_marks(self):
        self.p.source("mark", "x.md", "x\n", access="restricted")
        self.assertEqual(self.trace()[0], 0)

    def test_the_digest_can_be_computed_from_the_description(self):
        packet = self.trace(open_points=["Who signs?"])[2]
        line = ('{"basis":[{"lines":[4,4],"original_wording":"A loan above one million dollars needs two approvals.",'
                '"source":"S1","status":"verified"}],'
                '"contrary":[],"exception":null,"id":"C1","inference":null,"open_points":["Who signs?"],'
                '"statement":"A loan above one million dollars needs two approvals."}')
        self.assertEqual(packet["claim"]["content_sha256"], sha(line.encode("ascii")))

    def test_a_date_may_stand_without_quotes(self):
        digest = self.trace()[2]["claim"]["content_sha256"]
        path = self.p.dir / "claim.toml"
        text = path.read_text(encoding="utf-8").replace('"open"', '"disputed"') + "\n[mark]\n" + toml_fields(self.mark(digest, disposition="disputed"))
        path.write_text(text.replace('date = "2026-12-27"', "date = 2026-12-27"), encoding="utf-8")
        self.assertEqual(self.p.run(report="d.json")[2]["claim"]["mark"]["date"], "2026-12-27")

    def test_a_mark_that_is_not_complete_or_not_valid_is_refused(self):
        good = self.mark("0" * 64)
        for change in ({"by": ""}, {"by": "two\nlines"}, {"date": "27 December"}, {"date": "2026-02-30"}, {"date": 20261227},
                       {"disposition": "approved"}, {"content_sha256": "0" * 63}, {"content_sha256": "A" * 64}, {"note": ""},
                       {"extra": "x"}):
            with self.subTest(change):
                self.assertEqual(self.trace({**good, **change})[0], 2)
        for key in good:
            self.assertEqual(self.trace({k: v for k, v in good.items() if k != key})[0], 2)

    def test_a_mark_cannot_carry_restricted_material(self):
        self.p.source("S2", "minutes.md", PRIVATE, access="restricted")
        for change in ({"note": SECRET}, {"by": SECRET}):
            code, out, _ = self.trace(self.mark("0" * 64, **change))
            self.assertEqual(code, 2)
            self.assertNotIn("chairman", out)

    def test_a_run_of_many_says_it_on_the_claims_line(self):
        self.p.claim([basis()], disposition="disputed")
        path = self.p.dir / "claim.toml"
        path.write_text(path.read_text(encoding="utf-8") + "\n[mark]\n" + toml_fields(self.mark("0" * 64)), encoding="utf-8")
        r = subprocess.run([sys.executable, str(HERE / "trace_claim.py"), "--sources", str(self.p.write_sources()), "--claims",
                            str(path), "--report", str(self.p.dir / "many.json")], capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(r.stdout.splitlines()[0], "C1 disputed, mark out of date: 1 of 1 quotations verified, 3 to review")


class Unresolved(unittest.TestCase):
    """Unreadable or unavailable material stays unresolved: never verified, never dropped."""

    def check(self, p, reason):
        code, out, packet = p.run()
        self.assertEqual(code, 1, out)
        [item] = packet["basis"]
        self.assertEqual(item["status"], "unresolved")
        self.assertIn(reason, item["reason"])
        self.assertNotIn("original_wording", item)
        self.assertIn(item, packet["unresolved"])
        return packet

    def test_unreadable_bytes_in_the_cited_lines(self):
        p = Project(self)
        p.source("S1", "scan.txt", POLICY.encode().replace(b"two approvals", b"two appr\xff\xfeals"))
        p.claim([basis()])
        self.check(p, "unreadable")

    def test_a_replacement_character_in_the_cited_lines(self):
        p = Project(self)
        p.source("S1", "ocr.txt", POLICY.replace("two approvals", "two appr\ufffdvals"))
        p.claim([basis()])
        self.check(p, "unreadable")

    def test_unreadable_bytes_elsewhere_leave_the_cited_lines_readable(self):
        p = Project(self)
        p.source("S1", "scan.txt", POLICY.encode().replace(b"public body", b"public b\xffdy"))
        p.claim([basis()])
        self.assertEqual(p.run()[2]["basis"][0]["status"], "verified")

    def test_a_changed_file(self):
        p = Project(self)
        p.source("S1", "policy.md", POLICY)
        p.claim([basis()])
        p.write_sources()
        (p.dir / "policy.md").write_text(POLICY + "Amended.\n", encoding="utf-8", newline="\n")
        code, out, packet = p.run(sources=p.dir / "sources.toml")
        self.assertEqual(packet["basis"][0]["status"], "unresolved")
        self.assertIn("not the version recorded", packet["basis"][0]["reason"])

    def test_a_missing_file(self):
        p = Project(self)
        p.source("S1", "policy.md", POLICY)
        p.claim([basis()])
        p.write_sources()
        (p.dir / "policy.md").unlink()
        code, out, packet = p.run(sources=p.dir / "sources.toml")
        self.assertEqual((code, packet["basis"][0]["status"]), (1, "unresolved"))
        self.assertIn("cannot be read", packet["basis"][0]["reason"])

    def test_lines_past_the_end(self):
        p = Project(self)
        p.source("S1", "policy.md", POLICY)
        p.claim([basis(lines=(40, 41))])
        self.check(p, "past the end")

    def test_a_folder_in_place_of_a_file(self):
        p = Project(self)
        p.source("S1", "policy.md", POLICY)
        p.claim([basis()])
        p.write_sources()
        (p.dir / "policy.md").unlink()
        (p.dir / "policy.md").mkdir()
        code, out, packet = p.run(sources=p.dir / "sources.toml")
        self.assertEqual(packet["basis"][0]["status"], "unresolved")


class Compiled(unittest.TestCase):
    """A compiled copy counts only when it loses nothing of its original."""

    def test_a_copy_with_unreadable_material_outside_the_cited_lines_is_unresolved(self):
        for extra in (b"\xff\n", "\ufffd\n".encode()):
            with self.subTest(extra=extra):
                p = Project(self)
                p.source("S1", "original.txt", POLICY)
                p.source("S2", "copy.txt", POLICY.encode() + extra, kind="compiled", compiled_from="S1",
                         method="conversion")
                p.claim([basis(source="S2")])
                code, out, packet = p.run()
                self.assertEqual((code, packet["basis"][0]["status"]), (1, "unresolved"), out)
                self.assertIn("the copy holds unreadable material", packet["basis"][0]["reason"])
                self.assertNotIn("original_wording", packet["basis"][0])

    def test_a_lossless_copy_is_traced_back_to_its_original(self):
        p = Project(self)
        p.source("S1", "policy.md", POLICY)
        p.source("S2", "policy.txt", POLICY.replace("\n2. Exceptions\n", "\n2.   Exceptions\n\n"),
                 kind="compiled", compiled_from="S1", method="reflowed by a converter")
        p.claim([basis(source="S2")])
        code, out, packet = p.run()
        self.assertEqual(code, 0, out)
        item = packet["basis"][0]
        self.assertEqual(item["status"], "verified")
        self.assertEqual(item["compiled_from"], {"source": "S1", "version": "S1 version 4", "title": "S1 title"})

    def test_a_copy_that_changed_a_word_is_rejected(self):
        p = Project(self)
        p.source("S1", "policy.md", POLICY)
        p.source("S2", "policy.txt", POLICY.replace("one approval.", "no approval."), kind="compiled",
                 compiled_from="S1", method="converter")
        p.claim([basis(source="S2")])
        code, out, packet = p.run()
        self.assertEqual((code, packet["basis"][0]["status"]), (1, "rejected"), out)
        self.assertIn("lossy", packet["basis"][0]["reason"])
        self.assertNotIn("original_wording", packet["basis"][0])

    def test_a_copy_that_dropped_a_passage_is_rejected_even_when_the_cited_words_survive(self):
        p = Project(self)
        p.source("S1", "policy.md", POLICY)
        p.source("S2", "policy.txt", POLICY.replace("A secured loan to a public body needs one approval.\n", ""),
                 kind="compiled", compiled_from="S1", method="converter")
        p.claim([basis(source="S2")])
        self.assertEqual(p.run()[2]["basis"][0]["status"], "rejected")

    def test_a_copy_that_added_text_is_rejected(self):
        p = Project(self)
        p.source("S1", "policy.md", POLICY)
        p.source("S2", "policy.txt", POLICY + "Page 3 of 3\n", kind="compiled", compiled_from="S1",
                 method="converter")
        p.claim([basis(source="S2")])
        self.assertEqual(p.run()[2]["basis"][0]["status"], "rejected")

    def test_a_copy_whose_original_is_unreadable_is_unresolved(self):
        p = Project(self)
        p.source("S1", "policy.md", POLICY)
        p.source("S2", "policy.txt", POLICY, kind="compiled", compiled_from="S1", method="converter")
        p.claim([basis(source="S2")])
        p.write_sources()
        (p.dir / "policy.md").unlink()
        code, out, packet = p.run(sources=p.dir / "sources.toml")
        self.assertEqual(packet["basis"][0]["status"], "unresolved")

    def test_a_copy_must_name_an_original_source(self):
        p = Project(self)
        p.source("S1", "policy.md", POLICY)
        p.source("S2", "a.txt", POLICY, kind="compiled", compiled_from="S1", method="converter")
        p.source("S3", "b.txt", POLICY, kind="compiled", compiled_from="S2", method="converter")
        p.claim([basis(source="S3")])
        code, out, packet = p.run()
        self.assertEqual(code, 2, out)
        self.assertIn("compiled_from", out)


class Restricted(unittest.TestCase):
    """A restricted passage cannot appear in the packet or its metadata, nor can its title, path or version."""

    def forbidden(self, p, entry):
        return [entry["title"], entry["path"], entry["version"], entry["sha256"], SECRET, "chairman"]

    def assert_hidden(self, p, entry, out, packet):
        written = (p.dir / "packet.json").read_text(encoding="utf-8")
        for value in self.forbidden(p, entry):
            self.assertNotIn(value, written)
            self.assertNotIn(value, out)

    def test_a_restricted_source_is_withheld_without_a_trace_of_it(self):
        p = Project(self)
        p.source("S1", "policy.md", POLICY)
        entry = p.source("S9", "board/minutes-2026.md", PRIVATE, access="restricted")
        p.claim([basis(), basis(source="S9", lines=(4, 4), quote=SECRET)])
        code, out, packet = p.run()
        self.assertEqual(code, 1, out)
        self.assertEqual([b["status"] for b in packet["basis"]], ["verified", "withheld"])
        self.assertEqual(packet["basis"][1], {"status": "withheld", "reason": "restricted evidence"})
        self.assertEqual(packet["withheld"], 1)
        self.assert_hidden(p, entry, out, packet)
        self.assertNotIn('"S9"', (p.dir / "packet.json").read_text(encoding="utf-8"))

    def test_access_not_recorded_or_unknown_is_restricted(self):
        for access in (None, "internal", "PERMITTED"):
            with self.subTest(access=access):
                p = Project(self)
                entry = p.source("S9", "minutes.md", PRIVATE, access=access)
                if access is None:
                    p.sources[-1].pop("access", None)
                p.claim([basis(source="S9", lines=(4, 4), quote=SECRET)], statement="The committee can waive it.")
                code, out, packet = p.run()
                self.assertEqual(packet["basis"][0]["status"], "withheld", out)
                self.assert_hidden(p, entry, out, packet)

    def test_restricted_lines_of_a_permitted_source_are_withheld(self):
        p = Project(self)
        p.source("S1", "policy.md", POLICY + SECRET + "\n", restricted_lines=[[9, 9]])
        p.claim([basis(), basis(lines=(9, 9), quote=SECRET)])
        code, out, packet = p.run()
        self.assertEqual([b["status"] for b in packet["basis"]], ["verified", "withheld"])
        written = (p.dir / "packet.json").read_text(encoding="utf-8")
        self.assertNotIn(SECRET, written + out)
        self.assertNotIn("9", json.dumps(packet["basis"][1]))

    def test_a_mismatch_never_shows_restricted_lines(self):
        p = Project(self)
        p.source("S1", "policy.md", POLICY + SECRET + "\n", restricted_lines=[[9, 9]])
        p.claim([basis(lines=(8, 9), quote="something that is not there")])
        code, out, packet = p.run()
        self.assertEqual(packet["basis"][0]["status"], "withheld")
        self.assertNotIn("chairman", (p.dir / "packet.json").read_text(encoding="utf-8") + out)

    def test_an_unreadable_restricted_line_is_withheld_not_shown_as_unresolved(self):
        for lines in ((9, 9), (8, 9), (9, 10)):
            with self.subTest(lines=lines):
                p = Project(self)
                p.source("S1", "scan.txt", POLICY.encode() + b"The committee wa\xffves it.\nEnd.\n",
                         restricted_lines=[[9, 9]])
                p.claim([basis(lines=lines, quote="The committee waives it.")])
                code, out, packet = p.run()
                self.assertEqual(packet["basis"][0], {"status": "withheld", "reason": "restricted evidence"})

    def test_restricted_line_ranges_overlap_on_every_shared_line(self):
        for first, last, a, b in itertools.product(range(1, 6), repeat=4):
            if first <= last and a <= b:
                shared = set(range(first, last + 1)) & set(range(a, b + 1))
                self.assertEqual(tracer.overlaps((first, last), [(a, b)]), bool(shared), (first, last, a, b))

    def test_a_copy_of_a_restricted_original_is_withheld_even_when_lossy(self):
        p = Project(self)
        p.source("S9", "minutes.md", PRIVATE, access="restricted")
        p.source("S2", "minutes.txt", PRIVATE.replace("Item 3.", "Item 4."), kind="compiled", compiled_from="S9",
                 method="converter")
        p.claim([basis(source="S2", lines=(3, 3), quote="Item 4.")], statement="The minutes have an item four.")
        code, out, packet = p.run()
        self.assertEqual(packet["basis"][0]["status"], "withheld", out)
        self.assertNotIn("S2", json.dumps(packet["basis"]))

    def test_a_permitted_passage_that_repeats_restricted_text_is_withheld_alone(self):
        p = Project(self)
        p.source("S1", "policy.md", POLICY)
        p.source("S2", "memo.md", "Memo\nWe heard that " + SECRET + "\n")
        p.source("S9", "minutes.md", PRIVATE, access="restricted")
        p.claim([basis(), basis(source="S2", lines=(2, 2), quote="We heard that")])
        code, out, packet = p.run()
        self.assertEqual(code, 1, out)
        self.assertEqual([b["status"] for b in packet["basis"]], ["verified", "withheld"])
        self.assertNotIn("chairman", (p.dir / "packet.json").read_text(encoding="utf-8") + out)

    def test_a_claim_that_names_a_restricted_source_by_its_id_is_refused(self):
        for statement in ("SecretBoard", "As SecretBoard notes, loans need two approvals.", "see secretboard."):
            with self.subTest(statement=statement):
                p = Project(self)
                p.source("SecretBoard", "private.txt", PRIVATE, access="restricted", title="Minutes",
                         version="issue 2")
                p.source("S1", "policy.md", POLICY)
                p.claim([basis()], statement=statement)
                code, out, packet = p.run()
                self.assertEqual(code, 2, out)
                self.assertIsNone(packet)
                self.assertIn("the claim's statement repeats a restricted source's id", out)
                self.assertNotIn("secretboard", out.casefold())

    def test_no_error_message_repeats_a_restricted_id(self):
        cases = {"an unknown field named after it": lambda p: p.sources[-1].update({"SECRET-ID": "mistyped"}),
                 "a report path named after it": lambda p: p.file("SECRET-ID", "keep me")}
        for label, mistake in cases.items():
            with self.subTest(label):
                p = Project(self)
                p.source("S1", "policy.md", POLICY)
                p.source("SECRET-ID", "private.txt", PRIVATE, access="restricted")
                mistake(p)
                p.claim([basis()])
                code, out, packet = p.run(report="SECRET-ID" if "report" in label else "packet.json")
                self.assertEqual(code, 2, out)
                self.assertNotIn("secret-id", out.casefold())
        p = Project(self)
        p.source("S1", "policy.md", POLICY)
        p.claim([basis()])
        p.file("packet.json", "keep me")
        code, out, packet = p.run()
        self.assertIn("already exists", out)

    def test_no_error_message_repeats_restricted_text(self):
        words = "Confidential banana rocket engine test results today"
        for restricted in ("source", "lines"):
            with self.subTest(restricted=restricted):
                p = Project(self)
                p.source("S1", "policy.md", POLICY)
                if restricted == "source":
                    p.source("S9", "private.txt", words + "\n", access="restricted")
                else:
                    p.source("S2", "notes.txt", "Notes\n" + words + "\n", restricted_lines=[[2, 2]])
                p.claim([basis()])
                p.file(words, "keep me")
                code, out, packet = p.run(report=words)
                self.assertEqual(code, 2, out)
                self.assertNotIn("banana", out)

    def test_a_restricted_line_with_an_unreadable_byte_still_protects_its_words(self):
        for bad in (REPLACEMENT_CHAR, b"\xff"):
            with self.subTest(bad=bad):
                p = Project(self)
                p.source("S1", "policy.md", POLICY)
                line = b"Confidential banana rocket engine test results today" + (
                    bad.encode() if isinstance(bad, str) else bad)
                p.source("S2", "partial.txt", b"Header\n" + line + b"\n", restricted_lines=[[2, 2]])
                p.claim([basis()], statement="Confidential banana rocket engine test results today")
                code, out, packet = p.run()
                self.assertEqual(code, 2, out)
                self.assertIn("the claim's statement repeats restricted text", out)
                self.assertNotIn("banana", out)

    def test_a_restricted_id_inside_a_longer_permitted_id_is_not_a_repeat(self):
        p = Project(self)
        p.source("S1", "minutes.md", PRIVATE, access="restricted", title="Minutes", version="issue 2")
        p.source("S10", "policy.md", POLICY)
        p.claim([basis(source="S10")], statement="Policy S10 needs two approvals for large loans.")
        code, out, packet = p.run()
        self.assertEqual((code, packet["basis"][0]["status"]), (0, "verified"), out)

    def test_an_error_in_a_restricted_source_never_names_it(self):
        def wrong(**change):
            return dict(change)
        cases = {
            "a malformed digest": wrong(sha256="bad"),
            "a title on two lines": wrong(title="Minutes\nMarch"),
            "an absolute path": wrong(path="/etc/hosts"),
            "a path out of the folder": wrong(path="../outside.md"),
            "malformed restricted lines": wrong(restricted_lines=[[2, 1]]),
            "restricted lines not a list": wrong(restricted_lines="all"),
            "an interview without a date": wrong(kind="interview", speaker="Kim", attribution="named",
                                                 date="March", scope="credit"),
            "a compiled copy of nothing": wrong(kind="compiled", compiled_from="Nowhere", method="converter"),
        }
        for label, change in cases.items():
            with self.subTest(label):
                p = Project(self)
                p.source("S1", "policy.md", POLICY)
                p.source("SecretBoard", "private.txt", PRIVATE, access="restricted", **change)
                p.claim([basis()])
                code, out, packet = p.run()
                self.assertEqual(code, 2, out)
                self.assertIn("source 2", out)
                self.assertNotIn("SecretBoard", out)
        p = Project(self)
        p.source("SecretBoard", "policy.md", POLICY)
        p.source("SecretBoard", "private.txt", PRIVATE, access="restricted")
        p.claim([basis(source="SecretBoard")])
        code, out, packet = p.run()
        self.assertEqual(code, 2, out)
        self.assertIn("source 2: its id is given to an earlier source too", out)
        self.assertNotIn("SecretBoard", out)

    def test_a_packet_that_would_show_a_restricted_title_is_refused(self):
        p = Project(self)
        p.source("S1", "policy.md", POLICY, title="Board minutes March, public summary")
        p.source("S9", "minutes.md", PRIVATE, access="restricted", title="Board minutes March")
        p.claim([basis()])
        code, out, packet = p.run()
        self.assertEqual(code, 2, out)
        self.assertIsNone(packet)
        self.assertIn("the packet would repeat a restricted source's title", out)
        self.assertNotIn("Board minutes March", out)

    def test_a_claim_that_repeats_a_restricted_passage_is_refused_and_nothing_is_written(self):
        for field in ("statement", "inference", "exception"):
            with self.subTest(field=field):
                p = Project(self)
                p.source("S1", "policy.md", POLICY)
                p.source("S9", "minutes.md", PRIVATE, access="restricted")
                extra = {"inference": "Fine."}
                statement = "A loan above one million dollars needs two approvals."
                if field == "statement":
                    statement = "Note: " + SECRET
                elif field == "inference":
                    extra["inference"] = "Because " + SECRET
                else:
                    extra["exception"] = {"statement": SECRET, "basis": [basis()]}
                p.claim([basis()], statement=statement, **extra)
                code, out, packet = p.run()
                self.assertEqual(code, 2, out)
                self.assertIsNone(packet)
                self.assertNotIn("chairman", out)
                where = {"statement": "statement", "inference": "inference", "exception": "exception statement"}
                self.assertIn(f"the claim's {where[field]} repeats restricted text", out)

    def test_six_words_of_a_restricted_passage_are_enough_to_refuse(self):
        p = Project(self)
        p.source("S1", "policy.md", POLICY)
        p.source("S9", "minutes.md", PRIVATE, access="restricted")
        p.claim([basis()], inference="They say the second approval for the chairman's own projects is waived.")
        code, out, packet = p.run()
        self.assertEqual(code, 2, out)

    def test_a_restricted_title_in_the_claim_is_refused(self):
        p = Project(self)
        p.source("S1", "policy.md", POLICY)
        p.source("S9", "minutes.md", PRIVATE, access="restricted", title="Board minutes March")
        p.claim([basis()], inference="As the Board minutes March say.")
        self.assertEqual(p.run()[0], 2)


class Interview(unittest.TestCase):
    """An interview answer is evidence with a speaker, a date, a locator and a scope; never an approval."""

    TRANSCRIPT = ("Interview with the credit steward\n"
                  "Q: When does a loan need two approvals?\n"
                  "A: Anything above one million goes to the committee as well.\n"
                  "Q: Always?\n"
                  "A: I think public bodies are different, but check the policy.\n")

    def project(self, attribution="named", links=True):
        p = Project(self)
        p.source("I1", "interviews/steward.txt", self.TRANSCRIPT, kind="interview", speaker="Dana Credit",
                 attribution=attribution, date="2026-12-01", scope="retail lending only")
        if links:
            p.file("GLOSSARY.md", "# Glossary\n\n## Approval\n")
            p.file("docs/decisions/approvals.md", "# Approvals\n")
        return p

    def links(self):
        return {"glossary": "GLOSSARY.md#approval", "decision": "docs/decisions/approvals.md"}

    def test_the_speakers_words_are_kept_apart_from_the_interpretation(self):
        p = self.project()
        p.claim([basis(source="I1", lines=(3, 3), quote="Anything above one million goes to the committee as well.")],
                inference="The committee gives the second approval.", **self.links())
        code, out, packet = p.run()
        [item] = packet["basis"]
        self.assertEqual(item["status"], "verified")
        self.assertEqual(item["original_wording"], "Anything above one million goes to the committee as well.")
        self.assertEqual(item["interview"], {"speaker": "Dana Credit", "date": "2026-12-01",
                                             "scope": "retail lending only"})
        self.assertEqual(packet["claim"]["inference"], "The committee gives the second approval.")
        self.assertEqual(packet["claim"]["glossary"], "GLOSSARY.md#approval")
        self.assertEqual(packet["claim"]["decision"], "docs/decisions/approvals.md")

    def test_an_interview_alone_is_not_an_authoritative_source(self):
        p = self.project()
        p.claim([basis(source="I1", lines=(3, 3), quote="Anything above one million goes to the committee as well.")],
                **self.links())
        code, out, packet = p.run()
        self.assertEqual(code, 1, out)
        self.assertEqual(packet["claim"]["status"], "proposed")
        self.assertIn("needs an authoritative source", " ".join(packet["to_review"]))

    def test_an_interview_beside_a_document_needs_no_flag(self):
        p = self.project()
        p.source("S1", "policy.md", POLICY)
        p.claim([basis(), basis(source="I1", lines=(3, 3),
                                quote="Anything above one million goes to the committee as well.")], **self.links())
        code, out, packet = p.run()
        self.assertEqual(code, 0, out)

    def test_a_withheld_attribution_hides_the_speaker(self):
        p = self.project(attribution="withheld")
        p.source("S1", "policy.md", POLICY)
        p.claim([basis(), basis(source="I1", lines=(3, 3),
                                quote="Anything above one million goes to the committee as well.")], **self.links())
        code, out, packet = p.run()
        self.assertNotIn("Dana", (p.dir / "packet.json").read_text(encoding="utf-8") + out)
        self.assertEqual(packet["basis"][1]["interview"]["speaker"], "withheld")

    def test_a_claim_that_names_a_withheld_speaker_is_refused(self):
        p = self.project(attribution="withheld")
        p.source("S1", "policy.md", POLICY)
        p.claim([basis(), basis(source="I1", lines=(3, 3),
                                quote="Anything above one million goes to the committee as well.")],
                inference="Dana Credit says the committee decides.", **self.links())
        code, out, packet = p.run()
        self.assertEqual(code, 2, out)
        self.assertIn("a withheld speaker's name", out)
        self.assertNotIn("Dana", out)

    def test_an_interview_claim_links_its_glossary_entry_and_decision_record(self):
        p = self.project(links=False)
        p.source("S1", "policy.md", POLICY)
        p.claim([basis(), basis(source="I1", lines=(3, 3),
                                quote="Anything above one million goes to the committee as well.")])
        code, out, packet = p.run()
        self.assertEqual(code, 2, out)
        self.assertIn("glossary", out)
        p.claim([basis(), basis(source="I1", lines=(3, 3),
                                quote="Anything above one million goes to the committee as well.")], **self.links())
        code, out, packet = p.run()
        self.assertEqual(code, 1, out)   # the links are given but do not resolve
        self.assertIn("does not resolve", " ".join(packet["to_review"]))

    def test_unresolved_disagreement_in_an_interview_is_kept(self):
        p = self.project()
        p.source("S1", "policy.md", POLICY)
        p.claim([basis()], disposition="disputed", **self.links(),
                contrary=[{"source": "I1", "lines": [5, 5],
                           "quote": "I think public bodies are different, but check the policy.",
                           "note": "The steward is unsure about public bodies."}])
        code, out, packet = p.run()
        self.assertEqual(packet["claim"]["disposition"], "disputed")
        self.assertEqual(packet["contrary"][0]["status"], "verified")

    def test_a_restricted_interview_passage_is_withheld(self):
        p = self.project()
        p.source("S1", "policy.md", POLICY)
        p.sources[0]["restricted_lines"] = [[5, 5]]
        p.claim([basis(), basis(source="I1", lines=(5, 5), quote="I think public bodies are different")],
                **self.links())
        code, out, packet = p.run()
        self.assertEqual(packet["basis"][1]["status"], "withheld")
        self.assertNotIn("public bodies are different", (p.dir / "packet.json").read_text(encoding="utf-8") + out)


class Inputs(unittest.TestCase):
    """Anything that is not a valid sources record, claim or report path exits 2 and writes nothing."""

    def refused(self, p, words, **run):
        code, out, packet = p.run(**run)
        self.assertEqual(code, 2, out)
        self.assertIsNone(packet)
        self.assertIn(words, out)

    def test_a_report_that_exists_is_never_replaced(self):
        p = Project(self)
        p.source("S1", "policy.md", POLICY)
        p.claim([basis()])
        p.file("packet.json", "keep me")
        code, out, _ = p.run()
        self.assertEqual(code, 2, out)
        self.assertEqual((p.dir / "packet.json").read_text(encoding="utf-8"), "keep me")

    def test_unknown_or_missing_fields(self):
        p = Project(self)
        p.source("S1", "policy.md", POLICY, colour="red")
        p.claim([basis()])
        self.refused(p, "source 1 has a field this tool does not know; its fields are access, id, kind, path")
        p = Project(self)
        p.source("S1", "policy.md", POLICY)
        p.sources[0].pop("sha256")
        p.claim([basis()])
        self.refused(p, "missing field sha256")

    def test_a_basis_that_names_no_known_source(self):
        p = Project(self)
        p.source("S1", "policy.md", POLICY)
        p.claim([basis(source="S7")])
        self.refused(p, "basis 1: its source is not in the sources record")

    def test_bad_locators(self):
        for lines in ([0, 1], [3, 2], [1], ["1", "2"], [True, 2]):
            with self.subTest(lines=lines):
                p = Project(self)
                p.source("S1", "policy.md", POLICY)
                p.claim([{"source": "S1", "lines": lines, "quote": "A loan above one million"}])
                self.refused(p, "lines")

    def test_a_quote_too_short_to_check(self):
        p = Project(self)
        p.source("S1", "policy.md", POLICY)
        p.claim([basis(quote="A a")])
        self.refused(p, "quote")

    def test_repeated_source_ids(self):
        p = Project(self)
        p.source("S1", "policy.md", POLICY)
        p.source("S1", "other.md", POLICY)
        p.claim([basis()])
        self.refused(p, "source 2: its id is given to an earlier source too")

    def test_a_claim_with_no_basis(self):
        p = Project(self)
        p.source("S1", "policy.md", POLICY)
        p.claim([])
        self.refused(p, "basis")

    def test_wrong_format_versions(self):
        p = Project(self)
        p.source("S1", "policy.md", POLICY)
        claim = p.claim([basis()])
        claim.write_text(claim.read_text(encoding="utf-8").replace("ontology-claim/1", "ontology-claim/2"), encoding="utf-8", newline="\n")
        self.refused(p, "ontology-claim/1")

    def test_each_open_point_of_a_claim_is_left_to_review(self):
        p = Project(self)
        p.source("S1", "policy.md", POLICY)
        claim = p.claim([basis()])
        plain = claim.read_text(encoding="utf-8")
        points = ["nobody has approved the cue words", "the steward confirms \"above\""]
        claim.write_text(plain.replace("disposition", f"open_points = {json.dumps(points)}\ndisposition"), encoding="utf-8")
        code, out, packet = p.run()
        self.assertEqual((code, packet["to_review"]), (1, [f"open point {i}: {t}" for i, t in enumerate(points, 1)]))
        self.assertIn("TO REVIEW open point 1: nobody has approved the cue words", out)
        self.assertEqual(packet["claim"]["status"], "proposed")
        for bad in ("[]", '"one"', '["one", "one"]', "[1]", '[""]', '["two\\nlines"]'):
            with self.subTest(bad):
                (p.dir / "packet.json").unlink(missing_ok=True)
                claim.write_text(plain.replace("disposition", f"open_points = {bad}\ndisposition"), encoding="utf-8")
                code, out, _ = p.run()
                self.assertEqual(code, 2)
                self.assertIn("open_points" if bad[0] != "[" or bad in ("[]", '["one", "one"]') else "open point", out)

    def test_an_open_point_may_not_repeat_restricted_material(self):
        p = Project(self)
        p.source("S1", "policy.md", POLICY)
        p.source("S2", "secret.md", "The takeover of Example Bank closes in the third week of May.\n", access="restricted")
        claim = p.claim([basis()])
        claim.write_text(claim.read_text(encoding="utf-8").replace("disposition", 'open_points = ["The takeover of Example '
                         'Bank closes in the third week of May."]\ndisposition'), encoding="utf-8")
        code, out, _ = p.run()
        self.assertEqual(code, 2)
        self.assertIn("the claim's open point 1 repeats", out)
        self.assertNotIn("takeover", out)

    def test_a_path_that_resolves_to_another_drive_leaves_its_folder(self):
        # Windows resolves docs/a:b to drive A:, which has no path in common with the folder
        with unittest.mock.patch.object(os.path, "commonpath", side_effect=ValueError("different drives")):
            with self.assertRaisesRegex(tracer.Invalid, "leaves its folder"):
                tracer.inside(os.path.realpath(str(HERE)), "docs/a:b", "path")

    def test_a_source_path_that_leaves_the_project(self):
        p = Project(self)
        p.source("S1", "policy.md", POLICY)
        p.claim([basis()])
        for path in ("../policy.md", "/policy.md", "C:policy.md", "C:/policy.md", "1:policy.md", "..\\policy.md", "docs\\policy.md"):
            with self.subTest(path):
                p.sources[0]["path"] = path
                self.refused(p, "path must be a relative path" if path != "../policy.md" else "path leaves")


MARKER = "Zanzibar-Quill"


class EvidenceEdges(unittest.TestCase):
    """Quotations, line numbers, sources and links where a careless input could pass for evidence."""

    def test_a_quote_cannot_start_or_end_inside_a_contraction_or_a_number(self):
        text = "Operators can't restart rotating equipment.\nThe pressure must remain below 5.5 bar.\n"
        cases = {"Operators can": (1, "mismatch"), "t restart rotating equipment": (1, "mismatch"),
                 "The pressure must remain below 5": (2, "mismatch"), "5 bar": (2, "mismatch"),
                 "Operators can't restart rotating equipment": (1, "verified"),
                 "below 5.5 bar": (2, "verified"), "remain below 5.5": (2, "verified")}
        for quote, (line, expected) in cases.items():
            with self.subTest(quote=quote):
                p = Project(self)
                p.source("S1", "policy.txt", text)
                p.claim([basis(lines=(line, line), quote=quote)], statement="Proposed interpretation.")
                code, out, packet = p.run()
                self.assertEqual(packet["basis"][0]["status"], expected, out)

    def test_a_lone_carriage_return_ends_a_line(self):
        for ending in (b"\r", b"\r\n", b"\n"):
            with self.subTest(ending=ending):
                p = Project(self)
                p.source("S1", "policy.txt", ending.join([b"Shut the supply valve.",
                                                          b"The secret process starts before midnight.", b""]),
                         restricted_lines=[[2, 2]])
                p.claim([basis(lines=(1, 1), quote="The secret process starts before midnight.")],
                        statement="A maintenance proposal.")
                code, out, packet = p.run()
                self.assertEqual((code, packet["basis"][0]["status"]), (1, "mismatch"), out)
                self.assertNotIn("secret", out)
                p = Project(self)
                p.source("S1", "policy.txt", ending.join([b"Shut the supply valve.", b"Open the bypass line.", b""]))
                p.claim([basis(lines=(2, 2), quote="Open the bypass line.")], statement="A maintenance proposal.")
                code, out, packet = p.run()
                self.assertEqual(packet["basis"][0]["status"], "verified", out)

    def test_a_copy_whose_only_passage_is_withheld_is_not_listed(self):
        p = Project(self)
        p.source("SEALED", "minutes.txt", "The hidden project will start in October.\n", access="restricted")
        p.source("COPY-17", "copy.txt", "The  hidden project will start in October.\n", kind="compiled",
                 compiled_from="SEALED", method="text reflow", title="Working copy of the launch plan")
        p.claim([basis(source="COPY-17", lines=(1, 1), quote="The hidden project will start in October.")],
                statement="Proposal under review.")
        code, out, packet = p.run()
        self.assertEqual((code, packet["basis"][0]["status"]), (1, "withheld"), out)
        self.assertEqual(packet["sources"], [])
        self.assertNotIn("COPY-17", json.dumps(packet) + out)

    def test_a_byte_order_mark_does_not_hide_the_first_heading_or_word(self):
        p = Project(self)
        p.source("S1", "policy.md", "\ufeffA loan needs approval.\n")
        p.file("GLOSSARY.md", "\ufeff# Loan approval\n")
        p.claim([basis(quote="A loan needs approval.", lines=[1, 1])], glossary="GLOSSARY.md#loan-approval")
        packet = p.run()[2]
        self.assertEqual(packet["basis"][0]["status"], "verified")
        self.assertFalse([line for line in packet["to_review"] if "glossary link" in line])

    def test_a_heading_inside_a_code_block_is_not_an_anchor(self):
        for fence in ("```", "~~~"):
            with self.subTest(fence=fence):
                p = Project(self)
                p.source("S1", "policy.md", POLICY)
                p.file("GLOSSARY.md", f"# Glossary\n\nAn example entry:\n\n{fence}markdown\n## Loan approval\n{fence}\n")
                p.claim([basis()], glossary="GLOSSARY.md#loan-approval")
                code, out, packet = p.run()
                self.assertEqual(code, 1, out)
                self.assertIn("the glossary link GLOSSARY.md#loan-approval does not resolve", packet["to_review"])
        p = Project(self)
        p.source("S1", "policy.md", POLICY)
        p.file("GLOSSARY.md", "# Glossary\n\n```\ncode\n```\n\n## Loan approval\n")
        p.claim([basis()], glossary="GLOSSARY.md#loan-approval")
        code, out, packet = p.run()
        self.assertEqual(code, 0, out)


class RestrictedFailsClosed(unittest.TestCase):
    """When restricted material cannot be checked as recorded, nothing is written."""

    def refused(self, p, **run):
        code, out, packet = p.run(**run)
        self.assertEqual(code, 2, out)
        self.assertIsNone(packet)
        return out

    def test_a_run_of_words_across_adjacent_restricted_ranges_is_refused(self):
        p = Project(self)
        p.source("S1", "policy.md", POLICY)
        p.source("S2", "notes.txt", "General note.\nThe attendees decided contractors may access after midnight only\n"
                                     "when duty manager grants a token for the gate\n", restricted_lines=[[2, 2], [3, 3]])
        p.claim([basis()], inference="Access after midnight only when duty manager grants an exemption.")
        out = self.refused(p)
        self.assertIn("the claim's inference repeats restricted text", out)

    def test_restricted_material_that_is_not_the_recorded_version_is_refused(self):
        secret = "The pilot unit failed three safety inspections last month."
        changed = "the file is not the version recorded (its sha256 differs)"
        cases = {"a changed restricted file": ({"access": "restricted"}, secret + "\n",
                                               "Several engineers reviewed the checklist.\n", changed),
                 "a shifted restricted line": ({"restricted_lines": [[2, 2]]}, "Circulated last week.\n" + secret + "\n",
                                               "Draft.\nCirculated last week.\n" + secret + "\n", changed),
                 "a missing restricted file": ({"access": "restricted"}, secret + "\n", None,
                                               "the file cannot be read in full")}
        for label, (extra, recorded, now, why) in cases.items():
            with self.subTest(label):
                p = Project(self)
                p.source("S1", "policy.md", POLICY)
                p.source("S9", "private.txt", recorded, **extra)
                p.claim([basis()], inference=secret)
                sources = p.write_sources()
                if now is None:
                    (p.dir / "private.txt").unlink()
                else:
                    (p.dir / "private.txt").write_text(now, encoding="utf-8", newline="\n")
                out = self.refused(p, sources=sources)
                self.assertIn(f"source 2: its restricted material cannot be checked: {why}", out)
                self.assertNotIn("pilot", out)

    def test_a_restricted_file_over_the_size_limit_is_refused(self):
        p = Project(self)
        p.source("S1", "policy.md", POLICY)
        p.source("S9", "large.txt", b"The laboratory relocation is planned for next spring.\n" + b"x" * (16 << 20),
                 access="restricted")
        p.claim([basis()], inference="The laboratory relocation is planned for next spring.")
        out = self.refused(p)
        self.assertIn("source 2: its restricted material cannot be checked: the file cannot be read in full", out)

    def test_restricted_lines_past_the_end_of_the_file_are_refused(self):
        p = Project(self)
        p.source("S1", "policy.md", POLICY, restricted_lines=[[20, 21]])
        p.claim([basis()])
        out = self.refused(p)
        self.assertIn("source 1: its restricted material cannot be checked: its restricted_lines run past the end "
                      "of the file", out)


class ErrorsNeverEcho(unittest.TestCase):
    """An error names the field and the position, never a value, path or name the person supplied."""

    def test_no_error_repeats_a_value_from_the_inputs(self):
        def unknown_field(p):
            p.sources[0][MARKER] = "x"
        def unknown_source(p):
            p.claim([basis(source=MARKER)])
        def path_outside(p):
            p.sources[0]["path"] = f"../{MARKER}.txt"
        def existing_report(p):
            p.file(f"{MARKER}.json", "keep me")
            return {"report": f"{MARKER}.json"}
        def missing_sources(p):
            return {"sources": p.dir / f"{MARKER} sources.toml"}
        def malformed_sources(p):
            return {"sources": p.file(f"{MARKER} sources.toml", p.write_sources().read_text(encoding="utf-8") + "\nextra = [\n")}
        def repeated_table(p):
            return {"sources": p.file("sources2.toml", f'sources = "ontology-sources/1"\n[{MARKER}]\n[{MARKER}]\n')}
        def repeated_inline_key(p):
            return {"sources": p.file("sources2.toml", f'sources = "ontology-sources/1"\nt = {{{MARKER} = 1, {MARKER} = 2}}\n')}
        def missing_claim(p):
            return {"claim": p.dir / MARKER / "claim.toml"}
        for mistake in (unknown_field, unknown_source, path_outside, existing_report, missing_sources,
                        malformed_sources, repeated_table, repeated_inline_key, missing_claim):
            with self.subTest(mistake.__name__):
                p = Project(self)
                p.source("S1", "policy.md", POLICY)
                p.claim([basis()])
                run = mistake(p) or {}
                code, out, packet = p.run(**run)
                self.assertEqual(code, 2, out)
                self.assertTrue(out.startswith("ERROR "), out)
                self.assertNotIn(MARKER.casefold(), out.casefold())

    def test_the_command_line_errors_never_repeat_an_argument(self):
        p = Project(self)
        p.source("S1", "policy.md", POLICY)
        p.claim([basis()])
        r = subprocess.run([sys.executable, str(HERE / "trace_claim.py"), "--sources", str(p.write_sources()),
                            "--claim", str(p.dir / "claim.toml"), "--report", "Review", f"{MARKER}.json"],
                           capture_output=True, text=True, cwd=p.dir, encoding="utf-8")
        self.assertEqual(r.returncode, 2, r.stderr)
        self.assertNotIn(MARKER, r.stdout + r.stderr)
        self.assertIn("ERROR the command line is not valid", r.stderr)
        self.assertFalse((p.dir / "Review").exists())



class StructuralGuarantee(unittest.TestCase):
    """Nothing the tool copies from restricted material reaches the packet, the console or an error."""

    def test_two_entries_for_one_file_are_refused(self):
        for second in ("./notes.txt", "copy-of-notes.txt"):
            with self.subTest(second=second):
                p = Project(self)
                p.source("S1", "notes.txt", "Notes\nDoor code 9247.\nNothing else.\n", restricted_lines=[[2, 2]])
                if second.startswith("copy"):
                    p.file(second, "Notes\nDoor code 9247.\nNothing else.\n")
                p.sources.append({**p.sources[0], "id": "S2", "path": second})
                del p.sources[1]["restricted_lines"]
                p.claim([basis(source="S2", lines=(2, 2), quote="Door code 9247.")], statement="A proposal.")
                code, out, packet = p.run()
                self.assertEqual(code, 2, out)
                self.assertIn("source 2 records the same file as source 1" if second.startswith(".") else
                              "source 2 holds the same bytes as source 1 with different restrictions", out)
                self.assertNotIn("9247", out)

    def test_a_copy_of_restricted_material_is_restricted_material(self):
        p = Project(self)
        p.source("SEALED", "minutes.txt", "The hidden project will start in October.\n", access="restricted")
        p.source("COPY17", "extract.txt", "The  hidden project will start in October.\n", kind="compiled",
                 compiled_from="SEALED", method="text reflow", title="Working audit extraction")
        p.source("S1", "policy.md", POLICY)
        p.claim([basis()], inference="See COPY17 in extract.txt, Working audit extraction.")
        code, out, packet = p.run()
        self.assertEqual(code, 2, out)
        self.assertNotIn("COPY17", out)
        self.assertIn("the claim's inference repeats a restricted source's", out)

    def test_a_withheld_interview_does_not_reveal_its_kind(self):
        for links in (True, False):
            with self.subTest(links=links):
                outputs = {}
                for kind in ("original", "interview"):
                    p = Project(self)
                    extra = {"kind": "interview", "speaker": "Morgan Carter", "attribution": "named",
                             "date": "2026-12-20", "scope": "Large loans"} if kind == "interview" else {}
                    p.source("S1", "notes.txt", "The committee meets every Thursday.\n", access="restricted", **extra)
                    p.file("GLOSSARY.md", "# Glossary\n\n## Loan approval\n")
                    p.file("decision.md", "# Decision\n")
                    linked = {"glossary": "GLOSSARY.md#loan-approval", "decision": "decision.md"} if links else {}
                    p.claim([basis(lines=(1, 1), quote="The committee meets every Thursday.")],
                            statement="A proposal.", **linked)
                    code, out, packet = p.run()
                    outputs[kind] = (code, out, packet)
                self.assertEqual(outputs["original"], outputs["interview"])
                self.assertEqual(outputs["interview"][2]["to_review"],
                                 ["basis 1: withheld as restricted evidence; a person with access must check it"])

    def test_a_link_into_restricted_material_tells_nothing_about_it(self):
        for alias in ("symlink", "hard link", "copy"):
            with self.subTest(alias=alias):
                outputs = []
                for heading in ("## Approval", "## Something else"):
                    p = Project(self)
                    p.source("S1", "policy.md", POLICY)
                    p.source("S9", "private.md", f"# Board minutes\n\n{heading}\n", access="restricted")
                    glossary, private = p.dir / "GLOSSARY.md", p.dir / "private.md"
                    if alias == "symlink":
                        glossary.symlink_to(private)
                    elif alias == "hard link":
                        os.link(private, glossary)
                    else:
                        shutil.copyfile(private, glossary)
                    p.claim([basis()], glossary="GLOSSARY.md#approval")
                    outputs.append(p.run())
                self.assertEqual(outputs[0], outputs[1])
                self.assertEqual(outputs[0][0], 1)

    def test_a_withheld_line_of_an_interview_does_not_reveal_its_kind(self):
        outputs = {}
        for kind in ("original", "interview"):
            p = Project(self)
            p.source("S1", "policy.md", POLICY)
            extra = {"kind": "interview", "speaker": "Morgan Carter", "attribution": "named", "date": "2026-12-20",
                     "scope": "Large loans"} if kind == "interview" else {}
            p.source("S2", "notes.txt", "Opening remarks.\nThe committee meets every Thursday.\n",
                     restricted_lines=[[2, 2]], **extra)
            p.claim([basis(), basis(source="S2", lines=(2, 2), quote="The committee meets every Thursday.")])
            outputs[kind] = p.run()
        self.assertEqual(outputs["original"], outputs["interview"])
        self.assertEqual(outputs["interview"][0], 1, outputs["interview"][1])

    def test_a_quote_cannot_cut_a_word_with_a_separate_accent_or_a_curly_apostrophe(self):
        cases = {"Jose\u0301's authorization is required.": "s authorization is required.",
                 "Operators can\u2018t restart rotating equipment.": "t restart rotating equipment.",
                 "Operators can\u02bct restart rotating equipment.": "t restart rotating equipment.",
                 "The limit is 5,000 tonnes.": "000 tonnes."}
        for text, quote in cases.items():
            with self.subTest(text=text):
                p = Project(self)
                p.source("S1", "policy.txt", text + "\n")
                p.claim([basis(lines=(1, 1), quote=quote)], statement="A proposal.")
                code, out, packet = p.run()
                self.assertEqual(packet["basis"][0]["status"], "mismatch", out)

    def test_headings_are_read_as_markdown_shows_them(self):
        cases = {"<!-- draft\n## Approval\n-->\n": False, "<!-- ## Approval -->\n": False,
                 "Approval\n========\n": True, "Approval\n--------\n": True, "   ## Approval\n": True,
                 "    ## Approval\n": False}
        for body, resolves in cases.items():
            with self.subTest(body=body):
                p = Project(self)
                p.source("S1", "policy.md", POLICY)
                p.file("GLOSSARY.md", "# Glossary\n\n" + body)
                p.claim([basis()], glossary="GLOSSARY.md#approval")
                code, out, packet = p.run()
                self.assertEqual("the glossary link GLOSSARY.md#approval does not resolve" not in packet["to_review"],
                                 resolves, out)

    @unittest.skipIf(sys.platform == "win32", "needs a limit on file size")
    def test_a_report_that_cannot_be_written_in_full_is_removed(self):
        import resource
        p = Project(self)
        p.source("S1", "policy.md", POLICY)
        p.claim([basis()])
        r = subprocess.run([sys.executable, str(HERE / "trace_claim.py"), "--sources", str(p.write_sources()),
                            "--claim", str(p.dir / "claim.toml"), "--report", str(p.dir / "packet.json")],
                           capture_output=True, text=True,
                           preexec_fn=lambda: resource.setrlimit(resource.RLIMIT_FSIZE, (128, 128)), encoding="utf-8")
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertIn("ERROR cannot write the report in full; nothing was kept", r.stderr)
        self.assertNotIn("Traceback", r.stderr)
        self.assertFalse((p.dir / "packet.json").exists())

    def test_a_number_too_long_to_read_is_an_input_error(self):
        p = Project(self)
        p.source("S1", "policy.md", POLICY)
        claim = p.claim([basis()])
        claim.write_text(claim.read_text(encoding="utf-8").replace('id = "C1"', "id = " + "9" * 4500), encoding="utf-8", newline="\n")
        code, out, packet = p.run()
        self.assertEqual(code, 2, out)
        self.assertIn("ERROR cannot read the claim: it is not valid TOML", out)
        self.assertNotIn("Traceback", out)


class AuthorScreen(unittest.TestCase):
    """The screen of the claim author's own words: best effort, but it catches these spellings."""

    def test_a_short_restricted_line_with_an_unreadable_byte_is_caught_on_its_own(self):
        p = Project(self)
        p.source("S1", "policy.md", POLICY)
        p.source("S2", "notes.txt", b"Notes\nVault opens Fridays \xff\nPublic line.\nGate closes early.\n",
                 restricted_lines=[[2, 2], [4, 4]])
        p.claim([basis()], inference="The vault opens Fridays, as agreed.")
        code, out, packet = p.run()
        self.assertEqual(code, 2, out)
        self.assertIn("the claim's inference repeats restricted text", out)

    def test_a_byte_copy_of_a_restricted_compiled_copy_is_refused(self):
        p = Project(self)
        p.source("S9", "private.md", "Private\nThe vault opens on Fridays.\n", access="restricted")
        p.source("S10", "private.txt", "Private, scanned\nThe vault opens on Fridays.\n", kind="compiled",
                 compiled_from="S9", method="converter")
        shutil.copyfile(p.dir / "private.txt", p.dir / "policy.md")
        p.source("S1", "policy.md", (p.dir / "private.txt").read_text(encoding="utf-8"))
        p.claim([basis(lines=(2, 2), quote="The vault opens on Fridays.")])
        code, out, packet = p.run()
        self.assertEqual(code, 2, out)
        self.assertIn("holds the same bytes as source", out)
        self.assertNotIn("vault", out)

    def test_a_workbook_is_never_cited_by_lines(self):
        p = Project(self)
        p.source("S1", "policy.md", POLICY)
        p.source("W1", "limits.xlsx", "PK a workbook", kind="workbook")
        p.claim([basis(source="W1")])
        code, out, _ = p.run()
        self.assertEqual(code, 2, out)
        self.assertIn("workbook.py", out)

    def test_a_workbook_with_nothing_withheld_changes_no_packet(self):
        p = Project(self)
        p.source("S1", "policy.md", POLICY)
        p.source("W1", "limits.xlsx", "PK a workbook", kind="workbook")
        p.claim([basis()])
        code, out, packet = p.run()
        self.assertEqual(code, 0, out)
        self.assertEqual(packet["to_review"], [])

    def test_cells_this_tool_cannot_read_ask_a_person_with_access_to_check(self):
        for extra in ({"access": "restricted"}, {"protected_columns": ["E"]}):
            p = Project(self)
            p.source("S1", "policy.md", POLICY)
            p.source("W1", "limits.xlsx", b"PK\xff\xfe a workbook", kind="workbook", **extra)
            p.claim([basis()])
            code, out, packet = p.run()
            self.assertEqual(code, 1, out)
            self.assertIn(tracer.WORKBOOK_NOTE, packet["to_review"])

    def test_a_claim_naming_a_restricted_workbook_is_refused(self):
        p = Project(self)
        p.source("S1", "policy.md", POLICY)
        p.source("W1", "limits.xlsx", "PK a workbook", kind="workbook", access="restricted", title="Salary ledger")
        p.claim([basis()], statement="The salary ledger sets the limit.")
        code, out, _ = p.run()
        self.assertEqual(code, 2, out)
        self.assertNotIn("alary ledger", out)

    def test_two_hard_links_to_one_file_are_one_file_whatever_their_digests(self):
        p = Project(self)
        p.source("S1", "policy.md", POLICY)
        os.link(p.dir / "policy.md", p.dir / "alias.md")
        p.source("S9", "alias.md", POLICY, access="restricted")
        p.sources[-1]["sha256"] = "0" * 64   # a stale digest
        p.claim([basis()])
        code, out, packet = p.run()
        self.assertEqual(code, 2, out)
        self.assertIn("records the same file as source", out)

    @unittest.skipIf(sys.platform == "win32", "needs a limit on file size")
    def test_a_partial_report_that_cannot_be_removed_is_named_as_left(self):
        import resource
        p = Project(self)
        p.source("S1", "policy.md", POLICY)
        p.claim([basis()])
        wrapper = ("import os, runpy, sys\n"
                   "def denied(*a, **k):\n    raise PermissionError('unlink denied by the test')\n"
                   "os.unlink = denied\nsys.argv = sys.argv[1:]\nrunpy.run_path(sys.argv[0], run_name='__main__')\n")
        r = subprocess.run([sys.executable, "-c", wrapper, str(HERE / "trace_claim.py"), "--sources",
                            str(p.write_sources()), "--claim", str(p.dir / "claim.toml"), "--report",
                            str(p.dir / "packet.json")], capture_output=True, text=True,
                           preexec_fn=lambda: resource.setrlimit(resource.RLIMIT_FSIZE, (128, 128)), encoding="utf-8")
        out = r.stdout + r.stderr
        self.assertEqual(r.returncode, 2, out)
        self.assertIn("could not be removed", out)
        self.assertNotIn("Traceback", out)

    def test_a_restricted_name_of_punctuation_is_caught_joined_to_a_word(self):
        p = Project(self)
        p.source("S1", "policy.md", POLICY)
        p.source("S9", "private.md", "Private\n", access="restricted", title="!!!")
        p.claim([basis()], inference="Approval comes first!!!")
        code, out, packet = p.run()
        self.assertEqual(code, 2, out)
        self.assertIn("the claim's inference repeats a restricted source's title", out)

    def test_equivalent_spellings_of_restricted_names_are_caught(self):
        cases = {"a path with ./": ({"path": "evidence/internal-memo.md"}, "./evidence/internal-memo.md",
                                    "See evidence/internal-memo.md for the background."),
                 "a path with the other slash": ({"path": "evidence/internal-memo.md"}, "evidence/internal-memo.md",
                                                 "See evidence\\internal-memo.md for the background."),
                 "a path with both slashes": ({"path": "evidence/legal/internal-memo.md"}, "evidence/legal/internal-memo.md",
                                              "See evidence\\legal/internal-memo.md for the background."),
                 "a path as a program writes it": ({"path": "evidence/legal/internal-memo.md"}, "evidence/legal/internal-memo.md",
                                                   "See evidence\\\\legal\\\\internal-memo.md for the background."),
                 "a decomposed title": ({"title": "Caf\u00e9 expansion plan"}, "memo.md",
                                        "The Cafe\u0301 expansion plan sets the dates.")}
        for label, (meta, path, inference) in cases.items():
            with self.subTest(label):
                p = Project(self)
                p.source("S1", "policy.md", POLICY)
                p.source("S9", path, "Private memo.\n", access="restricted", **{k: v for k, v in meta.items()
                                                                              if k != "path"})
                p.claim([basis()], inference=inference)
                code, out, packet = p.run()
                self.assertEqual(code, 2, out)
                self.assertIn("the claim's inference repeats a restricted source's", out)

    def test_restricted_words_joined_by_punctuation_or_split_by_a_blank_line_are_caught(self):
        cases = {"joined by a colon": ("Decision:Approve bridge replacement following pressure test.\n", None,
                                       "Approve bridge replacement following pressure test."),
                 # Each line is six words, so only a run across the blank line holds these six.
                 "across a blank line": ("The night crews must start before\n\nopening the bypass valve at dawn.\n",
                                         [[1, 1], [3, 3]], "Night crews must start before opening the bypass early.")}
        for label, (text, ranges, inference) in cases.items():
            with self.subTest(label):
                p = Project(self)
                p.source("S1", "policy.md", POLICY)
                if ranges:
                    p.source("S2", "notes.txt", text, restricted_lines=ranges)
                else:
                    p.source("S9", "notes.txt", text, access="restricted")
                p.claim([basis()], inference=inference)
                code, out, packet = p.run()
                self.assertEqual(code, 2, out)
                self.assertIn("the claim's inference repeats restricted text", out)

class Templates(unittest.TestCase):
    def test_the_templates_filled_in_as_their_comments_say_trace_a_verified_claim(self):
        p = Project(self)
        lines = ["filler"] * 11 + ["A loan above one million dollars needs two approvals."]
        policy = p.file("evidence/credit-policy.md", "\n".join(lines) + "\n")
        templates = HERE.parent / "templates"
        sources = (templates / "sources.toml").read_text(encoding="utf-8").replace(
            "replace with the 64 hex digits of the file", sha(policy.read_bytes()))
        p.file("sources.toml", sources)
        p.file("claim.toml", (templates / "claim.toml").read_text(encoding="utf-8"))
        code, out, packet = p.run(sources=p.dir / "sources.toml")
        self.assertEqual(code, 0, out)
        self.assertEqual(packet["basis"][0]["status"], "verified")


# The rule that decides each cited passage's status, over every combination of its facts.

FACTS = ("restricted", "readable", "current", "in_range", "copy_lossless", "found")


def status_rule(restricted: bool, readable: bool, current: bool, in_range: bool, copy_lossless: bool,
                found: bool) -> str:
    """Restricted evidence is withheld whatever else holds; only readable, current, lossless, found words verify.

    post: (__return__ == "withheld") == restricted
    post: (__return__ == "verified") == (not restricted and readable and current and in_range and copy_lossless and found)
    post: __return__ != "unresolved" or (not restricted and not (readable and current and in_range))
    post: __return__ != "rejected" or (not restricted and readable and current and in_range and not copy_lossless)
    """
    return tracer.status(restricted, readable, current, in_range, copy_lossless, found)


class StatusRule(unittest.TestCase):
    def test_every_combination(self):
        for values in itertools.product((False, True), repeat=len(FACTS)):
            facts = dict(zip(FACTS, values))
            got = tracer.status(**facts)
            if facts["restricted"]:
                want = "withheld"
            elif not (facts["readable"] and facts["current"] and facts["in_range"]):
                want = "unresolved"
            elif not facts["copy_lossless"]:
                want = "rejected"
            else:
                want = "verified" if facts["found"] else "mismatch"
            self.assertEqual(got, want, facts)


# Restricted lines: the overlap test, over every whole number.

def overlap_rule(first: int, last: int, a: int, b: int) -> bool:
    """Cited lines touch a restricted range exactly when some line is in both.

    pre: 1 <= first <= last and 1 <= a <= b
    post: __return__ == (max(first, a) <= min(last, b))
    """
    return tracer.overlap(first, last, a, b)


# The leak guard, over every short text and passage of a small vocabulary.

# Each token and the word it must count as: case and end punctuation do not hide a word.
VOCABULARY = {"x": "x", "X.": "x", "y": "y", "(y": "y", "z,": "z"}


def expected_leak(text, passage, window):
    t = [VOCABULARY[w] for w in text]
    p = [VOCABULARY[w] for w in passage]
    k = min(window, len(p))
    runs = [p[i:i + k] for i in range(len(p) - k + 1)]
    return any(t[i:i + k] == run for run in runs for i in range(len(t) - k + 1))


class LeakRule(unittest.TestCase):
    def test_every_text_and_passage_of_a_small_vocabulary(self):
        tokens = list(VOCABULARY)
        cases = 0
        for window in (2, 3):
            with unittest.mock.patch.object(tracer, "WINDOW", window):
                for n in range(1, 5):
                    for passage in itertools.product(tokens, repeat=n):
                        for m in range(0, 5):
                            for text in itertools.product(tokens, repeat=m):
                                got = tracer.leaks(" ".join(text), " ".join(passage))
                                self.assertEqual(got, expected_leak(text, passage, window), (text, passage))
                                cases += 1
        self.assertGreater(cases, 1_000_000)

    def test_every_window_of_six_words_is_caught(self):
        words = SECRET.split()
        for start in range(len(words) - 5):
            window = " ".join(words[start:start + 6])
            self.assertTrue(tracer.leaks("prefix " + window + " suffix", SECRET), window)

    def test_five_words_alone_are_not_a_leak(self):
        self.assertFalse(tracer.leaks("the second approval for the", SECRET))

    def test_a_short_passage_is_caught_whole(self):
        self.assertTrue(tracer.leaks("as said: Limit  five\nmillion.", "Limit five million."))
        self.assertFalse(tracer.leaks("Limit five", "Limit five million."))


if __name__ == "__main__":
    unittest.main()
