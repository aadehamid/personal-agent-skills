"""Tests for reuse.py: compare a term with what already exists, and check a ruling on it before anyone relies on it.

Run: uv run --no-project --python=">=3.11" python -m unittest test_reuse
"""
import copy
import itertools
import json
import os
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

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
HIT = "1 result for exposure: Exposure, Risk Board"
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
        self.source("N1", "research/climate.md", "# Research\n\nThe climate vocabulary counts people.\n")
        for w in PLACES:
            self.source(f"F-{w}", f"searches/{w}.txt", "to be written\n")
        self.holders = [{"who": "steward", "may_grant": ["read", "approve"]},
                        {"who": "lead", "may_grant": ["read", "draft"]}]
        self.q = {
            "reuse": "ontology-reuse/1", "id": "R1", "question": "Do we need our own term for exposure?",
            "term": {"label": "exposure", "kind": "concept", "scope": "retail lending",
                     "purpose": "Report what each borrower owes.",
                     "definition": [passage("G1", 2, OWED)]},
            "search": [{"where": w, "name": f"{w} list", "date": "2026-12-19", "query": "exposure",
                        "found": [], "result": []} for w in PLACES],
        }
        self.alternatives(self.risk())

    @staticmethod
    def risk(**changes):
        return {"id": 1, "label": "Exposure", "kind": "concept", "publisher": "Risk Board",
                "scope": "retail lending", "scope_is": "same", "correspondence": "exact",
                "consequences": ["Reports can be compared with the board's."],
                "licence": "CC BY 4.0", "allows": ["map", "import"],
                "definition": [passage("V1", 2, OWED)], "licence_basis": [passage("V1", 4, LICENCE)], **changes}

    @staticmethod
    def climate(**changes):
        return {"id": 2, "label": "exposure", "kind": "concept", "publisher": "Climate Office",
                "scope": "natural hazards", "scope_is": "different", "correspondence": "distinct",
                "difference": "It counts people in a place, not money owed.",
                "licence": "CC BY 4.0", "allows": ["map"],
                "definition": [passage("V2", 2, "the presence of people in places that a hazard could affect")],
                "licence_basis": [passage("V2", 3, LICENCE)], **changes}

    def rewrite(self, sid, text):
        """Replace a source's file and record its new digest."""
        s = next(s for s in self.sources if s["id"] == sid)
        data = text if isinstance(text, bytes) else text.encode()
        self.file(s["path"], data)
        s["sha256"] = tt.sha(data)
        return s

    def alternatives(self, *entries, by=None):
        """Replace the alternatives, and what each search returned. by: the places that found each, by its number."""
        self.q["alternative"] = list(entries)
        by = {1: ("industry",), 2: ("publisher",), **(by or {})}
        for s in self.q["search"]:
            hits = [a for a in entries if s["where"] in by[a["id"]]]
            line = f"{len(hits)} result{'' if len(hits) == 1 else 's'} for exposure"
            line += ": " * bool(hits) + "; ".join(f"{a['label']}, {a['publisher']}" for a in hits)
            self.returned(s, [a["id"] for a in hits], line)
            s["saved"] = [] if s["where"] == "registry" else sorted(
                {p["source"] for a in hits for key in ("definition", "licence_basis") for p in a.get(key, [])})
        return self

    def returned(self, search, found, line):
        """Save what a search returned, and cite its line."""
        self.rewrite(f"F-{search['where']}", f"Search of the {search['where']} list\n{line}\n")
        search.update(found=found, result=[passage(f"F-{search['where']}", 2, line)])

    def conflict(self, **changes):
        self.q["conflict"] = {"statement": "One word names money owed and people at risk.",
                              "decision": "decisions/exposure.md",
                              "research": [{"question": "What does the climate vocabulary mean?", "state": "done",
                                            "answer": [passage("N1", 3, "The climate vocabulary counts people.")]}],
                              **changes}
        return self

    def not_run(self, i):
        for key in ("found", "result", "saved"):
            self.q["search"][i].pop(key)
        self.q["search"][i]["not_run"] = "offline"

    def write_question(self):
        return self.file("reuse.toml", toml(self.q))

    def write_roster(self):
        return self.file("authority.toml", toml({"authority": "ontology-authority/1", "holder": self.holders}))

    def line(self, outcome, n=None):
        """The line the report offers the expert for this ruling."""
        q = copy.deepcopy(self.q)
        q.pop("ruling", None)
        self.file("asked.toml", toml(q))
        report, _, _ = reuse.examine(self.write_sources(), self.dir / "asked.toml", None)
        return next(o["line"] for o in report["options"] if (o["outcome"], o["alternative"]) == (outcome, n))

    def rule(self, outcome="map", n=1, text=None):
        """Record the steward's ruling: a file that opens with the line the report offers."""
        text = text or f"{self.line(outcome, None if outcome == 'gap' else n)}\nI compared the definitions.\n"
        self.rewrite("I1", text)
        self.q["ruling"] = {"source": "I1"}
        return self

    def check(self, name="report.json", authority=True):
        args = ["--sources", self.write_sources(), "--question", self.write_question(), "--report", self.dir / name]
        if authority:
            args += ["--authority", self.write_roster()]
        r = subprocess.run([sys.executable, str(HERE / "reuse.py"), *map(str, args)], capture_output=True, text=True, encoding="utf-8")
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


class OverTwoLines(Base):
    def test_a_definition_over_two_lines_is_written_with_one_space(self):
        for quote, code, status in (("the amount a borrower owes the bank today", 1, "verified"),
                                    ("the amount a borrower owes a bank today", 1, "mismatch"),
                                    ("the amount a borrower\nowes the bank today", 2, None)):
            with self.subTest(quote):
                p = Project(self)
                p.rewrite("G1", "# Lending glossary\nExposure is the amount a borrower\nowes the bank today.\n")
                p.q["term"]["definition"] = [{"source": "G1", "lines": [2, 3], "quote": quote}]
                got, out, report = p.check()
                self.assertEqual(got, code, out)
                if report is None:
                    self.assertIn("write a line break or tab in the source as one space", out)
                else:
                    self.assertEqual(report["term"]["definition"][0]["status"], status)


class SameLabel(Base):
    """A shared label is never evidence of a shared meaning."""

    def test_a_same_label_term_with_another_scope_is_not_an_exact_match(self):
        for scope in ("narrower", "wider", "overlaps", "different"):
            with self.subTest(scope=scope):
                p = Project(self).alternatives(Project.climate(correspondence="exact", scope_is=scope)).conflict()
                p.rule("map", 2)
                report = self.state(p, "blocked", "alternative 2")
                alt = report["alternatives"][0]
                self.assertTrue(alt["same_label"])
                self.assertEqual((alt["correspondence"]["proposed"], alt["correspondence"]["standing"]),
                                 ("exact", "rejected"))

    def test_an_exact_match_needs_scopes_that_were_compared(self):
        p = Project(self).alternatives(Project.risk(scope_is="unknown")).conflict()
        report = self.state(p, "open")
        self.assertTrue(any("exact correspondence is unverified" in line for line in report["to_review"]))
        self.assertTrue(any("no match stands" in m for o in report["options"] if o["outcome"] == "map"
                            for m in o["missing"]))
        report = p.rule("map").check("ruled.json")[2]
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
        report = p.check("asked.json")[2]
        self.assertEqual(report["alternatives"][1]["correspondence"]["standing"], "unverified")
        self.assertTrue(any("alternative 2: not read" in line for line in report["to_review"]))
        self.state(p.rule("gap"), "blocked", "alternative 2")

    def test_a_changed_or_missing_file_leaves_the_alternative_unverified(self):
        for change in (lambda f: f.write_text("something else\n", encoding="utf-8", newline="\n"), lambda f: f.unlink()):
            p = Project(self)
            change(p.dir / "risk.txt")
            report = self.state(p.rule("map"), "blocked", "alternative 1")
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
            p = Project(self).alternatives(Project.risk(label="Amount owed"))
            (p.dir / "glossary.md").unlink()
            self.state(p.rule(outcome), "blocked", "the term's own definition")

    def test_a_search_counts_only_when_its_result_can_be_read(self):
        def failed(p, s):
            p.rewrite("F-registry", "Search of the registry list\nHTTP 503: the search was not run\n")

        def changed(p, s):
            p.file("searches/registry.txt", f"Search of the registry list\n{HIT}\n")

        def damaged(p, s):
            p.rewrite("F-registry", b"Search of the registry list\n0 results for exposure \xff\n")

        def gone(p, s):
            (p.dir / "searches/registry.txt").unlink()

        for change in (failed, changed, damaged, gone):
            with self.subTest(change=change.__name__):
                p = Project(self).alternatives(Project.climate()).conflict()
                change(p, p.q["search"][3])
                report = self.state(p.rule("gap"), "blocked", "search 4 (registry): no saved result of it can be read",
                                    "no search of a registry source has a result that can be read")
                self.assertEqual(report["searches"][3]["status"], "unverified")

    def test_an_interview_shows_what_an_owner_answered_and_no_other_search(self):
        for i, where in enumerate(PLACES):
            p = Project(self).alternatives(Project.climate()).conflict()
            p.source("I2", "talk.txt", "I found nothing there.\n", kind="interview", speaker="A. Expert",
                     attribution="named", date="2026-12-01", scope="lending")
            p.q["search"][i]["result"] = [passage("I2", 1, "I found nothing there.")]
            report = p.rule("gap").check()[2]
            self.assertEqual(report["decision"]["state"], "recorded" if where in ("local", "owner") else "blocked")

    def test_the_words_a_search_returned_are_in_the_report(self):
        p = Project(self).alternatives(Project.climate()).conflict()
        p.returned(p.q["search"][3], [], HIT)
        report = p.check()[2]        # a person compares these words with the numbers found
        self.assertEqual(report["searches"][3]["result"][0]["original_wording"], HIT)
        self.assertEqual(report["searches"][3]["status"], "no hits")

    def test_the_local_definition_must_be_read_too(self):
        p = Project(self)
        p.q["term"]["definition"] = [passage("G1", 2, "words that the glossary does not hold")]
        p.conflict().rule("map")
        report = self.state(p, "blocked")
        self.assertEqual(report["alternatives"][0]["correspondence"]["standing"], "unverified")

    def test_a_search_that_was_not_run_is_not_an_empty_search(self):
        p = Project(self).alternatives(Project.climate()).conflict()
        p.not_run(3)
        report = self.state(p.rule("gap"), "blocked", "no search of a registry", "search 4 (registry) was not run")
        self.assertEqual([s["status"] for s in report["searches"]], ["no hits"] * 3 + ["not run", "found"])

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
            p = Project(self).alternatives(Project.risk(), by={1: ("registry",)}).rule(outcome)
            report = self.state(p, "blocked", "registry")
            self.assertTrue(report["alternatives"][0]["lead_only"])
            self.assertEqual(report["alternatives"][0]["found_by"], ["registry"])

    def test_a_gap_waits_until_a_registry_hit_is_followed_to_its_publisher(self):
        p = Project(self).alternatives(Project.climate(), by={2: ("registry",)}).conflict().rule("gap")
        self.state(p, "blocked", "registry")

    def test_a_registry_listing_stays_a_lead_when_another_search_finds_the_term(self):
        p = Project(self).alternatives(Project.risk(), by={1: ("registry", "publisher")})
        self.assertEqual(p.rule("map").check("read.json")[2]["decision"]["state"], "recorded")
        text = f"Search of the registry list\n{HIT}\nExposure: {OWED}. {LICENCE}\n"
        p.rewrite("F-registry", text)
        p.q["alternative"][0]["definition"] = [passage("F-registry", 3, OWED)]
        self.state(p.rule("map"), "blocked", "registry")

    def test_a_registry_listing_is_no_licence(self):
        p = Project(self).alternatives(Project.risk(), by={1: ("registry", "publisher")})
        text = f"Search of the registry list\n{HIT}\nExposure: {OWED}. {LICENCE}\n"
        p.rewrite("F-registry", text)
        p.q["alternative"][0]["licence_basis"] = [passage("F-registry", 3, LICENCE)]
        self.state(p.rule("map"), "blocked", "licence")

    def test_another_page_of_the_registry_is_no_publishers_copy(self):
        for key, line, quote, words in (("definition", 1, OWED, "lead"), ("licence_basis", 2, LICENCE, "licence")):
            for place in (["registry"], ["registry", "publisher"], []):     # where the page was saved, or not recorded
                p = Project(self).alternatives(Project.risk(), by={1: ("registry", "publisher")})
                p.source("R1", "entry.txt", f"Exposure: {OWED}.\n{LICENCE}\n")
                p.q["alternative"][0][key] = [passage("R1", line, quote)]
                for s in p.q["search"]:
                    s["saved"] = s["saved"] + (["R1"] if s["where"] in place else [])
                report = self.state(p.rule("map"), "blocked", words)
                if key == "definition":         # the reason is the true one
                    reasons = json.dumps(report["decision"])
                    self.assertEqual(("a registry returned or saved" in reasons, "no readable search" in reasons),
                                     (bool(place), not place), reasons)

    def test_the_template_says_what_to_remove_when_a_search_did_not_run(self):
        text = (Path(reuse.__file__).parent.parent / "templates/reuse.toml").read_text(encoding="utf-8")
        self.assertIn("replace found, saved and the result with not_run", " ".join(text.replace("\n# ", " ").split()))
        p = Project(self)
        p.q["search"][0].update(not_run="no access", saved=["V1"])
        del p.q["search"][0]["found"], p.q["search"][0]["result"]
        self.assertEqual(p.check()[0], 2)
        del p.q["search"][0]["saved"]
        self.assertEqual(p.check()[0], 1)

    def test_a_source_counts_only_where_the_term_was_found(self):
        p = Project(self)
        p.q["search"][2]["saved"] = []
        p.q["search"][4]["saved"] = ["V1"]      # saved from a publisher whose search did not find the term
        self.state(p.rule("map"), "blocked", "lead", "licence")

    def test_a_copy_of_a_registry_listing_is_still_the_listing(self):
        for copy_of in ({"kind": "compiled", "compiled_from": "F-registry", "method": "by hand"}, {}):
            for key, quote, words in (("definition", OWED, "registry"), ("licence_basis", LICENCE, "licence")):
                p = Project(self).alternatives(Project.risk(), by={1: ("registry", "publisher")})
                text = f"Search\n{HIT}\nExposure: {OWED}. {LICENCE}\n"
                p.rewrite("F-registry", text)
                p.source("K1", "copy.txt", text + "\n" * len(copy_of), **copy_of)   # a compiled copy differs in bytes
                p.q["search"][4]["saved"] = ["K1", "V1"]
                p.q["alternative"][0][key] = [passage("K1", 3, quote)]
                self.state(p.rule("map"), "blocked", words)
        p = Project(self).alternatives(Project.risk(), by={1: ("registry", "publisher")})     # the result is the copy
        text = f"Search\n{HIT}\nExposure: {OWED}. {LICENCE}\n"
        p.source("K2", "listing.txt", text)
        p.source("K1", "copy.txt", text + "\n", kind="compiled", compiled_from="K2", method="by hand")
        p.q["search"][3]["result"] = [passage("K1", 2, HIT)]
        p.q["alternative"][0]["definition"] = [passage("K2", 3, OWED)]
        self.state(p.rule("map"), "blocked", "registry")

    def test_a_search_that_did_not_run_finds_no_publisher(self):
        p = Project(self).alternatives(Project.risk(), by={1: ("registry", "publisher")})
        p.rewrite("F-publisher", "HTTP 503\n")
        self.state(p.rule("map"), "blocked", "registry")
        p = Project(self).alternatives(Project.risk(), by={1: ("owner",)})
        p.rewrite("F-owner", "HTTP 503\n")
        entry = self.state(p.rule("map"), "blocked", "registry")["alternatives"][0]
        self.assertEqual((entry["found_by"], entry["ownership"]["status"]), ([], "not established"))


class Ruling(Base):
    """A ruling counts only when an authorized expert gave it, on these alternatives, in words that can be read."""

    def test_a_sound_ruling_is_recorded(self):
        for outcome in ("map", "import", "reject"):
            code, out, report = Project(self).rule(outcome).check()
            d = report["decision"]
            self.assertEqual((d["state"], d["outcome"], d["alternative"]), ("recorded", outcome, 1), out)
            self.assertEqual((d["by"], d["date"], d["rationale"]),
                             ("steward", "2026-12-20", "I compared the definitions."))
            self.assertEqual(code, 1 if outcome == "reject" else 0, out)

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
        p = Project(self).alternatives(Project.risk(), Project.climate(), by={2: ("registry",)}).conflict()
        del p.q["search"][4]
        p.not_run(1)
        code, out, report = p.rule("map").check()
        self.assertEqual((code, report["decision"]["state"]), (1, "recorded"), out)
        for words in ("no search of a publisher", "search 2 (owner) was not run", "alternative 2: no readable search"):
            self.assertTrue(any(words in line for line in report["to_review"]), (words, report["to_review"]))

    def test_without_a_ruling_the_report_lists_each_ruling_and_what_it_lacks(self):
        report = self.state(Project(self), "open", "authorized expert")
        self.assertIsNone(report["decision"]["outcome"])
        self.assertEqual([(o["outcome"], o["alternative"], bool(o["missing"])) for o in report["options"]],
                         [("map", 1, False), ("import", 1, False), ("reject", 1, False), ("gap", None, True)])
        for o in report["options"]:
            n = "" if o["alternative"] is None else f" {o['alternative']}"
            self.assertEqual(o["line"], f"R1 {o['outcome']}{n} {report['evidence_sha256']}")

    def test_nothing_can_be_ruled_until_the_terms_own_definition_is_read(self):
        p = Project(self)
        (p.dir / "glossary.md").unlink()
        self.state(p, "blocked", "the term's own definition")

    def test_only_a_holder_who_may_approve_can_rule(self):
        for who in ("lead", "A. Expert"):
            p = Project(self)
            p.sources[3]["speaker"] = who
            report = self.state(p.rule("map"), "blocked", "authority roster")
            self.assertEqual(report["decision"]["by"], who)

    def test_the_ruling_opens_with_a_line_the_report_offers(self):
        good = Project(self).line("map", 1)
        digest = good.split()[-1]
        for first in ("I agree with it", "R1 map 1", f"R1 map 1 {digest[:8]}", f"R_1 map 1 {digest}",
                      f"r1 map 1 {digest}", f"R1 map 2 {digest}", f"R1 map 01 {digest}",
                      f"R1 map {'9' * 5000} {digest}",
                      f"Interviewer: {good} | I have not ruled", f"Not {good}", f"{good} is wrong", ""):
            p = Project(self).rule(text=f"{first}\nI compared the definitions.\n")
            self.state(p, "blocked", "first line")
        p = Project(self).rule(text=f"  {good}  \nI compared the definitions.\n")
        self.assertEqual(p.check()[2]["decision"]["state"], "recorded")

    def test_a_ruling_gives_its_reasons_and_only_one_answer(self):
        p = Project(self)
        self.state(p.rule(text=p.line("map", 1) + "\n \n"), "blocked", "no rationale")
        p = Project(self)
        text = f"{p.line('map', 1)}\nI compared them.\nOn reflection: {p.line('reject', 1)}\n"
        self.state(p.rule(text=text), "blocked", "more than one")
        (p.dir / "report.json").unlink()
        old = p.line("reject", 1)
        p.q["term"]["purpose"] = "Report what each borrower owes today."
        for line in (old, old.upper(), old.replace("R1 ", "R1: ")):     # an answer to an earlier report
            text = f"{p.line('map', 1)}\nI compared them.\n{line}\n"
            self.state(p.rule(text=text), "blocked", "more than one")
            (p.dir / "report.json").unlink()

    def test_a_ruling_must_be_shown_and_read_in_full_and_name_its_speaker(self):
        def hidden(p, s):
            s["restricted_lines"] = [[3, 3]]

        def damaged(p, s):
            p.rewrite("I1", (p.dir / "ruling.txt").read_bytes() + b"\xff\n")

        def changed(p, s):
            p.file("ruling.txt", (p.dir / "ruling.txt").read_text(encoding="utf-8") + "More.\n")

        def gone(p, s):
            (p.dir / "ruling.txt").unlink()

        def nameless(p, s):
            s.update(speaker="Pat Quill", attribution="withheld")

        def memo(p, s):
            for key in ("speaker", "attribution", "date", "scope"):
                del s[key]
            s["kind"] = "original"

        def restricted(p, s):
            s["access"] = "restricted"

        reasons = set()
        for change in (hidden, damaged, changed, gone, nameless, memo, restricted):
            with self.subTest(change=change.__name__):
                p = Project(self)
                p.rule(text=f"{p.line('map', 1)}\nI compared them.\nFor a private reason of the board.\n")
                change(p, p.sources[3])
                report = self.state(p, "blocked", "named speaker")
                reasons.add(tuple(report["decision"]["why"]))
                self.assertEqual([report["decision"][k] for k in ("by", "date", "outcome", "rationale")], [None] * 4)
                self.assertNotIn("private reason", json.dumps(report))
        self.assertEqual(len(reasons), 1)     # the reason does not tell which it was
        p = Project(self).rule("map")
        p.source("W1", "limits.xlsx", b"PK", kind="workbook")
        p.q["ruling"] = {"source": "W1"}
        self.state(p, "blocked", "named speaker")

    def test_a_ruling_has_a_real_date_after_the_searches(self):
        for date, words in (("2026-02-30", "calendar"), ("2026-12-01", "before a search")):
            p = Project(self).rule("map")
            p.sources[3]["date"] = date
            self.state(p, "blocked", words)

    def test_whatever_changes_in_the_evidence_needs_a_new_ruling(self):
        def words(p):
            p.q["alternative"][0]["consequences"] = ["The board may change our term."]

        def version(p):
            p.rewrite("V1", STANDARD.replace("edition 3", "edition 4"))["version"] = "edition 4"

        def digest(p):
            p.rewrite("V1", STANDARD.replace("edition 3", "edition 4"))

        def title(p):
            next(s for s in p.sources if s["id"] == "V1")["title"] = "Another title"

        def research(p):
            p.rewrite("N1", "# Research\n\nThe climate vocabulary counts people.\n\nAnd money.\n")

        def search(p):
            p.rewrite("F-registry", "Search of the registry list\n0 results for exposure\nOne more page.\n")

        def original(p):
            p.rewrite("O1", STANDARD + "\n")

        def nothing(p):
            p.file("decisions/exposure.md", "# Two meanings of exposure\n\nThe steward ruled: map 1.\n")
            p.source("X1", "other.txt", "A source that nothing cites.\n")

        for change in (nothing, words, version, digest, title, research, search, original):
            with self.subTest(change=change.__name__):
                p = Project(self).alternatives(Project.risk(), Project.climate()).conflict()
                p.source("O1", "risk-original.txt", STANDARD + "\n\n")
                p.source("C1", "risk-copy.txt", STANDARD + "\n\n\n", kind="compiled", compiled_from="O1",
                         method="by hand")
                p.q["alternative"][0]["licence_basis"] = [passage("C1", 4, LICENCE)]
                p.q["search"][2]["saved"].append("C1")
                p.rule("map")
                self.assertEqual(p.check("before.json")[2]["decision"]["state"], "recorded")
                change(p)
                if change is nothing:
                    self.assertEqual(p.check()[2]["decision"]["state"], "recorded")
                else:
                    self.state(p, "blocked", "first line")

    def test_evidence_that_becomes_readable_after_the_ruling_needs_a_new_one(self):
        p = Project(self).alternatives(Project.climate()).conflict()
        glossary = p.dir / "glossary.md"
        glossary.unlink()
        p.rule("gap")
        glossary.write_text(GLOSSARY, encoding="utf-8", newline="\n")
        self.state(p, "blocked", "first line")
        p = Project(self).alternatives(Project.climate()).conflict()
        climate = next(s for s in p.sources if s["id"] == "V2")
        climate["restricted_lines"] = [[2, 2]]
        p.rule("gap")
        del climate["restricted_lines"]
        self.state(p, "blocked", "first line")

    def test_the_report_gives_the_expert_the_line_to_answer_with(self):
        p = Project(self)
        code, out, report = p.check()
        self.assertRegex(report["evidence_sha256"], "^[0-9a-f]{64}$")
        self.assertIn(p.line("map", 1), out)
        self.assertNotIn("R1 gap", out)       # it could not be recorded yet

    def test_a_ruling_needs_the_authority_roster(self):
        code, out, _ = Project(self).rule("map").check(authority=False)
        self.assertEqual(code, 2)
        self.assertIn("--authority", out)

    def test_a_person_whom_the_roster_limits_to_files_cannot_rule(self):
        p = Project(self).rule("map")
        for holder in p.holders:
            holder["targets"] = ["policies/"]
        self.state(p, "blocked", "limits them to named files")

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
                                 ("map", {"licence_basis": None}), ("map", {"licence": None}),
                                 ("map", {"licence_basis": [passage("I2", 1, "I think you may use it")]})):
            a = {k: v for k, v in Project.risk(**changes).items() if v is not None}
            with self.subTest(outcome=outcome, changes=changes):
                p = Project(self)
                p.source("I2", "talk.txt", "I think you may use it.\n", kind="interview", speaker="analyst",
                         attribution="named", date="2026-12-01", scope="lending")
                self.state(p.alternatives(a).rule(outcome), "blocked", "licence")

    def test_a_licence_nobody_read_is_listed_before_the_expert_rules(self):
        for key in ("licence_basis", "licence", "allows"):
            a = Project.risk()
            a.pop(key)
            report = self.state(Project(self).alternatives(a), "open")
            self.assertTrue(any("alternative 1: no licence was read" in line for line in report["to_review"]))

    def test_another_match_that_may_not_be_mapped_stays_on_the_list(self):
        for allows, listed in (([], True), (["import"], True), (["map"], False)):
            other = Project.climate(label="Hazard", correspondence="related", allows=allows)
            report = Project(self).alternatives(Project.risk(), other).rule("map").check()[2]
            self.assertEqual(report["decision"]["state"], "recorded")
            self.assertEqual(any("alternative 2: no licence was read" in x for x in report["to_review"]), listed)

    WROTE = "The lending team wrote this glossary itself."

    def unlicensed(self, by, proof=None, **changes):
        """A project whose alternative has no licence, found in these places, with this proof of who wrote it."""
        a = Project.risk(**changes)
        for key in ("licence", "allows", "licence_basis"):
            a.pop(key)
        p = Project(self)
        p.source("O1", "origin.md", f"# About the glossary\n{self.WROTE}\nSome terms come from the Risk Board.\n")
        if proof:
            a["ownership"] = [proof]
        return p.alternatives(a, by={1: by})

    def rights(self, p):
        report = p.check("rights.json")[2]
        (p.dir / "rights.json").unlink()
        lacks = {o["outcome"]: o["missing"] for o in report["options"]}
        return report["alternatives"][0]["ownership"]["status"], lacks["map"], lacks["import"]

    def test_where_a_term_was_found_gives_no_right_to_use_it(self):
        lacks = ["alternative 1: no licence was read that allows this use, and nothing cited shows that the project "
                 "wrote the wording"]
        for by in (("local",), ("owner",), ("local", "owner"), ("local", "publisher"), ("publisher",)):
            with self.subTest(by):
                self.assertEqual(self.rights(self.unlicensed(by)), ("not established", lacks, lacks))
                for outcome in ("map", "import"):
                    report = self.state(self.unlicensed(by).rule(outcome), "blocked", "no licence was read")
                    self.assertTrue(any("who wrote the wording is not established" in x for x in report["to_review"]))
                self.state(self.unlicensed(by).rule("reject"), "recorded")

    def test_evidence_that_the_project_wrote_it_does_wherever_it_was_found(self):
        for by in (("local",), ("owner",), ("local", "publisher"), ("publisher",)):
            with self.subTest(by):
                proof = passage("O1", 2, self.WROTE)
                self.assertEqual(self.rights(self.unlicensed(by, proof)), ("evidence cited", [], []))
                report = self.state(self.unlicensed(by, proof).rule("map"), "recorded")
                self.assertIn("alternative 1: no licence was read; check that the ownership evidence shows that the project "
                              "wrote this wording", report["to_review"])

    def test_the_owner_can_say_so_in_an_interview(self):
        p = self.unlicensed(("local",), passage("I2", 1, "We wrote that definition"))
        p.source("I2", "owner.txt", "We wrote that definition ourselves.\n", kind="interview", speaker="steward",
                 attribution="named", date="2026-12-20", scope="lending")
        self.assertEqual(self.rights(p), ("evidence cited", [], []))

    def test_words_that_are_not_there_or_come_from_a_registry_are_no_evidence(self):
        self.assertEqual(self.rights(self.unlicensed(("local",), passage("O1", 2, "The project owns this.")))[0], "not established")
        p = self.unlicensed(("local",), passage("F-registry", 1, "Search of the registry list"))
        self.assertEqual(self.rights(p)[0], "not established")

    def test_the_definition_itself_is_no_evidence_of_who_wrote_it(self):
        for quote in (OWED, f"Exposure: {OWED}.", "amount a borrower owes the bank today", "a borrower owes"):
            with self.subTest(quote):
                code, out, _ = self.unlicensed(("local",), passage("V1", 2, quote)).check()
                self.assertEqual(code, 2)
                self.assertIn("ownership must cite only the words that say who wrote the definition, and none of the "
                              "definition", out)

    def test_a_copy_of_a_copy_of_a_registry_source_is_no_evidence(self):
        for key in ("ownership", "licence_basis"):
            for sid in ("K1", "K2", "K3"):
                with self.subTest(key=key, sid=sid):
                    p = self.unlicensed(("local",))
                    text = f"{self.WROTE}\n{LICENCE}\n"
                    p.source("K1", "k1.md", text)
                    p.source("K2", "k2.md", text + "\n", kind="compiled", compiled_from="K1", method="by hand")
                    p.source("K3", "k3.md", text + "\n")
                    p.q["search"][PLACES.index("registry")]["saved"] = ["K1"]
                    p.q["search"][PLACES.index("local")]["saved"] += [sid]
                    a = p.q["alternative"][0]
                    a[key] = [passage(sid, 1, self.WROTE) if key == "ownership" else passage(sid, 2, LICENCE)]
                    if key == "licence_basis":
                        a.update(licence="CC BY 4.0", allows=["map", "import"])
                    status, to_map, to_import = self.rights(p)
                    self.assertEqual(status, "not established")
                    self.assertTrue(to_map and to_import)

    def test_the_report_says_that_its_format_changed(self):
        report = Project(self).check()[2]
        self.assertEqual(report["reuse"], "ontology-reuse-report/2")
        self.assertNotIn("own", report["alternatives"][0])

    def test_restricted_evidence_of_who_wrote_it_is_withheld_and_gives_nothing(self):
        p = self.unlicensed(("local",), passage("P1", 2, "The board wrote the secret glossary"))
        p.source("P1", "private.md", "# Private\nThe board wrote the secret glossary.\n", access="restricted")
        code, out, report = p.check()
        self.assertEqual(report["alternatives"][0]["ownership"]["status"], "withheld", out)
        self.assertNotIn("secret", json.dumps(report) + out)
        self.assertTrue(next(o for o in report["options"] if o["outcome"] == "map")["missing"])

    def test_changed_evidence_of_who_wrote_it_needs_a_new_ruling(self):
        p = self.unlicensed(("local",), passage("O1", 2, self.WROTE)).rule("map")
        p.rewrite("O1", f"# About the glossary\n{self.WROTE}\nCorrected: the Risk Board did.\n")
        self.state(p, "blocked")

    def test_the_version_comes_from_the_source_that_was_read(self):
        report = Project(self).check()[2]
        self.assertEqual(report["alternatives"][0]["definition"][0]["locator"]["version"], "V1 version 4")


class Conflict(Base):
    def test_open_research_blocks_a_ruling(self):
        p = Project(self).alternatives(Project.risk(), Project.climate())
        p.conflict(research=[{"question": "Which edition is in force?", "state": "open"}]).rule("map")
        self.state(p, "blocked", "conflict research 1 is open")

    def test_a_link_that_does_not_resolve_is_not_a_record(self):
        for changes in ({"decision": "decisions/none.md"}, {"decision": "decisions/exposure.md#other"},
                        {"decision": "../outside.md"}):
            p = Project(self).alternatives(Project.risk(), Project.climate()).conflict(**changes).rule("map")
            self.assertIsNone(self.state(p, "blocked", "does not resolve")["conflict"]["decision"])

    def test_research_is_done_when_its_answer_can_be_read(self):
        research = [{"question": "Which?", "state": "done", "answer": [passage("N1", 3, "It counts money.")]}]
        p = Project(self).alternatives(Project.risk(), Project.climate()).conflict(research=research).rule("map")
        self.state(p, "blocked", "conflict research 1: its answer cannot be read")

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
        self.assertEqual([(s["status"], s["found"], s["withheld"]) for s in report["searches"][2:]],
                         [("found", [1], 0), ("no hits", [], 0), ("withheld", [], 1)])
        text = out + json.dumps(report)
        for word in ("Chairman", "Board Office", "secret-terms", "P1", "draft nine", "natural hazards", "in a place"):
            self.assertNotIn(word, text)
        self.assertEqual(code, 1)

    def test_a_withheld_alternative_needs_a_conflict_record_whatever_its_label(self):
        reasons = set()
        for label in ("exposure", "Chairman waiver"):
            p = self.hidden()
            p.q["alternative"][1]["label"] = label
            del p.q["conflict"]
            reasons.add(tuple(self.state(p.rule("map"), "blocked", "alternative 2")["decision"]["why"]))
        self.assertEqual(len(reasons), 1)     # the reason says nothing about the label

    def test_a_ruling_cannot_rest_on_what_is_withheld(self):
        for outcome in ("map", "gap", "reject"):
            self.state(self.hidden().rule(outcome, 2), "blocked", "alternative 2")

    def test_a_change_to_a_withheld_alternative_needs_a_new_ruling(self):
        p = self.hidden().rule("map")
        self.assertEqual(p.check("before.json")[2]["decision"]["state"], "recorded")
        p.q["alternative"][1]["scope"] = "all approvals"
        self.state(p, "blocked", "first line")

    def test_a_search_that_found_a_withheld_alternative_names_nothing(self):
        p = self.hidden()
        os.symlink("board/secret-terms.txt", p.dir / "alias.txt")
        p.q["search"][4].update(name="Board Office", query="Chairman waiver", saved=[])
        code, out, report = p.check()
        self.assertEqual(set(report["searches"][4]), {"where", "date", "status", "found", "withheld"}, out)
        for word in ("Board Office", "Chairman", "alias"):
            self.assertNotIn(word, out + json.dumps(report))

    def test_a_search_that_saved_a_restricted_source_names_nothing(self):
        p = self.hidden()
        p.q["search"][0].update(name="Committee list", saved=["P1"])
        code, out, report = p.check()
        self.assertEqual(report["searches"][0]["status"], "withheld", out)
        for word in ("P1", "Committee list"):
            self.assertNotIn(word, out + json.dumps(report))

    def test_a_search_whose_result_is_withheld_names_nothing_and_does_not_count(self):
        p = self.hidden()
        p.q["search"][3].update(name="Committee list", result=[passage("P1", 4, "waives the second approval")])
        report = self.state(p.rule("gap"), "blocked", "no search of a registry")
        self.assertNotIn("Committee list", json.dumps(report))

    def test_no_other_words_may_name_a_withheld_alternative(self):
        for change in (lambda q: q["search"][0].update(query="Chairman waiver"),
                       lambda q: q["conflict"].update(statement="The Board Office disagrees.")):
            p = self.hidden()
            change(p.q)
            code, out, _ = p.check()
            self.assertEqual(code, 2, out)
            self.assertNotIn("Chairman", out)
            self.assertNotIn("Board Office", out)

    def test_an_error_does_not_tell_a_restricted_sources_kind(self):
        errors = set()
        for sid in ("W1", "ZZ"):
            p = self.hidden()
            p.source("W1", "limits.xlsx", b"PK", kind="workbook", access="restricted")
            p.q["alternative"][0]["definition"] = [passage(sid, 1, "any words here")]
            code, out, _ = p.check()
            self.assertEqual(code, 2)
            errors.add(out)
        self.assertEqual(len(errors), 1)

    def test_a_link_into_restricted_material_does_not_resolve(self):
        p = self.hidden()
        p.file("decisions/copy.md", tt.PRIVATE)
        report = self.state(p.conflict(decision="decisions/copy.md"), "blocked", "does not resolve")
        self.assertNotIn("copy.md", json.dumps(report))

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
                lambda q: alt(q).update({"from": "publisher"}), lambda q: alt(q).update(correspondence="close"),
                lambda q: alt(q).update(unread="no access"), lambda q: alt(q).pop("definition"),
                lambda q: alt(q).update(allows=["copy"]), lambda q: alt(q).update(consequences=[""]),
                lambda q: q["search"][0].update(where="web"), lambda q: q["search"][0].update(date="2026-02-30"),
                lambda q: q["search"][0].update(not_run="offline"), lambda q: q["search"][0].pop("found"),
                lambda q: q["search"][0].update(found=[7]), lambda q: q["search"][2].update(found=[]),
                lambda q: q["search"][2].update(found=[1, 1]), lambda q: q["search"][0].pop("result"),
                lambda q: q["search"][0].update(result=[]),
                lambda q: q["search"][0].update(saved=["ZZ"]), lambda q: q["search"][0].update(saved=[["V1"]]),
                lambda q: q.update(alternative=[alt(q), alt(q)])):
            self.refused(edit(change))

    def test_research_that_is_done_gives_its_answer(self):
        self.refused(Project(self).conflict(research=[{"question": "Which?", "state": "done"}]), "its answer")
        research = [{"question": "Which?", "state": "open", "answer": [passage("N1", 3, "counts people")]}]
        self.refused(Project(self).conflict(research=research), "its answer")

    def test_a_ruling_that_is_not_complete_is_refused(self):
        for ruling in ({"source": "ZZ"}, {"source": 1}, {"source": "I1", "outcome": "map"}):
            p = Project(self).rule("map")
            p.q["ruling"] = ruling
            self.refused(p, "the ruling")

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

    def test_each_file_is_read_once(self):
        p = Project(self).rule("map")
        p.source("P1", "private.txt", tt.PRIVATE, access="restricted")
        p.source("P2", "partly.txt", tt.PRIVATE + "More.\n", restricted_lines=[[4, 4]])
        p.source("W1", "limits.xlsx", b"PK", kind="workbook", access="restricted")
        opened, document = [], reuse.tc.Document
        with mock.patch.object(reuse.tc, "Document", lambda s: opened.append(s["id"]) or document(s)):
            reuse.examine(p.write_sources(), p.write_question(), p.write_roster())
        self.assertEqual(sorted(opened), sorted(s["id"] for s in p.sources))

    def test_no_report_is_replaced(self):
        p = Project(self)
        p.file("report.json", "keep me")
        r = subprocess.run([sys.executable, str(HERE / "reuse.py"), "--sources", str(p.write_sources()), "--question",
                            str(p.write_question()), "--report", str(p.dir / "report.json")], capture_output=True)
        self.assertEqual((r.returncode, (p.dir / "report.json").read_text(encoding="utf-8")), (2, "keep me"))

    def test_a_question_with_no_alternative_can_be_a_gap(self):
        p = Project(self).alternatives()
        del p.q["alternative"]
        code, out, report = p.rule("gap").check()
        self.assertEqual([o["outcome"] for o in report["options"]], ["gap"])
        self.assertEqual((code, report["decision"]["state"]), (0, "recorded"), out)

    def test_the_template_is_valid(self):
        p = Project(self)
        text = (HERE.parent / "templates" / "reuse.toml").read_text(encoding="utf-8")
        for sid in ("S1", "N2"):
            p.source(sid, f"{sid}.txt", f"Source {sid}.\n")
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
        common = {"term", "conflict", "research"}
        needs = {"map": {"published", "read", "fits", "licence"}, "import": {"published", "read", "fits", "licence"},
                 "reject": {"published", "read"}, "gap": {"searched", "settled", "nothing fits"}}
        every = common.union(*needs.values())
        for outcome, own in needs.items():
            self.assertEqual(reuse.missing(outcome, every), [])
            for fact in every:
                self.assertEqual(reuse.missing(outcome, every - {fact}), [fact] if fact in common | own else [])


if __name__ == "__main__":
    unittest.main()
