#!/usr/bin/env python3
"""Tests of glossary.py through its command line, on reports that trace_claim.py really wrote. Every document here is made
up."""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import trace_claim as tc  # noqa: E402
from test_trace_claim import sha, toml_fields  # noqa: E402

POLICY = "A loan above one million dollars needs two approvals.\nA renewal needs one approval only.\n"


class Case(unittest.TestCase):
    def setUp(self):
        holder = tempfile.TemporaryDirectory()
        self.addCleanup(holder.cleanup)
        self.dir, self.n = Path(holder.name), 0
        self.source(POLICY)
        self.claim("C1", disposition="accepted-for-review")
        self.claim("C2", disposition="disputed", line=2, quote="A renewal needs one approval only.")

    def source(self, text, **extra):
        (self.dir / "policy.md").write_bytes(text.encode())
        record = {"id": "S1", "path": "policy.md", "sha256": sha(text.encode()), "kind": "original", "title": "Loan policy", "version": "4",
                  "access": "permitted", **extra}
        (self.dir / "sources.toml").write_text('sources = "ontology-sources/1"\n[[source]]\n' + toml_fields(record), encoding="utf-8")

    def claim(self, cid, line=1, quote="needs two approvals", statement="Large loans need two approvals.", disposition="open", mark=None):
        text = toml_fields({"claim": tc.CLAIM_VERSION, "id": cid, "statement": statement, "disposition": disposition})
        if mark:
            text += "[mark]\n" + toml_fields({"by": "steward", "date": "2026-12-27", "disposition": disposition, "content_sha256": mark})
        text += "[[basis]]\n" + toml_fields({"source": "S1", "lines": [line, line], "quote": quote})
        (self.dir / "claims").mkdir(exist_ok=True)
        (self.dir / "claims" / f"{cid}.toml").write_text(text, encoding="utf-8")

    def traces(self):
        """The report of a run over the claims as they are now, and each claim's digest in it."""
        self.n += 1
        path = self.dir / f"traces{self.n}.json"
        r = subprocess.run([sys.executable, "-B", str(HERE / "trace_claim.py"), "--sources", str(self.dir / "sources.toml"), "--claims",
                            str(self.dir / "claims"), "--report", str(path)], capture_output=True, text=True, encoding="utf-8")
        self.assertIn(r.returncode, (0, 1), r.stderr)
        return path, {p["claim"]["id"]: p["claim"]["content_sha256"] for p in json.loads(path.read_text(encoding="utf-8"))["claims"]}

    def entry(self, digests, claims=("C1",), eid="T1", limits=(), confused=(), **changes):
        e = {"id": eid, "term": f"second approval {eid}", "kind": "rule", "definition": "What a large loan needs too (C1).", "compared": "R1", **changes}
        text = "[[entry]]\n" + toml_fields({key: value for key, value in e.items() if value is not None}) + ("" if limits else "limits = []\n")
        for c in claims:
            text += "[[entry.rests_on]]\n" + toml_fields({"claim": c, "content_sha256": digests.get(c, "0" * 64)})
        for limit in limits:
            text += "[[entry.limits]]\n" + toml_fields(limit)
        for other in confused:
            text += "[[entry.confused_with]]\n" + toml_fields(other)
        return text

    def beside(self, *entries, traces, more=(), name="beside.txt", head='glossary = "ontology-glossary/1"\ntitle = "Loans"\n'):
        """The reading page, with the exit code and what was said."""
        (self.dir / "glossary.toml").write_text(head + "".join(entries), encoding="utf-8")
        (self.dir / name).unlink(missing_ok=True)
        r = subprocess.run([sys.executable, "-B", str(HERE / "glossary.py"), "--glossary", str(self.dir / "glossary.toml"), "--traces", str(traces),
                            "--beside", str(self.dir / name), *more], capture_output=True, text=True, encoding="utf-8")
        return r.returncode, (self.dir / name).read_text(encoding="utf-8") if (self.dir / name).exists() else None, r.stdout + r.stderr

    def full_claim(self):
        """C1 with an inference, an exception, contrary evidence and an open point."""
        path = self.dir / "claims" / "C1.toml"
        passage = '[[{}]]\nsource = "S1"\nlines = [2, 2]\nquote = "A renewal needs one approval only."\n'.format
        path.write_text(path.read_text(encoding="utf-8").replace("Large loans need two approvals.", "Loans need two approvals if they are large.").replace(
            "disposition", 'inference = "Large means above one million."\nopen_points = ["Who signs?"]\ndisposition', 1)
            + passage("contrary") + 'note = "Renewals differ."\n[exception]\nstatement = "Renewals need one."\n' + passage("exception.basis"), encoding="utf-8")

    def check(self, *entries, traces, write=None, head='glossary = "ontology-glossary/1"\ntitle = "Loans"\n'):
        path = self.dir / "glossary.toml"
        path.write_text(head + "".join(entries), encoding="utf-8")
        cmd = [sys.executable, "-B", str(HERE / "glossary.py"), "--glossary", str(path), "--traces", str(traces)]
        r = subprocess.run(cmd + (["--write", str(self.dir / write) if write else ""] if write is not None else []), capture_output=True, text=True, encoding="utf-8")
        return r.returncode, r.stdout, r.stderr

    def told(self, *entries, traces):
        """What the console says is out of order."""
        code, out, err = self.check(*entries, traces=traces)
        lines = [line.removeprefix("OUT OF ORDER ") for line in out.splitlines()[:-1]]
        self.assertEqual((code, err), (int(bool(lines)), ""), out)
        return lines


class Order(Case):
    def test_an_entry_on_an_accepted_claim_is_in_order(self):
        traces, now = self.traces()
        code, out, err = self.check(self.entry(now), traces=traces)
        self.assertEqual((code, out, err), (0, "TOTAL 1 entries: 1 in order, 0 not. Whether a definition says what its claims say is for "
                                               "the reviewer.\n", ""))

    def test_a_claim_that_is_not_accepted_or_not_there_carries_no_entry(self):
        traces, now = self.traces()
        self.assertEqual(self.told(self.entry(now, ("C1", "C2", "C9")), traces=traces), [
            "T1: it rests on C2, which is not accepted-for-review", "T1: it rests on C9, which is not in the traces"])

    def test_a_claim_that_changed_after_the_entry_is_told(self):
        before = self.traces()[1]
        self.claim("C1", disposition="accepted-for-review", statement="Every loan needs two approvals.")
        want = ["T1: C1 is not as it was when the entry was written: read both again"]
        self.assertEqual(self.told(self.entry(before), traces=self.traces()[0]), want)
        self.claim("C1", disposition="accepted-for-review", quote="needs two")
        self.assertEqual(self.told(self.entry(before), traces=self.traces()[0]), want)

    def test_a_mark_that_is_out_of_date_and_a_passage_that_is_not_verified(self):
        now = self.traces()[1]
        self.claim("C1", disposition="accepted-for-review", mark=now["C1"])
        self.assertEqual(self.told(self.entry(now), traces=self.traces()[0]), [])
        path = self.dir / "claims" / "C1.toml"
        head, mark = path.read_text(encoding="utf-8").split("[mark]")
        path.write_text(head + "[mark]" + mark.replace("accepted-for-review", "rejected"), encoding="utf-8")
        self.assertEqual(self.told(self.entry(now), traces=self.traces()[0]), ["T1: it rests on C1, whose mark gives another disposition"])
        self.claim("C1", disposition="accepted-for-review", mark="0" * 64)
        self.assertEqual(self.told(self.entry(now), traces=self.traces()[0]), ["T1: it rests on C1, whose mark is out of date"])
        self.claim("C1", disposition="accepted-for-review", quote="needs three approvals")
        traces, now = self.traces()
        self.assertEqual(self.told(self.entry(now), traces=traces), ["T1: it rests on C1, which cites a passage that is not verified"])

    def test_a_withheld_passage_is_not_verified(self):
        self.source(POLICY, restricted_lines=[[1, 1]])
        traces, now = self.traces()
        self.assertEqual(self.told(self.entry(now), traces=traces), ["T1: it rests on C1, which cites a passage that is withheld"])

    def test_a_claim_that_a_text_names_is_one_that_the_entry_rests_on_or_waits_for(self):
        traces, now = self.traces()
        texts = {"definition": "Two (C1), and one for renewals (C2)."}
        limits = [{"text": "C2 is not settled."}, {"text": "C2 is not settled.", "waits_for": ["C2"]}, {"text": "XC2, C2-b, c2 and 2 are no claims."}]
        confused = [{"term": "first approval"}, {"term": "renewal", "difference": "See C2."}]
        self.assertEqual(self.told(self.entry(now, limits=limits, confused=confused, **texts), traces=traces), [
            "T1: the definition names C2, which the entry does not rest on", "T1: difference 2 names C2, which the entry does not rest on",
            "T1: limit 1 names C2, which the entry neither rests on nor waits for"])

    def test_a_text_that_names_a_claim_the_traces_do_not_hold_is_told(self):
        traces, now = self.traces()
        self.assertEqual(self.told(self.entry(now, definition="Two (C1, C9).", limits=[{"text": "C10 is open."}], confused=[
            {"term": "renewal", "difference": "See C11."}]), traces=traces), [
                "T1: the definition names C9, which the entry does not rest on", "T1: difference 1 names C11, which the entry does not rest on",
                "T1: limit 1 names C10, which the entry neither rests on nor waits for"])

    def test_a_word_that_cannot_be_an_id_is_not_a_claim(self):
        traces, now = self.traces()
        self.assertEqual(self.told(self.entry(now, definition="See C" + "9" * 128 + " and C\u0661 (C1)."), traces=traces), [])

    def test_a_limit_waits_only_for_a_claim_that_is_not_accepted_yet(self):
        traces, now = self.traces()
        self.assertEqual(self.told(self.entry(now, limits=[{"text": "Open.", "waits_for": ["C2", "C1", "C9"]}]), traces=traces), [
            "T1: limit 1 waits for C1, which is accepted-for-review now", "T1: limit 1 waits for C9, which is not in the traces"])

    def test_every_entry_is_checked(self):
        traces, now = self.traces()
        out = self.check(self.entry(now, ("C2",), eid="T1", definition="x"), self.entry(now, eid="T2"), self.entry({}, eid="T3"), traces=traces)[1]
        self.assertEqual([line.split(":")[0] for line in out.splitlines()], ["OUT OF ORDER T1", "OUT OF ORDER T3", "TOTAL 3 entries"])
        self.assertIn("1 in order, 2 not", out)


class Page(Case):
    def test_the_page_holds_each_entry_and_says_that_nothing_is_approved(self):
        traces, now = self.traces()
        entry = self.entry(now, limits=[{"text": "No claim says who signs."}, {"text": "Renewals.", "waits_for": ["C2"]}],
                           confused=[{"term": "first approval"}, {"term": "renewal", "difference": "One is a loan."}], other_names=["dual approval"])
        code, out, err = self.check(entry, traces=traces, write="page.md")
        self.assertEqual((code, err), (0, ""), out)
        self.assertEqual((self.dir / "page.md").read_bytes().decode(), """# Loans

Proposed. Nothing here is approved: that is for the owner of the terms.

## second approval T1

T1. Kind: rule. Other names: dual approval.

**Proposed definition.** What a large loan needs too (C1).

**Rests on.** C1.

**Comparison with existing terms, as the entry names it.** R1

**Limits.**

- No claim says who signs.
- Renewals. (Waits for C2.)

**Often confused with.**

- first approval: no claim states the difference yet.
- renewal: One is a loan.
""")
        self.assertEqual(self.check(entry, traces=traces, write="page.md"), (2, "", "ERROR the page path is empty or already exists; nothing is replaced\n"))
        for one in (entry, self.entry({})):     # in order or not
            self.assertEqual([self.check(one, traces=traces, write=w)[0] for w in ("", "page.md")], [2, 2])

    def test_no_page_when_an_entry_is_out_of_order(self):
        traces = self.traces()[0]
        code, out, _ = self.check(self.entry({}), traces=traces, write="page.md")
        self.assertEqual((code, (self.dir / "page.md").exists()), (1, False))
        self.assertIn("No page was written.\n", out)


class Beside(Case):
    def test_a_definition_stands_beside_what_its_claims_say(self):
        self.full_claim()
        traces, now = self.traces()
        code, page, said = self.beside(self.entry(now, ("C1", "C2"), definition="Loans need two approvals (C1). It is a rule.",
                                                  limits=[{"text": "Nobody says who signs."}]), traces=traces)
        self.assertEqual(code, 1, said)         # C2 is not accepted; the page is for drafting, so it is written all the same
        self.assertEqual(page.split("=" * 80 + "\n")[1], """T1: second approval T1

Definition: Loans need two approvals (C1). It is a rule.

C1, accepted-for-review
  Statement: Loans need two approvals if they are large.
  The drafter's inference: Large means above one million.
  Open point: Who signs?
  Source: "needs two approvals"
  Exception: Renewals need one.
  Source of the exception: "A renewal needs one approval only."
  Contrary evidence 1: "A renewal needs one approval only."
  The drafter's note on contrary evidence 1: Renewals differ.

The entry rests on these claims, and its definition does not name them:

C2, disputed
  Statement: Large loans need two approvals.
  Source: "A renewal needs one approval only."

Limits that the entry gives:
  Nobody says who signs.
""")

    def test_the_words_that_may_limit_a_claim_are_listed_with_an_approved_list(self):
        self.full_claim()
        traces, now = self.traces()
        cues = ("--cues", str(HERE.parent / "templates" / "cues.toml"))
        page = self.beside(self.entry(now), traces=traces, more=cues)[1]
        self.assertIn("  Statement: Loans need two approvals if they are large.\n    May limit it: two approvals, if\n", page)
        self.assertNotIn("May limit it", self.beside(self.entry(now), traces=traces)[1])
        self.assertEqual(self.beside(self.entry(now), traces=traces, more=("--cues", str(self.dir / "none.toml")))[:2], (2, None))

    def test_the_words_stand_as_they_are_and_nothing_is_hidden(self):
        words = "See https://example.org/no_renewals <!-- except\u200b for renewals -->"
        self.source(words + ".\n")
        path = self.dir / "claims" / "C1.toml"
        path.write_text(path.read_text(encoding="utf-8").replace("needs two approvals", words), encoding="utf-8")
        traces, now = self.traces()
        shown = words.replace("\u200b", "[U+200B]")
        page = self.beside(self.entry(now, definition=f"- {words} *so* if \u034f\u200c [U+200B] caf\u00e9 e\u0301 (C1)."), traces=traces)[1]
        self.assertIn(f"\nDefinition: - {shown} *so* if [U+034F][U+200C] [[U+200B] caf\u00e9 e\u0301 (C1).\n", page)
        self.assertIn(f'  Source: "{shown}"\n', page)
        self.assertEqual(self.beside(self.entry(now), traces=traces, name="page.md")[:2], (2, None))

    def test_a_note_stands_with_its_passage(self):
        self.full_claim()
        path = self.dir / "claims" / "C1.toml"
        first = '[[contrary]]\nsource = "S1"\nlines = [1, 1]\nquote = "large loan"\nnote = "Hidden."\n'
        path.write_text(path.read_text(encoding="utf-8").replace("[[contrary]]", first + "[[contrary]]", 1), encoding="utf-8")
        self.source(POLICY, restricted_lines=[[1, 1]])
        traces, now = self.traces()
        page = self.beside(self.entry(now), traces=traces)[1]
        self.assertIn("  Contrary evidence 1: a passage that is withheld\n  Contrary evidence 2: \"A renewal needs one approval only.\"\n"
                      "  The drafter's note on contrary evidence 2: Renewals differ.\n", page)

    def test_a_report_whose_texts_are_no_texts_is_invalid(self):
        self.full_claim()
        traces, _ = self.traces()
        kept = json.loads(traces.read_text(encoding="utf-8"))
        for change in (lambda p: p["claim"].update(statement=["Private text"]), lambda p: p["claim"].update(open_points="Who?"),
                       lambda p: p["claim"].update(inference={"a": 1}), lambda p: p["contrary"][0].update(note=["x"]),
                       lambda p: p["exception"].update(statement=5), lambda p: p["basis"][0].update(original_wording=7),
                       lambda p: p["claim"].update(disposition=["x"])):
            report = json.loads(json.dumps(kept))
            packet = report["claims"][0]
            change(packet)
            digest = tc.content_digest(packet["claim"], packet["basis"], packet["exception"], packet["contrary"])
            packet["claim"]["content_sha256"] = digest
            traces.write_text(json.dumps(report), encoding="utf-8")
            code, page, said = self.beside(self.entry({"C1": digest}), traces=traces, more=("--cues", str(HERE.parent / "templates" / "cues.toml")))
            self.assertEqual((code, page), (2, None), said)
            self.assertNotIn("Traceback", said)
            self.assertNotIn("Private", said)

    def test_a_claim_that_is_not_there_and_a_withheld_passage(self):
        self.full_claim()
        self.source(POLICY, restricted_lines=[[2, 2]])
        traces, now = self.traces()
        page = self.beside(self.entry(now, definition="Two (C1, C9)."), traces=traces)[1]
        self.assertIn("\nC9 is not in the traces.\n", page)
        self.assertIn("  Contrary evidence 1: a passage that is withheld\n", page)
        self.assertNotIn("A renewal needs", page)

    def test_a_sample_is_chosen_by_the_glossary_and_not_by_a_person(self):
        traces, now = self.traces()
        entries = [self.entry(now, eid=f"T{n}") for n in range(1, 21)]
        ids = lambda page: [part.split(":")[0] for part in page.split("=" * 80 + "\n")[1:]]
        first = ids(self.beside(*entries, traces=traces, more=("--sample", "5"))[1])
        self.assertEqual((len(first), first), (5, sorted(first, key=lambda t: int(t[1:]))))
        self.assertEqual(first, ids(self.beside(*entries, traces=traces, more=("--sample", "5"))[1]))
        self.assertLess(set(first), set(ids(self.beside(*entries, traces=traces, more=("--sample", "9"))[1])))
        others = {tuple(ids(self.beside(*entries, self.entry(now, eid="T21", term=f"term {n}"), traces=traces, more=("--sample", "5"))[1])) for n in range(4)}
        self.assertGreater(len(others), 1)
        for more in (("--sample", "0"), ("--sample", "21"), ("--sample", "x"), ("--write", str(self.dir / "page.md"))):
            self.assertEqual(self.beside(*entries, traces=traces, more=more)[:2], (2, None), more)
        (self.dir / "beside.txt").write_text("kept", encoding="utf-8")
        self.assertEqual(self.check(*entries, traces=traces)[0], 0)
        r = subprocess.run([sys.executable, "-B", str(HERE / "glossary.py"), "--glossary", str(self.dir / "glossary.toml"), "--traces", str(traces),
                            "--beside", str(self.dir / "beside.txt")], capture_output=True)
        self.assertEqual((r.returncode, (self.dir / "beside.txt").read_text(encoding="utf-8")), (2, "kept"))

    def test_entries_without_a_comparison_are_counted_and_are_no_fault(self):
        traces, now = self.traces()
        one, two = self.entry(now, compared=None), self.entry(now, eid="T2", compared="reuse/T2.json")
        for name, entries, count in (("a.md", (one, two), 1), ("b.md", (two,), 0)):
            with self.subTest(name):
                code, out, err = self.check(*entries, traces=traces, write=name)
                page = (self.dir / name).read_text(encoding="utf-8")
                self.assertEqual((code, err), (0, ""))
                self.assertEqual("NOT COMPARED 1 of 2 entries name no comparison" in out, bool(count), out)
                self.assertEqual("1 of the 2 entries name no comparison with existing terms." in page, bool(count), page)
                self.assertEqual(("NOT COMPARED" in out, "no comparison" in page), (bool(count),) * 2)
                self.assertEqual(page.count("**Comparison with existing terms, as the entry names it.** reuse\\/T2\\.json"), 1)
        for bad in ("", "\u200b", "\u3164", "R\u200b1", "R  1", " R1", "R\u00a01"):
            self.assertEqual(self.check(self.entry(now, compared=bad), traces=traces)[0], 2, ascii(bad))

    def test_the_page_shows_a_comparison_as_the_entry_names_it(self):
        traces, now = self.traces()
        self.assertEqual(self.check(self.entry(now, compared="reuse/loan[1](2)_a*b\\u200b \u00bd.json"), traces=traces, write="path.md")[0], 0)
        self.assertIn(r"names it.** reuse\/loan\[1\]\(2\)\_a\*b\\u200b ½\.json" + "\n", (self.dir / "path.md").read_text(encoding="utf-8"))

    def test_a_glossary_may_hold_many_terms(self):
        traces, now = self.traces()
        many = [self.entry(now, eid=f"T{i}", definition="What a large loan needs too (C1). " + "x " * 2000) for i in range(700)]
        code, out, err = self.check(*many, traces=traces, write="many.md")
        self.assertGreater((self.dir / "glossary.toml").stat().st_size, 5 << 19)
        self.assertEqual((code, err), (0, ""), out)
        self.assertEqual((self.dir / "many.md").read_text(encoding="utf-8").count("\n## "), 700)

    def test_the_page_gives_the_measured_faults(self):
        traces, now = self.traces()
        head = 'glossary = "ontology-glossary/1"\ntitle = "Loans"\n'
        sample = {"by": "R. Reader", "date": "2026-12-27", "read": 1, "faults": 1}
        table = lambda **change: "[sample]\n" + toml_fields({**sample, **change})
        self.assertEqual(self.check(table(), self.entry(now), traces=traces, write="page.md", head=head)[0], 0)
        self.assertIn(r"R\. Reader read 1 of the 1 entries against their claims on 2026-12-27 and found a fault in 1. Other entries may have faults too.",
                      (self.dir / "page.md").read_text(encoding="utf-8"))
        self.assertEqual(self.check(table(by="<!-- _Reader_"), self.entry(now), traces=traces, write="hidden.md", head=head)[0], 0)
        self.assertIn(r"\<\!\-\- \_Reader\_ read 1 of", (self.dir / "hidden.md").read_text(encoding="utf-8"))
        self.assertEqual(self.check(table(by="1. www.example.org"), self.entry(now), traces=traces, write="list.md", head=head)[0], 0)
        self.assertIn("\n1\\. www\\.example\\.org read 1 of", (self.dir / "list.md").read_text(encoding="utf-8"))
        for bad in ({"read": 2}, {"read": 0, "faults": 0}, {"faults": 2}, {"faults": -1}, {"date": "today"}, {"date": "9999-12-31"}, {"by": ""}, *({"by": f"A{hidden}B"} for hidden in ("\u200b", "\u3164", "\ufe0f", "  ", "\u00a0", "\t")), {"by": "\u3164"}, {"by": " A"}, {"more": "x"}, {"read": True}):
            self.assertEqual(self.check(table(**bad), self.entry(now), traces=traces, head=head)[0], 2, bad)


class Input(Case):
    def test_an_entry_that_is_not_complete_or_not_valid_is_refused_without_repeating_it(self):
        traces, now = self.traces()
        good = self.entry(now, limits=[{"text": "a"}])
        for bad in (good.replace('kind = "rule"\n', ""), good.replace('"rule"', '""'), good + 'extra = "odd"\n', good.replace('"T1"', '"T 1"'),
                    good.replace(now["C1"], "odd"), good + "waits_for = []\n", good + self.entry(now),
                    good + self.entry(now, eid="T2", term="SECOND approval T1"), good + "[[entry.rests_on]]\n" + toml_fields({"claim": "C1", "content_sha256": "0" * 64}),
                    self.entry(now, ()), good.replace("[[entry]]", "[[entry]]\nother_names = []"), "", "odd = "):
            code, out, err = self.check(bad, traces=traces)
            self.assertEqual((code, out), (2, ""), bad)
            self.assertTrue(err.startswith("ERROR ") and "odd" not in err, err)
        self.assertEqual(self.check(good, traces=traces, head='glossary = "x/1"\ntitle = "Loans"\n')[0], 2)

    def test_a_report_that_is_not_one_of_many_claims_is_refused(self):
        traces, now = self.traces()
        whole = json.loads(traces.read_text(encoding="utf-8"))
        broken = json.loads(json.dumps(whole))
        del broken["claims"][0]["claim"]["content_sha256"]
        twice = {**whole, "claims": whole["claims"] + whole["claims"][:1]}
        empty = json.loads(json.dumps(whole))
        empty["claims"][0]["basis"] = []
        bare = json.loads(json.dumps(whole))
        bare["claims"][0]["exception"] = {"statement": "Renewals.", "basis": []}
        hollow = json.loads(json.dumps(whole))
        hollow["claims"][0]["exception"] = {}
        changed = []
        for drop in (lambda p: p["basis"][0].pop("original_wording"), lambda p: p["basis"][0].pop("locator"),
                     lambda p: p["claim"].pop("statement"), lambda p: p["claim"].update(content_sha256=None),
                     lambda p: p["claim"].update(statement="Other."), lambda p: p["basis"][0].update(status="mismatch"),
                     lambda p: p.update(contrary=p["basis"]), lambda p: p.update(contrary={}), lambda p: p.update(contrary="")):
            other = json.loads(json.dumps(whole))
            drop(other["claims"][0])
            changed.append(json.dumps(other))
        for n, content in enumerate((*changed, json.dumps(hollow), "", "[]", "{}", "null", json.dumps(whole["claims"][0]), json.dumps(broken), json.dumps(twice), json.dumps(empty), json.dumps(bare), '{"report": "ontology-traces/1"}',
                                     '{"report": "ontology-traces/1", "claims": [1]}', "[" * 100000)):
            path = self.dir / f"bad{n}.json"
            path.write_text(content, encoding="utf-8")
            code, out, err = self.check(self.entry(now), traces=path)
            self.assertEqual((code, out), (2, ""), content[:60])
            self.assertIn("must be a report that trace_claim.py wrote", err)
        self.assertEqual(self.check(self.entry(now), traces=self.dir / "none.json")[0], 2)

    def test_a_report_may_be_larger_than_a_source(self):
        traces, now = self.traces()
        whole = json.loads(traces.read_text(encoding="utf-8"))
        whole["note"] = "x" * (tc.SOURCE_LIMIT + 1)
        traces.write_text(json.dumps(whole), encoding="utf-8")
        self.assertEqual(self.told(self.entry(now), traces=traces), [])

    def test_the_template_filled_in_as_its_comments_say_is_in_order(self):
        traces, now = self.traces()
        text = (HERE.parent / "templates" / "glossary.toml").read_text(encoding="utf-8").replace("0" * 64, now["C1"])
        code, out, err = self.check(text, traces=traces, head="")
        self.assertEqual((code, err), (0, ""), out)


if __name__ == "__main__":
    unittest.main()
