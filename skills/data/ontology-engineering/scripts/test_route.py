"""Tests for route.py and request.py: route a request to one entry point without widening anyone's authority.

Run: uv run --no-project --python=">=3.11" python -m unittest test_route
"""
import contextlib
import copy
import io
import itertools
import json
import socket
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path, PureWindowsPath
from unittest import mock

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import request  # noqa: E402
import resume  # noqa: E402

SHA = "a" * 64


def toml_value(value):
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, list):
        return "[" + ", ".join(toml_value(v) for v in value) + "]"
    return json.dumps(value, ensure_ascii=False)


def to_toml(data):
    lines = [f"{k} = {toml_value(v)}" for k, v in data.items() if not isinstance(v, (dict, list))
             or (isinstance(v, list) and not (v and isinstance(v[0], dict)))]
    for key, value in data.items():
        if isinstance(value, dict):
            lines += ["", f"[{key}]"] + [f"{k} = {toml_value(v)}" for k, v in value.items()]
        elif isinstance(value, list) and value and isinstance(value[0], dict):
            for row in value:
                lines += ["", f"[[{key}]]"] + [f"{k} = {toml_value(v)}" for k, v in row.items()]
    return "\n".join(lines) + "\n"


def run(argv, serving=None):
    out = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
        code = request.main(argv, serving=serving)
    return code, out.getvalue()


def grant(action, by="lead"):
    return {"action": action, "granted_by": by}


class RouteCase(unittest.TestCase):
    """A roster with a steward who may grant anything and a lead who may grant the everyday actions, and a host
    with the validation, ontology and change skills, CrossHair and grill-with-docs, but no pstack workflows."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)
        self.request = {
            "request": "ontology-request/1", "id": "REQ-1", "kind": "review", "caller": "reviewer",
            "owner": "steward", "purpose": "Check the loans release answers CQ1 exactly",
            "scope": ["release/loans.ttl"],
            "target": [{"path": "release/loans.ttl", "sha256": SHA}],
            "grant": [grant("read"), grant("test")],
        }
        self.roster = {
            "authority": "ontology-authority/1",
            "holder": [{"who": "steward", "may_grant": list(request.ACTIONS)},
                       {"who": "lead", "may_grant": ["read", "extract", "draft", "test"]}],
        }
        self.tools = {
            "tools": "ontology-tools/1",
            "skill": [{"name": "ontology", "version": "fc6ae5f"},
                      {"name": "ontology-validation", "version": "fc6ae5f"},
                      {"name": "ontology-change", "version": "fc6ae5f"}],
            "checker": [{"name": "crosshair", "version": "0.0.118"}],
            "companion": [{"name": "grill-with-docs", "version": "6634aff"}],
        }

    def write(self):
        paths = []
        for name, data in (("request.toml", self.request), ("authority.toml", self.roster),
                           ("tools.toml", self.tools)):
            (self.dir / name).write_text(to_toml(data), encoding="utf-8", newline="\n")
            paths.append(str(self.dir / name))
        return paths

    def route(self, serving=None, extra=()):
        req, roster, tools = self.write()
        code, out = run([req, "--authority", roster, "--tools", tools, "--json", *extra], serving=serving)
        return code, (json.loads(out) if code != 2 else out)

    def stopped(self, needle):
        code, report = self.route()
        self.assertEqual(code, 1, report)
        self.assertEqual(report["status"], "stopped")
        self.assertEqual(report["allowed"], [])
        self.assertTrue(any(needle in stop for stop in report["stops"]), report["stops"])
        return report


class Entry(RouteCase):
    def test_a_read_only_review_routes_to_validation_and_allows_only_reading_and_testing(self):
        code, report = self.route()
        self.assertEqual(code, 0, report)
        self.assertEqual(report["status"], "ready")
        self.assertEqual(report["entry"]["skill"], "ontology-validation")
        self.assertEqual(report["entry"]["version"], "fc6ae5f")
        self.assertEqual(report["allowed"], ["read", "test"])
        self.assertEqual(report["stops"], [])
        for key in ("owner", "scope", "risk", "prerequisites"):
            self.assertTrue(report[key], key)

    def test_each_kind_of_request_has_its_own_entry_point(self):
        self.tools["skill"] += [{"name": "ontology-discovery", "version": "1"},
                                {"name": "ontology-lifecycle", "version": "1"}]
        needs = {"new-work": ["read", "extract", "draft"], "review": ["read", "test"],
                 "change": ["read", "draft", "test"], "incident": ["read", "test", "contain"]}
        entries = {}
        for kind, actions in needs.items():
            with self.subTest(kind):
                self.request["kind"] = kind
                self.request["grant"] = [grant(a, "steward") for a in actions]
                code, report = self.route()
                self.assertEqual(code, 0, report)
                self.assertEqual(report["allowed"], sorted(actions))
                entries[kind] = report["entry"]["skill"]
        self.assertEqual(entries, {"new-work": "ontology-discovery", "review": "ontology-validation",
                                   "change": "ontology-change", "incident": "ontology-lifecycle"})

    def test_new_work_falls_back_to_the_ontology_skill_when_discovery_is_not_installed(self):
        self.request["kind"] = "new-work"
        self.request["grant"] = [grant("read"), grant("extract"), grant("draft")]
        code, report = self.route()
        self.assertEqual(code, 0, report)
        self.assertEqual(report["entry"]["skill"], "ontology")

    def test_a_missing_skill_blocks_its_own_route_and_no_other(self):
        self.request["kind"] = "incident"
        self.request["grant"] = [grant("read"), grant("test"), grant("contain", "steward")]
        self.stopped("ontology-lifecycle")
        self.request["kind"] = "review"
        self.request["grant"] = [grant("read"), grant("test")]
        self.assertEqual(self.route()[0], 0)

    def test_a_route_names_the_versions_and_inputs_it_was_decided_on(self):
        code, report = self.route()
        for name in ("request", "authority", "tools"):
            self.assertRegex(report["inputs"][name], r"^[0-9a-f]{64}$")
        self.assertEqual(report["request"], "REQ-1")


class Templates(unittest.TestCase):
    def test_the_templates_route_a_ready_review(self):
        folder = HERE.parent / "templates"
        code, out = run([str(folder / "request.toml"), "--authority", str(folder / "authority.toml"), "--tools",
                         str(folder / "tools.toml")])
        self.assertEqual(code, 0, out)
        self.assertIn("ENTRY ontology-validation", out)


class Authority(RouteCase):
    def test_a_review_never_allows_an_edit_a_release_or_a_deployment_even_when_granted(self):
        for action in ("draft", "release", "deploy", "approve", "propose-change"):
            with self.subTest(action):
                self.request["actions"] = ["read", "test", action]
                self.request["grant"] = [grant("read"), grant("test"), grant(action, "steward")]
                self.stopped(f"a review never allows {action}")

    def test_drafting_permission_never_grants_approval(self):
        self.request["kind"] = "change"
        self.request["actions"] = ["read", "draft", "test", "approve"]
        self.request["grant"] = [grant("read"), grant("draft"), grant("test")]
        self.stopped("missing authority: approve")
        del self.request["actions"]
        code, report = self.route()
        self.assertEqual(code, 0, report)
        self.assertNotIn("approve", report["allowed"])
        self.assertNotIn("release", report["allowed"])

    def test_a_grant_from_someone_outside_the_roster_is_unknown_authority(self):
        self.request["grant"].append(grant("read", "mallory"))
        self.stopped("unknown authority: mallory")

    def test_a_grant_its_giver_may_not_give_is_unknown_authority(self):
        self.request["kind"] = "change"
        self.request["actions"] = ["read", "draft", "test", "approve"]
        self.request["grant"] = [grant("read"), grant("draft"), grant("test"), grant("approve", "lead")]
        self.stopped("lead may not grant approve")

    def test_an_approval_granted_by_the_steward_is_allowed_on_a_change(self):
        self.request["kind"] = "change"
        self.request["actions"] = ["read", "draft", "test", "approve"]
        self.request["grant"] = [grant("read"), grant("draft"), grant("test"), grant("approve", "steward")]
        code, report = self.route()
        self.assertEqual(code, 0, report)
        self.assertIn("approve", report["allowed"])

    def test_an_install_or_network_fetch_needs_its_own_grant(self):
        for action in ("install", "network"):
            with self.subTest(action):
                self.request["actions"] = ["read", "test", action]
                self.request["grant"] = [grant("read"), grant("test")]
                self.stopped(f"missing authority: {action}")

    def test_new_work_may_search_public_vocabularies_without_a_grant(self):
        """The search is a standing permission of new work only. It is no action, so it adds none and needs none."""
        self.request["kind"] = "new-work"
        self.request["grant"] = [grant("read"), grant("extract"), grant("draft")]
        code, report = self.route()
        self.assertEqual(code, 0, report)
        self.assertEqual(report["allowed"], ["draft", "extract", "read"])
        # word for word, because each word widens or narrows what the owner allowed
        self.assertEqual(report["standing"], [
            "search public vocabularies online, and read the definitions and licences they publish. Send only the "
            "general term, never text from a source or a name that a source restricts. If the owner said to stay "
            "offline, record each search as not run"])
        req, roster, tools = self.write()
        self.assertIn(f"STANDING {report['standing'][0]}\n", run([req, "--authority", roster, "--tools", tools])[1])
        self.request["actions"] = ["network"]
        self.assertEqual(self.stopped("missing authority: network")["standing"], [])
        req, roster, tools = self.write()
        code, out = run([req, "--authority", roster, "--tools", tools])
        self.assertEqual((code, "STOP missing authority: network\n" in out), (1, True), out)
        self.assertNotIn("STANDING", out)
        self.assertNotIn("vocabular", out)

    def test_no_other_kind_has_a_standing_permission(self):
        for kind in ("review", "change", "incident"):
            with self.subTest(kind):
                self.request["kind"] = kind
                self.request["grant"] = [grant(a) for a in request.NEEDS[kind] if a != "contain"]
                self.request["grant"] += [grant("contain", "steward")] if kind == "incident" else []
                self.tools["skill"] = [{"name": s, "version": "1"} for s in ("ontology-validation", "ontology-change", "ontology-lifecycle")]
                code, report = self.route()
                self.assertEqual((code, report["standing"]), (0, []), report)
                req, roster, tools = self.write()
                code, out = run([req, "--authority", roster, "--tools", tools])
                self.assertEqual((code, "STANDING" in out, "vocabular" in out), (0, False, False), out)

    def test_a_missing_needed_action_stops_the_route(self):
        self.request["grant"] = [grant("read")]
        self.stopped("missing authority: test")


class NoAuthorityYet(RouteCase):
    """An intake before anyone has granted anything is valid: it stops, allows nothing and names what to ask for."""

    def setUp(self):
        super().setUp()
        self.request["kind"], self.request["grant"] = "new-work", []

    def nothing(self, *stops):
        code, report = self.route()
        self.assertEqual((code, report["status"], report["allowed"], report["standing"], report["stops"]),
                         (1, "stopped", [], [], list(stops)))
        self.assertEqual(self.route(serving="ontology-discovery"), (code, report))

    def test_no_grants_and_nobody_who_may_grant(self):
        self.roster["holder"] = []
        self.nothing("missing authority: read", "missing authority: extract", "missing authority: draft")
        self.request["target"].append({"path": "b.md", "sha256": SHA})
        self.nothing("missing authority: read", "missing authority: extract", "missing authority: draft")

    def test_no_grants_from_a_filled_roster(self):
        self.nothing("missing authority: read", "missing authority: extract", "missing authority: draft")

    def test_a_grant_while_the_roster_is_empty_is_unknown_authority(self):
        self.roster["holder"], self.request["grant"] = [], [grant("read")]
        self.nothing("unknown authority: lead is not in the authority roster (grants read)",
                     "missing authority: read", "missing authority: extract", "missing authority: draft")

    def test_a_roster_that_covers_part_of_the_work(self):
        self.roster["holder"] = [{"who": "lead", "may_grant": ["read"]}]
        self.request["grant"] = [grant("read")]
        self.nothing("missing authority: extract", "missing authority: draft")

    def test_the_file_a_person_writes_by_hand(self):
        """The templates say how to record it: the empty lists as they are written there."""
        _, _, tools = self.write()
        (self.dir / "r.toml").write_text(
            "request = 'ontology-request/1'\nid = 'R'\nkind = 'new-work'\ncaller = 'agent'\nowner = 'owner'\n"
            "purpose = 'Find the terms'\nscope = ['terms']\ngrant = []\n\n[[target]]\npath = 'a.md'\n"
            f"sha256 = '{SHA}'\n", encoding="utf-8", newline="\n")
        (self.dir / "a.toml").write_text("authority = 'ontology-authority/1'\nholder = []\n", encoding="utf-8", newline="\n")
        code, out = run([str(self.dir / "r.toml"), "--authority", str(self.dir / "a.toml"), "--tools", tools])
        self.assertEqual(code, 1, out)
        self.assertIn("ALLOWED nothing\nSTOP missing authority: read\nSTOP missing authority: extract\n"
                      "STOP missing authority: draft\n", out)
        for name in ("request.toml", "authority.toml"):
            self.assertIn({"request.toml": "grant = []", "authority.toml": "holder = []"}[name],
                          (HERE.parent / "templates" / name).read_text(encoding="utf-8"))


class TwoSources(RouteCase):
    """New work on two sources with a steward each, who granted everything it needs."""

    NEED = ("read", "extract", "draft")

    def setUp(self):
        super().setUp()
        self.request["kind"] = "new-work"
        self.request["target"] = [{"path": p, "sha256": SHA} for p in ("a/terms.md", "b/terms.md")]
        self.roster["holder"] = [{"who": who, "may_grant": list(self.NEED), "targets": [folder]}
                                 for who, folder in (("steward-a", "a/"), ("steward-b", "b/"))]
        self.request["grant"] = self.give("steward-a", "a/terms.md") + self.give("steward-b", "b/terms.md")

    def give(self, who, *targets, actions=NEED):
        return [{**grant(a, who), "targets": list(targets)} for a in actions]


class Sources(TwoSources):
    """A route is ready only when every action is granted on every source."""

    def test_both_stewards_grant_everything(self):
        code, report = self.route()
        self.assertEqual((code, report["allowed"], report["stops"], report["notes"]), (0, ["draft", "extract", "read"], [], []))

    def test_one_person_grants_on_each_source_in_a_grant_of_its_own(self):
        del self.roster["holder"][0]["targets"]
        self.request["grant"] = self.give("steward-a", "a/terms.md") + self.give("steward-a", "b/terms.md")
        self.assertEqual(self.route()[0], 0)

    def test_one_steward_withholds(self):
        self.request["grant"] = self.give("steward-a", "a/terms.md") + self.give("steward-b", "b/terms.md", actions=["read"])
        code, report = self.route()
        self.assertEqual((code, report["allowed"], report["standing"]), (1, [], []))
        self.assertEqual(report["stops"], ["missing authority: extract on b/terms.md", "missing authority: draft on b/terms.md"])

    def test_one_steward_cannot_grant_on_the_source_of_the_other(self):
        self.request["grant"] = self.give("steward-a", "a/terms.md", "b/terms.md")
        self.assertIn("unknown authority: steward-a may not grant extract on b/terms.md", self.stopped("on b/terms.md")["stops"])

    def test_a_grant_that_names_no_source_is_not_read_as_all_of_them(self):
        self.request["grant"] = [grant(a, "steward-a") for a in self.NEED]
        self.stopped("grant 1 names no targets: say on which of the 2 targets steward-a grants read")
        for holder in self.roster["holder"]:
            del holder["targets"]
        self.assertEqual(len(self.stopped("grant 1 names no targets")["notes"]), 2)   # a stopped route says so too

    def test_a_request_from_before_the_rule_learns_what_changed(self):
        """The owner granted all three. The route asks for the targets, and does not say that authority is missing."""
        self.roster["holder"] = [{"who": "lead", "may_grant": list(self.NEED)}]
        self.request["grant"] = [grant(a) for a in self.NEED]
        report = self.stopped("grant 1 names no targets")
        self.assertEqual(report["stops"], [f"grant {i} names no targets: say on which of the 2 targets lead grants {a}"
                                           for i, a in enumerate(self.NEED, 1)])
        self.assertEqual(len(report["notes"]), 1)
        self.assertIn("since 26 December 2026", report["notes"][0])
        self.assertIn("targets = ['path', ...]", report["notes"][0])
        del self.request["grant"][2]            # draft: nobody granted it
        self.assertEqual(self.stopped("missing authority: draft")["stops"][-1], "missing authority: draft")
        self.request["grant"][0]["targets"] = ["a/terms.md"]      # read is named for one, and missing on the other
        self.assertEqual(self.route()[1]["stops"], [
            "grant 2 names no targets: say on which of the 2 targets lead grants extract",
            "missing authority: read on b/terms.md", "missing authority: draft"])
        for g in self.request["grant"]:
            g["targets"] = ["a/terms.md", "b/terms.md"]
        self.request["grant"].append({**grant("draft"), "targets": ["a/terms.md", "b/terms.md"]})
        self.assertEqual((self.route()[0], self.route()[1]["notes"], self.route()[1]["limits"]), (0, [], []))

    def test_a_request_split_by_source_with_the_roster_of_both(self):
        self.request["target"] = self.request["target"][1:]
        self.request["grant"] = [grant(a, "steward-a") for a in self.NEED]
        self.stopped("unknown authority: steward-a may not grant extract on b/terms.md")
        self.request["grant"] = [grant(a, "steward-b") for a in self.NEED]
        self.assertEqual(self.route()[0], 0)

    def test_a_holder_without_targets_is_named_when_the_roster_has_others(self):
        """The roster then lets this person grant on any source. Only its owner knows whether that is meant."""
        self.request["target"] = self.request["target"][1:]
        self.request["grant"] = [grant(a, "steward-a") for a in self.NEED]
        del self.roster["holder"][0]["targets"]
        code, report = self.route()
        self.assertEqual((code, len(report["notes"])), (0, 1))
        self.assertIn("steward-a may grant on every target", report["notes"][0])
        req, roster, tools = self.write()
        self.assertIn(f"NOTE {report['notes'][0]}\n", run([req, "--authority", roster, "--tools", tools])[1])
        self.roster["holder"][0]["targets"] = "all"       # the owner's answer, on record
        self.assertEqual((self.route()[0], self.route()[1]["notes"]), (0, []))
        del self.roster["holder"][0]["targets"], self.roster["holder"][1]
        self.assertEqual(self.route()[1]["notes"], [])

    def test_a_holder_covers_a_file_or_a_folder_and_not_a_name_that_starts_alike(self):
        for targets, good in ((["b/terms.md"], True), (["b/"], True), (["a/", "b/"], True), (["b"], False),
                              (["b/term"], False), (["b/terms.md/"], False), (["B/"], False)):
            with self.subTest(targets):
                self.roster["holder"][1]["targets"] = targets
                self.assertEqual(self.route()[0], 0 if good else 1)

    def test_an_optional_action_is_needed_on_every_source_too(self):
        """A paid model that reads a source needs the yes for that source."""
        self.roster["holder"][0]["may_grant"].append("paid-call")
        self.request["actions"] = ["paid-call"]
        self.request["grant"] += self.give("steward-a", "a/terms.md", actions=["paid-call"])
        self.stopped("missing authority: paid-call on b/terms.md")


class ClearOfTargets(TwoSources):
    """An action such as opening a web page touches no source. Its grant says so, and the route keeps every source out."""

    def setUp(self):
        super().setUp()
        self.roster["holder"].append({"who": "owner", "may_grant": list(request.OPTIONAL) + ["read"], "targets": "all"})
        self.request["actions"] = ["network"]
        self.request["grant"].append({**grant("network", "owner"), "targets": "none"})

    def test_it_is_allowed_with_a_limit_for_each_source(self):
        code, report = self.route()
        self.assertEqual((code, report["allowed"]), (0, ["draft", "extract", "network", "read"]))
        self.assertEqual(report["limits"], [{"action": "network", "without": ["a/terms.md", "b/terms.md"]}])
        req, roster, tools = self.write()
        out = run([req, "--authority", roster, "--tools", tools])[1]
        for path in ("a/terms.md", "b/terms.md"):
            self.assertIn(f"LIMIT network may use or send nothing from {path}\n", out)

    def test_every_optional_action_may_have_it_and_no_other(self):
        for name in request.ACTIONS:
            with self.subTest(name):
                self.request["actions"] = [name] if name in request.OPTIONAL else []
                self.request["grant"][-1]["action"] = name
                code, report = self.route()
                if name in request.OPTIONAL:
                    self.assertEqual((code, report["limits"][0]["action"]), (0, name))
                else:
                    self.assertEqual(code, 2)
                    self.assertIn("targets = 'none' fits only an action that can run without a target", report)

    def test_a_grant_on_one_source_lifts_the_limit_for_that_source_alone(self):
        self.request["grant"].append({**grant("network", "owner"), "targets": ["a/terms.md"]})
        self.assertEqual(self.route()[1]["limits"], [{"action": "network", "without": ["b/terms.md"]}])
        self.request["grant"].append({**grant("network", "owner"), "targets": ["b/terms.md"]})
        self.assertEqual((self.route()[0], self.route()[1]["limits"]), (0, []))

    def test_one_source_has_the_same_limit(self):
        self.request["target"] = self.request["target"][:1]
        self.request["grant"] = self.give("steward-a", "a/terms.md") + self.request["grant"][-1:]
        self.assertEqual(self.route()[1]["limits"], [{"action": "network", "without": ["a/terms.md"]}])

    def test_a_holder_limited_to_a_source_cannot_give_it(self):
        self.roster["holder"][0]["may_grant"].append("network")
        self.request["grant"][-1]["granted_by"] = "steward-a"
        report = self.stopped("unknown authority: steward-a may not grant network with targets = 'none'")
        self.assertEqual(report["limits"], [])

    def test_a_grant_without_targets_says_that_none_is_a_choice(self):
        del self.request["grant"][-1]["targets"]
        self.assertEqual(self.stopped("write targets = 'none'")["stops"],
                         ["grant 7 names no targets: say on which of the 2 targets owner grants network, or write "
                          "targets = 'none' if nothing from them goes into it"])

    def test_a_limited_holder_is_not_told_to_write_what_the_roster_forbids(self):
        self.roster["holder"][0]["may_grant"].append("network")
        self.request["grant"][-1] = grant("network", "steward-a")
        self.assertEqual(self.route()[1]["stops"], [
            "grant 7 names no targets: say on which of the 2 targets steward-a grants network",
            "missing authority: network on b/terms.md"])
        self.roster["holder"][0]["targets"] = ["c/"]
        stops = self.route()[1]["stops"]
        self.assertIn("unknown authority: steward-a may not grant network on any of the 2 targets", stops)
        self.assertIn("missing authority: network", stops)

    def test_with_one_source_a_grant_without_targets_covers_it(self):
        self.request["target"] = self.request["target"][:1]
        del self.request["grant"][-1]["targets"]
        self.request["grant"] = self.give("steward-a", "a/terms.md") + self.request["grant"][-1:]
        code, report = self.route()
        self.assertEqual((code, "network" in report["allowed"], report["limits"]), (0, True, []))

    def test_other_words_and_an_empty_list_are_refused(self):
        for value in ("None", "all", "", []):
            with self.subTest(value):
                self.request["grant"][-1]["targets"] = value
                self.assertEqual(self.route()[0], 2)


class Permission(unittest.TestCase):
    def test_every_set_of_up_to_three_actions(self):
        """For every kind and every set of up to three actions, each requested or not, granted or not, and
        granted by someone who may or may not grant it: an action is allowed only when it is requested, validly
        granted and permitted for the kind, and any stop allows nothing."""
        cases = 0
        for kind in request.KINDS:
            permitted = set(request.PERMITS[kind]) | set(request.OPTIONAL)
            for size in (1, 2, 3):
                for names in itertools.combinations(request.ACTIONS, size):
                    for flags in itertools.product((False, True), repeat=3 * size):
                        requested = [n for n, f in zip(names, flags[0::3]) if f]
                        granted = [n for n, f, v in zip(names, flags[1::3], flags[2::3]) if f and v]
                        refused = [n for n, f, v in zip(names, flags[1::3], flags[2::3]) if f and not v]
                        allowed, stops = request.decide(kind, requested, {"a": set(granted)}, refused)
                        cases += 1
                        ok = not refused and all(n in permitted and n in granted for n in requested)
                        self.assertEqual(allowed, sorted(requested) if ok else [], (kind, names, flags))
                        self.assertEqual(bool(stops), not ok)
        self.assertEqual(cases, 4 * (14 * 8 + 91 * 64 + 364 * 512))

    def test_every_pair_of_actions_on_two_targets(self):
        """For every kind and pair of actions, each requested or not and granted on neither, one or both of two
        targets: an action is allowed only when it is granted on both."""
        cases = 0
        for kind in request.KINDS:
            permitted = set(request.PERMITS[kind]) | set(request.OPTIONAL)
            for pair in itertools.combinations(request.ACTIONS, 2):
                for flags in itertools.product((False, True), repeat=6):
                    requested = [n for n, f in zip(pair, flags[0::3]) if f]
                    held = {t: {n for n, f in zip(pair, flags[i::3]) if f} for i, t in ((1, "a"), (2, "b"))}
                    allowed, stops = request.decide(kind, requested, held, [])
                    cases += 1
                    ok = all(n in permitted and n in held["a"] and n in held["b"] for n in requested)
                    self.assertEqual((allowed, bool(stops)), (sorted(requested) if ok else [], not ok), (kind, pair, flags))
        self.assertEqual(cases, 4 * 91 * 64)

    def test_every_action_granted_clear_of_two_targets(self):
        """For every kind and action, granted on neither, one or both of two targets and granted clear of them or not:
        a grant clear of the targets allows an optional action and no other."""
        for kind, name in itertools.product(request.KINDS, request.ACTIONS):
            for a, b, clear in itertools.product((False, True), repeat=3):
                held = {"a": {name} if a else set(), "b": {name} if b else set()}
                allowed, stops = request.decide(kind, [name], held, [], {name} if clear else set())
                ok = name in request.PERMITS[kind] + request.OPTIONAL and (a and b or clear and name in request.OPTIONAL)
                self.assertEqual((allowed, bool(stops)), ([name] if ok else [], not ok), (kind, name, a, b, clear))
                self.assertEqual(request.decide(kind, [name], held, ["refused"], {name})[0], [])

    def test_no_target_allows_nothing(self):
        self.assertEqual(request.decide("review", ["read"], {}, []), ([], ["missing authority: read"]))


class Companions(RouteCase):
    def test_a_focused_interview_offers_grill_with_docs_with_the_same_permissions(self):
        direct = self.route()[1]
        self.request["interview"] = {"wanted": True, "decisions_span_sessions": False,
                                     "decisions_have_dependencies": False}
        code, report = self.route()
        self.assertEqual(code, 0, report)
        offer = report["interview"]
        self.assertEqual(offer["companion"], "grill-with-docs")
        self.assertTrue(offer["available"])
        self.assertIn("ask", offer["consent"])
        self.assertTrue(offer["why"])
        self.assertEqual(report["allowed"], direct["allowed"])

    def test_decisions_across_sessions_offer_wayfinder_or_a_manual_record_when_it_is_missing(self):
        for field in ("decisions_span_sessions", "decisions_have_dependencies"):
            with self.subTest(field):
                self.request["interview"] = {"wanted": True, "decisions_span_sessions": False,
                                             "decisions_have_dependencies": False, field: True}
                code, report = self.route()
                offer = report["interview"]
                self.assertEqual(offer["companion"], "wayfinder")
                self.assertFalse(offer["available"])
                self.assertIn("not installed", offer["limitation"])
                self.assertIn("interview-record", offer["fallback"])
                self.assertEqual(code, 0, report)   # discovery and validation go on without the companion

    def test_offers_never_add_an_action(self):
        self.request["interview"] = {"wanted": True, "decisions_span_sessions": True,
                                     "decisions_have_dependencies": True}
        self.request["property"] = [{"id": "P1", "kind": "race"}]
        code, report = self.route()
        self.assertEqual(report["allowed"], ["read", "test"])


class Verification(RouteCase):
    def property_route(self, prop):
        self.request["property"] = [dict(prop, id="P1")]
        code, report = self.route()
        self.assertEqual(code, 0, report)
        return report["verification"][0]

    def test_a_pure_function_goes_to_crosshair(self):
        claim = self.property_route({"kind": "pure-function"})
        self.assertEqual(claim["verifier"], "crosshair")
        self.assertEqual(claim["claim"], "can run")
        for key in ("why", "assumptions", "authority"):
            self.assertTrue(claim[key], key)

    def test_a_race_goes_to_a_state_model_and_a_missing_checker_blocks_the_claim(self):
        claim = self.property_route({"kind": "race"})
        self.assertEqual(claim["verifier"], "tlc")
        self.assertEqual(claim["claim"], "blocked")
        self.assertIn("not a formal pass", claim["reason"])

    def test_a_theorem_goes_to_a_proof_assistant_only_when_warranted(self):
        claim = self.property_route({"kind": "theorem", "general_proof_warranted": False})
        self.assertEqual(claim["verifier"], "crosshair")
        claim = self.property_route({"kind": "theorem", "general_proof_warranted": True})
        self.assertEqual(claim["verifier"], "lean")
        self.assertEqual(claim["claim"], "blocked")

    def test_a_checker_needs_test_authority_to_run(self):
        self.request["kind"] = "new-work"
        self.request["grant"] = [grant("read"), grant("extract"), grant("draft")]
        claim = self.property_route({"kind": "pure-function"})
        self.assertEqual(claim["claim"], "blocked")
        self.assertIn("test", claim["reason"])

    def test_pstack_workflows_are_offered_by_name_and_never_invoked(self):
        claim = self.property_route({"kind": "race"})
        names = {offer["workflow"] for offer in claim["offers"]}
        self.assertIn("statechart", names)
        for offer in claim["offers"]:
            self.assertIn("ask", offer["consent"])
            self.assertFalse(offer["available"])   # pstack is absent on this host


class Specialist(RouteCase):
    def test_the_specialist_and_the_coordinator_give_the_same_route_for_a_review(self):
        self.request["property"] = [{"id": "P1", "kind": "pure-function"}]
        self.request["interview"] = {"wanted": True, "decisions_span_sessions": False,
                                     "decisions_have_dependencies": False}
        self.assertEqual(self.route(), self.route(serving="ontology-validation"))

    def test_the_specialist_and_the_coordinator_stop_for_the_same_reason(self):
        self.request["grant"].append(grant("read", "mallory"))
        self.assertEqual(self.route(), self.route(serving="ontology-validation"))

    def test_a_specialist_sends_a_request_it_does_not_serve_back_to_the_coordinator(self):
        self.request["kind"] = "change"
        self.request["grant"] = [grant("read"), grant("draft"), grant("test")]
        code, report = self.route(serving="ontology-validation")
        self.assertEqual(code, 1, report)
        self.assertTrue(any("route.py" in stop for stop in report["stops"]), report["stops"])


class InvalidInput(RouteCase):
    def test_malformed_packets_are_refused_by_both_paths_with_the_same_message(self):
        cases = {
            "wrong version": lambda r: r.update(request="ontology-request/2"),
            "unknown kind": lambda r: r.update(kind="deploy"),
            "unknown key": lambda r: r.update(color="blue"),
            "missing owner": lambda r: r.pop("owner"),
            "unknown action": lambda r: r["grant"].append(grant("teleport")),
            "action not a string": lambda r: r["grant"].append({"action": 3, "granted_by": "lead"}),
            "bad digest": lambda r: r["target"][0].update(sha256="xyz"),
            "climbing path": lambda r: r["target"][0].update(path="../secret.ttl"),
            "path in a drive's current folder": lambda r: r["target"][0].update(path="C:files/a.md"),
            "path from a drive's root": lambda r: r["target"][0].update(path="C:/files/a.md"),
            "a colon in the first part": lambda r: r["target"][0].update(path="notes:1.md"),
            "absolute path": lambda r: r["target"][0].update(path="/etc/passwd"),
            "two-line purpose": lambda r: r.update(purpose="one\ntwo"),
            "a C1 control in the purpose": lambda r: r.update(purpose="one\x9btwo"),
            "a file pinned twice": lambda r: r["target"].append({"path": "release/loans.ttl", "sha256": "b" * 64}),
            "a line separator in a scope entry": lambda r: r.update(scope=["one\u2028two"]),
            "empty id": lambda r: r.update(id=""),
            "no grant field": lambda r: r.pop("grant"),
            "a grant for a file that is no target": lambda r: r["grant"][0].update(targets=["release/other.ttl"]),
            "a grant for a folder": lambda r: r["grant"][0].update(targets=["release/"]),
            "a grant given twice": lambda r: r["grant"].append(dict(r["grant"][0])),
            "a grant for no target": lambda r: r["grant"][0].update(targets=[]),
            "a grant that names a target twice": lambda r: r["grant"][0].update(targets=["release/loans.ttl"] * 2),
            "no target": lambda r: r.pop("target"),
            "unknown property kind": lambda r: r.update(property=[{"id": "P1", "kind": "vibe"}]),
            "warrant on a race": lambda r: r.update(
                property=[{"id": "P1", "kind": "race", "general_proof_warranted": True}]),
            "duplicate property": lambda r: r.update(
                property=[{"id": "P1", "kind": "race"}, {"id": "P1", "kind": "race"}]),
            "interview not a table": lambda r: r.update(interview=True),
            "actions not a list": lambda r: r.update(actions="read"),
            "duplicate action": lambda r: r.update(actions=["read", "read"]),
        }
        base = copy.deepcopy(self.request)
        for name, change in cases.items():
            with self.subTest(name):
                self.request = copy.deepcopy(base)
                change(self.request)
                coordinator = self.route()
                specialist = self.route(serving="ontology-validation")
                self.assertEqual(coordinator[0], 2, coordinator[1])
                self.assertEqual(coordinator, specialist)
                self.assertIn("ERROR", coordinator[1])

    def test_a_target_path_is_read_the_same_way_as_in_a_project_record(self):
        """A project record (resume.py) and a request name the same files, so they agree on roots, drives,
        backslashes and dots, whatever the host."""
        for path, good in (("files/a.md", True), ("a.md", True), ("files/a:b.md", True), ("C:/files/a.md", False),
                           ("C:files/a.md", False), ("c:a.md", False), ("notes:1.md", False), ("/files/a.md", False),
                           ("//host/share/a.md", False), ("files\\a.md", False), ("../a.md", False), ("./a.md", False)):
            for module, check in ((request, request.plain_path), (resume, resume.safe_path)):
                with self.subTest(path, module=module.__name__):
                    if good:
                        self.assertEqual(check(path, "the path"), path)
                    else:
                        with self.assertRaises(module.Invalid):
                            check(path, "the path")

    def test_every_short_path_gets_the_answer_that_a_project_record_gives(self):
        """All 9,330 paths of one to five of these characters. An accepted path has no root or drive on Windows."""
        def accepts(module, check, path):
            try:
                return check(path, "the path") == path
            except module.Invalid:
                return False

        found = {True: 0, False: 0}
        for size in range(1, 6):
            for path in map("".join, itertools.product("aC:/.\\", repeat=size)):
                good = accepts(request, request.plain_path, path)
                found[good] += 1
                self.assertEqual(good, accepts(resume, resume.safe_path, path), path)
                self.assertFalse(good and PureWindowsPath(path).anchor, path)
        self.assertEqual(sum(found.values()), 9330)
        self.assertGreater(found[True], 100)

    def test_a_malformed_roster_or_tools_profile_is_refused(self):
        cases = {
            "roster version": lambda: self.roster.update(authority="x"),
            "roster unknown action": lambda: self.roster["holder"][1]["may_grant"].append("teleport"),
            "roster duplicate holder": lambda: self.roster["holder"].append(dict(self.roster["holder"][1])),
            "roster without a holder field": lambda: self.roster.pop("holder"),
            "holder of no target": lambda: self.roster["holder"][1].update(targets=[]),
            "holder of some text": lambda: self.roster["holder"][1].update(targets="every"),
            "holder of a climbing path": lambda: self.roster["holder"][1].update(targets=["../"]),
            "holder of the whole disk": lambda: self.roster["holder"][1].update(targets=["/"]),
            "tools version": lambda: self.tools.update(tools="x"),
            "tools unknown section": lambda: self.tools.update(gadget=[{"name": "x", "version": "1"}]),
            "tools duplicate skill": lambda: self.tools["skill"].append(dict(self.tools["skill"][0])),
        }
        roster, tools = copy.deepcopy(self.roster), copy.deepcopy(self.tools)
        for name, change in cases.items():
            with self.subTest(name):
                self.roster, self.tools = copy.deepcopy(roster), copy.deepcopy(tools)
                change()
                self.assertEqual(self.route()[0], 2)

    def test_a_file_that_is_not_toml_is_refused(self):
        req, roster, tools = self.write()
        Path(req).write_bytes(b"\xff\xfe not toml")
        code, out = run([req, "--authority", roster, "--tools", tools])
        self.assertEqual(code, 2, out)
        self.assertIn("ERROR", out)

    def test_an_integer_too_long_to_read_is_refused(self):
        req, roster, tools = self.write()
        Path(req).write_text(Path(req).read_text(encoding="utf-8").replace('id = "REQ-1"', "id = " + "9" * 5000), encoding="utf-8", newline="\n")
        code, out = run([req, "--authority", roster, "--tools", tools])
        self.assertEqual(code, 2, out)
        self.assertIn("ERROR cannot read the request", out)

    def test_a_missing_file_is_refused(self):
        req, roster, tools = self.write()
        code, out = run([req, "--authority", str(self.dir / "absent.toml"), "--tools", tools])
        self.assertEqual(code, 2, out)


class Conduct(RouteCase):
    def test_routing_opens_no_network_connection_and_writes_no_file(self):
        req, roster, tools = self.write()
        before = sorted(p.name for p in self.dir.iterdir())
        with mock.patch.object(socket, "socket", side_effect=AssertionError("network")), \
                mock.patch.object(socket, "create_connection", side_effect=AssertionError("network")):
            code, out = run([req, "--authority", roster, "--tools", tools])
        self.assertEqual(code, 0, out)
        self.assertEqual(sorted(p.name for p in self.dir.iterdir()), before)

    def test_the_console_report_names_the_entry_the_allowed_actions_and_each_stop(self):
        req, roster, tools = self.write()
        code, out = run([req, "--authority", roster, "--tools", tools])
        self.assertIn("ROUTE REQ-1 review ready", out)
        self.assertIn("ENTRY ontology-validation fc6ae5f", out)
        self.assertIn("ALLOWED read test", out)
        self.request["grant"] = [grant("read")]
        req, roster, tools = self.write()
        code, out = run([req, "--authority", roster, "--tools", tools])
        self.assertEqual(code, 1)
        self.assertIn("STOP missing authority: test", out)

    def test_route_py_runs_as_a_script_from_any_folder(self):
        req, roster, tools = self.write()
        result = subprocess.run([sys.executable, str(HERE / "route.py"), req, "--authority", roster,
                                 "--tools", tools, "--json"], cwd=self.dir, capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["entry"]["skill"], "ontology-validation")


def one_action(kind: int, index: int, requested: bool, granted: bool, valid: bool) -> bool:
    """Whether request.decide allows one action for a kind: the action may be requested, granted, and granted by
    someone who may grant it. Permission.test_every_set_of_up_to_three_actions covers how actions combine."""
    name = request.ACTIONS[index]
    allowed, _stops = request.decide(request.KINDS[kind], [name] if requested else [],
                                     {"a": {name} if granted and valid else set()},
                                     [] if valid or not granted else [f"unknown authority for {name}"])
    return name in allowed


# Bounded symbolic checks of one_action, one kind each so that each condition stays well inside CrossHair's
# per-condition time limit on a slow runner. Together they cover every kind and every action.

def new_work_never_widens(index: int, requested: bool, granted: bool, valid: bool) -> bool:
    """
    pre: 0 <= index < 14
    post: not __return__ or (requested and granted and valid)
    post: not __return__ or request.ACTIONS[index] in request.PERMITS["new-work"] + request.OPTIONAL
    post: __return__ or not (requested and granted and valid and request.ACTIONS[index] in request.PERMITS["new-work"] + request.OPTIONAL)
    """
    return one_action(0, index, requested, granted, valid)


def review_never_widens(index: int, requested: bool, granted: bool, valid: bool) -> bool:
    """
    pre: 0 <= index < 14
    post: not __return__ or (requested and granted and valid)
    post: not __return__ or request.ACTIONS[index] in request.PERMITS["review"] + request.OPTIONAL
    post: __return__ or not (requested and granted and valid and request.ACTIONS[index] in request.PERMITS["review"] + request.OPTIONAL)
    """
    return one_action(1, index, requested, granted, valid)


def change_never_widens(index: int, requested: bool, granted: bool, valid: bool) -> bool:
    """
    pre: 0 <= index < 14
    post: not __return__ or (requested and granted and valid)
    post: not __return__ or request.ACTIONS[index] in request.PERMITS["change"] + request.OPTIONAL
    post: __return__ or not (requested and granted and valid and request.ACTIONS[index] in request.PERMITS["change"] + request.OPTIONAL)
    """
    return one_action(2, index, requested, granted, valid)


def incident_never_widens(index: int, requested: bool, granted: bool, valid: bool) -> bool:
    """
    pre: 0 <= index < 14
    post: not __return__ or (requested and granted and valid)
    post: not __return__ or request.ACTIONS[index] in request.PERMITS["incident"] + request.OPTIONAL
    post: __return__ or not (requested and granted and valid and request.ACTIONS[index] in request.PERMITS["incident"] + request.OPTIONAL)
    """
    return one_action(3, index, requested, granted, valid)


def each_target_needs_its_own_grant(kind: int, index: int, first: bool, second: bool) -> bool:
    """
    pre: 0 <= kind < 4
    pre: 0 <= index < 14
    post: __return__ == (first and second and request.ACTIONS[index] in request.PERMITS[request.KINDS[kind]] + request.OPTIONAL)
    """
    name = request.ACTIONS[index]
    held = {"a": {name} if first else set(), "b": {name} if second else set()}
    return name in request.decide(request.KINDS[kind], [name], held, [])[0]


def only_an_optional_action_runs_clear_of_the_targets(kind: int, index: int, first: bool, second: bool) -> bool:
    """
    pre: 0 <= kind < 4
    pre: 0 <= index < 14
    post: __return__ == (request.ACTIONS[index] in request.OPTIONAL or (first and second and request.ACTIONS[index] in request.PERMITS[request.KINDS[kind]]))
    """
    name = request.ACTIONS[index]
    held = {"a": {name} if first else set(), "b": {name} if second else set()}
    return name in request.decide(request.KINDS[kind], [name], held, [], {name})[0]


class Contracts(unittest.TestCase):
    def test_the_contracts_name_every_kind_in_order(self):
        self.assertEqual(request.KINDS, ("new-work", "review", "change", "incident"))
        self.assertEqual(len(request.ACTIONS), 14)


if __name__ == "__main__":
    unittest.main()
