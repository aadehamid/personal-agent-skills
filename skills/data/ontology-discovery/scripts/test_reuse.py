"""Tests for reuse.py: compare a term with what already exists, and check a ruling on it before anyone relies on it.

Run: uv run --no-project python -m unittest test_reuse
"""
import copy
import itertools
import json
import subprocess
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.dont_write_bytecode = True
sys.path.insert(0, str(HERE))
import reuse  # noqa: E402
import test_trace_claim as tt  # noqa: E402

GLOSSARY = """# Lending glossary
Exposure is the amount a borrower owes the bank today.
"""
STANDARD = """Risk vocabulary, edition 3
Exposure: the amount a borrower owes the bank today.
Commitment: an amount the bank has agreed to lend.
Licence: CC BY 4.0, free to share and adapt with attribution.
"""
WEATHER = """Climate vocabulary, edition 1
Exposure: the presence of people in places that a hazard could affect.
Licence: CC BY 4.0, free to share and adapt with attribution.
"""
OWED = "the amount a borrower owes the bank today"
LICENCE = "CC BY 4.0, free to share and adapt with attribution."
PLACES = ("local", "owner", "industry", "registry", "publisher")


def passage(source, line, quote):
    return {"source": source, "lines": [line, line], "quote": quote}


def toml(value, name=""):
    """A nested table as TOML: plain fields first, then tables, then lists of tables."""
    plain = {k: v for k, v in value.items() if not isinstance(v, dict) and not (
        isinstance(v, list) and v and isinstance(v[0], dict))}
    out = tt.toml_fields(plain) if plain else ""
    for key, v in value.items():
        path = f"{name}.{key}" if name else key
        if isinstance(v, dict):
            out += f"\n[{path}]\n" + toml(v, path)
        elif key not in plain:
            out += "".join(f"\n[[{path}]]\n" + toml(item, path) for item in v)
    return out


class Project(tt.Project):
    """A project with a glossary, two published vocabularies, a ruling and one question about a term."""

    def __init__(self, case):
        super().__init__(case)
        self.source("G1", "glossary.md", GLOSSARY)
        self.source("V1", "risk.txt", STANDARD)
        self.source("V2", "climate.txt", WEATHER)
        self.source("I1", "ruling.txt", "Not given yet.\n", kind="interview", speaker="steward", attribution="named",
                    date="2026-12-20", scope="lending")
        self.file("decisions/exposure.md", "# Two meanings of exposure\n")
        self.file("research/climate.md", "# Research\n\nThe climate vocabulary counts people.\n")
        self.file("searches/exposure.txt", "What each search for exposure returned.\n")
        self.holders = [{"who": "steward", "may_grant": ["read", "approve"]},
                        {"who": "lead", "may_grant": ["read", "draft"]}]
        self.q = {
            "reuse": "ontology-reuse/1", "id": "R1", "question": "Do we need our own term for exposure?",
            "term": {"label": "exposure", "kind": "concept", "scope": "retail lending",
                     "purpose": "Report what each borrower owes.",
                     "definition": [passage("G1", 2, OWED)]},
            "search": [{"where": w, "name": f"{w} list", "date": "2026-12-19", "query": "exposure",
                        "record": "searches/exposure.txt", "found": [1] if w == "industry" else []} for w in PLACES],
            "alternative": [self.risk()],
        }

    @staticmethod
    def risk(**changes):
        return {"id": 1, "label": "Exposure", "kind": "concept", "from": "industry", "publisher": "Risk Board",
                "scope": "retail lending", "scope_is": "same", "correspondence": "exact",
                "consequences": ["Reports can be compared with the board's."],
                "licence": "CC BY 4.0", "allows": ["map", "import"],
                "definition": [passage("V1", 2, OWED)], "licence_basis": [passage("V1", 4, LICENCE)], **changes}

    @staticmethod
    def climate(**changes):
        return {"id": 2, "label": "exposure", "kind": "concept", "from": "publisher", "publisher": "Climate Office",
                "scope": "natural hazards", "scope_is": "different", "correspondence": "distinct",
                "difference": "It counts people in a place, not money owed.",
                "licence": "CC BY 4.0", "allows": ["map"],
                "definition": [passage("V2", 2, "the presence of people in places that a hazard could affect")],
                "licence_basis": [passage("V2", 3, LICENCE)], **changes}

    def alternatives(self, *entries):
        """Replace the alternatives, each found by a search of the place it came from."""
        self.q["alternative"] = list(entries)
        for s in self.q["search"]:
            s["found"] = [a["id"] for a in entries if a["from"] == s["where"]]
        return self

    def conflict(self, **changes):
        self.q["conflict"] = {"statement": "One word names money owed and people at risk.",
                              "decision": "decisions/exposure.md",
                              "research": [{"question": "What does the climate vocabulary mean?", "state": "done",
                                            "record": "research/climate.md#research"}], **changes}
        return self

    def not_run(self, i):
        for key in ("found", "record"):
            self.q["search"][i].pop(key)
        self.q["search"][i]["not_run"] = "offline"

    def write_question(self):
        return self.file("reuse.toml", toml(self.q))

    def write_roster(self):
        return self.file("authority.toml", toml({"authority": "ontology-authority/1", "holder": self.holders}))

    def code(self):
        """The code the expert repeats, as a run without the ruling reports it."""
        q = copy.deepcopy(self.q)
        q.pop("ruling", None)
        self.file("asked.toml", toml(q))
        report, _, _ = reuse.examine(self.write_sources(), self.dir / "asked.toml", None)
        return report["question"]["code"]

    def transcript(self, said):
        """Record what the steward said as the only words of the interview."""
        text = f"Steward: {said}, because I compared them.\n"
        self.file("ruling.txt", text)
        next(s for s in self.sources if s["id"] == "I1")["sha256"] = tt.sha(text.encode())
        return [passage("I1", 1, said)]

    def rule(self, outcome="map", said=None, **changes):
        gap = outcome == "gap"
        self.q.pop("ruling", None)
        said = said or f"R1: {outcome} {'' if gap else str(changes.get('alternative', 1)) + ' '}{self.code()}"
        self.q["ruling"] = {"outcome": outcome,
                            **({} if gap else {"alternative": 1}),
                            "rationale": "The definitions and scopes agree." if not gap else "Nothing else fits.",
                            "words": self.transcript(said), **changes}
        return self

    def check(self, name="report.json", authority=True):
        args = ["--sources", self.write_sources(), "--question", self.write_question(), "--report", self.dir / name]
        if authority:
            args += ["--authority", self.write_roster()]
        r = subprocess.run([sys.executable, str(HERE / "reuse.py"), *map(str, args)], capture_output=True, text=True)
        path = self.dir / name
        if r.returncode == 2:
            self.case.assertFalse(path.exists(), r.stderr)
            return 2, r.stderr, None
        return r.returncode, r.stdout + r.stderr, json.loads(path.read_text(encoding="utf-8"))


class Base(unittest.TestCase):
    def state(self, p, state, *why, code=1):
        got, out, report = p.check()
        self.assertEqual((got, report and report["decision"]["state"]), (code, state), out)
        for words in why:
            self.assertTrue(any(words in w for w in report["decision"]["why"]), (words, report["decision"]["why"]))
        return report


class SameLabel(Base):
    """A shared label is never evidence of a shared meaning."""

    def test_a_same_label_term_with_another_scope_is_not_an_exact_match(self):
        for scope in ("narrower", "wider", "overlaps", "different"):
            with self.subTest(scope=scope):
                p = Project(self).alternatives(Project.climate(correspondence="exact", scope_is=scope)).conflict()
                p.rule("map", alternative=2)
                report = self.state(p, "blocked", "alternative 2")
                alt = report["alternatives"][0]
                self.assertTrue(alt["same_label"])
                self.assertEqual((alt["correspondence"]["proposed"], alt["correspondence"]["standing"]),
                                 ("exact", "rejected"))

    def test_an_exact_match_needs_scopes_that_were_compared(self):
        p = Project(self).alternatives(Project.risk(scope_is="unknown")).conflict()
        report = self.state(p, "open")
        self.assertTrue(any("exact correspondence is unverified" in line for line in report["to_review"]))
        report = Project.check(p.rule("map"), "ruled.json")[2]
        self.assertEqual(report["decision"]["state"], "blocked")
        self.assertEqual(report["alternatives"][0]["correspondence"]["standing"], "unverified")

    def test_scopes_called_the_same_but_written_differently_go_to_the_reviewer(self):
        p = Project(self).alternatives(Project.risk(scope="all lending")).rule("map")
        code, out, report = p.check()
        self.assertEqual((code, report["decision"]["state"]), (1, "recorded"), out)
        self.assertTrue(any("scopes are written differently" in line for line in report["to_review"]), out)

    def test_a_shared_label_with_another_meaning_needs_a_conflict_record(self):
        p = Project(self).alternatives(Project.risk(), Project.climate()).rule("map")
        self.state(p, "blocked", "conflict")
        self.state_after_conflict(p)

    def state_after_conflict(self, p):
        p.conflict().rule("map")
        code, out, report = p.check("second.json")
        self.assertEqual((code, report["decision"]["state"]), (0, "recorded"), out)

    def test_labels_are_compared_as_words(self):
        for label, same in (("EXPOSURE", True), ("ex-posure", False), ("exposures", False), ("Exposure (risk)", False)):
            p = Project(self).alternatives(Project.risk(label=label))
            self.assertEqual(p.check()[2]["alternatives"][0]["same_label"], same, label)
        p = Project(self)
        p.q["term"]["label"] = "credit exposure"
        p.alternatives(Project.risk(label="CreditExposure"))
        self.assertTrue(p.check()[2]["alternatives"][0]["same_label"])

    def test_things_of_another_kind_do_not_correspond(self):
        for correspondence in ("exact", "close", "broader", "narrower", "related"):
            p = Project(self).alternatives(Project.risk(kind="class", correspondence=correspondence,
                                                        difference="One is a class.")).conflict().rule("map")
            report = self.state(p, "blocked")
            self.assertEqual(report["alternatives"][0]["correspondence"]["standing"], "rejected")


class Unread(Base):
    """What nobody read is unverified. It is not a match, and not an empty search."""

    def test_a_source_nobody_could_open_blocks_the_decision(self):
        a = Project.climate(unread="the publisher's page refuses automated readers")
        a.pop("definition")
        p = Project(self).alternatives(Project.risk(), a).conflict()
        report = self.state(p, "blocked", "alternative 2")
        self.assertEqual(report["alternatives"][1]["correspondence"]["standing"], "unverified")
        p.rule("gap")
        self.assertEqual(p.check("gap.json")[2]["decision"]["state"], "blocked")

    def test_a_changed_or_missing_file_leaves_the_alternative_unverified(self):
        for change in (lambda f: f.write_text("something else\n"), lambda f: f.unlink()):
            p = Project(self).rule("map")
            sources = p.write_sources
            change(p.dir / "risk.txt")
            p.write_sources = sources
            report = self.state(p, "blocked", "alternative 1")
            self.assertEqual(report["alternatives"][0]["definition"][0]["status"], "unresolved")

    def test_words_that_are_not_in_the_source_are_not_a_definition(self):
        p = Project(self).alternatives(Project.risk(definition=[passage("V1", 2, "the amount a bank may lose")]))
        p.conflict().rule("map")
        self.assertEqual(self.state(p, "blocked")["alternatives"][0]["correspondence"]["standing"], "unverified")

    def test_every_passage_of_a_definition_must_be_read(self):
        a = Project.risk(definition=[passage("V1", 2, OWED), passage("V1", 3, "words that are not there")])
        self.state(Project(self).alternatives(a).conflict().rule("map"), "blocked", "alternative 1")

    def test_every_ruling_needs_the_terms_own_definition(self):
        for outcome in ("map", "reject", "gap"):
            p = Project(self).alternatives(Project.risk(label="Amount owed")).rule(outcome)
            (p.dir / "glossary.md").unlink()
            self.state(p, "blocked", "the term's own definition")

    def test_a_search_without_its_record_is_not_a_search(self):
        p = Project(self).alternatives(Project.climate()).conflict()
        p.file("searches/registry.txt", "No results for exposure.\n")
        p.q["search"][3]["record"] = "searches/registry.txt"
        p.rule("gap")
        self.assertEqual(p.check("whole.json")[2]["decision"]["state"], "recorded")
        p.file("searches/registry.txt", "One result for exposure.\n")
        self.state(p, "blocked", "changed")
        (p.dir / "searches/registry.txt").unlink()
        report = p.check("gone.json")[2]
        self.assertEqual((report["decision"]["state"], report["searches"][3]["result"]), ("blocked", "no record"))
        for words in ("search 4 (registry): its record does not resolve", "no search of a registry"):
            self.assertTrue(any(words in w for w in report["decision"]["why"]), words)
        del p.q["ruling"]
        self.assertEqual(p.check("asked.json")[2]["decision"]["state"], "blocked")

    def test_the_local_definition_must_be_read_too(self):
        p = Project(self)
        p.q["term"]["definition"] = [passage("G1", 2, "words that the glossary does not hold")]
        p.conflict().rule("map")
        report = self.state(p, "blocked")
        self.assertEqual(report["alternatives"][0]["correspondence"]["standing"], "unverified")

    def test_a_search_that_was_not_run_is_not_an_empty_search(self):
        p = Project(self).alternatives(Project.climate()).conflict()
        p.not_run(3)
        report = self.state(p, "blocked", "registry")
        self.assertEqual([s["result"] for s in report["searches"]], ["no hits"] * 3 + ["not run", "found"])
        self.assertTrue(any("no search of a registry" in w for w in report["decision"]["why"]))
        p.rule("gap")
        self.assertEqual(p.check("gap.json")[2]["decision"]["state"], "blocked")

    def test_an_interview_is_not_the_publishers_copy(self):
        p = Project(self)
        p.source("I2", "talk.txt", "Exposure is what a borrower owes.\n", kind="interview", speaker="A. Expert",
                 attribution="named", date="2026-12-01", scope="lending")
        p.alternatives(Project.risk(definition=[passage("I2", 1, "what a borrower owes")]))
        p.conflict().rule("map")
        self.assertEqual(self.state(p, "blocked")["alternatives"][0]["correspondence"]["standing"], "unverified")


class Registry(Base):
    def test_a_registry_hit_is_a_lead_and_never_authority(self):
        for outcome in ("map", "import", "reject"):
            p = Project(self).alternatives(Project.risk(**{"from": "registry"})).rule(outcome)
            report = self.state(p, "blocked", "registry")
            self.assertTrue(report["alternatives"][0]["lead_only"])

    def test_a_gap_waits_until_a_registry_hit_is_followed_to_its_publisher(self):
        p = Project(self).alternatives(Project.climate(**{"from": "registry"})).conflict().rule("gap")
        self.state(p, "blocked", "registry")


class Ruling(Base):
    """A ruling counts only when an authorized expert gave it, on these alternatives, in words that can be read."""

    def test_a_sound_ruling_is_recorded(self):
        for outcome in ("map", "import", "reject"):
            code, out, report = Project(self).rule(outcome).check()
            self.assertEqual(report["decision"]["state"], "recorded", out)
            self.assertEqual(code, 1 if outcome == "reject" else 0, out)
            self.assertEqual((report["decision"]["outcome"], report["decision"]["alternative"]), (outcome, 1))
            self.assertEqual(report["decision"]["words"][0]["status"], "verified")

    def test_a_gap_is_recorded_when_every_place_was_searched_and_nothing_fits(self):
        p = Project(self).alternatives(Project.climate()).conflict().rule("gap")
        code, out, report = p.check()
        d = report["decision"]
        self.assertEqual((code, d["state"], d["alternative"]), (0, "recorded", None), out)

    def test_a_gap_needs_scopes_that_were_compared(self):
        p = Project(self).alternatives(Project.climate(scope_is="unknown")).conflict().rule("gap")
        self.state(p, "blocked", "alternative 2")

    def test_a_gap_is_not_justified_while_an_exact_match_stands(self):
        self.state(Project(self).rule("gap"), "blocked", "alternative 1")

    def test_a_gap_needs_every_kind_of_place_searched(self):
        for i, where in enumerate(PLACES[:4]):
            p = Project(self).alternatives(Project.climate()).conflict()
            del p.q["search"][i]
            self.state(p.rule("gap"), "blocked", where)

    def test_a_map_tells_the_reviewer_where_nobody_looked(self):
        p = Project(self).alternatives(Project.risk(), Project.climate(**{"from": "registry"})).conflict()
        del p.q["search"][4]
        p.not_run(1)
        code, out, report = p.rule("map").check()
        self.assertEqual((code, report["decision"]["state"]), (1, "recorded"), out)
        for words in ("no search of a publisher", "search 2 (owner) was not run", "2: a registry's listing"):
            self.assertTrue(any(words in line for line in report["to_review"]), (words, report["to_review"]))

    def test_without_a_ruling_the_decision_stays_open(self):
        report = self.state(Project(self), "open", "authorized expert")
        self.assertIsNone(report["decision"]["outcome"])

    def test_only_a_holder_who_may_approve_can_rule(self):
        for who in ("lead", "A. Expert"):
            p = Project(self)
            p.sources[3]["speaker"] = who
            report = self.state(p.rule("map"), "blocked", "authority roster")
            self.assertEqual(report["decision"]["by"], who)

    def test_the_rulings_words_must_be_in_their_source(self):
        p = Project(self).rule("map", words=[passage("I1", 1, "Import every term they have")])
        self.state(p, "blocked", "words")

    def test_a_ruling_on_other_alternatives_does_not_carry_over(self):
        p = Project(self).rule("map")
        p.q["alternative"][0]["consequences"] = ["The board may change our term."]
        self.state(p, "blocked", "changed")

    def test_a_new_version_of_a_cited_source_needs_a_new_ruling(self):
        p = Project(self).rule("map")
        text = STANDARD.replace("edition 3", "edition 4")
        p.file("risk.txt", text)
        for s in p.sources:
            if s["id"] == "V1":
                s.update(sha256=tt.sha(text.encode()), version="edition 4")
        self.state(p, "blocked", "changed")

    def test_who_ruled_and_when_come_from_the_transcript(self):
        d = Project(self).rule("map").check()[2]["decision"]
        self.assertEqual((d["by"], d["date"]), ("steward", "2026-12-20"))

    def test_two_rulings_in_one_transcript_settle_nothing(self):
        for other, state in (("R1 reject 1", "blocked"), ("R1: gap", "blocked"), ("R1 map 1", "recorded"),
                             ("R2 reject 1", "recorded")):
            p = Project(self).rule("map")
            text = (p.dir / "ruling.txt").read_text() + f"Steward: {other} {p.code()}, on reflection.\n"
            p.file("ruling.txt", text)
            p.sources[3]["sha256"] = tt.sha(text.encode())
            report = p.check()[2]
            self.assertEqual(report["decision"]["state"], state, (other, report["decision"]["why"]))
            self.assertEqual(any("more than one ruling" in w for w in report["decision"]["why"]), state == "blocked")

    def test_a_ruling_needs_a_named_speaker(self):
        for speaker in ("A. Expert", "withheld"):
            p = Project(self)
            p.holders += [{"who": "withheld", "may_grant": ["approve"]}]
            p.sources[3].update(speaker=speaker, attribution="withheld")
            if speaker == "withheld":
                self.assertEqual(p.rule("map").check()[0], 2)   # the report's own word is that speaker's name
            else:
                self.assertIsNone(self.state(p.rule("map"), "blocked", "speaker")["decision"]["by"])
        p = Project(self)
        said = f"R1: map 1 {p.code()}"
        p.source("M1", "memo.txt", said + "\n")   # a document does not say who gave the ruling
        self.state(p.rule("map", words=[passage("M1", 1, said)]), "blocked", "speaker")

    def test_the_words_must_give_this_ruling(self):
        code = Project(self).code()
        for outcome, said in (("reject", f"R1: map 1 {code}"), ("import", f"R1: map 1 {code}"),
                              ("map", "I agree with it"), ("map", f"map 1 {code}"), ("map", "R1: map 1"),
                              ("map", "R1: map 1 please"), ("map", f"R1: map 12 {code}")):
            self.state(Project(self).rule(outcome, said=said), "blocked", f"R1 {outcome} 1 {code}")
        p = Project(self).alternatives(Project.risk(), Project.climate(correspondence="related")).conflict()
        self.state(p.rule("map", alternative=2, said=f"R1: map 1 {p.code()}"), "blocked", "R1 map 2")

    def test_old_words_cannot_carry_a_ruling_on_a_changed_question(self):
        p = Project(self)
        said = f"R1: map 1 {p.code()}"
        p.q["alternative"][0]["consequences"] = ["The board may change our term."]
        self.state(p.rule("map", said=said), "blocked", "changed")

    def test_the_report_gives_the_expert_the_line_to_answer_with(self):
        code, out, report = Project(self).check()
        self.assertEqual(report["question"]["code"], report["question"]["sha256"][:8])
        self.assertIn(f"R1 map 1 {report['question']['code']}", out)

    def test_changed_research_needs_a_new_ruling(self):
        p = Project(self).alternatives(Project.risk(), Project.climate()).conflict().rule("map")
        self.assertEqual(p.check("before.json")[2]["decision"]["state"], "recorded")
        p.file("decisions/exposure.md", "# Two meanings of exposure\n\nThe steward ruled: map 1.\n")
        self.assertEqual(p.check("written-up.json")[2]["decision"]["state"], "recorded")
        p.file("research/climate.md", "# Research\n\nThe climate vocabulary counts money.\n")
        self.state(p, "blocked", "changed")

    def test_a_ruling_needs_the_authority_roster(self):
        code, out, _ = Project(self).rule("map").check(authority=False)
        self.assertEqual(code, 2)
        self.assertIn("--authority", out)

    def test_an_import_needs_an_exact_match(self):
        a = Project.risk(correspondence="close", difference="It leaves out fees.")
        self.state(Project(self).alternatives(a).conflict().rule("import"), "blocked", "exact")
        code, out, report = Project(self).alternatives(a).conflict().rule("map").check()
        self.assertEqual((code, report["decision"]["state"]), (0, "recorded"), out)

    def test_an_unresolved_or_distinct_term_cannot_be_mapped(self):
        for c in ("unresolved", "distinct"):
            a = Project.risk(correspondence=c, difference="Not settled.")
            self.state(Project(self).alternatives(a).conflict().rule("map"), "blocked", "alternative 1")


class Licence(Base):
    def test_reuse_needs_a_licence_that_was_read_and_allows_it(self):
        for outcome, changes in (("import", {"allows": ["map"]}), ("map", {"allows": []}),
                                 ("map", {"licence_basis": [passage("V1", 4, "public domain, no conditions")]}),
                                 ("map", {"licence_basis": None}), ("map", {"licence": None})):
            a = {k: v for k, v in Project.risk(**changes).items() if v is not None}
            with self.subTest(outcome=outcome, changes=changes):
                self.state(Project(self).alternatives(a).rule(outcome), "blocked", "licence")

    def test_a_licence_nobody_read_is_listed_before_the_expert_rules(self):
        for key in ("licence_basis", "licence", "allows"):
            a = Project.risk()
            a.pop(key)
            report = self.state(Project(self).alternatives(a), "open")
            self.assertTrue(any("alternative 1: no licence was read" in line for line in report["to_review"]))

    def test_our_own_term_needs_no_licence_but_the_reviewer_is_told(self):
        a = Project.risk(**{"from": "owner"})
        for key in ("licence", "allows", "licence_basis"):
            a.pop(key)
        code, out, report = Project(self).alternatives(a).rule("map").check()
        self.assertEqual((code, report["decision"]["state"]), (1, "recorded"), out)
        self.assertTrue(any("licence" in line for line in report["to_review"]))

    def test_the_version_comes_from_the_source_that_was_read(self):
        report = Project(self).check()[2]
        self.assertEqual(report["alternatives"][0]["definition"][0]["locator"]["version"], "V1 version 4")


class Conflict(Base):
    def test_open_research_blocks_a_ruling(self):
        p = Project(self).alternatives(Project.risk(), Project.climate())
        p.conflict(research=[{"question": "Which edition is in force?", "state": "open"}]).rule("map")
        self.state(p, "blocked", "research")

    def test_a_link_that_does_not_resolve_is_not_a_record(self):
        for changes in ({"decision": "decisions/none.md"}, {"decision": "decisions/exposure.md#other"},
                        {"research": [{"question": "Which?", "state": "done", "record": "gone.md"}]}):
            p = Project(self).alternatives(Project.risk(), Project.climate()).conflict(**changes).rule("map")
            self.state(p, "blocked", "does not resolve")

    def test_the_conflict_and_its_research_are_in_the_report(self):
        report = Project(self).alternatives(Project.risk(), Project.climate()).conflict().check()[2]
        self.assertEqual(report["conflict"]["decision"], "decisions/exposure.md")
        self.assertEqual(report["conflict"]["research"][0]["state"], "done")


class Restricted(Base):
    """Restricted evidence leaves a number and nothing else."""

    def hidden(self):
        p = Project(self)
        p.source("P1", "board/secret-terms.txt", tt.PRIVATE, access="restricted", title="Board term list",
                 version="draft nine")
        return p.alternatives(Project.risk(), Project.climate(
            label="Chairman waiver", publisher="Board Office",
            definition=[passage("P1", 4, "waives the second approval")],
            licence_basis=[passage("P1", 4, "waives the second approval")])).conflict()

    def test_a_withheld_alternative_shows_only_its_number(self):
        code, out, report = self.hidden().check()
        self.assertEqual(report["alternatives"][1], {"id": 2, "status": "withheld", "reason": "restricted evidence"})
        self.assertEqual([(s["result"], s["found"], s["withheld"]) for s in report["searches"][2:]],
                         [("found", [1], 0), ("no hits", [], 0), ("found", [], 1)])
        text = out + json.dumps(report)
        for word in ("Chairman", "Board Office", "secret-terms", "P1", "draft nine", "natural hazards", "in a place"):
            self.assertNotIn(word, text)
        self.assertEqual(code, 1)

    def test_a_ruling_cannot_rest_on_what_is_withheld(self):
        for outcome, extra in (("map", {"alternative": 2}), ("gap", {}), ("reject", {"alternative": 2})):
            self.state(self.hidden().rule(outcome, **extra), "blocked", "alternative 2")

    def test_a_link_into_restricted_material_does_not_resolve(self):
        p = self.hidden()
        p.file("decisions/copy.md", tt.PRIVATE)
        self.state(p.conflict(decision="decisions/copy.md"), "blocked", "does not resolve")

    def test_a_restricted_workbook_leaves_a_note(self):
        p = Project(self)
        p.source("W1", "limits.xlsx", b"PK not read", kind="workbook", protected_columns=["B"])
        code, out, report = p.rule("map").check()
        self.assertEqual((code, report["decision"]["state"]), (1, "recorded"), out)
        self.assertTrue(any("workbook" in line for line in report["to_review"]), out)

    def test_the_authors_words_may_not_repeat_restricted_text(self):
        p = self.hidden()
        p.q["question"] = "Is it true that the committee waives the second approval for the chairman?"
        code, out, _ = p.check()
        self.assertEqual(code, 2)
        self.assertNotIn("chairman", out)

    def test_a_withheld_licence_does_not_allow_reuse(self):
        p = self.hidden()
        p.q["alternative"][0]["licence_basis"] = [passage("P1", 4, "waives the second approval")]
        p.q["alternative"][0]["licence"] = "Chairman waiver"
        report = self.state(p.rule("map"), "blocked", "licence")
        self.assertEqual(report["alternatives"][0]["licence"], {"status": "withheld", "reason": "restricted evidence"})
        self.assertNotIn("P1", json.dumps(report))
        self.assertNotIn("Chairman", json.dumps(report))


class Input(unittest.TestCase):
    def refused(self, p, words=""):
        code, out, _ = p.check()
        self.assertEqual(code, 2, out)
        self.assertIn(words, out)

    def test_a_question_that_is_not_complete_is_refused(self):
        def edit(change):
            p = Project(self)
            change(p.q)
            return p
        alt = lambda q: q["alternative"][0]   # noqa: E731
        for change in (
                lambda q: q.update(reuse="ontology-reuse/2"), lambda q: q.update(extra="x"),
                lambda q: q["term"].update(kind="thing"), lambda q: q["term"].update(definition=[]),
                lambda q: alt(q).update(id=0), lambda q: alt(q).update(id=True),
                lambda q: alt(q).update(correspondence="same"), lambda q: alt(q).update(scope_is="similar"),
                lambda q: alt(q).update({"from": "web"}), lambda q: alt(q).update(correspondence="close"),
                lambda q: alt(q).update(unread="no access"), lambda q: alt(q).pop("definition"),
                lambda q: alt(q).update(allows=["copy"]), lambda q: alt(q).update(consequences=[""]),
                lambda q: q["search"][0].update(where="web"), lambda q: q["search"][0].update(date="2026-02-30"),
                lambda q: q["search"][0].update(not_run="offline"), lambda q: q["search"][0].pop("found"),
                lambda q: q["search"][0].update(found=[7]), lambda q: q["search"][2].update(found=[]),
                lambda q: q["search"][2].update(found=[1, 1]), lambda q: q["search"][0].pop("record"),
                lambda q: q["search"][0].update(record=" "), lambda q: q.update(alternative=[alt(q), alt(q)])):
            self.refused(edit(change))

    def test_research_that_is_done_links_its_record(self):
        self.refused(Project(self).conflict(research=[{"question": "Which?", "state": "done"}]), "link its record")

    def test_a_ruling_that_is_not_complete_is_refused(self):
        for changes in ({"outcome": "approve"}, {"alternative": 9}, {"outcome": "gap", "alternative": 1}, {"words": []},
                        {"by": "steward"}, {"alternative": True}, {"rationale": " "}):
            p = Project(self).rule("map")
            p.q["ruling"].update(changes)
            self.refused(p)
        p = Project(self).rule("map")
        del p.q["ruling"]["alternative"]
        self.refused(p)

    def test_an_error_repeats_no_value_or_path(self):
        p = Project(self)
        p.q["alternative"][0]["correspondence"] = "zebra"
        code, out, _ = p.check()
        self.assertEqual(code, 2)
        self.assertNotIn("zebra", out)
        p = Project(self).rule("map")
        p.holders[0]["zebra"] = "x"
        code, out, _ = p.check()
        self.assertEqual(code, 2)
        self.assertNotIn("zebra", out)
        self.assertNotIn(str(p.dir), out)

    def test_no_report_is_replaced(self):
        p = Project(self)
        p.file("report.json", "keep me")
        r = subprocess.run([sys.executable, str(HERE / "reuse.py"), "--sources", str(p.write_sources()), "--question",
                            str(p.write_question()), "--report", str(p.dir / "report.json")], capture_output=True)
        self.assertEqual((r.returncode, (p.dir / "report.json").read_text()), (2, "keep me"))

    def test_a_question_with_no_alternative_can_be_a_gap(self):
        p = Project(self).alternatives()
        del p.q["alternative"]
        code, out, report = p.rule("gap").check()
        self.assertEqual((code, report["decision"]["state"]), (0, "recorded"), out)

    def test_the_template_is_valid(self):
        p = Project(self)
        text = (HERE.parent / "templates" / "reuse.toml").read_text(encoding="utf-8")
        q = reuse.read_question(p.file("template.toml", text), reuse.tc.read_sources(p.write_sources()))
        self.assertIsNone(q["ruling"])


# The standing of a proposed correspondence, over every combination of its facts.

def standing_rule(correspondence: int, both_read: bool, same_kind: bool, scope: int) -> str:
    """A proposed correspondence stands only on two definitions that were read, and an exact one only in one scope.

    pre: 0 <= correspondence < 7 and 0 <= scope < 6
    post: both_read or __return__ == "unverified"
    post: __return__ != "stands" or correspondence != 0 or (same_kind and scope == 0)
    post: __return__ != "stands" or scope != 5
    post: __return__ != "stands" or correspondence >= 5 or same_kind
    post: __return__ != "stands" or correspondence != 6
    post: not (both_read and same_kind and scope == 0 and correspondence < 6) or __return__ == "stands"
    """
    return reuse.standing(reuse.CORRESPONDENCES[correspondence], both_read, same_kind, reuse.SCOPES[scope])


class Rules(unittest.TestCase):
    def test_every_combination_has_the_standing_expected(self):
        yes_no = (False, True)
        for c, read, kind, scope in itertools.product(reuse.CORRESPONDENCES, yes_no, yes_no, reuse.SCOPES):
            if not read:
                expected = "unverified"
            elif c == "unresolved":
                expected = "unresolved"
            elif scope == "unknown":
                expected = "unverified"
            elif c == "distinct":
                expected = "stands"
            elif not kind:
                expected = "rejected"
            else:
                bad = {"exact": ("narrower", "wider", "overlaps", "different"), "broader": ("narrower",),
                       "narrower": ("wider",)}.get(c, ())
                expected = "rejected" if scope in bad else "stands"
            self.assertEqual(reuse.standing(c, read, kind, scope), expected, (c, read, kind, scope))

    def test_a_ruling_stands_only_when_no_need_is_missing(self):
        common = {"term", "authority", "words", "one ruling", "unchanged", "conflict", "research"}
        needs = {"map": {"published", "read", "fits", "licence"}, "import": {"published", "read", "fits", "licence"},
                 "reject": {"published", "read"}, "gap": {"searched", "settled", "nothing fits"}}
        every = common.union(*needs.values())
        for outcome, own in needs.items():
            self.assertEqual(reuse.missing(outcome, every), [])
            for fact in every:
                self.assertEqual(reuse.missing(outcome, every - {fact}), [fact] if fact in common | own else [])


if __name__ == "__main__":
    unittest.main()
