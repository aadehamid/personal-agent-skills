"""Tests for impact.py, on the bakery of the templates: a bread module, a shop module that requires it, and a till."""

import contextlib
import hashlib
import io
import json
import os
from datetime import date
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

import impact

TEMPLATES = Path(__file__).resolve().parents[1] / "templates"
DAY = date(2026, 12, 22)
B = "https://id.example.org/bakery/"
PREFIXES = f"""@prefix b: <{B}> .
@prefix owl: <http://www.w3.org/2002/07/owl#> .
@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .
@prefix skos: <http://www.w3.org/2004/02/skos/core#> .
@prefix dcterms: <http://purl.org/dc/terms/> .
@prefix sh: <http://www.w3.org/ns/shacl#> .
"""


def field(name, text="A field."):
    return (
        f'b:{name} a owl:DatatypeProperty ; rdfs:label "{name}"@en ; skos:definition "{text}"@en ; '
        "rdfs:domain b:Loaf .\n"
    )


BREAD = (
    'b:Loaf a owl:Class ; rdfs:label "Loaf"@en ; skos:definition "One baked loaf."@en .\n'
    + field("weight")
    + field("price")
)
SHOP = 'b:Order a owl:Class ; rdfs:label "Order"@en ; skos:definition "An order for loaves."@en .\n'
SHAPES = "b:LoafShape a sh:NodeShape ; sh:targetClass b:Loaf ; sh:property [ sh:path b:price ; sh:minCount 1 ] .\n"
STRICTER = SHAPES + "b:LoafShape sh:property [ sh:path b:weight ; sh:minCount 1 ] .\n"
CQ1 = f"""contract = 'answer-set/1'
question = 'CQ1'
query = 'cq1.rq'
variables = ['field']
expected = [['<{B}weight>'], ['<{B}price>']]
multiplicity = 'multiset'
order = 'any'
comparison = 'rdf-term'
graph_scope = 'default'
inference = 'none'
basis = 'The till owner, 1 December 2026.'
"""
QUERY = "PREFIX b: <%s> PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>\n" % B
BY_LABEL = QUERY + "SELECT ?field WHERE { VALUES ?field { b:weight b:price } ?field rdfs:label ?label }"


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def consumer_rule(reached: bool, broken: bool, gaps: bool) -> str:
    """
    post: (__return__ == "breaks") == broken
    post: __return__ != "kept" or (reached and not broken and not gaps)
    post: __return__ != "apart" or not (reached or broken or gaps)
    post: __return__ in ("breaks", "unknown", "kept", "apart")
    """
    return impact.consumer_state(reached, broken, gaps)


def class_rule(proposed: int, structure: int, meaning_kept: bool, broken: bool, unsettled: bool) -> int:
    """
    pre: 0 <= proposed <= 2 and 0 <= structure <= 2
    post: __return__ >= proposed and __return__ >= structure
    post: __return__ == 2 or not (broken or unsettled or not meaning_kept)
    post: __return__ in (proposed, structure, 2)
    post: __return__ != 2 or broken or unsettled or not meaning_kept or 2 in (proposed, structure)
    """
    return impact.needed_class(proposed, structure, meaning_kept, impact.verdict(broken, unsettled))


# Headers that no package may have, each with what is said about it. Rules 1 and 14 of release.md, ontology skill.
OWN = f'<{B}bread> a owl:Ontology ; owl:versionIRI <{B}bread/1.0.0> ; owl:versionInfo "1.0.0" .\n'
NOT_NAMED = "does not give this version, and no other, as owl:versionInfo in its header"
BAD_HEADERS = (
    ("", "describes 0 ontologies in bread.ttl"),
    (OWN + "b:other a owl:Ontology .\n", "describes 2 ontologies in bread.ttl"),
    (OWN.replace(f"owl:versionIRI <{B}bread/1.0.0> ; ", ""), "has 0 version IRIs in its header"),
    (OWN + f"<{B}bread> owl:versionIRI b:other .\n", "has 2 version IRIs in its header"),
    (OWN.replace(' ; owl:versionInfo "1.0.0"', ""), NOT_NAMED),
    (OWN.replace(f"<{B}bread/1.0.0>", f'"{B}bread/1.0.0"'), "has 0 version IRIs in its header"),
    (OWN.replace("1.0.0", "2.0.0"), NOT_NAMED),
    (OWN + f'<{B}bread> owl:versionInfo "2.0.0" .\n', NOT_NAMED),
)


class Bakery(unittest.TestCase):
    """The templates as a working project. The change adds one field to the bread module."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name).resolve()
        shutil.copytree(TEMPLATES / "register", self.home / "register")
        for name in ("assessment.toml", "questions.toml"):
            shutil.copy(TEMPLATES / name, self.home / name)
        self.write("contracts/cq1.toml", CQ1)
        self.query(QUERY + "SELECT ?field WHERE { ?field rdfs:domain b:Loaf }")
        self.package("releases", "bread", "1.0.0", BREAD)
        self.package("trial", "bread", "1.0.0", BREAD)
        self.trial(BREAD + field("allergen"), "1.1.0-rc.1")

    def write(self, name, text):
        path = self.home / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8", newline="\n")
        return path

    def query(self, text):
        self.write("contracts/cq1.rq", text)

    def edit(self, name, *pairs):
        path = self.home / name
        text = path.read_text(encoding="utf-8")
        for old, new in pairs:
            self.assertIn(old, text)
            text = text.replace(old, new)
        path.write_text(text, encoding="utf-8", newline="\n")

    def package(self, releases, module, version, body, shapes="", needs=None, header=None, top=None):
        """header: other requirements than the manifest has. top: the whole header as Turtle."""
        folder = self.home / releases / module / version
        shutil.rmtree(folder, ignore_errors=True)
        asks = (
            "".join(f" ; dcterms:requires <{B}{m}/{v}>" for m, v in (needs if header is None else header or {}).items())
            if needs or header
            else ""
        )
        self.write(
            f"{releases}/{module}/{version}/{module}.ttl",
            PREFIXES
            + (
                f"<{B}{module}> a owl:Ontology ; "
                f'owl:versionIRI <{B}{module}/{version}> ; owl:versionInfo "{version}"{asks} .\n'
                if top is None
                else top
            )
            + body,
        )
        self.write(f"{releases}/{module}/{version}/shapes.ttl", PREFIXES + shapes)
        self.write(
            f"{releases}/{module}/{version}/manifest.json",
            json.dumps(
                {"files": {n: sha(folder / n) for n in (f"{module}.ttl", "shapes.ttl")}, "depends_on": needs or {}}
            ),
        )
        return folder

    def trial(self, body, version, shapes=""):
        """Make another trial candidate, and pin both sides again."""
        self.package("trial", "bread", version, body, shapes)
        self.pins(
            f'packages.bread = {{ version = "{version}"', baseline=("bread", "1.0.0"), candidate=("bread", version)
        )

    def pins(self, *_, **sides):
        out, side = [], None
        for line in (self.home / "assessment.toml").read_text(encoding="utf-8").splitlines():
            side = line.strip("[]") if line.startswith("[") else side
            if line.startswith("packages."):
                chosen = sides[side]
                pairs = [chosen] if isinstance(chosen[0], str) else chosen
                if out[-1].startswith("packages."):
                    continue
                folder = {"baseline": "releases", "candidate": "trial"}[side]
                out.extend(
                    f'packages.{m} = {{ version = "{v}", manifest = '
                    f'"{sha(self.home / folder / m / v / "manifest.json")}" }}'
                    for m, v in pairs
                )
            else:
                out.append(line)
        (self.home / "assessment.toml").write_text("\n".join(out) + "\n", encoding="utf-8", newline="\n")

    def assess(self, as_of=DAY):
        return impact.assess(self.home / "assessment.toml", as_of)

    def till(self, report):
        return next(c for c in report["consumers"] if c["id"] == "till")

    def assertOpen(self, part, report=None):
        report = report or self.assess()
        self.assertTrue(any(part in item for item in report["open"]), (part, report["open"]))
        self.assertNotEqual(report["verdict"], "keeps")
        return report

    def assertUnknown(self, part):
        """The till is unknown for this reason and no other, and the change is planned as major."""
        report = self.assess()
        till = self.till(report)
        self.assertEqual((till["state"], len(till["unsettled"])), ("unknown", 1), till)
        self.assertIn(part, till["unsettled"][0])
        self.assertEqual((report["verdict"], report["class"]["needed"]), ("unsettled", "major"))

    def run_main(self, *args):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            code = impact.main([str(a) for a in args])
        return code, out.getvalue()


class Answers(Bakery):
    def test_an_added_field_that_breaks_a_consumer_is_breaking(self):
        report = self.assess()
        self.assertEqual(
            (report["verdict"], report["class"]["proposed"], report["class"]["needed"]), ("breaks", "minor", "major")
        )
        self.assertEqual(report["changes"]["added"], [B + "allergen"])
        self.assertEqual((report["changes"]["statements_removed"], report["changes"]["removed"]), (0, []))
        till = self.till(report)
        self.assertEqual((till["state"], till["unsettled"]), ("breaks", []))
        self.assertIn(
            ["till", "CQ1", "http://www.w3.org/2000/01/rdf-schema#domain", B + "Loaf"], till["reached_through"]
        )
        self.assertEqual(report["open"], ["bread 1.1.0-rc.1 is not a major step from 1.0.0"])
        self.assertEqual(report["go_on_with"]["step"], 3)
        [question] = [q for q in report["questions"] if q["id"] == "CQ1"]
        self.assertEqual(
            (question["baseline"]["status"], question["candidate"]["diagnostic"]), ("pass", "unexpected-row")
        )
        self.assertIn([f"<{B}allergen>"], question["candidate"]["observed"])

    def test_the_same_change_as_a_major_version_goes_to_the_plan(self):
        self.trial(BREAD + field("allergen"), "2.0.0-rc.1")
        self.edit("assessment.toml", ('class = "minor"', 'class = "major"'))
        report = self.assess()
        self.assertEqual((report["verdict"], report["open"], report["go_on_with"]["step"]), ("breaks", [], 5))

    def test_an_added_field_that_no_consumer_notices_keeps(self):
        self.query(BY_LABEL)
        report = self.assess()
        self.assertEqual((report["verdict"], report["class"]["needed"], report["open"]), ("keeps", "minor", []))
        self.assertEqual((self.till(report)["state"], report["go_on_with"]["step"]), ("kept", 5))
        self.assertFalse(report["applied"])

    def test_an_answer_that_was_meant_to_change_still_breaks_its_consumer(self):
        self.edit("assessment.toml", ("answers_to_change = []", 'answers_to_change = ["CQ1"]'))
        report = self.assess()
        self.assertEqual((report["verdict"], self.till(report)["state"]), ("breaks", "breaks"))
        self.assertIn("question CQ1 gives another answer", report["breaks"])
        self.query(BY_LABEL)
        self.assertOpen("CQ1 was meant to change and is kept")

    def test_a_question_that_the_baseline_does_not_answer_settles_nothing(self):
        self.query(QUERY + "SELECT ?field WHERE { ?field rdfs:range b:Loaf }")
        report = self.assertOpen("question CQ1 is not-established")
        self.assertEqual(self.till(report)["state"], "unknown")

    def test_a_question_that_nobody_uses_is_open_too(self):
        self.query(QUERY + "SELECT ?field WHERE { ?field rdfs:range b:Loaf }")
        (self.home / "register/till.toml").unlink()
        self.assertEqual(self.assess()["open"], ["question CQ1 is not-established: missing on the baseline"])

    def test_a_break_is_not_hidden_by_what_is_unsettled(self):
        self.edit("register/till.toml", ("attested_on = 2026-12-10", "attested_on = 2026-01-10"))
        report = self.assess()
        self.assertEqual((report["verdict"], self.till(report)["state"]), ("breaks", "breaks"))
        self.assertEqual(len(self.till(report)["unsettled"]), 1)

    def test_a_change_of_the_shapes_alone_is_a_change(self):
        self.query(BY_LABEL)
        self.trial(BREAD, "1.1.0-rc.1", SHAPES)
        report = self.assess()
        self.assertEqual(
            (report["verdict"], report["open"], report["changes"]["added"]), ("keeps", [], [B + "LoafShape"])
        )

    def test_a_question_that_cannot_be_evaluated_is_open(self):
        self.query(QUERY + "SELECT ?field WHERE { GRAPH ?g { ?field rdfs:domain b:Loaf } }")
        self.assertOpen("question CQ1 is blocked: dataset-query")

    def test_the_class_is_raised_and_never_lowered(self):
        self.query(BY_LABEL)
        for old, new, needed in (
            ('class = "minor"', 'class = "major"', "major"),
            ('class = "major"', 'class = "patch"', "minor"),
            ('meaning_kept = "yes"', 'meaning_kept = "not-sure"', "major"),
            ('meaning_kept = "not-sure"', 'meaning_kept = "no"', "major"),
        ):
            self.edit("assessment.toml", (old, new))
            self.assertEqual(self.assess()["class"]["needed"], needed, new)

    def test_a_removed_or_deprecated_term_is_major(self):
        self.write("contracts/cq1.toml", CQ1.replace(f", ['<{B}price>']", ""))
        self.query(QUERY + "SELECT ?field WHERE { VALUES ?field { b:weight } ?field rdfs:label ?label }")
        self.edit("register/till.toml", (f', "{B}price"', ""))
        self.trial(BREAD.replace(field("price"), ""), "1.1.0-rc.1")
        report = self.assess()
        self.assertEqual((report["class"]["needed"], report["changes"]["removed"]), ("major", [B + "price"]))
        self.trial(BREAD + "b:price owl:deprecated true .\n", "1.1.0-rc.1")
        report = self.assess()
        self.assertEqual((report["class"]["needed"], report["changes"]["deprecated"]), ("major", [B + "price"]))

    def test_another_wording_is_a_patch_that_a_person_reads(self):
        self.query(BY_LABEL)
        self.edit("assessment.toml", ('class = "minor"', 'class = "patch"'))
        self.trial(BREAD.replace("One baked loaf.", "A loaf, baked."), "1.0.1-rc.1")
        report = self.assess()
        self.assertEqual(
            (report["verdict"], report["class"]["needed"], report["changes"]["reworded"]),
            ("keeps", "patch", [B + "Loaf"]),
        )

    def test_a_version_that_does_not_go_up_is_open(self):
        self.query(BY_LABEL)
        for version in ("1.0.0-rc.1", "1.0.1", "0.9.0"):
            self.trial(BREAD + field("allergen"), version)
            self.assertEqual(self.assertOpen(f"bread {version} is not a minor step")["go_on_with"]["step"], 3)

    def test_a_candidate_without_the_change_is_open(self):
        self.query(BY_LABEL)
        self.trial(BREAD, "1.1.0-rc.1")
        self.assertOpen("the candidate says the same as the baseline")

    def test_the_same_data_is_read_on_both_sides(self):
        path = self.write("records.ttl", PREFIXES + "b:note rdfs:domain b:Loaf .\n")
        self.edit("assessment.toml", ("data = {}", f'data = {{ "records.ttl" = "{sha(path)}" }}'))
        self.write("contracts/cq1.toml", CQ1.replace("expected = [", f"expected = [['<{B}note>'], "))
        [question] = [q for q in self.assess()["questions"] if q["id"] == "CQ1"]
        self.assertEqual((question["baseline"]["status"], question["result"]), ("pass", "changed"))
        self.write("records.ttl", PREFIXES)
        report = self.assertOpen("the data file records.ttl is not the one that the request names")
        self.assertIsNone(report["changes"])

    def test_a_blank_node_that_moves_names_its_owner(self):
        old = BREAD + "b:Loaf rdfs:subClassOf [ a owl:Restriction ; owl:onProperty b:price ; owl:minCardinality 1 ] .\n"
        self.package("releases", "bread", "1.0.0", old)
        self.trial(old.replace("Cardinality 1", "Cardinality 2"), "1.1.0-rc.1")
        self.assertEqual(self.assess()["changes"]["terms"], [B + "Loaf"])


class Consumers(Bakery):
    def setUp(self):
        super().setUp()
        self.query(BY_LABEL)

    def test_records_that_no_longer_fit_break_their_consumer(self):
        path = self.write("register/loaf.ttl", PREFIXES + "b:loaf1 a b:Loaf ; b:price 3 .\n")
        self.edit("register/till.toml", ("records = {}", f'records = {{ "loaf.ttl" = "{sha(path)}" }}'))
        self.package("releases", "bread", "1.0.0", BREAD, SHAPES)
        self.trial(BREAD + field("allergen"), "1.1.0-rc.1", SHAPES)
        self.assertEqual(self.till(self.assess())["state"], "kept")
        self.trial(BREAD, "1.1.0-rc.1", STRICTER)
        report = self.assess()
        till = self.till(report)
        self.assertEqual((report["verdict"], report["class"]["needed"], till["state"]), ("breaks", "major", "breaks"))
        self.assertIn(f"path {B}weight", till["breaks"][0])
        self.edit("register/loaf.ttl", ("b:price 3", "b:weight 3"))
        self.assertUnknown("its records are not the ones that its record names")
        self.edit("register/till.toml", (sha_of(PREFIXES + "b:loaf1 a b:Loaf ; b:price 3 .\n"), sha(path)))
        self.assertUnknown("its records already fail on the baseline")

    def test_an_old_or_future_record_is_unknown(self):
        self.edit("register/till.toml", ("attested_on = 2026-12-10", "attested_on = 2026-09-22"))
        self.assertUnknown("its record is out of date: attested on 2026-09-22, more than the allowed 90 days ago")
        self.edit("register/till.toml", ("attested_on = 2026-09-22", "attested_on = 2026-09-23"))
        self.assertEqual(self.till(self.assess())["state"], "kept")
        self.edit("register/till.toml", ("attested_on = 2026-09-23", "attested_on = 2026-12-23"))
        self.assertUnknown("attested on 2026-12-23, a day still to come")

    def test_what_nothing_tests_is_unknown(self):
        whole = (self.home / "register/till.toml").read_text(encoding="utf-8")
        term = f'"{B}price"]'
        for old, new, reason in (
            (', question = "CQ1" }', " }", "nothing tests its assumption: A loaf has two fields."),
            (term, f'"{B}price", "{B}Loaf"]', f"{B}Loaf changes, and none of its questions tests it"),
            (term, f'"{B}price", "{B}crust"]', f"unknown dependency: no package here describes the term {B}crust"),
            ('questions = ["CQ1"]', 'questions = ["CQ1", "CQ2"]', "question CQ2 is untested"),
            ('questions = ["CQ1"]', 'questions = ["CQ1", "CQ9"]', "unknown dependency: question CQ9"),
            ("properties = []", 'properties = ["no-lost-order"]', "unknown dependency: property no-lost-order"),
            ('deployed = "1.0.0"', 'deployed = "0.9.0"', "it runs bread 0.9.0, and the baseline here is 1.0.0"),
            ('supported = ["1.0.0"]', "supported = []", "does not list bread 1.0.0"),
            ("[uses]", '[uses]\ncake = { deployed = "3.0.0", supported = [] }', "unknown dependency cake 3.0.0"),
        ):
            with self.subTest(reason):
                self.write("register/till.toml", whole)
                self.edit("register/till.toml", (old, new))
                self.assertUnknown(reason)

    def test_a_term_is_tested_only_by_a_question_that_fails_without_it(self):
        self.edit("register/till.toml", (f'"{B}price"]', f'"{B}price", "{B}Loaf"]'))
        for extra in ("VALUES ?unused { b:Loaf }", "OPTIONAL { b:Loaf rdfs:comment ?unused }"):
            self.query(BY_LABEL.replace("?label }", f"?label . {extra} }}"))
            self.assertUnknown(f"{B}Loaf changes, and none of its questions tests it")
        self.query(BY_LABEL.replace("?label }", "?label . b:Loaf ^rdfs:domain ?field }"))
        report = self.assess()
        self.assertEqual((self.till(report)["state"], report["questions"][0]["tests"]), ("kept", [B + "Loaf"]))
        self.assertIn("http://www.w3.org/2000/01/rdf-schema#domain", report["questions"][0]["reads"])

    def test_a_term_that_is_only_pointed_at_is_unknown(self):
        self.edit("register/till.toml", (f'"{B}price"]', f'"{B}price", "{B}crust"]'))
        body = BREAD + "b:Loaf rdfs:seeAlso b:crust .\n"
        self.package("releases", "bread", "1.0.0", body)
        self.trial(body + field("allergen"), "1.1.0-rc.1")
        self.assertUnknown(f"no package here describes the term {B}crust")

    def test_a_term_of_a_package_outside_the_assessment_is_found_there(self):
        self.package("releases", "oven", "3.0.0", field("heat"))
        self.edit("register/till.toml", ("[uses]", '[uses]\noven = { deployed = "3.0.0", supported = ["3.0.0"] }'))
        self.edit("register/till.toml", (f'"{B}price"]', f'"{B}price", "{B}heat"]'))
        self.assertEqual(self.till(self.assess())["state"], "kept")
        self.edit("register/till.toml", (f"{B}heat", f"{B}cold"))
        self.assertUnknown(f"no package here describes the term {B}cold")

    def test_records_that_no_shape_looks_at_test_nothing(self):
        path = self.write("register/loaf.ttl", PREFIXES + "b:loaf1 a b:Loaf ; b:price 3 .\n")
        self.edit("register/till.toml", ("records = {}", f'records = {{ "loaf.ttl" = "{sha(path)}" }}'))
        self.package("releases", "bread", "1.0.0", BREAD, SHAPES)
        empty = "b:LoafShape a sh:NodeShape ; sh:targetClass b:Loaf "
        for shapes in (
            "",
            SHAPES.replace("b:Loaf ;", "b:Bun ;"),
            SHAPES + "b:LoafShape sh:deactivated true .\n",
            empty + ".\n",
            empty + "; sh:property [ sh:path b:price ; sh:minCount 0 ] .\n",
            empty + "; sh:closed false ; sh:node b:LoafShape .\n",
        ):
            with self.subTest(shapes):
                self.trial(BREAD + field("allergen"), "1.1.0-rc.1", shapes)
                self.assertUnknown("no shape of the candidate that could fail looks at its records in loaf.ttl")

    def test_a_shape_can_look_at_the_object_of_a_record(self):
        path = self.write("register/loaf.ttl", PREFIXES + "b:loaf1 b:price 3 .\n")
        self.edit("register/till.toml", ("records = {}", f'records = {{ "loaf.ttl" = "{sha(path)}" }}'))
        shape = "b:PriceShape a sh:NodeShape ; sh:targetObjectsOf b:price ; sh:nodeKind sh:Literal .\n"
        self.package("releases", "bread", "1.0.0", BREAD, shape)
        self.trial(BREAD + field("allergen"), "1.1.0-rc.1", shape)
        self.assertEqual(self.till(self.assess())["state"], "kept")
        self.trial(BREAD + field("allergen"), "1.1.0-rc.1", shape.replace("b:price", "b:weight"))
        self.assertUnknown("no shape of the candidate that could fail")

    def test_a_package_outside_the_assessment_gets_the_same_checks(self):
        self.edit("register/till.toml", ("[uses]", '[uses]\noven = { deployed = "3.0.0", supported = ["3.0.0"] }'))
        self.package("releases", "oven", "3.0.0", f"<{B}oven> owl:imports <{B}grain/4.0.0> .\n")
        self.assertUnknown(f"of what it uses, unknown dependency <{B}grain/4.0.0>: oven 3.0.0 imports it")
        folder = self.package("releases", "oven", "3.0.0", "")
        with open(folder / "oven.ttl", "a", encoding="utf-8", newline="\n") as f:
            f.write(field("heat"))
        self.assertUnknown("of what it uses, oven 3.0.0: oven.ttl does not match its manifest hash")
        self.package("releases", "oven", "3.0.0", "", needs={"cake": "1.0.0"})
        self.package("releases", "cake", "1.0.0", "", needs={"oven": "3.0.0"})
        self.assertOpen("till: of what it uses, cake requires itself, through cake, oven")
        self.package("releases", "oven", "3.0.0", "")
        self.assertEqual(self.till(self.assess())["state"], "kept")
        self.edit("register/till.toml", ('supported = ["3.0.0"]', 'supported = ["2.0.0"]'))
        self.assertUnknown("its record does not list oven 3.0.0, which it runs, as supported")

    def test_a_consumer_that_nothing_tests_is_unknown(self):
        self.edit(
            "register/till.toml",
            ('questions = ["CQ1"]', "questions = []"),
            (', question = "CQ1" }', " }"),
            ('assumptions = [{ says = "A loaf has two fields." }]', "assumptions = []"),
        )
        self.assertUnknown("so nothing tests it")

    def test_a_module_from_elsewhere_can_be_stated_to_be_independent(self):
        self.edit("register/till.toml", ("[uses]", '[uses]\nfoaf = { deployed = "0.99", supported = [] }'))
        self.assertUnknown("unknown dependency foaf 0.99")
        self.edit("register/register.toml", ("# [independent]", "[independent]"), ("# foaf", "foaf"))
        self.assertEqual(self.till(self.assess())["state"], "kept")

    def test_a_package_outside_the_assessment_that_requires_the_change_is_unknown(self):
        self.package("releases", "cake", "3.0.0", "", needs={"bread": "1.0.0"})
        self.edit("register/till.toml", ("[uses]", '[uses]\ncake = { deployed = "3.0.0", supported = ["3.0.0"] }'))
        self.assertUnknown("it uses cake 3.0.0, which requires bread and is not part of this assessment")

    def test_a_consumer_of_something_else_is_apart(self):
        self.package("releases", "oven", "1.0.0", "")
        self.write(
            "register/baker.toml",
            (self.home / "register/till.toml")
            .read_text(encoding="utf-8")
            .replace('id = "till"', 'id = "baker"')
            .replace("bread = {", "oven = {"),
        )

        def baker():
            return next(c for c in self.assess()["consumers"] if c["id"] == "baker")

        self.assertEqual((baker()["state"], baker()["reached_through"], baker()["untested"]), ("apart", [], []))
        # What nothing tests about it is listed and does not hold up a change that does not reach it.
        whole = (self.home / "register/baker.toml").read_text(encoding="utf-8")
        for old, new, item in (
            (', question = "CQ1" }', " }", "nothing tests its assumption: A loaf has two fields."),
            ('questions = ["CQ1"]', 'questions = ["CQ1", "CQ2"]', "question CQ2 is untested"),
        ):
            self.edit("register/baker.toml", (old, new))
            self.assertEqual((baker()["state"], baker()["untested"]), ("apart", [item]))
            self.assertIn(f"still untested: {item}", "\n".join(impact.lines(self.assess())))
            self.write("register/baker.toml", whole)
        # A term that it names reaches it, whatever its modules are.
        self.edit("register/baker.toml", (f'"{B}price"]', f'"{B}price", "{B}Loaf"]'))
        self.assertEqual((baker()["state"], baker()["reached_through"]), ("unknown", [["baker", B + "Loaf"]]))
        self.edit("register/baker.toml", (f"{B}Loaf", f"{B}crust"))
        self.assertEqual((baker()["state"], baker()["reached_through"]), ("unknown", []))
        self.write("register/baker.toml", whole)
        self.query(QUERY + "SELECT ?field WHERE { ?field rdfs:domain b:Loaf }")
        self.assertEqual(baker()["state"], "breaks")

    def test_two_versions_that_a_consumer_pulls_in_are_open(self):
        for version in ("1.0.0", "2.0.0"):
            self.package("releases", "grain", version, "")
        self.package("releases", "cake", "1.0.0", "", needs={"grain": "2.0.0"})
        self.package("releases", "oven", "3.0.0", "", needs={"grain": "1.0.0", "cake": "1.0.0"})
        whole = (self.home / "register/till.toml").read_text(encoding="utf-8")
        self.edit("register/till.toml", ("[uses]", '[uses]\noven = { deployed = "3.0.0", supported = ["3.0.0"] }'))
        self.assertUnknown("two versions of grain are asked for by what it uses: 1.0.0 and 2.0.0")
        self.write("register/till.toml", whole)
        self.package("releases", "oven", "3.0.0", "", needs={"cake": "1.0.0"})
        both = "".join(
            f'{m} = {{ deployed = "{v}", supported = ["{v}"] }}\n' for m, v in (("oven", "3.0.0"), ("grain", "1.0.0"))
        )
        self.edit("register/till.toml", ("[uses]", f"[uses]\n{both}"))
        self.assertUnknown("two versions of grain are asked for by what it uses: 1.0.0 and 2.0.0")

    def test_a_version_that_the_baseline_requires_can_be_one_of_the_two(self):
        for version in ("1.0.0", "2.0.0"):
            self.package("releases", "grain", version, "")
        self.package("trial", "grain", "1.0.0", "")
        self.package("releases", "bread", "1.0.0", BREAD, needs={"grain": "1.0.0"})
        self.package("trial", "bread", "1.1.0-rc.1", BREAD + field("allergen"), needs={"grain": "1.0.0"})
        self.pins(baseline=("bread", "1.0.0"), candidate=("bread", "1.1.0-rc.1"))
        self.package("releases", "oven", "3.0.0", "", needs={"grain": "2.0.0"})
        text = (self.home / "register/till.toml").read_text(encoding="utf-8")
        oven = 'oven = { deployed = "3.0.0", supported = ["3.0.0"] }'
        self.write("register/till.toml", text.replace("[uses]", f"[uses]\n{oven}"))
        self.assertUnknown("two versions of grain are asked for by what it uses: 1.0.0 and 2.0.0")
        # A consumer that runs the oven alone has one grain, whatever the bread requires.
        self.write("register/till.toml", text[: text.index("[uses]")] + f"[uses]\n{oven}\n")
        self.assertEqual(self.till(self.assess())["state"], "apart")

    def test_a_retired_consumer_no_longer_counts(self):
        self.query(QUERY + "SELECT ?field WHERE { ?field rdfs:domain b:Loaf }")
        self.edit("register/till.toml", ('status = "active" ', 'status = "retired"\nretired_on = 2026-12-22 '))
        report = self.assess()
        self.assertEqual((report["consumers"], report["verdict"]), ([], "breaks"))
        self.edit("register/till.toml", ("retired_on = 2026-12-22", "retired_on = 2026-12-23"))
        report = self.assess()
        self.assertEqual((self.till(report)["state"], report["register"][0]["consumers"]), ("breaks", ["till"]))

    def test_an_empty_list_proves_nothing_until_somebody_states_it(self):
        (self.home / "register/till.toml").unlink()
        report = self.assess()
        self.assertEqual((report["verdict"], report["register"][0]["list"]), ("keeps", "confirmed-none"))
        whole = (self.home / "register/register.toml").read_text(encoding="utf-8")
        self.edit("register/register.toml", ("on = 2026-12-10", "on = 2026-09-01"))
        self.assertOpen("who uses bread is stale")
        self.write("register/register.toml", whole[: whole.index("[[coverage]]")])
        self.assertOpen("who uses bread is unknown: nobody has stated")

    def test_a_folder_behind_a_link_is_refused_and_not_passed_over(self):
        (self.home / "elsewhere").mkdir()
        (self.home / "register/market").symlink_to(self.home / "elsewhere")
        with self.assertRaisesRegex(impact.BadInput, "market is a link to a folder"):
            self.assess()

    def test_a_question_reads_the_datatype_that_its_query_names(self):
        self.query(f'SELECT ?field WHERE {{ VALUES ?field {{ <{B}weight> }} ?field ?p ?o '
                   f'FILTER (?o != "3"^^<{B}Money>) }}')
        self.assertIn(f"{B}Money", self.assess()["questions"][0]["reads"])

    def test_a_consumer_in_a_subfolder_is_read(self):
        (self.home / "register/shop").mkdir()
        (self.home / "register/till.toml").rename(self.home / "register/shop/till.toml")
        self.assertEqual(self.till(self.assess())["state"], "kept")


def sha_of(text):
    return hashlib.sha256(text.encode()).hexdigest()


class Packages(Bakery):
    def setUp(self):
        super().setUp()
        self.query(BY_LABEL)

    def test_the_path_to_each_package_is_in_the_report(self):
        self.package("releases", "shop", "2.0.0", SHOP, needs={"bread": "1.0.0"})
        self.package("trial", "shop", "2.1.0-rc.1", SHOP, needs={"bread": "1.1.0-rc.1"})
        self.pins(baseline=("shop", "2.0.0"), candidate=("shop", "2.1.0-rc.1"))
        self.edit("register/till.toml", ("bread = {", "shop = {"), ("1.0.0", "2.0.0"))
        self.edit("register/register.toml", ('module = "bread"', 'module = "shop"'))
        report = self.assertOpen("who uses bread is unknown")
        self.assertEqual(
            {p["module"]: p["asked_for"] for p in report["packages"]["baseline"]},
            {
                "shop": [{"version": "2.0.0", "by": "the request"}],
                "bread": [{"version": "1.0.0", "by": "the request > shop 2.0.0"}],
            },
        )
        self.assertEqual(report["modules"], {"bread": "changed", "shop": "same content"})
        self.assertIn(["till", "shop", "bread"], self.till(report)["reached_through"])
        self.assertEqual(self.till(report)["state"], "kept")

    def test_every_package_that_asks_for_another_is_kept(self):
        for name in ("shop", "cake"):
            self.package("releases", name, "2.0.0", "", needs={"bread": "1.0.0"})
        self.pins(baseline=[("cake", "2.0.0"), ("shop", "2.0.0")], candidate=("bread", "1.1.0-rc.1"))
        bread = next(p for p in self.assess()["packages"]["baseline"] if p["module"] == "bread")
        self.assertEqual(
            [a["by"] for a in bread["asked_for"]], ["the request > cake 2.0.0", "the request > shop 2.0.0"]
        )

    def test_a_managed_package_that_imports_something_unknown_is_open(self):
        self.trial(BREAD + field("allergen") + f"<{B}bread> owl:imports <{B}grain/4.0.0> .\n", "1.1.0-rc.1")
        self.assertOpen(f"candidate: unknown dependency <{B}grain/4.0.0>: bread 1.1.0-rc.1 imports it")
        self.trial(BREAD + field("allergen"), "1.1.0-rc.1", f"<{B}s> owl:imports <{B}grain/5.0.0> .\n")
        self.assertOpen(f"candidate: unknown dependency <{B}grain/5.0.0>: bread 1.1.0-rc.1 imports it")
        self.trial(BREAD + field("allergen"), "1.1.0-rc.1", f"<{B}s> owl:imports <{B}bread> .\n")
        self.assertEqual(self.assess()["verdict"], "keeps")

    def test_a_package_that_only_follows_needs_no_larger_step(self):
        self.package("releases", "shop", "2.0.0", SHOP, needs={"bread": "1.0.0"})
        self.package("trial", "shop", "2.0.1-rc.1", SHOP, needs={"bread": "1.1.0-rc.1"})
        self.pins(baseline=("shop", "2.0.0"), candidate=("shop", "2.0.1-rc.1"))
        self.edit(
            "register/register.toml",
            (
                "[[coverage]]",
                '[[coverage]]\nmodule = "shop"\nstated_by = "bakery owner"\n'
                'on = 2026-12-10\nwords = "Nothing uses it."\n\n[[coverage]]',
            ),
        )
        report = self.assess()
        self.assertEqual((report["verdict"], report["open"]), ("keeps", []))

    def test_two_paths_to_two_versions_are_open_and_none_is_chosen(self):
        for releases in ("releases", "trial"):
            self.package(releases, "shop", "2.0.0", SHOP, needs={"bread": "1.0.0"})
        self.pins(
            baseline=[("bread", "1.0.0"), ("shop", "2.0.0")], candidate=[("bread", "1.1.0-rc.1"), ("shop", "2.0.0")]
        )
        report = self.assertOpen(
            "two versions of bread are asked for: 1.1.0-rc.1 by the request; 1.0.0 by the request > shop 2.0.0"
        )
        self.assertEqual((report["verdict"], report["questions"], report["go_on_with"]["step"]), ("unsettled", [], 4))
        bread = next(p for p in report["packages"]["candidate"] if p["module"] == "bread")
        self.assertEqual((bread["version"], bread["manifest"]), (None, None))
        self.assertEqual([a["version"] for a in bread["asked_for"]], ["1.1.0-rc.1", "1.0.0"])
        self.assertIn("bread in no version", "\n".join(impact.lines(report)))
        self.assertEqual(self.till(report)["state"], "unknown")

    def test_every_requested_version_is_followed(self):
        for module, version, needs in (
            ("cake", "1.0.0", {"grain": "1.0.0"}),
            ("pie", "1.0.0", {"grain": "2.0.0"}),
            ("grain", "1.0.0", {"flour": "1.0.0"}),
            ("grain", "2.0.0", {"salt": "1.0.0"}),
            ("flour", "1.0.0", None),
            ("salt", "1.0.0", None),
        ):
            self.package("trial", module, version, "", needs=needs)
        self.pins(baseline=("bread", "1.0.0"), candidate=[("cake", "1.0.0"), ("pie", "1.0.0")])
        report = self.assertOpen("two versions of grain are asked for: 1.0.0 by the request > cake 1.0.0; 2.0.0 by")
        found = {p["module"]: p["asked_for"] for p in report["packages"]["candidate"]}
        self.assertEqual(found["salt"], [{"version": "1.0.0", "by": "the request > pie 1.0.0 > grain 2.0.0"}])
        self.assertIn("trial/grain/2.0.0/grain.ttl", report["inputs"]["before"])

    def test_two_requirements_that_disagree_are_open(self):
        self.package("releases", "shop", "2.0.0", SHOP, needs={"bread": "1.0.0", "cake": "1.0.0"})
        self.package("releases", "cake", "1.0.0", "", needs={"bread": "0.9.0"})
        self.pins(baseline=("shop", "2.0.0"), candidate=("bread", "1.1.0-rc.1"))
        self.assertOpen(
            "baseline: two versions of bread are asked for: 1.0.0 by the request > shop 2.0.0; "
            "0.9.0 by the request > shop 2.0.0 > cake 1.0.0"
        )

    def test_an_unknown_dependency_blocks_the_claim(self):
        self.package("trial", "bread", "1.1.0-rc.1", BREAD + field("allergen"), needs={"grain": "4.0.0"})
        self.pins(baseline=("bread", "1.0.0"), candidate=("bread", "1.1.0-rc.1"))
        report = self.assertOpen(
            "candidate: unknown dependency grain 4.0.0, asked for by the request > bread 1.1.0-rc.1"
        )
        self.assertEqual(
            (report["verdict"], report["class"]["needed"], report["changes"]), ("unsettled", "major", None)
        )
        # Nothing was compared, so even a consumer of something else may not be called apart.
        self.package("releases", "oven", "1.0.0", "")
        self.edit("register/till.toml", ("bread = {", "oven = {"))
        till = self.till(self.assess())
        self.assertEqual((till["state"], till["unsettled"]), ("unknown", ["the two sides were not compared"]))
        self.assertEqual(report["inputs"]["before"], report["inputs"]["after"])
        self.assertTrue(any("releases/bread/1.0.0/manifest.json" in n for n in report["inputs"]["before"]))

    def test_a_cycle_is_open(self):
        self.package("releases", "bread", "1.0.0", BREAD, needs={"shop": "2.0.0"})
        self.package("releases", "shop", "2.0.0", SHOP, needs={"bread": "1.0.0"})
        self.pins(baseline=("bread", "1.0.0"), candidate=("bread", "1.1.0-rc.1"))
        self.assertOpen("baseline: bread requires itself, through bread, shop")

    def test_a_changed_baseline_is_not_the_one_requested(self):
        self.package("releases", "bread", "1.0.0", BREAD + field("salt"))
        self.assertOpen("baseline: bread 1.0.0 is not the package that the request names")

    def test_an_altered_package_is_open(self):
        with open(self.home / "releases/bread/1.0.0/bread.ttl", "a", encoding="utf-8", newline="\n") as f:
            f.write(field("salt"))
        self.assertOpen("baseline: bread 1.0.0: bread.ttl does not match its manifest hash")

    def test_a_header_that_differs_from_the_manifest_is_open(self):
        self.package("releases", "shop", "2.0.0", SHOP, needs={"bread": "1.0.0"}, header={"bread": "0.9.0"})
        self.pins(baseline=("shop", "2.0.0"), candidate=("bread", "1.1.0-rc.1"))
        self.assertOpen("shop 2.0.0 requires other versions in its header than in its manifest")

    def test_only_the_header_says_what_a_package_requires(self):
        said = f"b:receipt a b:Record ; dcterms:requires <{B}bread/{{}}> .\n"      # a record, and no header
        self.package("releases", "shop", "2.0.0", SHOP + said.format("1.0.0"), needs={"bread": "1.0.0"}, header={})
        self.pins(baseline=("shop", "2.0.0"), candidate=("bread", "1.1.0-rc.1"))
        self.assertOpen("shop 2.0.0 requires other versions in its header than in its manifest")
        self.package("releases", "shop", "2.0.0", SHOP + said.format("0.9.0"), needs={"bread": "1.0.0"})
        self.pins(baseline=("shop", "2.0.0"), candidate=("bread", "1.1.0-rc.1"))
        self.assertNotIn("requires other versions in its header", " ".join(self.assess()["open"]))

    def test_a_package_without_one_proper_header_is_open(self):
        record = f'b:receipt a b:Record ; owl:versionIRI <{B}bread/1.0.0> ; owl:versionInfo "1.0.0" .\n'   # no header
        for top, said in BAD_HEADERS:
            with self.subTest(said, top=top):
                self.package("releases", "bread", "1.0.0", BREAD + record, top=top)
                # The shop names no version of the bread in its header, which must not pass because the bread has none.
                self.package("releases", "shop", "2.0.0", SHOP, needs={"bread": "1.0.0"}, header={})
                self.pins(baseline=("shop", "2.0.0"), candidate=("bread", "1.1.0-rc.1"))
                self.assertOpen(f"bread 1.0.0 {said}")

    def test_a_version_iri_may_have_any_form(self):
        for form in ("bread-1.0.0", "releases/v1.0.0", "1.0.0/bread", "bread/1.0.0.owl", "bread/2026-12-23"):
            with self.subTest(form):
                self.package("releases", "bread", "1.0.0", BREAD, top=OWN.replace("bread/1.0.0", form))
                self.pins(baseline=("bread", "1.0.0"), candidate=("bread", "1.1.0-rc.1"))
                self.assertFalse([item for item in self.assess()["open"] if "header" in item])

    def test_an_ontology_from_elsewhere_is_compared_by_its_files(self):
        for name, body in (("old", BREAD), ("new", BREAD + field("allergen"))):
            self.write(f"outside/{name}.ttl", PREFIXES + f"<{B}bread> a owl:Ontology .\n" + body)
        self.outside()
        report = self.assess()
        self.assertEqual((report["verdict"], report["open"], self.till(report)["state"]), ("keeps", [], "kept"))
        self.query(QUERY + "SELECT ?field WHERE { ?field rdfs:domain b:Loaf }")
        self.assertEqual(self.assess()["verdict"], "breaks")
        self.write("outside/new.ttl", PREFIXES + f"<{B}bread> a owl:Ontology ; owl:imports <{B}grain> .\n" + BREAD)
        self.assertOpen("candidate: outside/new.ttl is not the file that the request names")
        self.outside()
        self.assertOpen(f"candidate: unknown dependency <{B}grain>")

    def outside(self):
        text = (self.home / "assessment.toml").read_text(encoding="utf-8")
        self.write(
            "assessment.toml",
            text[: text.index("[baseline]")]
            + "".join(
                f'[{side}]\noutside = "bread"\nversion = "{version}"\n'
                f'files = {{ "outside/{name}.ttl" = "{sha(self.home / "outside" / (name + ".ttl"))}" }}\n'
                for side, name, version in (("baseline", "old", "1.0.0"), ("candidate", "new", "1.1.0"))
            ),
        )

    def test_relative_names_are_refused(self):
        self.write("outside/old.ttl", PREFIXES + "<#loaf> a b:Loaf .\n")
        self.write("outside/new.ttl", PREFIXES + "<#loaf> a b:Loaf , b:Bun .\n")
        self.outside()
        with self.assertRaisesRegex(impact.BadInput, "relative IRIs"):
            self.assess()


class Properties(Bakery):
    def checkout(self):
        """The checkout of the other tests, with its map in the assessment and its property in the till's record."""
        from test_assurance import Checkout

        other = Checkout("setUp")
        other.setUp()
        self.addCleanup(other.doCleanups)
        self.query(BY_LABEL)
        (other.home / "verified.toml").write_bytes(other.map)
        self.edit(
            "assessment.toml",
            ('# verified = "verified.toml"', f'verified = "{other.home.as_posix()}/verified.toml"'),
            ('# repository = "../.."', f'repository = "{other.root.as_posix()}"'),
        )
        self.edit("register/till.toml", ("properties = []", 'properties = ["no-lost-order"]'))
        return other

    def test_a_report_depends_on_every_file_that_a_property_looks_at(self):
        other = self.checkout()
        for name in ("src/table.csv", "src/made.py", "../evidence/orders-tlc.txt"):
            with self.subTest(name):
                other.write(name, "1\n")
                path = self.home / f"{Path(name).stem}.json"
                self.run_main("assess", self.home / "assessment.toml", "--as-of", DAY, "--report", path)
                self.assertEqual(impact.still_holds(self.home / "assessment.toml", path, DAY), [])
                other.write(name, "2\n")
                self.assertEqual(impact.still_holds(self.home / "assessment.toml", path, DAY), [f"{name} changed"])
        if sys.platform == "win32":   # its files have no execute bit
            return
        path = self.home / "mode.json"
        self.run_main("assess", self.home / "assessment.toml", "--as-of", DAY, "--report", path)
        (other.root / "src/table.csv").chmod(0o755)
        self.assertEqual(impact.still_holds(self.home / "assessment.toml", path, DAY), ["src/table.csv changed"])

    def test_a_use_that_rests_on_an_outdated_check_is_unknown(self):
        from test_assurance import CODE, SPLIT

        other = self.checkout()
        self.assertEqual(self.till(self.assess())["state"], "kept")
        other.write("src/screen.py", "WIDTH = 90\n")
        self.assertUnknown("property no-lost-order is unknown: check it again")
        other.write("src/orders.py", SPLIT)
        self.assertUnknown("property no-lost-order is stale: check it again")
        other.write("src/orders.py", CODE)
        self.edit("register/till.toml", ('properties = ["no-lost-order"]', "properties = []"))
        self.assertEqual(self.assess()["verdict"], "keeps")


class Reports(Bakery):
    def report(self, name="report.json"):
        code, said = self.run_main(
            "assess", self.home / "assessment.toml", "--as-of", DAY, "--report", self.home / name
        )
        return code, said, self.home / name

    def files(self):
        return {p.relative_to(self.home).as_posix(): p.read_bytes() for p in self.home.rglob("*") if p.is_file()}

    def test_nothing_is_applied(self):
        before = self.files()
        code, said, path = self.report()
        self.assertEqual(code, 1)
        self.assertIn("Nothing was applied", said)
        after = self.files()
        self.assertEqual({k: v for k, v in after.items() if k != "report.json"}, before)
        report = json.loads(path.read_bytes())
        self.assertEqual(report["inputs"]["before"], report["inputs"]["after"])
        self.assertEqual(
            report["inputs"]["before"]["releases/bread/1.0.0/bread.ttl"],
            sha_of(before["releases/bread/1.0.0/bread.ttl"].decode()),
        )
        self.assertLessEqual(
            {n for n in before if n.startswith(("releases/", "register/", "contracts/"))},
            set(report["inputs"]["before"]),
        )
        self.assertNotIn(str(self.home), path.read_text(encoding="utf-8"))

    def test_the_same_inputs_give_the_same_report_in_another_process(self):
        self.package("releases", "bread", "1.0.0", BREAD, SHAPES)
        limit = "b:Loaf rdfs:subClassOf [ a owl:Restriction ; owl:onProperty b:price ; owl:minCardinality 1 ] .\n"
        self.trial(BREAD + field("allergen") + field("salt") + limit, "1.1.0-rc.1", STRICTER)
        self.query(
            QUERY + "SELECT ?field WHERE { { ?field rdfs:domain b:Loaf } UNION { b:Loaf rdfs:subClassOf ?field } }"
        )
        path = self.write("register/loaf.ttl", PREFIXES + "b:loaf1 a b:Loaf ; b:price 3 .\n[] a b:Loaf ; b:price 4 .\n")
        self.edit("register/till.toml", ("records = {}", f'records = {{ "loaf.ttl" = "{sha(path)}" }}'))
        self.assertIn(b"a blank node", self.made_three_times())

    def test_a_blank_node_that_a_package_check_names_is_the_same_in_every_report(self):
        self.trial(BREAD + field("allergen") + "[] a b:Loaf .\n", "1.1.0-rc.1", SHAPES)
        self.assertIn(b"on a blank node", self.made_three_times())

    def test_rows_that_may_come_in_any_order_are_sorted(self):
        self.query(QUERY + "SELECT ?field WHERE { ?field rdfs:domain b:Loaf } ORDER BY DESC(?field)")
        [question] = [q for q in self.assess()["questions"] if q["id"] == "CQ1"]
        self.assertEqual(question["candidate"]["observed"], [[f"<{B}{n}>"] for n in ("allergen", "price", "weight")])

    def test_the_order_of_rows_decides_nothing(self):
        # Two wrong rows for one expected row: whichever the checker saw first would name the difference.
        self.write("contracts/cq1.toml", CQ1.replace(f"['<{B}weight>'], ", ""))
        found = set()
        for order in ("ASC", "DESC"):
            self.query(
                QUERY + 'SELECT ?field WHERE { { b:price rdfs:label "price"@en . BIND(b:price AS ?field) '
                "FILTER NOT EXISTS { b:allergen ?p ?o } } UNION { b:allergen rdfs:label ?l . VALUES ?field "
                f'{{ b:other "{B}price" }} }} }} ORDER BY {order}(isIRI(?field))'
            )
            [question] = [q for q in self.assess()["questions"] if q["id"] == "CQ1"]
            self.assertEqual(question["result"], "changed")
            found.add(json.dumps(question["candidate"]))
        self.assertEqual(len(found), 1)

    def made_three_times(self):
        """The one report that three processes make of the same inputs."""
        made = set()
        for seed in ("1", "2", "3"):
            subprocess.run(
                [
                    sys.executable,
                    "-B",
                    impact.__file__,
                    "assess",
                    str(self.home / "assessment.toml"),
                    "--as-of",
                    str(DAY),
                    "--report",
                    str(self.home / f"r{seed}.json"),
                ],
                env={**os.environ, "PYTHONHASHSEED": seed},
                capture_output=True,
            )
            made.add((self.home / f"r{seed}.json").read_bytes())
        self.assertEqual(len(made), 1)
        return made.pop()

    def test_a_report_holds_until_something_it_read_changes(self):
        path = self.report()[2]
        self.assertEqual(impact.still_holds(self.home / "assessment.toml", path, DAY), [])
        self.edit("register/till.toml", ('criticality = "high" ', 'criticality = "low" '))
        self.assertEqual(impact.still_holds(self.home / "assessment.toml", path, DAY), ["register/till.toml changed"])
        self.write(
            "register/new.toml",
            (self.home / "register/till.toml").read_text(encoding="utf-8").replace('id = "till"', 'id = "new"'),
        )
        self.assertIn("register/new.toml is new", impact.still_holds(self.home / "assessment.toml", path, DAY))

    def test_a_report_ages_with_the_records_that_it_rests_on(self):
        path = self.report()[2]
        self.assertEqual(impact.still_holds(self.home / "assessment.toml", path, date(2027, 3, 10)), [])
        [reason] = impact.still_holds(self.home / "assessment.toml", path, date(2027, 3, 11))
        self.assertIn("on 2027-03-11 the verdict is breaks", reason)
        self.assertIn("its record is out of date", reason)

    def test_a_report_ends_when_a_consumer_retires(self):
        self.query(BY_LABEL)
        self.edit("register/till.toml", ('status = "active" ', 'status = "retired"\nretired_on = 2026-12-24 '))
        path = self.report()[2]
        self.assertEqual(impact.still_holds(self.home / "assessment.toml", path, date(2026, 12, 23)), [])
        [reason] = impact.still_holds(self.home / "assessment.toml", path, date(2026, 12, 24))
        self.assertIn("the verdict is keeps, with other consumers", reason)

    def test_a_comparison_that_stopped_early_still_depends_on_every_input(self):
        path = self.write("register/loaf.ttl", PREFIXES)
        self.edit("register/till.toml", ("records = {}", f'records = {{ "loaf.ttl" = "{sha(path)}" }}'))
        self.package("trial", "bread", "1.1.0-rc.1", BREAD, needs={"grain": "4.0.0"})
        self.pins(baseline=("bread", "1.0.0"), candidate=("bread", "1.1.0-rc.1"))
        path = self.report()[2]
        self.assertIsNone(json.loads(path.read_bytes())["changes"])
        for name in ("contracts/cq1.rq", "register/loaf.ttl", "trial/bread/1.1.0-rc.1/bread.ttl"):
            before = (self.home / name).read_bytes()
            self.write(name, before.decode() + "# more\n")
            self.assertEqual(impact.still_holds(self.home / "assessment.toml", path, DAY), [f"{name} changed"])
            self.write(name, before.decode())

    def test_an_edited_report_does_not_hold(self):
        path = self.report()[2]
        path.write_text(path.read_text(encoding="utf-8").replace('"verdict": "breaks"', '"verdict": "keeps"'), encoding="utf-8", newline="\n")
        [reason] = impact.still_holds(self.home / "assessment.toml", path, DAY)
        self.assertIn("it was edited", reason)
        path.write_text("{}", encoding="utf-8", newline="\n")
        with self.assertRaises(impact.BadInput):
            impact.still_holds(self.home / "assessment.toml", path, DAY)

    def test_a_report_whose_input_is_gone_does_not_hold(self):
        path = self.report()[2]
        (self.home / "contracts/cq1.rq").unlink()
        [reason] = impact.still_holds(self.home / "assessment.toml", path, DAY)
        self.assertIn("it cannot be made again: cannot read", reason)

    def test_a_report_is_new_and_stays_out_of_the_folders_it_is_about(self):
        self.report()
        self.assertEqual(self.report()[0], 2)
        for name in ("releases/r.json", "trial/bread/r.json", "register/r.json", "none/r.json"):
            self.assertEqual(self.report(name)[0], 2, name)
            self.assertFalse((self.home / name).exists())

    def test_each_verdict_has_its_exit_code(self):
        self.assertEqual(self.report()[0], 1)
        self.query(BY_LABEL)
        self.assertEqual(self.report("kept.json")[0], 0)
        self.edit("register/till.toml", ('supported = ["1.0.0"]', "supported = []"))
        self.assertEqual(self.report("open.json")[0], 3)

    def test_pin_prints_what_an_assessment_names(self):
        code, said = self.run_main("pin", self.home / "releases/bread/1.0.0", self.home / "questions.toml")
        self.assertEqual(code, 0)
        self.assertIn(
            f'bread = {{ version = "1.0.0", manifest = "{sha(self.home / "releases/bread/1.0.0/manifest.json")}" }}',
            said,
        )
        self.assertIn(sha(self.home / "questions.toml"), said)
        self.assertEqual(self.run_main("pin", self.home / "none")[0], 2)

    def test_a_file_that_changes_during_the_run_stops_it(self):
        real = impact.ask_all

        def ask_all(*args):
            found = real(*args)
            self.edit("register/till.toml", ("the till desk", "another desk"))
            return found

        impact.ask_all = ask_all
        self.addCleanup(setattr, impact, "ask_all", real)
        with self.assertRaisesRegex(impact.BadInput, "register/till.toml. Run again"):
            self.assess()


class Input(Bakery):
    def test_input_that_is_not_valid_is_refused(self):
        for name, old, new in (
            ("assessment.toml", "assessment/1", "assessment/2"),
            ("assessment.toml", 'asked_by = "counter staff"', ""),
            ("assessment.toml", 'came_from = "direct"', 'came_from = "me"'),
            ("assessment.toml", 'class = "minor"', 'class = "small"'),
            ("assessment.toml", "on = 2026-12-20", 'on = "2026-12-20"'),
            ("assessment.toml", "on = 2026-12-20", "on = 2026-12-23"),
            ("assessment.toml", "answers_to_change = []", 'answers_to_change = ["CQ9"]'),
            ("assessment.toml", "packages.bread", 'packages."../bread"'),
            ("assessment.toml", '"1.0.0"', '"1.0"'),
            ("assessment.toml", '# verified = "', 'verified = "'),
            ("assessment.toml", "data = {}", 'data = { "a" = "b" }'),
            ("assessment.toml", 'register = "register"', 'register = "contracts"'),
            ("questions.toml", 'id = "CQ2"', 'id = "CQ1"'),
            ("questions.toml", "waits_for", "contract"),
            ("questions.toml", 'waits_for = "the oven module"', ""),
            ("questions.toml", 'id = "CQ1"', 'id = "CQ3"'),
            ("contracts/cq1.toml", "exp", "Exp"),
            ("contracts/cq1.rq", "SELECT", "SELEKT"),
            ("register/till.toml", 'criticality = "high"', 'criticality = "none"'),
            ("register/till.toml", "properties = []", "properties = []\nextra = 1"),
            ("register/till.toml", "properties = []", ""),
            ("register/till.toml", 'status = "active"', 'status = "retired"'),
            ("register/till.toml", "[uses]", "[used]"),
            ("register/till.toml", 'question = "CQ1"', 'question = "CQ2"'),
            ("register/till.toml", "supported =", "support ="),
            ("register/till.toml", "scope =", "scopes ="),
            ("register/register.toml", "= 90", "= 0"),
            ("register/register.toml", "words =", "said ="),
            ("register/register.toml", "[[coverage]]", "[coverage]"),
        ):
            with self.subTest(f"{name}: {new}"):
                before = (self.home / name).read_bytes()
                self.edit(name, (old, new))
                self.assertEqual(self.run_main("assess", self.home / "assessment.toml", "--as-of", DAY)[0], 2)
                (self.home / name).write_bytes(before)
        shutil.copy(self.home / "register/till.toml", self.home / "register/copy.toml")
        self.assertEqual(self.run_main("assess", self.home / "assessment.toml", "--as-of", DAY)[0], 2)


if __name__ == "__main__":
    unittest.main()
