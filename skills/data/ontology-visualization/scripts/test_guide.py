"""Tests for guide.py through its command line, on made-up decisions and on output in the form that TLC 1.7.4 gives."""
import contextlib
import hashlib
import io
from pathlib import Path
import re
import sys
import tempfile
import unittest
import unittest.mock
from unittest import mock

sys.path.insert(0, str(Path(__file__).parent))
import guide  # noqa: E402

DECISION = """# Pay only what was received

Status: Decided
Date: 2026-12-01

## Decision

> A clerk pays an invoice line only up to the
> quantity that was received.

### Exception

A service has no receipt.

## Consequences

- Nobody pays *before* a receipt.
"""
SPEC = "---- MODULE Budget ----\n====\n"
CONFIG = """\\* Two workers. PROPERTY in a comment is none.
CONSTANTS
    Workers = {w1, w2}
    Limit = 3   (* small *)
SPECIFICATION Spec
INVARIANTS TypeOK WithinLimit
"""
HEAD = "TLC2 Version 2.19 of 08 August 2024 (rev: 5a47802)\nSemantic processing of module Budget\nStarting...\n"
BROKEN = HEAD + """Error: Invariant WithinLimit is violated.
Error: The behavior up to this point is:
State 1: <Initial predicate>
/\\ state = ( <<w1, 1>> :> "none" @@
  <<w2, 1>> :> "none" )
/\\ pc = (w1 :> "idle" @@ w2 :> "idle")

State 2: <ReadBudget line 51, col 5 to line 56, col 32 of module Budget>
/\\ state = ( <<w1, 1>> :> "none" @@
  <<w2, 1>> :> "none" )
/\\ pc = (w1 :> "read" @@ w2 :> "idle")

State 3: <WriteReserve line 59, col 5 to line 65, col 31 of module Budget>
/\\ state = ( <<w1, 1>> :> "reserved" @@
  <<w2, 1>> :> "none" )
/\\ pc = (w1 :> "read" @@ w2 :> "idle")

49 states generated, 34 distinct states found, 20 states left on queue.
Finished in 00s at (2026-12-23 11:54:15)
"""
CLEAN = HEAD + """Model checking completed. No error has been found.
  Estimates of the probability that TLC did not check all reachable states
1015 states generated, 1,412 distinct states found, 0 states left on queue.
"""
STOPPED = HEAD + """Progress(5) at 2026-12-23 11:54:15: 900 states generated, 300 distinct states found, 40 states left on queue.
901 states generated, 301 distinct states found, 41 states left on queue.
"""
CHART = "stateDiagram-v2\n  [*] --> s0\n"
STEPS = """
[[path.step]]
title = 'Find the rule'
text = 'Look for the policy first.'
stage = 'evidence'
source = 'D1'
under = 'Decision'
quote = 'A clerk pays an invoice line only up to the quantity that was received.'

[[path.step]]
title = 'Ask for approval'
text = 'The owner decides.'
stage = 'approval'
open = 'No owner has been asked.'

[[path.step]]
title = 'Go back'
text = 'Put the old version in place.'
stage = 'recovery'
run = 'R1'
"""


def sha(text):
    return hashlib.sha256(text if isinstance(text, bytes) else text.encode()).hexdigest()


class Case(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.dir = Path(folder.name).resolve()
        self.files = {"decision.md": DECISION, "run.txt": "restored\n", "Budget.tla": SPEC, "Budget.cfg": CONFIG,
                      "tlc.out": BROKEN, "chart.mmd": CHART, "budget.py": "pass\n"}
        self.parts = {
            "head": "guide = 'ontology-guide/1'\ntitle = 'Three ways to work'\nsummary = 'How a rule is made.'\n"
                    "audience = 'colleague'\nmade = 2026-12-23\n",
            "source": "[[source]]\nid = 'D1'\ntitle = 'Pay only what was received'\nrevision = 'policy 4'\n"
                      "path = 'decision.md'\nsha256 = '{decision.md}'\nreaders = ['colleague', 'owner']\n",
            "run": "[[run]]\nid = 'R1'\nkind = 'demonstration'\ncomplete = true\nsubject = 'a small lending ontology'\n"
                   "date = 2026-12-22\nby = 'the agent'\nresult = 'the old answers came back.'\npath = 'run.txt'\n"
                   "sha256 = '{run.txt}'\nreaders = ['colleague']\n",
            "path": "[[path]]\nid = 'build'\ntitle = 'A new build'\nquestion = 'May this invoice be paid?'\n" + STEPS,
            "model": "[[model]]\nid = 'M1'\ntitle = 'Two workers, one allowance'\nrule = 'WithinLimit'\n"
                     "means = 'The workers never hold more than the limit.'\n"
                     "spec = { path = 'Budget.tla', sha256 = '{Budget.tla}' }\n"
                     "config = { path = 'Budget.cfg', sha256 = '{Budget.cfg}' }\n"
                     "output = { path = 'tlc.out', sha256 = '{tlc.out}' }\n"
                     "chart = { path = 'chart.mmd', sha256 = '{chart.mmd}' }\n"
                     "code = [{ path = 'budget.py', sha256 = '{budget.py}' }]\n"
                     "assumptions = ['The ledger is one file.']\ngaps = ['Power cuts.']\nreaders = ['colleague']\n"
                     "actions = { ReadBudget = 'a worker reads the total', WriteReserve = 'a worker holds an amount' }\n"}

    def write(self, **changed):
        """Write every file, with the digests that belong to them; a part of the guide file may be given instead."""
        for name, text in self.files.items():
            (self.dir / name).write_bytes(text if isinstance(text, bytes) else text.encode())
        text = "\n".join({**self.parts, **changed}.values())
        for name, content in self.files.items():
            text = text.replace("{" + name + "}", sha(content))
        (self.dir / "guide.toml").write_text(text)

    def run_(self, *args, code=0):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            got = guide.main([str(a) for a in args])
        self.assertEqual(got, code, out.getvalue() + err.getvalue())
        return out.getvalue() + err.getvalue()

    def build(self, code=0, **changed):
        self.write(**changed)
        return self.again(code)

    def again(self, code=0):
        out = self.dir / "guide.md"
        out.unlink(missing_ok=True)
        said = self.run_("build", self.dir / "guide.toml", "--out", out, code=code)
        self.assertEqual(out.exists(), code == 0)
        return out.read_text() if code == 0 else said

    def part(self, name, old, new):
        self.assertIn(old, self.parts[name])
        return {name: self.parts[name].replace(old, new, 1)}


class Steps(Case):
    def test_a_guide(self):
        text = self.build()
        for words in ("> A clerk pays an invoice line only up to the quantity that was received.\n", "**Quoted** from *Pay only what was received*, below "
                      f"\"Decision\" (a decision; policy 4; sha256 {sha(DECISION)[:12]}).",
                      "**Not done.** No owner has been asked. Nothing here says how it would end.",
                      "**Shown on made-up material** on 2026-12-22 by the agent: a small lending ontology. Result: the "
                      "old answers came back.", "**The question:** May this invoice be paid?",
                      "**Counted by the tool:** Of 3 steps, 0 were done on real material, 1 shown on made-up material, 1 not done and 1 explained "
                      "only. None of them is a finished review.", "(evidence: `run.txt`, sha256 ",
                      "| Pay only what was received | Decision | a decision | policy 4 | `decision.md` | A new build: Find the rule |"):
            self.assertIn(words, text)
        self.assertEqual(text, self.again())
        self.assertIn("CURRENT", self.run_("check", self.dir / "guide.toml", self.dir / "guide.md"))
        self.run_("build", self.dir / "guide.toml", "--out", self.dir / "guide.md", code=2)

    def test_a_real_check_and_a_review_are_named_as_such(self):
        for kind, word, counted in (("check", "**Checked** on", "1 was done on real material, 0 shown"),
                                    ("review", "**Reviewed** on", "1 was done on real material, 0 shown")):
            text = self.build(**self.part("run", "demonstration", kind))
            self.assertIn(word, text)
            self.assertIn(counted, text)
            self.assertEqual("None of them is a finished review" in text, kind == "check")
            self.assertIn("- **Checked** and **Reviewed**: somebody", text)
            self.assertNotIn("- **Shown on made-up", text)
        self.assertIn("kind must be", self.build(2, **self.part("run", "demonstration", "approval")))

    def test_a_source_that_moved(self):
        self.write()
        (self.dir / "decision.md").write_text(DECISION + "\n")
        self.assertIn("decision.md changed", self.again(1))
        self.files["decision.md"] = DECISION.replace("up to", "up to and over")
        self.assertIn("does not stand below", self.build(1))
        self.files["decision.md"] = DECISION.replace("## Decision", "## Outcome")
        self.assertIn('no heading "Decision"', self.build(1))
        self.files["decision.md"] = DECISION + "\n## Decision\n\nA clerk pays an invoice line only up to the quantity that was received.\n"
        self.assertIn('more than one heading', self.build(1))
        self.files["decision.md"] = DECISION.replace("## Decision", "```\n## Decision\n```")
        self.assertIn('no heading "Decision"', self.build(1))
        self.write()
        (self.dir / "decision.md").unlink()
        self.assertIn("cannot read decision.md", self.again(1))

    def test_a_built_guide_that_is_no_longer_right(self):
        self.build()
        (self.dir / "guide.md").write_text((self.dir / "guide.md").read_text().replace("Not done", "Done"))
        self.assertIn("not what its sources give", self.run_("check", self.dir / "guide.toml", self.dir / "guide.md", code=1))
        self.build()
        (self.dir / "run.txt").write_text("failed\n")
        self.assertIn("run.txt changed", self.run_("check", self.dir / "guide.toml", self.dir / "guide.md", code=1))
        self.write()
        self.assertIn("cannot read", self.run_("check", self.dir / "guide.toml", self.dir / "none.md", code=2))

    def test_words_below_another_heading_do_not_count(self):
        for under, quote, code in (("Decision", "A service has no receipt.", 0), ("Exception", "A service has no receipt.", 0),
                                   ("Decision", "Nobody pays *before* a receipt.", 1), ("Exception", "Nobody pays", 1),
                                   ("Consequences", "Nobody pays *before* a receipt.", 0)):
            with self.subTest(under=under, quote=quote):
                path = self.parts["path"].replace("'Decision'", f"'{under}'").replace(
                    "A clerk pays an invoice line only up to the quantity that was received.", quote)
                self.build(code, path=path)
        self.assertIn("> Nobody pays before a receipt.\n", (self.dir / "guide.md").read_text())

    def test_a_quote_is_whole_sentences(self):
        self.files["decision.md"] = DECISION.replace("## Consequences", """## Rules

> Yes. Ask the owner for a release unless
> it was delegated. Keep the old copy.
> "Wait for the receipt." Then pay.
> This was rejected: Pay at once. Use form 1.5 for it.

1. First a list
2. Second item. With more

Before a table
| a | b |
## Consequences""")
        for quote, code in (("Ask the owner for a release unless it was delegated.", 0), ("Keep the old copy.", 0),
                            ("Ask the owner for a release", 1), ("it was delegated.", 1), ("Yes. Ask the owner", 1),
                            ("Ask the owner for a release unless it was delegated. Keep the old copy.", 0),
                            ("Then pay.", 0), ("Then pay", 1), ("First a list", 1), ("First a list Second item.", 1),
                            ("Second item.", 0), ("With more", 1), ("item. With more", 1), ("Nothing like it.", 1),
                            ("Pay at once.", 1), ("This was rejected: Pay at once.", 0), ("Use form 1.", 1),
                            ("| a | b |", 1), ("a", 1), ("Before a table", 1)):
            with self.subTest(quote):
                self.build(code, path=self.parts["path"].replace("'Decision'", "'Rules'").replace(
                    "A clerk pays an invoice line only up to the quantity that was received.", quote))

    def test_how_to_read_it_explains_only_what_is_there(self):
        text = self.build(**self.part("head", "made =", "terms = { digest = 'a *fingerprint*' }\nmade ="))
        self.assertIn("**Words used here:**\n\n- digest: a \\*fingerprint\\*\n", text)
        for line in ("- A line with a bar", "- **Shown on made-up material**:", "- **Not done**:", "- **sha256** and",
                     "- **Model**:", "That alone is no bug."):
            self.assertIn(line, text)
        self.assertNotIn("- **Checked** and", text)
        text = self.build(**self.part("path", "source = 'D1'\nunder = 'Decision'\n"
                                      "quote = 'A clerk pays an invoice line only up to the quantity that was received.'\n",
                                      "run = 'R1'\n"), source="")
        self.assertNotIn("- **Explained only**:", text)
        self.assertNotIn("- A line with a bar", text)
        text = self.build(model="", **self.part("path", "open = 'No owner has been asked.'", ""))
        self.assertIn("- **Explained only**:", text)
        for line in ("- **Not done**:", "- **Model**:", "That alone is no bug.", "Words used here"):
            self.assertNotIn(line, text)

    def test_code_type_shows_the_text_as_it_is(self):
        for text, shown in (("a|b", "`a|b`"), (" a ", "`  a  `"), ("a `b` c", "``a `b` c``"), ("`b`", "`` `b` ``"), ("a\n b", "`a  b`")):
            self.assertEqual(guide.code_span(text), shown)
        self.assertEqual(guide.code_span("a|b", cell=True), "`a\\|b`")

    def test_the_list_of_quotes_is_in_order(self):
        extra = "".join(f"\n[[path.step]]\ntitle = 'Step {n}'\ntext = 'x'\nstage = 'work'\nsource = 'D1'\n"
                        "under = 'Exception'\nquote = 'A service has no receipt.'\n" for n in (5, 3, 8, 1, 7, 2, 6, 4))
        text = self.build(path=self.parts["path"] + extra)
        used = re.findall(r"\| A new build: (Step \d) \|", text)
        self.assertEqual(used, [f"Step {n}" for n in range(1, 9)])

    def test_a_run_that_shows_two_steps_is_told_once(self):
        text = self.build(**self.part("path", "open = 'No owner has been asked.'", "run = 'R1'"))
        self.assertEqual(text.count("the old answers came back"), 1)
        self.assertIn("**Shown on made-up material**, in the same run as step 2.", text)

    def test_what_a_source_is(self):
        for line, words in (("Status: Decided", "(a decision;"), ("**Status:** Approved, 1 May", "(a decision: Approved, 1 May;"),
                            ("Status: Proposed", "(not clearly decided: Proposed;"), ("Status: Not decided", "(not clearly decided: Not"),
                            ("", "(a source without a status, so no recorded decision;"),
                            ("```\nStatus: Decided\n```", "(a source without a status"),
                            ("## Status\n\nAccepted", "(a decision;"), ("## Status\n\nDraft\n\nAccepted", "(not clearly decided: Draft"),
                            ("## Context\n\nStatus: Decided", "(a source without a status")):
            self.files["decision.md"] = DECISION.replace("Status: Decided", line)
            self.assertIn(words, self.build(), line)
        for word in ("Superseded by 7", "withdrawn", "Rejected", "Decided; superseded in part by 7", "Rescinded", "Repealed in May",
                     "Decision rescinded"):
            self.files["decision.md"] = DECISION.replace("Decided", word)
            self.assertIn("may no longer be in force", self.build(1))

    def test_a_status_that_the_tool_does_not_know(self):
        for line in ("Status: Decided?", "Status:", "Status: Approved by the board", "Status: Scrapped", "Status: Not approved",
                     "Status: Approved unless the board objects", "| Status | Date |\n|---|---|\n| Decided | May |"):
            self.files["decision.md"] = DECISION.replace("Status: Decided", line)
            self.assertIn("cannot tell from its status", self.build(1), line)

    def test_only_the_source_itself_says_its_status(self):
        for head in ("> Status: Decided", "- > Status: Decided", "<p>Status: Decided</p>", "Old text <!--\nStatus: Decided\n-->",
                     "Previous status: Decided", "> ## Status\n>\n> Decided", "`Status: Decided`x"):
            self.files["decision.md"] = DECISION.replace("Status: Decided", head)
            self.assertIn("(a source without a status", self.build(), head)
        self.files["decision.md"] = DECISION + "\n| Status | Date |\n|---|---|\n| Rejected | May |\n"
        self.assertIn("(a decision;", self.build())
        for top, said in (("example: |\n  Status: Decided", "(a source without a status"), ("status: >\n  Draft", "Draft;"),
                          ("superseded_by: null\nstatus: decided\narchived: false", "(a decision;"),
                          ("status: decided\nother:\n  status: rescinded", "(a decision;")):
            self.files["decision.md"] = f"---\n{top}\n---\n" + DECISION.replace("Status: Decided", "")
            self.assertIn(said, self.build(), top)

    def test_every_way_to_say_that_it_is_replaced(self):
        for head in ("Status: Decided\nSuperseded by: ADR-24", "Status: Decided\nOwner: x\nSuperseded by ADR-24",
                     "Status: Decided\n\nThis policy has been withdrawn.", "Status: Decided\n\n> [!WARNING]\n> It is now obsolete.",
                     "> **Superseded** by 2\n\nStatus: Decided", "Status: Decided\n\n<p>This was replaced by 2.</p>",
                     "Status: Decided\n\n- Replaced-by: 2", "Status: Decided\n\n## Superseded by ADR-24", "Status: Decided\n\nThe owner\nsaid that this rule\nis void."):
            self.files["decision.md"] = DECISION.replace("Status: Decided", head)
            self.assertIn("may no longer be in force", self.build(1), head)
        for top in ("superseded_by: 2", "deprecated: true", "status: >\n  Superseded"):
            self.files["decision.md"] = f"---\n{top}\n---\n{DECISION}"
            self.assertIn("may no longer be in force", self.build(1), top)
        self.files["decision.md"] = "# Loan rule (withdrawn)\n" + DECISION[DECISION.index("\n"):]
        self.assertIn("may no longer be in force", self.build(1))
        for head in ("Status: Decided\nSuperseded by: none", "Status: Decided\n\nThe rejected invoices go back.",
                     "Status: Decided\n\n## Rejected options", "Status: Decided\n\n## Rejected", "> A note.\n\nStatus: Decided",
                     "Status: Decided\n\n<!-- a > b\nSuperseded by 2 -->",
                     "Status: Decided\n\n<!-- Superseded by 2 -->"):
            self.files["decision.md"] = DECISION.replace("Status: Decided", head)
            self.assertIn("(a decision;", self.build(), head)

    def test_a_status_in_other_forms(self):
        top, body = "# Rule\n\n", DECISION[DECISION.index("## Decision"):]
        for head, said in (("Status: Approved in principle, pending decision", "not clearly decided: Approved in principle, pending"),
                           ("Status: Approved,\npending the budget", "not clearly decided: Approved, pending the budget"),
                           ("Status: Accepted (2026-05-01)", "a decision: Accepted (2026-05-01)"),
                           ("- **Status**: decided on 3rd March 2026", "a decision: decided on 3rd March 2026"),
                           ("Status: Decided\nOwner: the board", "a decision"), ("Status: *Decided*", "a decision"),
                           ("Status\n------\n\nAccepted", "a decision"),
                           ("## Status\n\nAccepted\n\nPending the budget", "not clearly decided: Pending"),
                           ("Status: Decided\nOwner: the board\nof directors", "a decision;"), ("Decision status: Draft", "not clearly decided: Draft"),
                           ("Status: Decided\n\nStatus: Draft", "not clearly decided: Draft"),
                           ("Status: ~~Decided~~ Draft", "not clearly decided: "), ("Status: Undecided", "not clearly decided: Undecided"),
                           ("<!--\nStatus: Decided\n-->", "a source without"), ("    Status: Decided", "a source without"),
                           ("| Status | Draft |\n|---|---|", "not clearly decided: in a table: ")):
            self.files["decision.md"] = f"{top}{head}\n\n{body}"
            self.assertIn(f"({said}", self.build(model="").replace("\\", ""), head)
        for head in ("- **Status:** Superseded by 2", "Status\n------\n\nSuperseded by 2", "Status: obsolete",
                     "Status: Decided\n\n## Status\n\nSuperseded by 2",
                     "## Status\n\nAccepted\n\nSuperseded by [2](2.md)", "> Superseded by 2", "Status: no longer valid",
                     "## Status: Withdrawn", "| Status | Superseded |\n|---|---|", "Status: Decided,\nthen replaced by 2",
                     "| Status | Date |\n|---|---|\n| Rejected | May |"):
            self.files["decision.md"] = f"{top}{head}\n\n{body}"
            self.assertIn("may no longer be in force", self.build(1), head)
        for said, code in (("status: 'Decided'", 0), ("status: obsolete", 1)):
            self.files["decision.md"] = f"\ufeff---\n# Decision\n{said}\n---\n{top}{body}"
            self.assertIn("(a decision;" if not code else "may no longer", self.build(code))

    def quote(self, body, quote, code, under="Decision", head="## Decision"):
        self.files["decision.md"] = f"# Rule\n\nStatus: Decided\n\n{head}\n\n{body}\n"
        path = self.parts["path"].replace("'A clerk pays an invoice line only up to the quantity that was received.'",
                                          f"'{quote}'").replace("under = 'Decision'", f"under = '{under}'")
        return self.build(code, path=path, model="")

    def test_headings_as_people_write_them(self):
        for head in ("Decision\n--------", "## **Decision**", "## Decision ##", "## [Decision](x.md)"):
            self.quote("Pay now.", "Pay now.", 0, head=head)
        self.quote("Pay now.", "Pay now.", 0, under="De\u0301cision", head="## D\u00e9cision")
        self.quote("Keep it.\n\nOther rules\n-----------\n\nPay now.", "Pay now.", 1)
        self.quote("Wrong:\n\n```\nPay now.\n```\n\n<!-- Pay now. -->\n\n    Pay now.", "Pay now.", 1)

    def test_a_quote_never_loses_the_rest_of_its_sentence(self):
        for body, quote, code in (
                ("Do not pay for work such as e.g. External work.", "External work.", 1),
                ("Do not pay for e.g. external services.", "external services.", 1),
                ("Pay for e.g. services, if the owner agrees.", "Pay for e.g.", 1),
                ("Never pay invoice no. 5. Ask first.", "Ask first.", 0), ("Never ask Dr. Smith.", "Smith.", 1),
                ("Do not trust J. Smith.", "Smith.", 1), ("Never pay by Fri. Pay later.", "Pay later.", 0),
                ("- Only after approval\n- Only with a receipt", "Only with a receipt", 1),
                ("We rejected this:\n\n- Pay at once.", "Pay at once.", 1), ("We rejected this:\n\nPay at once.", "Pay at once.", 1),
                ("- We rejected:\n  - Pay at once.", "Pay at once.", 1), ("- Ask.\n- Pay at once.", "Pay at once.", 0),
                ("We rejected:\n\n- One.\n\nPay at once.", "Pay at once.", 0),
                ("We rejected this:\n\n- One.\n- Pay at once.", "Pay at once.", 1), ("Never open the file. pay at once.", "pay at once.", 1),
                ("| Rejected | Pay at once. |\n|---|---|", "Pay at once.", 1), ("Is it plan B? Pay later.", "Pay later.", 0),
                ("Pay now.[^1]\n\n[^1]: Not for services.", "Pay now.", 1), ("~~Pay now.~~", "Pay now.", 1),
                ("Use `A  B`.", "Use `A B`.", 1), ("Use `A  B`.", "Use `A  B`.", 0), ("Use  two\nlines.", "Use two lines.", 0),
                ("A caf\u00e9 pays.", "A cafe\u0301 pays.", 0), ("Pay (now). Go.", "Pay (now).", 0),
                ('He said "Pay now." Then go.', 'He said "Pay now."', 0), ("**Pay now.** Go.", "**Pay now.**", 0)):
            with self.subTest(body=body, quote=quote):
                self.quote(body, quote, code)
        self.assertIn("> Use `A  B`.\n", self.quote("Use `A  B`.", "Use `A  B`.", 0))

    def test_a_quote_comes_from_what_a_reader_sees(self):
        old = "First. Pay now. Then stop."
        for body in (f"Do not run `{old}` here.", f"It is a draft. <!-- {old} -->", f"No to [the rule](old.md \"{old}\").",
                     f"No to ![x](old.png \"{old}\").", f"<div>\n{old}\n</div>", "![Pay now.](old.png)", "Pay now. <!-- Not yet. -->",
                     f"Never follow the old way ({old[:-1]}).", f'Never say "{old}" again.', f"Never say \u201c{old}\u201d again.",
                     f"Ask first.[^1]\n\n[^1]: {old}", "- Never:\n\n  > ## Example\n  >\n  > Pay now."):
            self.quote(body, "Pay now.", 1)
        for body, quote in (("Consult the [lending policy](policy.md).", "Consult the lending policy."),
                            ("**Pay now.** Go.", "Pay now."), ("Pay now. `pay.py` does it. Go.", "Pay now."),
                            ("Pay now. `pay.py` does it. Go.", "`pay.py` does it."), ("Go. (`pay.py` helps.)", "Go."),
                            ("Ask (first). Pay now.", "Pay now."), ("Pay *now*. Go.", "Pay now."), ("Pay R&amp;D.", "Pay R&D."),
                            ("> Pay now.", "Pay now."), ("Pay \\*now\\*.", "Pay \\*now\\*.")):
            self.quote(body, quote, 0)
        self.assertIn("> Pay \\*now\\*.\n", self.quote("Pay \\*now\\*.", "Pay \\*now\\*.", 0))
        self.quote("A <br> b.", "A <br> b.", 1)
        self.quote("Never use e.g. `rm`.", "`rm`.", 1)
        self.quote("Never use the old way (Look. `rm` works. Go).", "`rm` works.", 1)
        self.assertIn("> Use `a|b`.\n", self.quote("Use `a|b`.", "Use `a|b`.", 0))

    def test_a_heading_inside_a_quotation_or_a_list_starts_no_section(self):
        for held in ("> ## Decision\n>\n> Draft.", "- ## Decision\n\n  Draft."):
            self.quote(f"{held}\n\nPay now.", "Pay now.", 1, head="## Context")
        self.quote("> ## Old\n>\n> Draft.\n>\n> Pay later.\n\nPay now.", "Pay now.", 0)
        self.quote("> ## Old\n>\n> Draft.\n>\n> Pay later.\n\nPay now.", "Pay later.", 1)

    def test_what_was_begun_is_not_finished(self):
        for kind in ("review", "check", "demonstration"):
            self.parts["run"] = re.sub("kind = .*", f"kind = ' {kind} '", self.parts["run"]).replace("= true", "= false")
            text = self.build()
            self.assertIn("**Begun, not finished** on 2026-12-22", text)
            self.assertIn("Of 3 steps, 0 were done on real material, 0 shown on made-up material, 1 begun and not finished, 1 not "
                          "done and 1 explained only. None of them is a finished review.", text)
            self.assertIn("- **Begun, not finished**: somebody", text)
        self.assertIn("complete must be true or false", self.build(2, **self.part("run", "= false", "= 'no'")))
        self.assertIn("complete is missing", self.build(2, **self.part("run", "complete = false\n", "")))

    def test_only_the_tool_writes_in_bold(self):
        count = "Of 3 steps, 3 were done on real material."
        text = self.build(**self.part("path", "The owner decides.", f"**Counted by the tool:** {count}"))
        self.assertIn(f"\n\\*\\*Counted by the tool:\\*\\* {count}\n", text)
        self.assertIn("- **Bold words inside the text** are the tool's.", text)
        for term in ("Not done", " not  DONE", "Stopped early", "Reviewed"):
            said = self.build(2, **self.part("head", "made =", f"terms = {{ '{term}' = 'x' }}\nmade ="))
            self.assertIn("is a word of the tool", said)

    def test_half_a_guide_is_taken_away(self):
        self.write()
        out = self.dir / "guide.md"

        class Full(io.StringIO):
            def write(self, text):
                raise OSError(28, "full")

        def opened(path, *rest, **named):
            open(path, *rest, **named).close()
            return Full()

        with unittest.mock.patch.object(guide, "open", opened, create=True):
            self.assertIn("cannot write", self.run_("build", self.dir / "guide.toml", "--out", out, code=2))
        self.assertFalse(out.exists())
        out.write_text("mine")
        self.run_("build", self.dir / "guide.toml", "--out", out, code=2)
        self.assertEqual(out.read_text(), "mine")

    def test_every_path_needs_evidence_approval_and_recovery(self):
        for stage in ("evidence", "approval", "recovery"):
            self.assertIn(f"no step for {stage}", self.build(2, **self.part("path", f"'{stage}'", "'work'")))
        self.assertIn("stage must be", self.build(2, **self.part("path", "stage = 'evidence'",
                                                                 "stage = 'evidence'\nrun='R1'\n[[path.step]]\ntitle='x'\n"
                                                                 "text='y'\nstage='party'")))

    def test_what_a_step_may_say(self):
        for old, new, words in (("run = 'R1'", "run = 'R1'\nopen = 'later'", "give run or open"),
                                ("run = 'R1'", "run = 'R2'", "no run R2"), ("source = 'D1'", "source = 'D2'", "no source D2"),
                                ("under = 'Decision'\n", "", "belong together"),
                                ("run = 'R1'", "", "nothing in the guide uses run R1"),
                                ("open = 'No owner has been asked.'", "done = true", "done is not known"),
                                ("text = 'The owner decides.'\n", "", "text is missing")):
            with self.subTest(new):
                self.assertIn(words, self.build(2, **self.part("path", old, new)))
        self.assertIn("*Explained only", self.build(**self.part("path", "open = 'No owner has been asked.'", "")))
        self.assertIn("later date than the guide", self.build(2, **self.part("run", "2026-12-22", "2026-12-24")))

    def test_words_of_the_author_make_no_markup(self):
        text = self.build(**self.part("path", "The owner decides.", "# **Not done.** <b>x</b> [a](b) `c` | 1"))
        self.assertIn("\n\\# \\*\\*Not done.\\*\\* \\<b\\>x\\</b\\> \\[a\\](b) \\`c\\` \\| 1\n", text)
        self.assertIn("must be a line of text", self.build(2, **self.part("path", "'The owner decides.'",
                                                                         "'''a\n\n## b'''")))


class Hidden(Case):
    def test_a_thing_that_is_not_for_this_audience(self):
        for part in ("source", "run", "model"):
            self.assertIn("not for the audience", self.build(2, **self.part(part, "['colleague", "['owner")))
            readers = re.search(r"readers = .*\n", self.parts[part])[0]
            self.assertIn("readers is missing", self.build(2, **self.part(part, readers, "")))
        self.assertNotIn("Pay only", self.build(2, **self.part("source", "['colleague', ", "[")))

    def test_hidden_phrases(self):
        self.files["hidden.txt"] = "nothing like it\n\nQuantity  THAT was\n"
        head = self.parts["head"] + "hidden = 'hidden.txt'\n"
        said = self.build(2, head=head)
        self.assertIn("hidden phrase 2", said)
        self.assertNotIn("quantity", said)
        self.files["hidden.txt"] = "a_b *c\n"
        self.assertIn("hidden phrase 1", self.build(2, head=head, **self.part("path", "The owner decides.", "See a_b *c.")))
        for seen in ("a sec\u00adret", "a&#32;secret", "\uff41 secret", "A\u00a0Secret", "a s&#101;cret"):
            self.files["hidden.txt"] = "a secret\n"
            self.files["chart.mmd"] = CHART + f"  s0: {seen}\n"
            self.assertIn("hidden phrase 1", self.build(2, head=head), seen)
        self.files["chart.mmd"] = CHART
        self.files["hidden.txt"] = "nothing like it\n"
        self.build(head=head)
        self.files["hidden.txt"] = "\n"
        self.assertIn("is empty", self.build(2, head=head))
        del self.files["hidden.txt"]
        (self.dir / "hidden.txt").unlink()
        self.assertIn("cannot read the hidden", self.build(2, head=head))

    def test_a_hidden_phrase_in_pieces(self):
        self.files["hidden.txt"] = "customer North\n"
        head = self.parts["head"] + "hidden = 'hidden.txt'\n"
        body = "Contact customer `North`."
        self.files["decision.md"] = f"# Rule\n\nStatus: Decided\n\n## Decision\n\n{body}\n"
        path = self.parts["path"].replace("A clerk pays an invoice line only up to the quantity that was received.", body)
        self.assertIn("hidden phrase 1", self.build(2, head=head, path=path, model=""))
        self.files["decision.md"] = DECISION
        self.files["chart.mmd"] = "flowchart LR\n a[customer<br/>North]\n"
        self.assertIn("hidden phrase 1", self.build(2, head=head))

    def test_a_folder_of_this_computer(self):
        self.assertIn("a folder of this computer", self.build(2, **self.part("path", "The owner decides.", f"In {self.dir}.")))
        self.files["Budget.cfg"] = CONFIG + f"\nVIEW {Path.home()}\n"
        self.assertIn("a folder of this computer", self.build(2))


class Models(Case):
    def test_a_rule_that_breaks(self):
        text = self.build()
        for words in ("**The rule breaks in this model.**", "| 0 | The start | `state = ( <<w1, 1>> :> \"none\" @@ ",
                      "| 1 | a worker reads the total | `pc = (w1 :> \"read\" @@ w2 :> \"idle\")` |",
                      "| 2 | a worker holds an amount | `state = ( <<w1, 1>> :> \"reserved\"",
                      "```mermaid\nstateDiagram-v2", "no evidence", "- The ledger is one file.", "- Power cuts.",
                      "The workers never hold more than the limit. In the model it is called WithinLimit.",
                      "    Limit = 3\n", f"code sha256 {sha('pass' + chr(10))[:12]}."):
            self.assertIn(words, text)
        self.assertNotIn("small *)", text)
        self.assertNotIn("PROPERTY", text)
        self.assertNotIn("| 3 |", text)

    def test_what_else_may_be_said(self):
        self.files["tlc.out"] = CLEAN
        text = self.build()
        self.assertIn("looked at every one of the 1,412 states that its config allows. This is no proof", text)
        self.assertNotIn("| 0 |", text)
        self.assertIn("```mermaid", text)
        self.files["tlc.out"] = STOPPED
        text = self.build()
        self.assertIn("**Stopped early.** TLC did not look at every state, so it says nothing about the rest. 41 states", text)
        self.assertNotIn("```mermaid", text)
        self.files["tlc.out"] = CLEAN.replace(" 0 states left", " 1 states left")
        self.assertIn("**Stopped early.**", self.build())
        self.files["tlc.out"] = CLEAN.replace(" 0 states left", " 1,000 states left")
        self.assertIn("**Stopped early.**", self.build())
        self.files["tlc.out"] = CLEAN.replace("Model checking completed. No error has been found.\n", "")
        self.assertIn("**Stopped early.**", self.build())
        self.files["tlc.out"] = CLEAN[:CLEAN.index("1015")]
        self.assertIn("**Stopped early.**", self.build())
        for problem in ("Deadlock reached.", "Temporal properties were violated.\n\nError: The following behavior constitutes "
                        "a counter-example:"):
            self.files["tlc.out"] = HEAD + f"Error: {problem}\n" + CLEAN[len(HEAD):].replace("No error has been found.", "")
            text = self.build()
            self.assertIn("**No result for this rule.** There is another problem: " + problem.split("\n")[0], text)
            self.assertNotIn("Stopped early", text)
            self.assertNotIn("```mermaid", text)
        self.files["tlc.out"] = HEAD
        self.assertIn("**Stopped early.**", self.build())

    def test_a_model_that_was_not_run(self):
        model = self.parts["model"].replace("output = { path = 'tlc.out', sha256 = '{tlc.out}' }\n", "")
        self.assertIn("would look like a result", self.build(2, model=model))
        text = self.build(model=model.replace("chart = { path = 'chart.mmd', sha256 = '{chart.mmd}' }\n", ""))
        self.assertIn("**Not run.**", text)
        self.assertIn("**Bounds.** The config that the author names", text)
        self.assertNotIn("TLC output", text)

    def test_a_model_that_drifted(self):
        for name, words in (("Budget.tla", "The model changed"), ("Budget.cfg", "The config changed"),
                            ("budget.py", "The code changed")):
            self.write()
            (self.dir / name).write_text("other")
            text = self.again()
            self.assertIn(f"**Out of date.** {words}", text)
            for gone in ("The rule breaks", "| 0 |", "mermaid"):
                self.assertNotIn(gone, text)
        (self.dir / "Budget.tla").write_text("other")
        self.assertIn("The model and the code changed", self.again())
        for name in ("tlc.out", "chart.mmd"):
            self.write()
            (self.dir / name).write_text("other")
            self.assertIn(f"{name} changed", self.again(1))

    def test_output_that_does_not_belong_to_the_model(self):
        self.files["tlc.out"] = CLEAN.replace("module Budget", "module Budget2")
        self.assertIn("not about the module Budget", self.build(2))
        for output in (STOPPED + CLEAN, CLEAN[CLEAN.index("Semantic"):]):
            self.files["tlc.out"] = output
            self.assertIn("the whole output of one run", self.build(2))
        self.files["tlc.out"] = HEAD + "Error: Invariant WithinLimit is violated.\n"
        self.assertIn("cannot read every step", self.build(2))
        self.files["tlc.out"] = CLEAN
        for config in (CONFIG.replace(" WithinLimit", ""), CONFIG.replace(" WithinLimit", " \\* WithinLimit"),
                       CONFIG.replace(" WithinLimit", "\nPROPERTY WithinLimit")):
            self.files["Budget.cfg"] = config
            self.assertIn("TLC never checked it", self.build(2))

    def test_a_run_that_went_on_after_the_first_break(self):
        self.files["tlc.out"] = BROKEN + BROKEN[len(HEAD):].replace("WithinLimit", "TypeOK")
        text = self.build()
        self.assertEqual(text.count("| The start |"), 1)
        self.assertNotIn("| 3 |", text)

    def test_a_rule_that_is_broken_from_the_start(self):
        self.files["tlc.out"] = HEAD + ("Error: Invariant WithinLimit is violated by the initial state:\n/\\ n = 5\n"
                                        "/\\ pc = \"idle\"\n\nFinished computing initial states: 1 distinct state.\n")
        text = self.build()
        self.assertIn("**The rule breaks in this model.**", text)
        self.assertIn('| 0 | The start | `n = 5`; `pc = "idle"` |', text)

    def test_a_config_is_read_as_tlc_reads_it(self):
        self.files["tlc.out"] = CLEAN
        self.files["Budget.cfg"] = CONFIG + 'CONSTANT Label = "(* archived *) \\\\* x"\n'
        self.assertIn('CONSTANT Label = "(* archived *) \\\\* x"', self.build())
        for config in (CONFIG.replace(" WithinLimit", "") + 'CONSTANT Label = "INVARIANT WithinLimit off"\n',):
            self.files["Budget.cfg"] = config
            self.assertIn("TLC never checked it", self.build(2))
        self.files["Budget.cfg"] = CONFIG + "(* one (* two *) three *)\n"
        self.assertIn("a comment inside a comment", self.build(2))
        self.files["Budget.cfg"] = CONFIG + "CONSTANT WithinLimit <- TypeOK\n"
        self.assertIn("something else in the place of WithinLimit", self.build(2))

    def test_a_model_without_a_start(self):
        self.files["tlc.out"] = CLEAN.replace("1,412 distinct", "0 distinct")
        text = self.build()
        self.assertIn("**No result for this rule.** There is another problem: the model has no possible start", text)
        self.assertNotIn("No break found", text)

    def test_a_config_that_joins_states(self):
        self.files["tlc.out"] = CLEAN
        for word in ("VIEW View", "SYMMETRY Workers"):
            self.files["Budget.cfg"] = CONFIG + word + "\n"
            text = self.build()
            self.assertIn(f"The config has a {word.split()[0]}, which makes TLC treat different states as the same one. It "
                          "looked at 1,412 groups of states", text)
            self.assertNotIn("every one of the 1,412", text)
        self.files["Budget.cfg"] = CONFIG + "VIEW View\n"
        for shown in ("0\n", "[n |-> 0]\n"):       # with -view, TLC prints the view in the place of the variables
            self.files["tlc.out"] = HEAD + f"Error: Invariant WithinLimit is violated by the initial state:\n{shown}Finished in 00s\n"
            self.assertIn("cannot read every step", self.build(2))
        self.files["tlc.out"] = re.sub(r"(?m)^(/\\|  ).*\n", "", BROKEN).replace(">\n", ">\n0\n")
        self.assertIn("cannot read every step", self.build(2))

    def test_another_rule_that_breaks(self):
        self.files["tlc.out"] = BROKEN.replace("WithinLimit", "TypeOK")
        text = self.build()
        self.assertIn("**No result for this rule.** There is another problem: Invariant TypeOK is violated.", text)
        self.assertNotIn("| The start |", text)

    def test_the_steps_are_the_ones_of_tlc(self):
        self.files["tlc.out"] = BROKEN.replace('/\\ pc = (w1 :> "idle"', '/\\ msg = "a  b"\n/\\ pc = (w1 :> "idle"', 1).replace(
            '/\\ pc = (w1 :> "read"', '/\\ msg = "a b"\n/\\ pc = (w1 :> "read"')
        text = self.build()
        self.assertIn('`msg = "a  b"`', text)
        self.assertIn('| 1 | a worker reads the total | `msg = "a b"`; `pc', text)
        crlf = {name: self.files[name].replace("\n", "\r\n") for name in ("tlc.out", "Budget.cfg", "decision.md")}
        table = text[text.index("| Step |"):text.index("The chart")]
        self.files |= crlf
        self.assertIn(table, self.build())
        self.files["tlc.out"] = BROKEN.replace("<WriteReserve line 59", "<W!Reserve line 59")
        self.assertIn("no words for W!Reserve", self.build(2))
        self.assertIn("| 2 | holds it |", self.build(**self.part("model", "WriteReserve =", "'W!Reserve' = 'holds it', X =")))
        self.files["tlc.out"] = BROKEN.replace("<WriteReserve line 59, col 5", "<WriteReserve somewhere")
        self.assertIn("cannot read every step", self.build(2))

    def test_the_other_modules_of_a_model(self):
        self.files["tlc.out"] = CLEAN.replace("Semantic", "Semantic processing of module Naturals\nSemantic processing of "
                                              "module Worker\nSemantic", 1)
        self.assertIn("exactly the other files that TLC read: Worker", self.build(2))
        self.files["Worker.tla"] = "---- MODULE Worker ----\n====\n"
        named = self.part("model", "code =", "modules = [{ path = 'Worker.tla', sha256 = '{Worker.tla}' }]\ncode =")
        self.assertIn("module sha256 " + sha(self.files["Worker.tla"])[:12], self.build(**named))
        (self.dir / "Worker.tla").write_text("other")
        self.assertIn("**Out of date.** A module changed", self.again())
        self.files["tlc.out"] = CLEAN
        self.assertIn("exactly the other files that TLC read: none", self.build(2, **named))
        self.files["tlc.out"] = CLEAN.replace("Starting", "Semantic processing of module Worker\nStarting")
        self.assertIn("not about the module Budget", self.build(2, **named))

    def test_an_action_without_words(self):
        self.assertIn("no words for WriteReserve", self.build(2, **self.part("model", "WriteReserve", "Other")))

    def test_a_model_without_code(self):
        text = self.build(**self.part("model", "code = [{ path = 'budget.py', sha256 = '{budget.py}' }]\n", ""))
        self.assertIn("**The rule breaks in this model.** TLC found the steps below. No program is named here, so this is no "
                      "bug in any program", text)
        self.assertNotIn("only a run of the program answers", text)
        self.assertIn("only a run of the program answers", self.build())

    def test_a_chart_cannot_leave_its_box(self):
        self.files["chart.mmd"] = CHART + "```\n# Proved\n"
        self.assertIn("````mermaid\n" + CHART + "```\n# Proved\n````", self.build())


class Template(Case):
    def test_the_template_works_once_its_digests_are_filled_in(self):
        self.files = {
            "policy.md": "# Loans\n\nStatus: Decided\n\n## Decision\n\nA loan lasts 21 days unless a holiday falls on the "
                         "last day.\n",
            "rehearsal.txt": "the same answers\n", "Lending.tla": "---- MODULE Lending ----\n====\n",
            "Lending.cfg": "SPECIFICATION Spec\nINVARIANT OneLoan\n",
            "tlc.txt": CLEAN.replace("module Budget", "module Lending")}
        text = (Path(__file__).parent.parent / "assets/teaching-guide.toml").read_text()
        for name in self.files:
            text, n = re.subn(f'(path = "{re.escape(name)}",? ?\\n?sha256 = )"0{{64}}"', rf'\1"{{{name}}}"', text)
            self.assertEqual(n, 1, name)
        self.parts = {"all": text}
        built = self.build()
        self.assertIn("> A loan lasts 21 days unless a holiday falls on the last day.", built)
        self.assertIn("**Not done.** The owner has not been asked.", built)


class Wrong(Case):
    def test_a_guide_file_that_is_not_valid(self):
        for part, old, new in (("head", "ontology-guide/1", "x"), ("head", "2026-12-23", "'today'"),
                               ("head", "summary", "sumary"), ("head", "made = 2026-12-23", "made = 2026-12-23T10:00:00"),
                               ("source", "[[source]]", "[source]"), ("source", "'{decision.md}'", "'abc'"),
                               ("source", "['colleague', 'owner']", "[]"), ("path", "[[path]]", "[[paths]]"),
                               ("model", "assumptions = ['The ledger is one file.']", "assumptions = []"),
                               ("model", "gaps = ['Power cuts.']\n", ""), ("run", "'the agent'", "''"), ("run", "'run.txt'", "'/etc/hosts'"),
                               ("head", "made =", "terms = { digest = 1 }\nmade ="), ("head", "made =", "terms = 1\nmade ="),
                               ("source", "id = 'D1'", "id = 'D1'\nid = 'D1'")):
            with self.subTest(new):
                self.build(2, **self.part(part, old, new))
        actions = re.search(r"actions = .*", self.parts["model"])[0]
        for output in (CLEAN, BROKEN):
            self.files["tlc.out"] = output
            self.assertIn("actions must be a table", self.build(2, **self.part("model", actions, "actions = 'First'")))
        self.assertIn("must be a line of text", self.build(2, **self.part("run", "'demonstration'", "['check']")))
        self.assertIn("no step for approval", self.build(2, **self.part("path", "'approval'", "['approval']")))
        self.assertIn("stage must be a line of text", self.build(2, path=self.parts["path"] + "\n[[path.step]]\ntitle = 'x'\n"
                                                                 "text = 'x'\nstage = ['work']\n"))
        self.build(**self.part("path", "source = 'D1'", "source = ' D1 '"))
        self.assertIn("must be written as [[run]]", self.build(2, **self.part("run", "[[run]]", "[run]")))
        self.assertIn("is there twice", self.build(2, source=self.parts["source"] * 2))
        self.assertIn("has no path", self.build(2, head="path = []\n" + self.parts["head"], path="", source="", run=""))
        self.files["decision.md"] = b"\xff\xfe"
        self.assertIn("not a text file", self.build(2))
        self.run_("build", self.dir / "none.toml", "--out", self.dir / "x.md", code=2)
        self.write()
        self.run_("build", self.dir / "guide.toml", "--out", self.dir / "none/x.md", code=2)


def finding_rule(ran: bool, current: bool, broken: bool, failed: bool, finished: bool, left: int) -> str:
    """What the guide says of a model is never better than what was found.

    post: (__return__ == "no break") == (ran and current and not (broken or failed) and finished and left == 0)
    post: (__return__ == "breaks") == (ran and current and broken)
    post: (__return__ == "another problem") == (ran and current and failed and not broken)
    post: (__return__ == "not run") == (not ran)
    post: (__return__ == "out of date") == (ran and not current)
    """
    return guide.finding(ran, current, broken, failed, finished, left)


if __name__ == "__main__":
    unittest.main()
