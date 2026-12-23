"""Tests for guide.py through its command line, on made-up decisions and on output that TLC 1.7.4 really gave."""
import contextlib
import hashlib
import io
from pathlib import Path
import re
import sys
import tempfile
import unittest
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
            "run": "[[run]]\nid = 'R1'\nkind = 'demonstration'\nsubject = 'a small lending ontology'\n"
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
        for words in ("> A clerk pays an invoice line only up to the quantity that was received.\n", "Quoted from *Pay only what was received*, below "
                      f"\"Decision\" (a decision; policy 4; sha256 {sha(DECISION)[:12]}).",
                      "**Not done.** No owner has been asked. Nothing here says how it would end.",
                      "**Shown on made-up material** on 2026-12-22 by the agent: a small lending ontology. Result: the "
                      "old answers came back.", "**The question:** May this invoice be paid?",
                      "Of 3 steps, 0 were done on real material, 1 shown on made-up material, 1 not done and 1 explained "
                      "only. No review was carried out on this path.",
                      "| Pay only what was received | Decision | a decision | policy 4 | A new build: Find the rule |"):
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
            self.assertEqual("No review was carried out" in text, kind == "check")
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
        self.assertIn("> Nobody pays \\*before\\* a receipt.", (self.dir / "guide.md").read_text())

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
                            ("Then pay.", 0), ("Then pay", 1), ("First a list", 0), ("First a list Second item.", 1),
                            ("Second item.", 0), ("With more", 0), ("item. With more", 1), ("Nothing like it.", 1),
                            ("Pay at once.", 1), ("This was rejected: Pay at once.", 0), ("Use form 1.", 1),
                            ("| a | b |", 0), ("Before a table", 0)):
            with self.subTest(quote):
                self.build(code, path=self.parts["path"].replace("'Decision'", "'Rules'").replace(
                    "A clerk pays an invoice line only up to the quantity that was received.", quote))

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
                            ("Status: Proposed", "(not decided: Proposed;"), ("Status: Not decided", "(not decided: Not"),
                            ("Status:", "(not decided: its status is empty;"), ("", "(a source without a status, so no recorded decision;"),
                            ("```\nStatus: Decided\n```", "(a source without a status"),
                            ("## Status\n\nAccepted", "(a decision;"), ("## Status\n\nDraft\n\nAccepted", "(not decided: Draft"),
                            ("## Context\n\nStatus: Decided", "(a source without a status")):
            self.files["decision.md"] = DECISION.replace("Status: Decided", line)
            self.assertIn(words, self.build(), line)
        for word in ("Superseded by 7", "withdrawn", "Rejected", "Decided; superseded in part by 7"):
            self.files["decision.md"] = DECISION.replace("Decided", word)
            self.assertIn("may no longer be in force", self.build(1))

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

    def test_a_folder_of_this_computer(self):
        self.assertIn("a folder of this computer", self.build(2, **self.part("path", "The owner decides.", f"In {self.dir}.")))
        self.files["Budget.cfg"] = CONFIG + f"\nVIEW {Path.home()}\n"
        self.assertIn("a folder of this computer", self.build(2))


class Models(Case):
    def test_a_rule_that_breaks(self):
        text = self.build()
        for words in ("**The rule breaks.**", "| 0 | The start | state = ( \\<\\<w1, 1\\>\\> :\\> \"none\" @@ ",
                      "| 1 | a worker reads the total | pc = (w1 :\\> \"read\" @@ w2 :\\> \"idle\") |",
                      "| 2 | a worker holds an amount | state = ( \\<\\<w1, 1\\>\\> :\\> \"reserved\"",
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
        self.assertIn("looked at every one of its 1,412 states. This is no proof", text)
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
        self.files["tlc.out"] = CLEAN[:CLEAN.index("1015")]
        self.assertIn("**Stopped early.**", self.build())
        self.files["tlc.out"] = HEAD + "Error: Deadlock reached.\n" + CLEAN[len(HEAD):].replace("Model checking completed. ", "")
        self.assertIn("nothing about the rest. Deadlock reached.", self.build())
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
        self.files["tlc.out"] = BROKEN.replace("WithinLimit", "TypeOK")
        self.assertIn("about the rule TypeOK, not WithinLimit", self.build(2))
        self.files["tlc.out"] = HEAD + "Error: Invariant WithinLimit is violated.\n"
        self.assertIn("without the steps", self.build(2))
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
        self.assertIn("**The rule breaks.**", text)
        self.assertIn('| 0 | The start | n = 5; pc = "idle" |', text)

    def test_an_action_without_words(self):
        self.assertIn("no words for WriteReserve", self.build(2, **self.part("model", "WriteReserve", "Other")))

    def test_a_model_without_code(self):
        text = self.build(**self.part("model", "code = [{ path = 'budget.py', sha256 = '{budget.py}' }]\n", ""))
        self.assertIn("nothing says that a program does the same", text)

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
                               ("model", "gaps = ['Power cuts.']\n", ""), ("run", "'the agent'", "''"),
                               ("source", "id = 'D1'", "id = 'D1'\nid = 'D1'")):
            with self.subTest(new):
                self.build(2, **self.part(part, old, new))
        self.assertIn("must be written as [[run]]", self.build(2, **self.part("run", "[[run]]", "[run]")))
        self.assertIn("is there twice", self.build(2, source=self.parts["source"] * 2))
        self.assertIn("has no path", self.build(2, head="path = []\n" + self.parts["head"], path="", source="", run=""))
        self.files["decision.md"] = b"\xff\xfe"
        self.assertIn("not a text file", self.build(2))
        self.run_("build", self.dir / "none.toml", "--out", self.dir / "x.md", code=2)
        self.write()
        self.run_("build", self.dir / "guide.toml", "--out", self.dir / "none/x.md", code=2)


def finding_rule(ran: bool, current: bool, broken: bool, finished: bool, left: int) -> str:
    """What the guide says of a model is never better than what was found.

    post: (__return__ == "no break") == (ran and current and not broken and finished and left == 0)
    post: (__return__ == "breaks") == (ran and current and broken)
    post: (__return__ == "not run") == (not ran)
    post: (__return__ == "out of date") == (ran and not current)
    """
    return guide.finding(ran, current, broken, finished, left)


if __name__ == "__main__":
    unittest.main()
