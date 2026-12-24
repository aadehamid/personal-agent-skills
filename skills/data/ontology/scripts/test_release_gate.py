"""Tests for release_gate.py: what blocks a candidate, which decisions count, and what may be issued.

Run from this folder:
  uv run --no-project --python=">=3.11" --with rdflib --with pyyaml --with pyshacl python -m unittest test_release_gate

The model check runs when TLA2TOOLS names tla2tools.jar 1.7.4 and java is installed (JAVA names another java); without
it, it is skipped, which is not a pass. With REQUIRE_TLC=1, as CI sets it, a missing TLA2TOOLS fails the check instead.
"""
import contextlib
from datetime import datetime
import hashlib
import io
import itertools
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import tomllib
import unittest
from unittest import mock

import yaml

import build_package
import release_gate
from release_gate import standing, verdict

HERE = Path(__file__).resolve().parent
TEMPLATES, FORMAL = HERE.parent / "templates", HERE.parent / "formal"
# tla2tools.jar 1.7.4, the TLC pin in SOURCES.md. The model check runs only a jar with this digest.
TLC_SHA256 = "936a262061c914694dfd669a543be24573c45d5aa0ff20a8b96b23d01e050e88"
CORE = """@prefix owl: <http://www.w3.org/2002/07/owl#> .
<https://id.example.org/library/core> a owl:Ontology .
<https://id.example.org/library/Thing> a owl:Class .
"""
WORDS = {"technical": ("Codex", "agent", "No open finding."),
         "domain": ("The head librarian", "person", "This is right."),
         "release": ("The ontology owner", "person", "Issue lending 1.0.0.")}


def call(tool, *argv):
    out = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
        code = tool.main([str(a) for a in argv])
    return code, out.getvalue()


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


class Project:
    """A folder with one built candidate, its evidence and a gate file."""

    def __init__(self, case, requires=None):
        self.case, self.dir = case, Path(tempfile.mkdtemp())
        case.addCleanup(shutil.rmtree, self.dir)
        self.releases, self.decisions, self.gate = self.dir / "releases", [], {
            "answers": "rc.yaml", "author": "Claude Opus", "uses": ["desk"], "readiness": "readiness.json",
            "no_identities": "This release matches no records."}
        for name in ("ontology-skeleton.ttl", "shapes-skeleton.ttl"):
            shutil.copy(TEMPLATES / name, self.dir)
        self.answers = yaml.safe_load((TEMPLATES / "package-answers.yaml").read_text(encoding="utf-8"))
        self.approval = {"who": WORDS["release"][0], "recorded_in": "decisions/3.md", "words": WORDS["release"][2]}
        self.answers.update(approval=self.approval)
        if requires:
            self.core(requires)
            self.answers["requires"] = {"core": requires}
        self.candidate()

    def core(self, version, text=CORE, change="First."):
        (self.dir / "core.ttl").write_text(text, encoding="utf-8", newline="\n")
        answers = {"module": "core", "version": version, "ontology_iri": "https://id.example.org/library/core",
                   "title": "Core", "description": "Core.", "sources": ["core.ttl"], "changes": [change],
                   "known_gaps": "none", "issued": "2026-10-20", "approval": self.approval}
        if "-" in version:
            del answers["issued"], answers["approval"]
        self.build("core.yaml", answers)

    def build_file(self, name, answers):
        (self.dir / name).write_text(yaml.safe_dump(answers), encoding="utf-8", newline="\n")

    def build(self, name, answers):
        self.build_file(name, answers)
        code, out = call(build_package, "build", self.dir / name, "--releases", self.releases)
        self.case.assertEqual(code, 0, out)

    def candidate(self, version="1.0.0-rc.1"):
        self.version = version
        self.package = self.releases / "lending" / version
        self.build("rc.yaml", {k: v for k, v in {**self.answers, "version": version}.items()
                               if k not in ("issued", "approval")})
        self.questions()

    def change(self, old="Lending", new="Loaning", name="ontology-skeleton.ttl"):
        path = self.dir / name
        text = path.read_text(encoding="utf-8")
        self.case.assertIn(old, text)
        path.write_text(text.replace(old, new), encoding="utf-8", newline="\n")

    def questions(self, **use):
        """The readiness report on the candidate as it is now."""
        graphs = [self.package / "lending.ttl"]
        graphs += [self.releases / m / v / f"{m}.ttl" for m, v in (self.answers.get("requires") or {}).items()]
        row = {"id": "desk", "status": "ready-for-authorization", "exceptions": [], "checks": [
            {"question": "CQ1", "role": "critical", "outcome": "pass"},
            {"question": "HO1", "role": "held-out", "outcome": "pass"}], **use}
        self.readiness = {"report": "readiness-report/1", "uses": [row],
                          "candidates": [{"sha256": sha(g), "format": "turtle"} for g in graphs]}
        self.save()

    def save(self):
        (self.dir / "readiness.json").write_text(json.dumps(self.readiness), encoding="utf-8", newline="\n")

    def write_gate(self):
        def lines(row):
            return [f"{k} = {json.dumps(v, ensure_ascii=False)}" for k, v in row.items()]
        text = ["gate = 'release-gate/1'", *lines(self.gate)]
        for d in self.decisions:
            text += ["[[decision]]", *lines(d)]
        (self.dir / "gate.toml").write_text("\n".join(text) + "\n", encoding="utf-8", newline="\n")

    def check(self, *more):
        """The exit code, the output and the report of a check."""
        self.write_gate()
        path = self.dir / "check.json"
        path.unlink(missing_ok=True)
        code, out = call(release_gate, "check", self.dir / "gate.toml", "--releases", self.releases, "--report", path,
                         *more)
        return code, out, json.loads(path.read_text(encoding="utf-8")) if path.exists() else None

    def decide(self, *authorities, **changes):
        binds = self.check()[2]["binds"]
        for a in authorities or release_gate.AUTHORITIES:
            who, by, words = WORDS[a]
            self.decisions.append({"authority": a, "decided": "approve", "who": who, "by": by, "words": words,
                                   "recorded_in": "decisions/3.md", "binds": binds, **changes})

    def issue(self, report="issued.json", **changes):
        (self.dir / "release.yaml").write_text(yaml.safe_dump({**self.answers, **changes}), encoding="utf-8", newline="\n")
        self.write_gate()
        code, out = call(release_gate, "issue", self.dir / "gate.toml", "--answers", self.dir / "release.yaml",
                         "--releases", self.releases, "--report", self.dir / report)
        return code, out

    def issued(self):
        return sorted(p.name for p in (self.releases / "lending").iterdir() if "-" not in p.name)


class Base(unittest.TestCase):
    def blocked(self, project, words):
        code, out, report = project.check()
        self.assertEqual((code, report["state"]), (1, "blocked"), out)
        self.assertIn(words, out)
        self.assertEqual(project.issue()[0], 1)
        self.assertEqual((project.issued(), (project.dir / "issued.json").exists()), ([], False))
        return report


class Progress(Base):
    def test_an_unchanged_candidate_with_three_decisions_is_issued(self):
        p = Project(self)
        code, out, report = p.check()
        self.assertEqual((code, report["state"]), (1, "waits for a decision"), out)
        self.assertEqual(report["candidate"], sha(p.package / "manifest.json"))
        self.assertIn('use "desk": CQ1 (critical): pass; HO1 (held-out): pass', out)
        for a in release_gate.AUTHORITIES:
            self.assertEqual(p.issue()[0], 1)
            p.decide(a)
        self.assertEqual(p.check()[0], 0)
        before = {f.name: f.read_bytes() for f in p.package.iterdir()}
        code, out = p.issue()
        self.assertEqual((code, p.issued()), (0, ["1.0.0"]), out)
        self.assertEqual({f.name: f.read_bytes() for f in p.package.iterdir()}, before)
        kept = json.loads((p.dir / "issued.json").read_text(encoding="utf-8"))
        self.assertEqual(kept["issued"], {"version": "1.0.0",
                                          "manifest": sha(p.releases / "lending/1.0.0/manifest.json")})
        self.assertEqual([d["words"] for d in kept["decisions"]], [WORDS[a][2] for a in release_gate.AUTHORITIES])
        self.assertEqual(call(build_package, "verify", p.dir / "release.yaml", "--releases", p.releases)[0], 0)

    def test_two_checks_of_one_candidate_give_one_digest(self):
        p = Project(self)
        self.assertEqual(p.check()[2]["binds"], p.check("--as-of", "2027-03-01")[2]["binds"])

    def test_nothing_is_replaced(self):
        p = Project(self)
        p.decide()
        (p.dir / "issued.json").write_text("mine", encoding="utf-8", newline="\n")
        self.assertEqual((p.issue()[0], p.issued()), (2, []))
        self.assertEqual((p.dir / "issued.json").read_text(encoding="utf-8"), "mine")
        self.assertEqual(p.issue("a.json")[0], 0)
        self.assertEqual(p.issue("b.json")[0], 2)
        self.assertFalse((p.dir / "b.json").exists())


class Stale(Base):
    def stale(self, p, *authorities):
        code, out, report = p.check()
        self.assertEqual((code, report["state"]), (1, "waits for a decision"), out)
        self.assertEqual([a for a, s in report["authorities"].items() if s == "stale"],
                         list(authorities or release_gate.AUTHORITIES))
        self.assertEqual((p.issue()[0], p.issued()), (1, []))

    def test_a_candidate_changed_after_its_approval_needs_new_decisions(self):
        p = Project(self)
        p.decide()
        p.change()
        shutil.rmtree(p.package)
        p.candidate()
        self.stale(p)
        p.decide("technical", "domain")
        self.stale(p, "release")
        p.decide("release")
        self.assertEqual((p.issue()[0], p.issued()), (0, ["1.0.0"]))

    def test_a_new_candidate_version_needs_new_decisions(self):
        p = Project(self)
        p.decide()
        p.candidate("1.0.0-rc.2")
        self.stale(p)

    def test_a_dependency_rebuilt_under_the_same_version_needs_new_decisions(self):
        p = Project(self, requires="1.0.0")
        p.decide()
        self.assertEqual(p.check()[0], 0)
        shutil.rmtree(p.releases / "core")
        p.core("1.0.0", CORE + "<https://id.example.org/library/Other> a owl:Class .\n")
        p.questions()
        self.stale(p)

    def test_a_dependency_with_the_same_graph_and_another_manifest_needs_new_decisions(self):
        p = Project(self, requires="1.0.0")
        p.decide()
        shutil.rmtree(p.releases / "core")
        p.core("1.0.0", change="Another history.")
        self.stale(p)

    def test_other_uses_or_other_evidence_need_new_decisions(self):
        for change in (lambda p: p.gate.update(uses=["desk", "kiosk"]),
                       lambda p: p.gate.update(author="Somebody else"),
                       lambda p: p.gate.update(no_identities="Another reason."),
                       lambda p: (p.readiness.update(as_of="2026-12-23"), p.save())):
            p = Project(self)
            p.readiness["uses"].append({**p.readiness["uses"][0], "id": "kiosk"})
            p.save()
            p.decide()
            self.assertEqual(p.check()[0], 0)
            change(p)
            self.stale(p)


class Release(Base):
    def refused(self, p, words, **changes):
        code, out = p.issue(**changes)
        self.assertEqual((code, p.issued()), (2, []), out)
        self.assertIn(words, out)
        self.assertFalse((p.dir / "issued.json").exists())

    def test_the_release_must_be_the_approved_candidate(self):
        p = Project(self)
        p.decide()
        for changes, name in (({"title": "Another title"}, "lending.ttl"), ({"known_gaps": "none"}, "CHANGELOG.md"),
                              ({"shapes": []}, "shapes.ttl"), ({"changes": ["Something else."]}, "CHANGELOG.md"),
                              ({"catalog_iri": "https://id.example.org/other"}, "catalog.ttl"),
                              ({"rights": "None."}, "lending.ttl")):
            with self.subTest(changes=changes):
                self.refused(p, name, **changes)

    def test_other_sources_do_not_give_the_approved_candidate(self):
        p = Project(self)
        p.decide()
        shutil.copy(p.dir / "ontology-skeleton.ttl", p.dir / "other.ttl")
        p.change(name="other.ttl")
        self.refused(p, "do not give the approved candidate", sources=["other.ttl"])

    def test_the_approval_must_be_the_decision_that_stands(self):
        p = Project(self)
        p.decide()
        for key in ("who", "words", "recorded_in"):
            self.refused(p, "approval", approval={**p.approval, key: "Something else"})
        p.decide("release", words="Issue it, second thoughts settled.")
        self.refused(p, "approval")
        self.assertEqual(p.issue(approval={**p.approval, "words": "Issue it, second thoughts settled."})[0], 0)

    def test_the_release_must_have_the_candidates_version(self):
        p = Project(self)
        p.decide()
        self.refused(p, "must name lending 1.0.0", version="1.0.1")

    def test_a_source_that_changes_while_it_is_issued_stops_the_release(self):
        p = Project(self)
        p.decide()
        build, calls = build_package.build, []

        def later(answers, releases):
            calls.append(answers["version"])
            files = build(answers, releases)
            if len(calls) == 3:
                p.change()
            return files
        with mock.patch.object(build_package, "build", later):
            self.refused(p, "changed during the run")
        self.assertEqual(calls, ["1.0.0-rc.1", "1.0.0", "1.0.0-rc.1"])

    def test_a_change_while_the_release_is_written_takes_it_back(self):
        p = Project(self)
        p.readiness["uses"].append({**p.readiness["uses"][0], "id": "kiosk"})
        p.save()
        p.decide()
        check = build_package.problems

        def later(*args):
            p.gate["uses"] = ["desk", "kiosk"]
            p.write_gate()
            return check(*args)
        with mock.patch.object(build_package, "problems", later):
            self.refused(p, "changed during the run")
        self.assertEqual(set(p.check()[2]["authorities"].values()), {"stale"})

    def test_a_report_that_cannot_be_written_takes_the_release_back(self):
        p = Project(self)
        p.decide()
        with mock.patch.object(release_gate.json, "dump", side_effect=OSError("full")):
            self.refused(p, "cannot write the report")

    def test_a_report_never_goes_into_the_releases_folder(self):
        p = Project(self, requires="1.0.0")
        p.decide()
        for place in ("releases/core/1.0.0/r.json", "releases/lending/1.0.0-rc.1/r.json", "releases/r.json",
                      "releases/../releases/r.json"):
            self.refused_report(p, place)
        self.assertEqual(p.issue()[0], 0)

    def test_a_report_never_goes_into_a_package_that_the_releases_folder_links_to(self):
        p = Project(self)
        p.decide()
        for link, real, place in (("releases/old/1.0.0", "store/1.0.0", ""), ("releases/more", "other", "1.0.0/")):
            (p.dir / real / place).mkdir(parents=True)
            (p.dir / link).parent.mkdir(exist_ok=True)
            (p.dir / link).symlink_to(p.dir / real)
            for folder in (link, real):
                self.refused_report(p, f"{folder}/{place}r.json")
                self.assertEqual(call(release_gate, "check", p.dir / "gate.toml", "--releases", p.releases, "--report",
                                      p.dir / folder / place / "r.json")[0], 2)
        self.assertEqual(p.issue()[0], 0)

    def refused_report(self, p, place):
        code, out = p.issue(place)
        self.assertEqual((code, p.issued()), (2, []), out)
        self.assertIn("outside the releases folder and its packages", out)
        self.assertFalse((p.dir / place).exists())

    def test_shapes_that_share_a_blank_node_are_built_alike_and_issued(self):
        p = Project(self)
        with open(p.dir / "shapes-skeleton.ttl", "a", encoding="utf-8", newline="\n") as f:
            f.write("""
@prefix s: <http://www.w3.org/ns/shacl#> .
<https://e.org/A> a s:NodeShape ; s:targetClass <https://e.org/T> ; s:property _:shared .
<https://e.org/B> a s:NodeShape ; s:targetClass <https://e.org/U> ; s:property _:shared .
_:shared s:path <https://e.org/p> ; s:maxCount 1 .
""")
        shutil.copy(p.dir / "shapes-skeleton.ttl", p.dir / "more.ttl")
        p.answers["shapes"] = ["shapes-skeleton.ttl", "more.ttl"]
        shutil.rmtree(p.package)
        p.candidate()
        p.decide()
        self.assertEqual(p.check()[0], 0)
        self.assertEqual(p.issue()[0], 0)
        self.assertEqual((p.package / "shapes.ttl").read_bytes(),
                         (p.releases / "lending/1.0.0/shapes.ttl").read_bytes())

    def test_a_release_that_fails_its_own_check_is_not_kept(self):
        p = Project(self)
        p.decide()
        with mock.patch.object(build_package, "problems", return_value=["lending 1.0.0: something"]):
            code, out = p.issue()
        self.assertEqual((code, p.issued()), (1, []), out)
        self.assertIn("FAIL lending 1.0.0: something", out)
        self.assertFalse((p.dir / "issued.json").exists())

    def test_a_date_changed_after_the_first_read_stops_the_release(self):
        p = Project(self)
        p.questions(checks=[{"question": "HO1", "role": "held-out", "outcome": "pass"},
                            {"question": "CQ2", "role": "noncritical", "outcome": "fail"}],
                    exceptions=[{"question": "CQ2", "state": "valid", "expires": "2099-12-31"}])
        p.decide()
        assess = release_gate.assess

        def later(*args):
            p.build_file("release.yaml", {**p.answers, "issued": "2100-01-01"})
            return assess(*args)
        with mock.patch.object(release_gate, "assess", later):
            self.refused(p, "changed during the run", issued="2026-12-22")


class Blocks(Base):
    def test_an_altered_package_blocks(self):
        p = Project(self)
        p.decide()
        path = p.package / "lending.ttl"
        path.write_text(path.read_text(encoding="utf-8") + "# one more line\n", encoding="utf-8", newline="\n")
        p.questions()
        self.blocked(p, "lending.ttl does not match its manifest hash")

    def test_a_file_that_the_builder_did_not_write_blocks(self):
        p = Project(self)
        (p.package / "notes.txt").write_text("more", encoding="utf-8", newline="\n")
        p.decide()
        self.blocked(p, "differs from a fresh build of its answers: notes.txt")

    def test_a_change_during_the_check_stops_it(self):
        weigh = release_gate.question_results
        for change in (lambda p: p.change(), lambda p: (p.package / "notes.txt").write_text("more", encoding="utf-8", newline="\n")):
            p = Project(self)

            def later(*args):
                change(p)
                return weigh(*args)
            with mock.patch.object(release_gate, "question_results", later):
                code, out, report = p.check()
            self.assertEqual((code, report), (2, None), out)
            self.assertIn("changed during the run", out)

    def test_a_package_sealed_again_after_an_edit_blocks(self):
        p = Project(self)
        path, manifest = p.package / "lending.ttl", p.package / "manifest.json"
        path.write_text(path.read_text(encoding="utf-8").replace("Lending", "Loaning"), encoding="utf-8", newline="\n")
        data = json.loads(manifest.read_text(encoding="utf-8"))
        data["files"]["lending.ttl"] = sha(path)
        manifest.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8", newline="\n")
        p.questions()
        p.decide()
        self.blocked(p, "differs from a fresh build of its answers: lending.ttl")

    def test_an_altered_dependency_blocks(self):
        p = Project(self, requires="1.0.0")
        path = p.releases / "core/1.0.0/core.ttl"
        path.write_text(path.read_text(encoding="utf-8") + "# one more line\n", encoding="utf-8", newline="\n")
        p.questions()
        p.decide()
        self.blocked(p, "core 1.0.0: core.ttl does not match its manifest hash")

    def test_a_missing_dependency_blocks(self):
        p = Project(self, requires="1.0.0")
        shutil.rmtree(p.releases / "core")
        p.write_gate()
        code, out = call(release_gate, "check", p.dir / "gate.toml", "--releases", p.releases)
        self.assertEqual(code, 2)
        self.assertIn("requires core 1.0.0, which is not released", out)

    def test_a_held_identity_blocks_until_a_person_settles_it(self):
        p = Project(self)
        ledger = (TEMPLATES / "identities.toml").read_text(encoding="utf-8")
        (p.dir / "ledger.toml").write_text(ledger, encoding="utf-8", newline="\n")
        del p.gate["no_identities"]
        p.gate["identities"] = "ledger.toml"
        waiting = ["event 3 is held, so a and b stay two things: the birth dates differ"]
        with mock.patch.object(release_gate.identities, "build", return_value={"to_review": waiting}):
            p.decide()
            self.blocked(p, "records: event 3 is held")
        self.assertEqual(p.check()[2]["state"], "may be issued" if not release_gate.identities.build(
            release_gate.identities.read_ledger(p.dir / "ledger.toml"))["to_review"] else "blocked")
        p.decide()
        (p.dir / "ledger.toml").write_text(ledger + "\n# another entry\n", encoding="utf-8", newline="\n")
        self.assertEqual(set(p.check()[2]["authorities"].values()), {"stale"})

    def test_questions_asked_of_another_file_block(self):
        p = Project(self)
        old = p.readiness
        p.change()
        shutil.rmtree(p.package)
        p.candidate()
        p.readiness = old
        p.save()
        p.decide()
        self.blocked(p, "the questions were not asked of lending 1.0.0-rc.1 as it is now")

    def test_questions_asked_without_a_dependency_block(self):
        p = Project(self, requires="1.0.0")
        p.readiness["candidates"].pop()
        p.save()
        self.blocked(p, "the questions were not asked of core 1.0.0 as it is now")

    def test_a_question_that_did_not_pass_blocks_its_use(self):
        held = {"question": "HO1", "role": "held-out", "outcome": "pass"}
        for change in ({"checks": [{"question": "CQ1", "role": "critical", "outcome": "fail"}, held]},
                       {"checks": [held, {"question": "CQ2", "role": "noncritical", "outcome": "fail"}]},
                       {"checks": [{"question": "CQ1", "role": "critical", "outcome": "pass"}]},
                       {"status": "blocked"}, {"status": "pilot-only"}, {"id": "kiosk"}):
            with self.subTest(change=change):
                p = Project(self)
                p.questions(**change)
                p.decide()
                self.blocked(p, 'use "desk"')

    def test_an_exception_counts_through_its_last_day(self):
        p = Project(self)
        p.questions(checks=[{"question": "HO1", "role": "held-out", "outcome": "pass"},
                            {"question": "CQ2", "role": "noncritical", "outcome": "fail"}],
                    exceptions=[{"question": "CQ2", "state": "valid", "expires": "2027-03-31"}])
        self.assertEqual(p.check("--as-of", "2027-03-31")[2]["state"], "waits for a decision")
        code, out, report = p.check("--as-of", "2027-04-01")
        self.assertEqual(report["state"], "blocked")
        self.assertIn("CQ2 fail", out)
        p.readiness["uses"][0]["exceptions"][0]["state"] = "expired"
        p.save()
        self.assertEqual(p.check("--as-of", "2027-03-31")[2]["state"], "blocked")

    def test_an_exception_must_hold_on_the_day_of_issue_and_on_the_release_date(self):
        for today, issued, code in (("2027-03-31", "2027-03-31", 0), ("2027-04-01", "2027-03-31", 1),
                                    ("2027-03-31", "2027-04-01", 1)):
            with self.subTest(today=today, issued=issued):
                p = Project(self)
                p.questions(checks=[{"question": "HO1", "role": "held-out", "outcome": "pass"},
                                    {"question": "CQ2", "role": "noncritical", "outcome": "fail"}],
                            exceptions=[{"question": "CQ2", "state": "valid", "expires": "2027-03-31"}])
                with mock.patch.object(release_gate, "now", return_value=datetime.fromisoformat(today)):
                    p.decide()
                    got, out = p.issue(issued=issued)
                self.assertEqual((got, p.issued()), (code, [] if code else ["1.0.0"]), out)
        self.assertEqual(call(release_gate, "issue", "g", "--answers", "a", "--releases", "r", "--report", "x",
                              "--as-of", "2026-01-01")[0], 2)

    def test_a_malformed_mapping_blocks_and_a_changed_one_makes_decisions_stale(self):
        p = Project(self)
        good = (TEMPLATES / "mappings.sssom.tsv").read_text(encoding="utf-8")
        p.gate["mappings"] = ["m.sssom.tsv"]
        (p.dir / "m.sssom.tsv").write_text(good, encoding="utf-8", newline="\n")
        p.decide()
        self.assertEqual(p.check()[0], 0)
        (p.dir / "m.sssom.tsv").write_text(good + "\n", encoding="utf-8", newline="\n")
        self.assertEqual(set(p.check()[2]["authorities"].values()), {"stale"})
        (p.dir / "m.sssom.tsv").write_text(good.replace("subject_id", "subject", 1), encoding="utf-8", newline="\n")
        self.blocked(p, "m.sssom.tsv: ")

    def test_what_a_reviewer_may_accept_is_listed_and_does_not_block(self):
        p = Project(self)
        with open(p.dir / "ontology-skeleton.ttl", "a", encoding="utf-8", newline="\n") as f:
            f.write("\n<https://id.example.org/library/Bare> a <http://www.w3.org/2002/07/owl#Class> .\n")
        shutil.rmtree(p.package)
        p.candidate()
        code, out, report = p.check()
        self.assertEqual(report["state"], "waits for a decision", out)
        self.assertRegex(out, r"to see: (label|definition): .*Bare")

    def test_a_question_that_read_another_file_blocks(self):
        p = Project(self)
        p.readiness["candidates"].append({"sha256": "0" * 64, "format": "turtle"})
        p.save()
        p.decide()
        self.blocked(p, "the questions also read 1 file(s) that are no part of the release and no named example")

    def test_a_named_example_holds_records_and_no_terms(self):
        p = Project(self)
        path = p.dir / "example.ttl"
        path.write_text("<https://e.org/1> a <https://id.example.org/library/Loan> .", encoding="utf-8", newline="\n")
        p.gate["examples"] = ["example.ttl"]
        p.readiness["candidates"].append({"sha256": sha(path), "format": "turtle"})
        p.save()
        p.decide()
        code, out, report = p.check()
        self.assertEqual((code, report["notes"]),
                         (0, ["the questions also read the example example.ttl, which is no part of the release"]), out)
        p.readiness["candidates"].append(p.readiness["candidates"][-1])
        p.save()
        p.decide()
        self.blocked(p, "the questions also read 1 file(s) that are no part of the release")

    def test_an_example_that_declares_or_describes_a_term_blocks(self):
        """A record may use the release's terms; a statement about a term, old or new, belongs in the release."""
        o, r, k = ("http://www.w3.org/2002/07/owl#", "http://www.w3.org/2000/01/rdf-schema#",
                   "http://www.w3.org/2004/02/skos/core#")
        lib = "https://id.example.org/library/"
        for text, term in ((f"<e:1> a <{o}Class>", "e:1"), (f"<e:1> a <{o}FunctionalProperty>", "e:1"),
                           (f"<e:1> a <{o}TransitiveProperty>", "e:1"), (f"<e:1> a <{k}Concept>", "e:1"),
                           ("<e:1> a <http://www.w3.org/ns/shacl#NodeShape>", "e:1"),
                           (f"<e:1> <{r}subClassOf> <e:2>", "e:1"), (f"<e:1> <{r}domain> <e:2>", "e:1"),
                           (f"<e:1> <{o}inverseOf> <e:2>", "e:1"), (f"<e:1> <{k}broader> <e:2>", "e:1"),
                           (f'<{lib}Loan> <{r}label> "Loan"@fr', lib + "Loan"),
                           (f'<{lib}core-term> <{r}label> "x"@en', None),
                           (f"<e:1> a <{lib}Loan>, <{o}NamedIndividual> ; <{o}sameAs> <e:2> ; <{r}label> 'a'@en",
                            None)):
            with self.subTest(text=text):
                p = Project(self)
                (p.dir / "example.ttl").write_text(text + " .", encoding="utf-8", newline="\n")
                p.gate["examples"] = ["example.ttl"]
                p.decide()
                code, out, report = p.check()
                self.assertEqual((code, report["blocks"]), (1, [
                    f"the example example.ttl declares or describes the term {term}, which belongs in the release"])
                    if term else (0, []), out)

    def test_an_example_that_describes_a_term_of_a_dependency_blocks(self):
        p = Project(self, requires="1.0.0")
        (p.dir / "example.ttl").write_text("<https://id.example.org/library/Thing> <e:p> 1 .", encoding="utf-8", newline="\n")
        p.gate["examples"] = ["example.ttl"]
        self.blocked(p, "describes the term https://id.example.org/library/Thing")

    def test_a_candidate_that_depends_on_a_candidate_is_blocked(self):
        p = Project(self, requires="1.0.0-rc.1")
        p.decide()
        self.blocked(p, "core 1.0.0-rc.1 is itself a candidate")

    def test_an_example_that_the_questions_did_not_read_still_binds(self):
        p = Project(self)
        p.gate["examples"] = ["example.ttl"]
        (p.dir / "example.ttl").write_text("<https://e.org/1> a <https://e.org/T> .", encoding="utf-8", newline="\n")
        p.decide()
        (p.dir / "example.ttl").write_text("<https://e.org/2> a <https://e.org/T> .", encoding="utf-8", newline="\n")
        self.assertEqual(set(p.check()[2]["authorities"].values()), {"stale"})

    def test_a_dependency_that_says_something_else_in_each_folder_is_refused(self):
        for line in ("<entry> a <e:T> .", "<e:1> a <T> .", "<e:1> <p> 1 .", '<e:1> <e:p> "x"^^<aDatatype> .',
                     '<e:1> <e:p> ( [ <e:p> "x"^^<#d> ] ) .'):
            with self.subTest(line=line):
                p = Project(self, requires="1.0.0")
                path, manifest = p.releases / "core/1.0.0/core.ttl", p.releases / "core/1.0.0/manifest.json"
                path.write_text(path.read_text(encoding="utf-8") + line + "\n", encoding="utf-8", newline="\n")
                data = json.loads(manifest.read_text(encoding="utf-8"))
                data["files"]["core.ttl"] = sha(path)
                manifest.write_text(json.dumps(data), encoding="utf-8", newline="\n")
                p.questions()
                code, out, _ = p.check()
                self.assertEqual(code, 2)
                self.assertIn("core 1.0.0 has a relative IRI", out)

    def test_a_use_that_this_release_does_not_name_is_noted(self):
        p = Project(self)
        p.readiness["uses"].append({**p.readiness["uses"][0], "id": "kiosk"})
        p.save()
        self.assertEqual(p.check()[2]["notes"],
                         ['the readiness report has a use that this release does not name: "kiosk"'])


class Decisions(Base):
    def test_a_refusal_blocks_until_the_same_authority_approves(self):
        for authority in release_gate.AUTHORITIES:
            p = Project(self)
            p.decide()
            p.decide(authority, decided="refuse")
            self.blocked(p, f"{authority}: REFUSED")
            p.decide(authority)
            self.assertEqual(p.check()[0], 0)

    def test_the_author_approves_neither_the_technical_side_nor_the_meaning(self):
        for authority in ("technical", "domain"):
            p = Project(self)
            p.decide()
            p.decisions = [d for d in p.decisions if d["authority"] != authority]
            p.decide(authority, who="  claude   OPUS ")
            code, out, report = p.check()
            self.assertEqual((code, report["authorities"][authority]), (1, "missing"), out)
            self.assertIn("the author cannot approve their own work", out)

    def test_only_a_person_decides_on_the_domain_and_the_release(self):
        for authority in ("domain", "release"):
            p = Project(self)
            p.decide()
            p.decisions = [d for d in p.decisions if d["authority"] != authority]
            p.decide(authority, by="agent")
            code, out, report = p.check()
            self.assertEqual((code, report["authorities"][authority]), (1, "missing"), out)
            p.decide(authority, by="agent", decided="refuse")
            self.assertEqual(p.check()[2]["state"], "blocked")

    def test_an_owner_who_made_the_candidate_may_release_it(self):
        p = Project(self)
        p.gate["author"] = WORDS["release"][0]
        p.decide()
        self.assertEqual(p.issue()[0], 0)

    def test_every_combination_of_checks_and_decisions(self):
        states = ("approved", "refused", "stale", "missing")
        for blocked, *each in itertools.product((False, True), states, states, states):
            want = "blocked" if blocked or "refused" in each else (
                "may be issued" if each == ["approved"] * 3 else "waits for a decision")
            self.assertEqual(verdict(blocked, *each), want)

    def test_the_last_decision_on_the_digest_stands(self):
        pairs = [(b, a) for b in (1, 2) for a in (True, False)]
        for n in range(4):
            for row in itertools.product(pairs, repeat=n):
                now = [a for b, a in row if b == 1]
                want = ("approved" if now[-1] else "refused") if now else "stale" if row else "missing"
                self.assertEqual(standing(list(row), 1), want)


class Legacy(Base):
    def snapshot(self, folder):
        return {str(p.relative_to(folder)): (p.read_bytes() if p.is_file() else None, p.stat().st_mtime_ns)
                for p in folder.rglob("*")}

    def test_an_old_package_is_read_and_left_as_it_is(self):
        p = Project(self)
        p.build("old.yaml", p.answers)
        old = p.releases / "lending/1.0.0/manifest.json"
        data = json.loads(old.read_text(encoding="utf-8"))
        for recorded in (True, False):
            if not recorded:
                del data["approved_by"]
                old.write_text(json.dumps(data), encoding="utf-8", newline="\n")
            before = self.snapshot(p.dir)
            code, out = call(release_gate, "read", "lending/1.0.0", "--releases", p.releases)
            self.assertEqual(code, 0, out)
            self.assertIn(sha(old), out)
            self.assertIn('release approval: The ontology owner: "Issue lending 1.0.0."' if recorded
                          else "release approval: none recorded", out)
            self.assertIn("technical and domain decisions: a package does not record them", out)
            self.assertEqual(self.snapshot(p.dir), before)

    def test_an_old_package_that_was_altered_is_named(self):
        p = Project(self)
        p.build("old.yaml", p.answers)
        with open(p.releases / "lending/1.0.0/shapes.ttl", "a", encoding="utf-8", newline="\n") as f:
            f.write("# more\n")
        code, out = call(release_gate, "read", "lending/1.0.0", "--releases", p.releases)
        self.assertEqual(code, 1)
        self.assertIn("FAIL lending 1.0.0: shapes.ttl does not match", out)

    def test_a_check_changes_nothing(self):
        p = Project(self)
        p.decide()
        p.write_gate()
        before = self.snapshot(p.dir)
        call(release_gate, "check", p.dir / "gate.toml", "--releases", p.releases)
        self.assertEqual(self.snapshot(p.dir), before)


class Input(Base):
    def test_values_that_do_not_fit_are_refused(self):
        d = {"authority": "technical", "decided": "approve", "who": "A", "by": "agent", "words": "Yes.",
             "recorded_in": "x", "binds": "0" * 64}
        for change, words in (
                ({"uses": []}, "uses must be a list"), ({"uses": ["desk", "desk"]}, "twice"),
                ({"author": " "}, "author must be text"), ({"more": 1}, "unknown key: more"),
                ({"identities": "x.toml"}, "give identities"), ({"no_identities": ""}, "must be text"),
                ({"answers": "none.yaml"}, "cannot read an answers file"), ({"readiness": "none.json"}, "cannot read"),
                ({"mappings": "x"}, "mappings must be a list"),
                ([{**d, "authority": "legal"}], "decision 1: authority must be one of"),
                ([{**d, "decided": "yes"}], "decided must be one of"), ([{**d, "by": "model"}], "by must be one of"),
                ([{**d, "binds": "abc"}], "binds must be the digest"), ([{**d, "who": ""}], "who must be text"),
                ([{k: v for k, v in d.items() if k != "words"}], "decision 1 has no words")):
            with self.subTest(change=change):
                p = Project(self)
                if isinstance(change, list):
                    p.decisions = change
                else:
                    p.gate.update(change)
                code, out, report = p.check()
                self.assertEqual((code, report), (2, None), out)
                self.assertIn(words, out)

    def test_a_report_of_another_kind_is_refused(self):
        for change in ({"report": "readiness-report/2"}, {"uses": {}}, {"uses": [1]}, {"candidates": [{}]},
                       {"candidates": [{"sha256": [], "format": "turtle"}]},
                       {"candidates": [{"sha256": "0" * 64, "format": "nt"}]}):
            p = Project(self)
            p.readiness.update(change)
            p.save()
            code, out, _ = p.check()
            self.assertEqual(code, 2, out)
            self.assertIn("is not a", out)
        p = Project(self)
        (p.dir / "readiness.json").write_text('{"uses": [], ' + json.dumps(p.readiness)[1:], encoding="utf-8", newline="\n")
        self.assertEqual(p.check()[0], 2)

    def test_a_gate_file_of_another_version_is_refused(self):
        p = Project(self)
        p.write_gate()
        path = p.dir / "gate.toml"
        for text, words in ((path.read_text(encoding="utf-8").replace("gate/1", "gate/2"), "gate must be"),
                            ("gate = ", "is not TOML")):
            path.write_text(text, encoding="utf-8", newline="\n")
            code, out = call(release_gate, "check", path, "--releases", p.releases)
            self.assertEqual(code, 2)
            self.assertIn(words, out)

    def test_a_release_is_not_a_candidate(self):
        p = Project(self)
        (p.dir / "rc.yaml").write_text(yaml.safe_dump(p.answers), encoding="utf-8", newline="\n")
        code, out, _ = p.check()
        self.assertEqual(code, 2)
        self.assertIn("answers names a release", out)

    def test_the_template_is_a_sound_gate_file(self):
        gate = tomllib.loads((TEMPLATES / "release-gate.toml").read_text(encoding="utf-8"))
        gate.pop("gate")
        p = Project(self)
        p.decisions = gate.pop("decision", [])
        p.gate = {**gate, "answers": "rc.yaml", "readiness": "readiness.json", "uses": ["desk"]}
        code, out, report = p.check()
        self.assertEqual((code, report["state"]), (1, "waits for a decision"), out)


# The two rules, checked by CrossHair from scripts/check.sh over every value.

def approval_rule(first: int, yes: bool, second: int, also: bool, now: int) -> str:
    """After two decisions of one authority, the candidate as it is now is approved only by the last decision on it.

    post: (__return__ == "approved") == (also if second == now else first == now and yes)
    post: __return__ != "missing"
    """
    return standing([(first, yes), (second, also)], now)


def issue_rule(blocked: bool, t: int, d: int, r: int, now: int) -> bool:
    """Nothing is issued unless no check blocks and each authority approved exactly the candidate as it is now.

    post: __return__ == (not blocked and t == now and d == now and r == now)
    """
    return verdict(blocked, *(standing([(x, True)], now) for x in (t, d, r))) == release_gate.MAY


@unittest.skipUnless(os.environ.get("TLA2TOOLS") or os.environ.get("REQUIRE_TLC") == "1",
                     "TLC is not installed (set TLA2TOOLS); this is not a pass")
class Model(unittest.TestCase):
    """TLC checks ReleaseGate.tla. Each broken variant is made here, from the one configuration, and must fail."""

    def tlc(self, *change):
        if not os.environ.get("TLA2TOOLS"):
            self.fail("REQUIRE_TLC=1 needs TLA2TOOLS to name tla2tools.jar 1.7.4")
        jar = os.environ["TLA2TOOLS"]
        self.assertEqual(sha(jar), TLC_SHA256, f"{jar} is not tla2tools.jar 1.7.4")
        work = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, work)
        shutil.copy(FORMAL / "ReleaseGate.tla", work)
        config = (FORMAL / "ReleaseGate.cfg").read_text(encoding="utf-8")
        if change:
            self.assertEqual(config.count(change[0]), 1)
            config = config.replace(*change)
        (work / "ReleaseGate.cfg").write_text(config, encoding="utf-8", newline="\n")
        java = [os.environ.get("JAVA", "java"), f"-Djava.io.tmpdir={work}", "-XX:+UseParallelGC", "-cp", jar]
        r = subprocess.run([*java, "tlc2.TLC", "-workers", "1", "-deadlock", "ReleaseGate.tla"],
                           capture_output=True, text=True, cwd=work, timeout=600, encoding="utf-8")
        return r.returncode, r.stdout + r.stderr, re.findall(r"^State \d+: <(\w+)", r.stdout, re.M)

    def test_only_what_was_approved_is_issued(self):
        code, out, _ = self.tlc()
        self.assertEqual(code, 0, out)
        self.assertIn("No error has been found", out)

    def test_an_unchanged_candidate_can_be_issued(self):
        _, out, steps = self.tlc("INVARIANT IssuedAsApproved", "INVARIANT NeverIssued")
        self.assertIn("Invariant NeverIssued is violated", out)
        self.assertEqual(sorted(steps[:-2]), ["Approve", "Approve", "Approve", "Initial", "Validate"])
        self.assertEqual(steps[-2:], ["Check", "Issue"])

    def test_an_approval_that_leaves_out_a_part_issues_a_changed_candidate(self):
        for part in ('"content", ', '"dependencies", ', ', "uses"'):
            with self.subTest(part=part):
                _, out, steps = self.tlc(part, "")
                self.assertIn("Invariant IssuedAsApproved is violated", out)
                self.assertIn("Revise", steps)
                self.assertEqual(steps[-2:], ["Check", "Issue"])

    def test_without_a_last_look_a_changed_candidate_is_issued(self):
        _, out, steps = self.tlc("LastLook = TRUE", "LastLook = FALSE")
        self.assertIn("Invariant IssuedAsItIs is violated", out)
        self.assertEqual(steps[-3:], ["Check", "Revise", "Issue"])


class TlcPin(unittest.TestCase):
    def test_the_model_check_and_the_source_record_pin_the_same_jar(self):
        rows = [line for line in (HERE.parent / "SOURCES.md").read_text(encoding="utf-8").splitlines()
                if line.startswith("| TLC,")]
        self.assertEqual(len(rows), 1, "SOURCES.md needs exactly one TLC row")
        self.assertEqual(re.findall(r"sha256 `([0-9a-f]{64})`", rows[0]), [TLC_SHA256])


if __name__ == "__main__":
    unittest.main()
