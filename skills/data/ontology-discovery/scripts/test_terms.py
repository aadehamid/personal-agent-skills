"""Tests for terms.py: build a matcher from approved SKOS labels, and find candidate concepts in a permitted document.

Run: uv run --no-project --python=">=3.11" --with spacy==3.8.21 --with rdflib python -m unittest test_terms
Without spaCy or rdflib, the tests that need them skip; REQUIRE_SPACY=1 and REQUIRE_RDFLIB=1 turn a skip into a failure.
"""
import importlib.util
import itertools
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unicodedata
import unittest
import unittest.mock
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.dont_write_bytecode = True
sys.path.insert(0, str(HERE))
import terms  # noqa: E402
import test_extract as te  # noqa: E402


def needs(*modules):
    absent = [m for m in modules
              if importlib.util.find_spec(m) is None and os.environ.get(f"REQUIRE_{m.upper()}") != "1"]
    return unittest.skipIf(absent, f"not installed: {', '.join(absent)}")


PREFIXES = """@prefix skos: <http://www.w3.org/2004/02/skos/core#> .
@prefix owl: <http://www.w3.org/2002/07/owl#> .
@prefix dcterms: <http://purl.org/dc/terms/> .
@prefix xsd: <http://www.w3.org/2001/XMLSchema#> .
"""
LENDING = PREFIXES + """@prefix l: <https://example.org/lending/> .
l:exposure a skos:Concept ; skos:inScheme l:scheme ; dcterms:dateAccepted "2026-01-05"^^xsd:date ;
    skos:prefLabel "exposure"@en, "engagement"@fr ; skos:altLabel "amount owed"@en, "amount outstanding"@en-GB ;
    skos:hiddenLabel "expozure"@en .
l:default a skos:Concept ; skos:inScheme l:scheme ; dcterms:dateAccepted "2026-01-05"^^xsd:date ;
    skos:prefLabel "probability of default"@en ; skos:altLabel "chairman's list"@en .
l:old a skos:Concept ; skos:inScheme l:scheme ; dcterms:dateAccepted "2020-01-05"^^xsd:date ; owl:deprecated true ;
    skos:prefLabel "gearing"@en .
l:draft a skos:Concept ; skos:inScheme l:scheme ; skos:prefLabel "haircut"@en .
l:other a skos:Concept ; skos:inScheme l:elsewhere ; dcterms:dateAccepted "2026-01-05"^^xsd:date ;
    skos:prefLabel "covenant"@en .
"""
CLIMATE = PREFIXES + """@prefix c: <https://example.org/climate/> .
c:exposure a skos:Concept ; skos:inScheme c:scheme ; skos:prefLabel "Exposure"@en .
"""
MEMO = """# Lending memo
The exposure rose in May. An expozure was found.
The amount owed by the caf\u00e9 is small.

It uses PD, but it never uses pd.
Gearing, haircut and the chairman's list are old words.
A moratorium is new.
"""
L, C = "https://example.org/lending/", "https://example.org/climate/"


class Project(te.Project):
    def __init__(self, case, memo=MEMO):
        super().__init__(case)
        self.source("S1", "memo.md", memo)
        self.vocabularies, self.abbreviations = [], [{"text": "PD", "concept": L + "default"}]
        self.rights = ["read", "approve"]
        self.limit = None
        self.excluded = [{"concept": L + "default", "label": "chairman's list", "reason": "restricted"}]
        self.vocabulary("LEND", "lending.ttl", LENDING, scheme=L + "scheme", scope="retail lending", hidden="permitted")
        self.vocabulary("CLIM", "climate.ttl", CLIMATE, scheme=C + "scheme", scope="natural hazards",
                        approval="whole vocabulary")

    def vocabulary(self, vid, name, text, **extra):
        self.file(name, text)
        self.vocabularies.append({"id": vid, "path": name, "sha256": te.sha(text.encode()), "approval": "each concept",
                                  **extra})

    def write_profile(self, **head):
        body = "".join(f"{k} = {te.toml_value(v)}\n" for k, v in {
            "terms": "ontology-terms/1", "version": "2026.12", "language": "en", "approved_by": "steward",
            **head}.items())
        for name, tables in (("vocabulary", self.vocabularies), ("abbreviation", self.abbreviations),
                             ("exclude", self.excluded)):
            for t in tables:
                body += f"\n[[{name}]]\n" + "".join(f"{k} = {te.toml_value(v)}\n" for k, v in t.items())
        return self.file("terms.toml", body)

    def call(self, *args, env=None):
        wrapper = te.WRAPPER.replace('if os.environ.get("BLOCK_SPACY"):',
                                     'if os.environ.get("BLOCK_RDFLIB"):\n    sys.modules["rdflib"] = None\n'
                                     'if os.environ.get("BLOCK_SPACY"):')
        r = subprocess.run([sys.executable, "-c", wrapper, str(HERE / "terms.py"), *map(str, args)],
                           capture_output=True, text=True, cwd=self.dir,
                           env={"PATH": os.environ["PATH"], "PYTHONDONTWRITEBYTECODE": "1", **(env or {})}, encoding="utf-8")
        self.case.assertNotIn("NETWORK ATTEMPT", r.stderr)
        self.case.assertNotIn("Traceback", r.stderr)
        return r.returncode, r.stdout + r.stderr

    def build(self, name="matcher.json", env=None, **head):
        roster = self.file("authority.toml", 'authority = "ontology-authority/1"\n[[holder]]\nwho = "steward"\n'
                           f"may_grant = {json.dumps(self.rights)}\n"
                           + (f"targets = {json.dumps(self.limit)}\n" if self.limit else ""))
        code, out = self.call("build", "--profile", self.write_profile(**head), "--authority", roster,
                              "--matcher", self.dir / name, env=env)
        path = self.dir / name
        return code, out, json.loads(path.read_text(encoding="utf-8")) if path.exists() else None

    def match(self, name="report.json", matcher="matcher.json", source="S1", env=None):
        path = self.dir / name
        code, out = self.call("match", "--profile", self.dir / "terms.toml", "--matcher", self.dir / matcher,
                              "--sources", self.write_sources(), "--source", source, "--report", path, env=env)
        return code, out, json.loads(path.read_text(encoding="utf-8")) if path.exists() else None

    def both(self):
        code, out, _ = self.build()
        self.case.assertIn(code, (0, 1), out)
        return self.match()


def found(report):
    return {(i["text"], c["concept"].split("example.org/")[1], tuple(m["predicate"] for m in c["matched_as"]))
            for i in report["items"] for c in i["candidates"]}


@needs("rdflib")
class Build(unittest.TestCase):
    def test_every_entry_keeps_where_its_label_comes_from(self):
        code, out, m = Project(self).build()
        self.assertEqual(code, 0, out)
        entry = next(e for e in m["entries"] if e["text"] == "amount outstanding")
        self.assertEqual(entry, {"concept": L + "exposure", "scheme": L + "scheme", "scope": "retail lending",
                                 "predicate": "altLabel", "language": "en-gb", "text": "amount outstanding",
                                 "display": "exposure"})
        self.assertEqual([(v["id"], v["sha256"]) for v in m["vocabularies"]],
                         [("LEND", te.sha(LENDING.encode())), ("CLIM", te.sha(CLIMATE.encode()))])
        self.assertEqual((m["version"], m["approved_by"]), ("2026.12", "steward"))

    def test_only_approved_labels_enter(self):
        m = Project(self).build()[2]
        text = json.dumps(m)
        for word in ("gearing", "haircut", "chairman", "engagement", "covenant"):
            self.assertNotIn(word, text)
        self.assertEqual(m["left_out"], {"deprecated concepts": 1, "concepts not approved": 1, "excluded concepts": 0,
                                         "excluded labels": 1, "hidden labels not permitted": 0,
                                         "labels not in the profile's language": 1,
                                         "concepts without a preferred label": 0,
                                         "members of a scheme that the file does not say are concepts": 0,
                                         "labels that cannot be matched": 0})

    def one(self, body, **extra):
        """A project whose only vocabulary holds the lending prefixes and these concepts."""
        p = Project(self)
        p.vocabularies, p.abbreviations, p.excluded = [], [], []
        p.vocabulary("LEND", "lending.ttl", PREFIXES + "@prefix l: <https://example.org/lending/> .\n" + body,
                     scheme=L + "scheme", scope="retail lending", **{"approval": "whole vocabulary", **extra})
        return p

    def test_only_someone_who_may_approve_can_sign_the_profile(self):
        p = Project(self)
        p.rights = ["read"]
        for head in ({}, {"approved_by": "somebody"}):
            code, out, m = p.build(**head)
            self.assertEqual((code, m), (2, None), out)
            self.assertIn("authority roster", out)
            p.rights = ["read", "approve"]
        p.limit = ["lending.ttl"]
        code, out, m = p.build()
        self.assertEqual((code, m), (2, None), out)
        self.assertIn("limits them to named files", out)

    def test_any_mark_of_deprecation_but_false_keeps_a_concept_out(self):
        for mark, out_of_it in (('"true"', 1), ('"yes"@en', 1), ('"1"^^xsd:boolean', 1), ("l:newer", 1), ("false", 0)):
            m = self.one("l:a a skos:Concept ; skos:inScheme l:scheme ; skos:prefLabel \"loan\"@en ;\n"
                         f"  owl:deprecated {mark} .\n"
                         'l:b a skos:Concept ; skos:inScheme l:scheme ; skos:prefLabel "limit"@en .\n').build()[2]
            self.assertEqual(m["left_out"]["deprecated concepts"], out_of_it, mark)

    def test_a_concept_deprecated_in_one_vocabulary_stays_out_of_every_other(self):
        body = 'l:a a skos:Concept ; skos:inScheme {} ; skos:prefLabel "loan"@en {}.\n'
        p = self.one(body.format("l:scheme", "") + 'l:b a skos:Concept ; skos:inScheme l:scheme ; '
                     'skos:prefLabel "limit"@en .\n')
        p.vocabulary("TWO", "two.ttl", PREFIXES + "@prefix l: <https://example.org/lending/> .\n"
                     + body.format("l:other", "; owl:deprecated true ")
                     + 'l:c a skos:Concept ; skos:inScheme l:other ; skos:prefLabel "fee"@en .\n',
                     scheme=L + "other", scope="fees", approval="whole vocabulary")
        code, out, m = p.build()
        self.assertEqual({e["text"] for e in m["entries"]}, {"limit", "fee"}, out)
        self.assertEqual(m["left_out"]["deprecated concepts"], 2)

    def two(self, first, second, **extra):
        """A project with two vocabularies that share the lending namespace, and nothing else."""
        p = self.one(first + 'l:b a skos:Concept ; skos:inScheme l:scheme ; skos:prefLabel "limit"@en .\n', **extra)
        p.vocabulary("TWO", "two.ttl", PREFIXES + "@prefix l: <https://example.org/lending/> .\n" + second
                     + 'l:c a skos:Concept ; skos:inScheme l:other ; skos:prefLabel "fee"@en .\n',
                     scheme=L + "other", scope="fees", approval="whole vocabulary")
        return p

    LOAN = 'l:a a skos:Concept ; skos:inScheme l:scheme ; skos:prefLabel "loan"@en ; skos:altLabel "advance"@en .\n'

    def test_a_statement_about_a_concept_counts_in_any_file_without_membership(self):
        code, out, m = self.two(self.LOAN, "l:a owl:deprecated true .\n").build()
        self.assertEqual({e["text"] for e in m["entries"]}, {"limit", "fee"}, out)
        p = self.two(self.LOAN, 'l:a skos:hiddenLabel "advance"@en, "lown"@en .\n', hidden="permitted")
        p.abbreviations = [{"text": "lown", "concept": L + "a"}]
        self.refused(p, "abbreviation 1 is a label")
        p.abbreviations = []
        self.assertIn("advance", {e["text"] for e in p.build()[2]["entries"]})      # shown as an alternative label too
        for tag in ("en", "fr"):        # an excluded label that another file, or language, prefers
            p = self.two(self.LOAN, f'l:a skos:prefLabel "advance"@{tag} .\n')
            p.excluded = [{"concept": L + "a", "label": "advance", "reason": "restricted"}]
            self.assertEqual({e["text"] for e in p.build()[2]["entries"]}, {"limit", "fee"}, tag)

    def test_a_retired_scheme_is_refused(self):
        self.refused(self.one(self.LOAN + "l:scheme owl:deprecated true .\n"), "deprecated")
        self.refused(self.two(self.LOAN, "l:scheme owl:deprecated true .\n"), "deprecated")

    def test_an_exclusion_holds_in_every_scheme(self):
        second = self.LOAN.replace("l:scheme", "l:other").replace("loan", "credit")
        others = {"limit", "fee"}
        for label, left in (("loan", others), ("credit", others), ("advance", others | {"loan", "credit"})):
            p = self.two(self.LOAN, second)
            p.excluded = [{"concept": L + "a", "label": label, "reason": "restricted"}]
            code, out, m = p.build()
            self.assertEqual({e["text"] for e in m["entries"]}, left, out)

    def test_an_abbreviation_is_no_way_around_a_hidden_label(self):
        for text in ("expozure", "EXPOZURE", "expozition"):     # the last is hidden in another language
            p = Project(self)
            del p.vocabularies[0]["hidden"]
            changed = LENDING.replace('"expozure"@en', '"expozure"@en, "expozition"@fr')
            p.file("lending.ttl", changed)
            p.vocabularies[0]["sha256"] = te.sha(changed.encode())
            p.abbreviations = [{"text": text, "concept": L + "exposure"}]
            self.refused(p, "abbreviation 1 is a label")

    def test_no_other_spelling_brings_back_a_refused_label(self):
        """A refusal compares labels at least as broadly as a match does."""
        for label, ways in (("risk - code", ("risk-code", "RISK -CODE", "risk- code")), ("m\u00b2", ("m2", "M\u00b2")),
                            ("fee , schedule", ("fee, schedule",)), ("Ma\u00dfe", ("MASSE", "masse")),
                            ("\u30ab\uff9e", ("\u30ab \uff9e", "\u30ac")), ("bad debt", ("bad\u00ad debt",)),
                            ("\u210c edge", ("h edge",))):
            for text in ways:
                body = self.LOAN.replace('"advance"@en', f'"advance"@en ; skos:%s "{label}"@en')
                p = self.one(body % "hiddenLabel")
                p.abbreviations = [{"text": text, "concept": L + "a"}]
                self.refused(p, "abbreviation 1 is a label")
                p = self.one(body % "altLabel" + f'l:a skos:altLabel "{text}"@en .\n')
                p.excluded = [{"concept": L + "a", "label": label, "reason": "restricted"}]
                code, out, m = p.build()
                self.assertEqual({e["text"] for e in m["entries"]}, {"loan", "advance"}, (label, text, out))

    def test_a_shown_label_lifts_no_other_spelling_of_a_hidden_one(self):
        body = self.LOAN.replace('"advance"@en', '"m2"@en ; skos:hiddenLabel "m\u00b2"@en')
        for text, code in (("m2", 0), ("M2", 0), ("m\u00b2", 2)):
            p = self.one(body)
            p.abbreviations = [{"text": text, "concept": L + "a"}]
            self.assertEqual(p.build()[0], code, text)

    def test_a_label_with_other_words_lifts_no_hidden_one(self):
        body = self.LOAN.replace('"advance"@en', '"risk code"@en ; skos:hiddenLabel "riskcode"@en')
        for text, code in (("RISK CODE", 0), ("riskcode", 2)):
            p = self.one(body)
            p.abbreviations = [{"text": text, "concept": L + "a"}]
            self.assertEqual(p.build()[0], code, text)

    def test_only_a_label_that_entered_lifts_a_hidden_one(self):
        hidden = self.LOAN.replace('"advance"@en', '"advance"@en ; skos:hiddenLabel "lown"@en')
        draft = 'l:a a skos:Concept ; skos:inScheme l:third ; skos:prefLabel "loan"@en ; skos:altLabel "lown"@en .\n'
        for accepted, refused in (("", True), ('l:a dcterms:dateAccepted "2026-01-05"^^xsd:date .\n', False)):
            p = self.two(hidden, hidden.replace("l:scheme", "l:other"))
            p.vocabularies[1]["hidden"] = "permitted"
            p.vocabulary("THREE", "three.ttl", PREFIXES + "@prefix l: <https://example.org/lending/> .\n" + draft
                         + accepted + 'l:d a skos:Concept ; skos:inScheme l:third ; skos:prefLabel "bond"@en .\n',
                         scheme=L + "third", scope="bonds")
            m = p.build()[2]
            self.assertEqual({e["predicate"] for e in m["entries"] if e["text"] == "lown"},
                             set() if refused else {"altLabel"})
            p.abbreviations = [{"text": "lown", "concept": L + "a"}]
            self.assertEqual(p.build("again.json")[0], 2 if refused else 0)

    def test_only_a_date_accepts_a_concept(self):
        for value, kept in (('"2026-01-05"^^xsd:date', True), ('"2026-01-05Z"^^xsd:date', True),
                            ('"2026-01-05T10:00:00.5+01:00"^^xsd:dateTime', True), ("false", False),
                            ('"not-a-date"^^xsd:date', False), ('"2026-02-30"^^xsd:date', False), ('"yes"', False),
                            ('"2026-01-05T10:00:00"^^xsd:date', False),
                            ('"10000-01-01"^^xsd:date', True), ('"-0001-12-31"^^xsd:date', True),
                            ('"12000-02-29"^^xsd:date', True), ('"11900-02-29"^^xsd:date', False),
                            ('"02026-01-05"^^xsd:date', False), ('"2026-13-05"^^xsd:date', False),
                            ('"2026-01-00"^^xsd:date', False), ('"2026-01-05T24:00:00Z"^^xsd:dateTime', True),
                            ('"2026-01-05T24:00:01Z"^^xsd:dateTime', False),
                            ('"2026-01-05T25:00:00"^^xsd:dateTime', False),
                            ('"2026-01-05+14:00"^^xsd:date', True), ('"2026-01-05+24:00"^^xsd:date', False),
                            ('"2026-01-05-14:30"^^xsd:date', False),
                            ('"2026-01-05+0\u0665:00"^^xsd:date', False), ('"2026-01-05"^^xsd:date, "no"', False)):
            p = self.one(self.LOAN + f"l:a dcterms:dateAccepted {value} .\n" + 'l:b a skos:Concept ; skos:inScheme '
                         'l:scheme ; skos:prefLabel "limit"@en ; dcterms:dateAccepted "2026-01-05"^^xsd:date .\n',
                         approval="each concept")
            self.assertEqual("loan" in {e["text"] for e in p.build()[2]["entries"]}, kept, value)

    def test_text_or_iris_that_are_not_valid_are_refused(self):
        self.refused(self.one(self.LOAN.replace('"advance"', '"adv\\uD800"')), "not valid")
        self.refused(self.one(self.LOAN + '<https://example.org/bad SECRET-MARKER> a skos:Concept ; '
                              'skos:inScheme l:scheme ; skos:prefLabel "bad"@en .\n'), "not valid")

    def test_a_member_that_skos_makes_a_concept_is_one(self):
        """Only a concept can be a top concept or stand in a SKOS relation, so its type need not be written."""
        for says in ("l:n skos:topConceptOf l:scheme .", "l:scheme skos:hasTopConcept l:n .",
                     "l:n skos:inScheme l:scheme ; skos:broader l:a .",
                     "l:n skos:inScheme l:scheme . l:a skos:related l:n .",
                     "l:n skos:inScheme l:scheme ; skos:exactMatch <https://example.org/%ZZ> ."):      # another's
            m = self.one(self.LOAN + says + ' l:n skos:prefLabel "new"@en .\n').build()[2]
            self.assertIn("new", {e["text"] for e in m["entries"]}, says)
            self.assertFalse(any(m["left_out"].values()), says)
        m = self.one(self.LOAN + 'l:n a skos:Collection ; skos:inScheme l:scheme ; '
                     'skos:prefLabel "new"@en .\n').build()[2]
        self.assertNotIn("new", {e["text"] for e in m["entries"]})
        self.assertEqual(m["left_out"]["members of a scheme that the file does not say are concepts"], 1)

    def test_a_concept_without_an_iri_is_refused(self):
        self.refused(self.one(self.LOAN + '[] a skos:Concept ; skos:inScheme l:scheme ; skos:prefLabel "x"@en .\n'),
                     "without an IRI")

    def test_a_file_may_start_with_a_byte_order_mark(self):
        p = self.one(self.LOAN)
        text = "\ufeff" + (p.dir / p.vocabularies[0]["path"]).read_text(encoding="utf-8")
        p.vocabularies = [{**p.vocabularies[0], "path": "bom.ttl", "sha256": te.sha(text.encode())}]
        p.file("bom.ttl", text)
        self.assertEqual(p.build()[0], 0)

    def test_a_preferred_label_that_cannot_be_matched_can_be_excluded(self):
        body = self.LOAN + 'l:n a skos:Concept ; skos:inScheme l:scheme ; skos:prefLabel "\u20ac"@en ; ' \
            'skos:altLabel "euro"@en .\n'
        p = self.one(body)
        p.excluded = [{"concept": L + "n", "label": "\u20ac", "reason": "restricted"}]
        m = p.build()[2]
        self.assertEqual((m["left_out"]["excluded concepts"], {e["concept"] for e in m["entries"]}), (1, {L + "a"}))

    def test_a_blank_preferred_label_is_no_name(self):
        for blank in ("", "  "):
            body = self.LOAN + f'l:n a skos:Concept ; skos:inScheme l:scheme ; skos:prefLabel "{blank}"@en'
            m = self.one(body + ' ; skos:altLabel "new"@en .\n').build()[2]
            self.assertEqual(m["left_out"]["concepts without a preferred label"], 1)
            self.assertEqual({e["concept"] for e in m["entries"]}, {L + "a"})
            m = self.one(body + ' ; skos:prefLabel "new"@en-gb .\n').build()[2]
            self.assertIn("new", {e["display"] for e in m["entries"]})

    def test_each_label_left_out_is_counted(self):
        m = self.one(self.LOAN + 'l:a skos:altLabel "\u20ac"@en, " \u20ac "@en, "prestamo", '
                     '"pr\u00eat"@fr .\n').build()[2]
        self.assertEqual({k: n for k, n in m["left_out"].items() if n},
                         {"labels that cannot be matched": 2, "labels not in the profile's language": 2})

    def test_a_vocabulary_that_is_too_large_or_missing_says_so(self):
        p = self.one(self.LOAN + "#" * (16 << 20) + "\n")
        self.refused(p, "at most 16777216 bytes")
        (p.dir / p.vocabularies[0]["path"]).unlink()
        self.refused(p, "missing")

    def test_an_iri_must_be_valid(self):
        for iri, good in (("https://example.org/a%20b", True), ("http://[::1]/a#b", True), ("urn:x:1", True),
                          ("https://example.org/caf\u00e9?x=(1)", True), ("https://example.org/%ZZ", False),
                          ("https://example.org/a b", False), ("https://example.org/a#b#c", False),
                          ("https://example.org/[a]", False), ("https://example.org/a@[::1]", False),
                          ("https://me@[::1]:80/a", True), ("https://[::1]a", False),
                          ("example", False), ("urn:", False), ("urn:#a", False)):
            self.assertEqual(bool(terms.IRI.fullmatch(iri)), good, iri)
        p = self.one(self.LOAN + '<https://example.org/%ZZ> a skos:Concept ; skos:inScheme l:scheme .\n')
        self.refused(p, "an IRI that is not valid")
        p = self.one(self.LOAN)
        p.vocabularies[0]["scheme"] = "https://example.org/bad scheme"
        self.refused(p, "scheme must be")

    def test_a_hidden_label_that_two_files_treat_differently_stays_out(self):
        hidden = 'l:a a skos:Concept ; skos:inScheme {} ; skos:prefLabel "loan"@en ; skos:hiddenLabel "lown"@en .\n'
        m = self.two(hidden.format("l:scheme"), hidden.format("l:other"), hidden="permitted").build()[2]
        self.assertNotIn("lown", json.dumps(m))
        self.assertEqual(m["left_out"]["hidden labels not permitted"], 2)

    def test_a_shown_label_that_is_also_hidden_is_matched_as_shown(self):
        body = self.LOAN.replace(" .\n", ' ; skos:hiddenLabel "Loan"@en .\n')
        for extra, kinds in (({}, {"prefLabel"}), ({"hidden": "permitted"}, {"prefLabel", "hiddenLabel"})):
            m = self.one(body, **extra).build()[2]
            self.assertEqual({e["predicate"] for e in m["entries"] if e["text"].lower() == "loan"}, kinds)

    def test_a_malformed_value_keeps_the_concept_out_and_is_not_repeated(self):
        for mark in ('"SECRET-MARKER"^^xsd:boolean', '"SECRET-MARKER"^^xsd:date', '"FALSE "^^xsd:boolean', '"false"'):
            p = self.one(f'l:a a skos:Concept ; skos:inScheme l:scheme ; skos:prefLabel "loan"@en ; '
                         f'owl:deprecated {mark} ; dcterms:dateAccepted "SECRET-MARKER"^^xsd:date .\n'
                         'l:b a skos:Concept ; skos:inScheme l:scheme ; skos:prefLabel "limit"@en .\n')
            code, out, m = p.build()
            self.assertEqual({e["text"] for e in m["entries"]}, {"limit"}, mark)
            self.assertNotIn("SECRET", out)
            self.assertEqual(len(out.splitlines()), 2, out)

    def test_a_relative_iri_for_a_concept_is_refused(self):
        concept = '{} a skos:Concept ; skos:inScheme l:scheme ; skos:prefLabel "loan"@en .\n'
        for iri in ("<a>", "<../a>", "<//host/a>", "<#a>", "<>"):
            self.refused(self.one(concept.format(iri)), "relative IRI")
        self.refused(self.one(self.LOAN + "<a> owl:deprecated true .\n"), "relative IRI")
        m = self.one("@base <https://example.org/base/> .\n" + concept.format("<a>")).build()[2]
        self.assertEqual(m["entries"][0]["concept"], "https://example.org/base/a")
        titled = self.one('<> a owl:Ontology ; skos:prefLabel "Lending terms"@en .\n' + self.LOAN)
        self.assertEqual(titled.build()[0], 0)          # the file's own title says nothing of a concept

    def test_a_label_that_cannot_be_matched_is_counted(self):
        m = self.one('l:a a skos:Concept ; skos:inScheme l:scheme ; skos:prefLabel "euro"@en ; '
                     f'skos:altLabel "\u20ac"@en , "\\n"@en , "{"x" * 1001}"@en .\n').build()[2]
        self.assertEqual([e["text"] for e in m["entries"]], ["euro"])
        self.assertEqual(m["left_out"]["labels that cannot be matched"], 3)

    def test_nothing_is_left_out_without_a_count(self):
        p = Project(self)
        p.vocabularies, p.abbreviations, p.excluded = [], [], []
        p.vocabulary("LEND", "lending.ttl", LENDING + 'l:thing skos:inScheme l:scheme ; skos:prefLabel "thing"@en .\n'
                     'l:bare a skos:Concept ; skos:inScheme l:scheme ; dcterms:dateAccepted "2026-01-05"^^xsd:date ;\n'
                     '    skos:prefLabel "untagged" .\n', scheme=L + "scheme", scope="retail lending")
        m = p.build()[2]
        self.assertEqual([m["left_out"][k] for k in ("members of a scheme that the file does not say are concepts",
                                                     "concepts without a preferred label",
                                                     "labels not in the profile's language",
                                                     "hidden labels not permitted")], [1, 1, 2, 1])

    def test_a_hidden_label_needs_permission(self):
        p = Project(self)
        del p.vocabularies[0]["hidden"]
        m = p.build()[2]
        self.assertNotIn("expozure", json.dumps(m))
        self.assertEqual(m["left_out"]["hidden labels not permitted"], 1)

    def test_an_excluded_preferred_label_takes_its_concept_out(self):
        p = Project(self)
        p.abbreviations = []
        p.excluded = [{"concept": L + "default", "label": "Probability of Default", "reason": "restricted"}]
        self.assertNotIn(L + "default", json.dumps(p.build()[2]))
        p = Project(self)
        p.abbreviations, p.excluded = [], [{"concept": L + "default", "reason": "restricted"}]
        m = p.build()[2]
        self.assertNotIn(L + "default", json.dumps(m))
        self.assertEqual(m["left_out"]["excluded concepts"], 1)

    def test_the_same_input_gives_the_same_bytes(self):
        p = Project(self)
        p.build("a.json")
        p.build("b.json")
        self.assertEqual((p.dir / "a.json").read_bytes(), (p.dir / "b.json").read_bytes())

    def refused(self, p, words, **head):
        code, out, m = p.build(**head)
        self.assertEqual((code, m), (2, None), out)
        self.assertIn(words, out)

    def test_input_that_nobody_approved_is_refused(self):
        p = Project(self)
        p.file("lending.ttl", LENDING.replace("exposure\"@en", "exposition\"@en"))
        self.refused(p, "not the version")
        for change, words in ((lambda p: p.vocabularies[0].update(scheme=L + "none"), "vocabulary 1 holds no concept"),
                              (lambda p: p.abbreviations.append({"text": "GR", "concept": L + "old"}),
                               "abbreviation 2"),
                              (lambda p: p.abbreviations.append({"text": "X", "concept": L + "none"}),
                               "abbreviation 2"),
                              (lambda p: p.abbreviations.append({"text": "Chairman's list", "concept": L + "default"}),
                               "abbreviation 2"),
                              (lambda p: p.excluded.append({"concept": L + "none", "reason": "x"}), "exclude 2"),
                              (lambda p: p.excluded.append({"concept": L + "exposure", "label": "none", "reason": "x"}),
                               "exclude 2"),
                              (lambda p: p.vocabularies[0].update(approval="some"), "approval"),
                              (lambda p: p.vocabularies[0].update(hidden="yes"), "hidden"),
                              (lambda p: p.vocabularies[1].update(id="LEND"), "vocabulary 2"),
                              (lambda p: p.vocabularies[0].update(path="../x.ttl"), "leaves its folder")):
            p = Project(self)
            change(p)
            self.refused(p, words)
        self.refused(Project(self), "terms = ", terms="ontology-terms/2")

    def test_a_vocabulary_that_is_not_sound_is_refused(self):
        for text, words in ((LENDING + "l:x l:y", "Turtle"),
                            (LENDING + 'l:exposure skos:prefLabel "risk"@en .', "two preferred labels"),
                            (LENDING + 'l:exposure skos:prefLabel " exposure"@en .', "two preferred labels")):
            p = Project(self)
            p.vocabularies = []
            p.vocabulary("LEND", "lending.ttl", text, scheme=L + "scheme", scope="retail lending")
            self.refused(p, words)


@needs("rdflib", "spacy")
class Match(unittest.TestCase):
    def test_a_homonym_gives_both_concepts_and_merges_neither(self):
        code, out, report = Project(self).both()
        item = next(i for i in report["items"] if i["text"] == "exposure")
        self.assertEqual([(c["concept"], c["scope"]) for c in item["candidates"]],
                         [(C + "exposure", "natural hazards"), (L + "exposure", "retail lending")])
        self.assertEqual((code, item["status"]), (1, "candidate"))
        self.assertTrue(any("exposure" in line and "2 concepts" in line for line in report["to_review"]), out)

    def test_restricted_deprecated_and_draft_labels_never_match(self):
        code, out, report = Project(self).both()
        self.assertFalse({"Gearing", "haircut", "chairman's list"} & {i["text"] for i in report["items"]})
        self.assertNotIn("chairman", out + json.dumps(report))

    def test_a_hidden_label_is_never_a_display_term(self):
        report = Project(self).both()[2]
        item = next(i for i in report["items"] if i["text"] == "expozure")
        self.assertEqual([(c["display"], c["matched_as"]) for c in item["candidates"]],
                         [("exposure", [{"predicate": "hiddenLabel", "language": "en"}])])

    def test_a_candidate_says_which_kind_and_language_of_label_matched(self):
        report = Project(self, "The amount outstanding, the amount owed and PD.\n").both()[2]
        self.assertEqual([(i["text"], i["candidates"][0]["matched_as"]) for i in report["items"]], [
            ("amount outstanding", [{"predicate": "altLabel", "language": "en-gb"}]),
            ("amount owed", [{"predicate": "altLabel", "language": "en"}]),
            ("PD", [{"predicate": "abbreviation", "language": "en"}])])

    def test_overlapping_terms_with_different_concepts_are_listed(self):
        p = Project(self, "The probability of default exposure is high.\n")
        p.vocabularies = []
        p.vocabulary("LEND", "lending.ttl", LENDING.replace('"amount owed"@en', '"default exposure"@en'),
                     scheme=L + "scheme", scope="retail lending")
        code, out, report = p.both()
        self.assertEqual([i["text"] for i in report["items"]],
                         ["probability of default", "default exposure", "exposure"])
        overlaps = [line for line in report["to_review"] if "overlap" in line]
        self.assertEqual(len(overlaps), 1, out)     # exposure lies inside another label of its own concept
        self.assertIn("items 1 and 2", overlaps[0])

    def test_an_overlap_is_listed_when_both_texts_may_name_the_same_two_concepts(self):
        p = Project(self, "A loan fee.\n")
        p.vocabularies, p.abbreviations, p.excluded = [], [], []
        p.vocabulary("ONE", "one.ttl", PREFIXES + "".join(
            f'<{L}{n}> a skos:Concept ; skos:inScheme <{L}s> ; skos:prefLabel "loan"@en ; '
            'skos:altLabel "loan fee"@en .\n' for n in "ab"), scheme=L + "s", scope="x", approval="whole vocabulary")
        code, out, report = p.both()
        self.assertEqual([line for line in report["to_review"] if "overlap" in line],
                         ["items 1 and 2 overlap and may name different concepts; a person decides"])

    def test_a_match_never_ends_inside_a_letter(self):
        p = Project(self, "\u4e2d\u0301\u6587 \u4e2d\u6587\n")
        p.vocabularies, p.abbreviations, p.excluded = [], [], []
        p.vocabulary("ONE", "one.ttl", PREFIXES + f'<{L}a> a skos:Concept ; skos:inScheme <{L}s> ; '
                     'skos:prefLabel "\u4e2d"@en .\n', scheme=L + "s", scope="x", approval="whole vocabulary")
        self.assertEqual([(i["text"], i["chars"]) for i in p.both()[2]["items"]], [("\u4e2d", [4, 5])])

    def test_what_could_not_be_read_as_usual_is_listed(self):
        p = Project(self, "\u1112\u1161\u11ab exposure\n\n" + "word " * 210000 + "exposure\n\nThe amount owed.\n")
        code, out, report = p.both()
        self.assertEqual({tuple(i["lines"]) for i in report["items"]}, {(1, 1), (3, 3), (5, 5)})
        self.assertTrue(any(line.startswith("lines 1-1 were matched without NFC") for line in report["to_review"]))
        self.assertEqual(report["unmatched_lines"], [])

    def test_words_do_not_depend_on_case(self):
        for label, text in (("can't pay", "CAN'T PAY"), ("vs. rate", "VS. RATE"), ("Ma\u00dfe", "MASSE"),
                            ("Masse", "MA\u00dfE"), ("\u0130stanbul fee", "i\u0307stanbul FEE"), ("10km", "10KM")):
            p = Project(self, f"One {text} two.\n")
            p.vocabularies, p.abbreviations, p.excluded = [], [], []
            p.vocabulary("ONE", "one.ttl", PREFIXES + f"<{L}a> a skos:Concept ; skos:inScheme <{L}s> ; "
                         f'skos:prefLabel "{label}"@en .\n', scheme=L + "s", scope="x", approval="whole vocabulary")
            self.assertEqual([i["text"] for i in p.both()[2]["items"]], [text], label)

    def test_labels_equal_but_for_case_folding_are_both_given(self):
        p = Project(self, "MASSE\n")
        p.vocabularies, p.abbreviations, p.excluded = [], [], []
        p.vocabulary("ONE", "one.ttl", PREFIXES + "".join(
            f'<{L}{n}> a skos:Concept ; skos:inScheme <{L}s> ; skos:prefLabel "{label}"@en .\n'
            for n, label in (("size", "Ma\u00dfe"), ("mass", "Masse"))), scheme=L + "s", scope="x",
            approval="whole vocabulary")
        code, out, report = p.both()
        self.assertEqual([len(i["candidates"]) for i in report["items"]], [2], out)

    def test_a_byte_order_mark_hides_nothing(self):
        p = Project(self, "\ufeffexposure\nexposure\n")
        report = p.both()[2]
        self.assertEqual([(i["text"], i["chars"], i["bytes"]) for i in report["items"]],
                         [("exposure", [1, 9], [3, 11]), ("exposure", [10, 18], [12, 20])])

    def test_a_byte_order_mark_does_not_join_a_heading_to_the_next_line(self):
        for memo, chars, unmatched in (("# Risk\nexposure rose.\n", [7, 15], [[1, 1]]), ("\nexposure\n", [1, 9], [])):
            for mark in ("", "\ufeff"):
                p = Project(self, mark + memo)
                p.vocabularies, p.abbreviations, p.excluded = [], [], []
                p.vocabulary("ONE", "one.ttl", PREFIXES + f'<{L}a> a skos:Concept ; skos:inScheme <{L}s> ; '
                             'skos:prefLabel "risk exposure"@en ; skos:altLabel "exposure"@en .\n', scheme=L + "s",
                             scope="x", approval="whole vocabulary")
                report = p.both()[2]
                self.assertEqual([(i["text"], i["chars"]) for i in report["items"]],
                                 [("exposure", [n + len(mark) for n in chars])], ascii(mark + memo))
                self.assertEqual(report["unmatched_lines"], unmatched)

    def test_a_mark_after_a_line_break_keeps_its_place(self):
        p = Project(self, "first\n\u0301loan\n")
        p.vocabularies, p.abbreviations, p.excluded = [], [], []
        p.vocabulary("ONE", "one.ttl", PREFIXES + f'<{L}a> a skos:Concept ; skos:inScheme <{L}s> ; '
                     'skos:prefLabel "\u0301loan"@en .\n', scheme=L + "s", scope="x", approval="whole vocabulary")
        report = p.both()[2]
        self.assertEqual([(i["chars"], i["lines"]) for i in report["items"]], [([6, 11], [2, 2])])
        self.assertEqual(report["unmatched_lines"], [[1, 1]])

    def test_a_ligature_matches_its_letters_except_in_an_abbreviation(self):
        p = Project(self, "The \ufb01nance team and the \ufb01x.\n")
        p.vocabularies, p.excluded = [], []
        p.vocabulary("ONE", "one.ttl", PREFIXES + f'<{L}a> a skos:Concept ; skos:inScheme <{L}s> ; '
                     'skos:prefLabel "finance"@en .\n', scheme=L + "s", scope="x", approval="whole vocabulary")
        p.abbreviations = [{"text": "fix", "concept": L + "a"}]
        self.assertEqual([i["text"] for i in p.both()[2]["items"]], ["\ufb01nance"])

    def test_a_source_that_cannot_be_matched_gets_this_tools_advice(self):
        for change, words in (({"kind": "compiled", "compiled_from": "S0", "method": "converter"}, "match an original"),
                              ({"sha256": "0" * 64}, "then match"), ({}, "matching needs the whole file as text")):
            p = Project(self)
            if "kind" in change:
                p.source("S0", "first.md", "The exposure rose.\n")
            p.source("S2", "other.md", "The exposure rose.\n" if change else b"\xff exposure\n", **change)
            p.build()
            code, out, report = p.match(source="S2")
            self.assertEqual((code, report), (2, None), out)
            self.assertIn(words, out)
            self.assertNotIn("extract", out)

    def test_what_spacy_is_given_is_screened_as_it_is_given(self):
        for memo, title in (("A plan\n!!!\n??? now.", "!!! ???"), ("A\nplan !!!\n??? now.", "!!!  ???")):
            p = Project(self, memo + "\n\nThe exposure rose.\n")
            p.source("P1", "private.md", "nothing alike\n", access="restricted", title=title)
            p.build()
            code, out, report = p.match(env={"SPY": str(p.dir / "spy.txt")})
            self.assertNotIn("!!! ???", (p.dir / "spy.txt").read_text(encoding="utf-8"))
            self.assertEqual([i["text"] for i in report["items"]], ["exposure"])
            self.assertTrue(any(line.startswith("lines 1-3 were withheld before") for line in report["to_review"]), out)

    def test_a_vocabulary_that_gives_no_label_is_screened_too(self):
        p = Project(self)
        p.vocabulary("DRAFT", "draft.ttl", PREFIXES + f"<{L}n> a skos:Concept ; skos:inScheme <{L}new> .\n",
                     scheme=L + "new", scope="Internal pricing memorandum")
        p.source("P1", "private.md", "nothing alike\n", access="restricted", title="Internal  pricing, memorandum")
        self.assertEqual(p.build()[0], 0)
        code, out, report = p.match()
        self.assertEqual((code, report), (2, None))
        self.assertNotIn("Internal", out)

    def test_a_title_in_the_report_is_screened_whatever_its_spacing(self):
        p = Project(self)
        p.source("S2", "other.md", "The exposure rose.\n", title="Internal pricing")
        p.source("P1", "private.md", "nothing alike\n", access="restricted", title="Internal,  pricing")
        p.build()
        code, out, report = p.match(source="S2")
        self.assertEqual((code, report), (2, None), out)

    def test_a_source_id_is_compared_whole(self):
        copied = "the-north-desk-plans-a-large-sale"        # an id that repeats a restricted passage
        for sid, code in (("S1-B", 1), ("P1", 2), ("Internal-pricing", 2), (copied, 2)):
            p = Project(self)
            p.sources = []
            p.source(sid, "memo.md", "The exposure rose.\n", title="Memo", version="issue 1")
            p.source("S1", "private.md", "The north desk plans a large sale.\n", access="restricted", title="P1")
            p.source("X1", "other.md", "nothing alike either\n", access="restricted", title="Internal,  pricing")
            p.build()
            self.assertEqual(p.match(source=sid)[0], code, sid)

    def test_a_title_and_version_are_screened_together(self):
        p = Project(self)
        p.source("S2", "other.md", "The exposure rose.\n", title="Internal", version="pricing")
        p.source("P1", "private.md", "nothing alike\n", access="restricted", title="Internal, pricing 7")
        p.build()
        self.assertEqual(p.match(source="S2")[0], 1)
        p.sources[-1]["title"] = "Internal pricing"
        self.assertEqual(p.match("again.json", source="S2")[0], 2)

    def test_a_report_that_is_too_large_names_this_tool(self):
        with unittest.mock.patch.object(terms.extract, "REPORT_LIMIT", 100_000):
            p = Project(self, "exposure\n\n" * 1000)
            p.build()
            with self.assertRaisesRegex(terms.Invalid, "match a shorter document"):
                terms.match(p.dir / "terms.toml", p.dir / "matcher.json", p.write_sources(), "S1", p.dir / "r.json")
        self.assertFalse((p.dir / "r.json").exists())

    def test_the_whole_report_is_screened(self):
        p = Project(self)
        p.source("P1", "private.md", "nothing alike\n", access="restricted", title="credit policy")
        p.build()
        code, out, report = p.match()
        self.assertEqual((code, report), (2, None), out)

    def test_one_concept_in_two_schemes_is_one_concept(self):
        p = Project(self, "The loan is due.\n")
        p.vocabularies, p.abbreviations, p.excluded = [], [], []
        for vid, scheme in (("ONE", "scheme"), ("TWO", "other")):
            p.vocabulary(vid, f"{vid}.ttl", PREFIXES + f"<{L}a> a skos:Concept ; skos:inScheme <{L}{scheme}> ; "
                         'skos:prefLabel "loan"@en .\n', scheme=L + scheme, scope=vid, approval="whole vocabulary")
        code, out, report = p.both()
        self.assertEqual([len(i["candidates"]) for i in report["items"]], [2], out)
        self.assertFalse(any("may name" in line for line in report["to_review"]), out)

    def test_an_updated_tool_needs_a_new_matcher(self):
        for change in ({"tool_sha256": "0" * 64}, {"tool_sha256": None}):
            p = Project(self)
            m = p.build()[2]
            p.file("matcher.json", json.dumps({**m, **change, "sha256": terms.sealed({**m, **change})}))
            code, out, report = p.match()
            self.assertEqual((code, report), (2, None), out)
            self.assertIn("another version of this tool", out)

    def test_each_script_counts_toward_the_tools_version(self):
        def version(folder):
            code = ("import sys, terms; print(terms.TOOL_SHA256, *sorted(m.__file__ for m in list(sys.modules.values()) "
                    "if str(getattr(m, '__file__', None)).startswith(sys.argv[1])), sep='\\n')")
            out = subprocess.run([sys.executable, "-c", code, str(folder)], cwd=folder, capture_output=True, text=True,
                                 check=True, encoding="utf-8").stdout.splitlines()
            return out[0], [Path(f).name for f in out[1:]]
        with tempfile.TemporaryDirectory() as d:
            copy = Path(d).resolve() / "a folder"
            shutil.copytree(HERE, copy, ignore=shutil.ignore_patterns("__pycache__"))
            first, loaded = version(copy)
            self.assertLessEqual({"terms.py", "extract.py", "request.py", "reuse.py", "trace_claim.py", "documents.py"}, set(loaded))
            for name in loaded:
                text = (copy / name).read_text(encoding="utf-8")
                (copy / name).write_text(text + "# changed\n", encoding="utf-8", newline="\n")
                self.assertNotEqual(version(copy)[0], first, name)
                (copy / name).write_text(text, encoding="utf-8", newline="\n")
            self.assertEqual(version(copy)[0], first)

    def test_an_update_while_the_tool_runs_keeps_the_version_it_loaded(self):
        with tempfile.TemporaryDirectory() as d:
            copy = Path(d).resolve() / "scripts"
            shutil.copytree(HERE, copy, ignore=shutil.ignore_patterns("__pycache__"))
            code = ("import sys, terms; before = terms.TOOL_SHA256; open('extract.py', 'a').write('# changed\\n'); "
                    "print(before == terms.TOOL_SHA256, before == terms.tool_sha256())")
            out = subprocess.run([sys.executable, "-c", code], cwd=copy, capture_output=True, text=True,
                                 check=True, encoding="utf-8").stdout
        self.assertEqual(out.split(), ["True", "False"])

    def test_a_script_that_is_replaced_during_the_start_stops_the_tool(self):
        # The update comes after Python has read a script and before the tool takes its version: for terms.py, when it
        # imports the next script. A changed comment changes no rule, so it stops nothing.
        code = """if True:
            import importlib, os, runpy, sys
            changed, added, *args = sys.argv[1:]
            def update():
                if not added:
                    return os.remove(changed)
                with open(changed, "a", encoding="utf-8") as f:
                    f.write(added.replace("\\\\0", chr(0)))
            class Update:
                def find_spec(self, name, *_):
                    if name == "extract":
                        sys.meta_path.remove(self)
                        update()
            if changed == "terms.py":
                sys.meta_path.insert(0, Update())
            elif added == "from a release without LOADED":
                with open(changed, encoding="utf-8") as f:
                    new = f.read()
                with open(changed, "w", encoding="utf-8") as f:
                    f.writelines(line for line in new.splitlines(True) if not line.startswith("LOADED = "))
                importlib.import_module(changed.removesuffix(".py"))
                with open(changed, "w", encoding="utf-8") as f:
                    f.write(new)
            else:
                importlib.import_module(changed.removesuffix(".py"))
                update()
            sys.argv = ["terms.py", *args]
            runpy.run_path("terms.py", run_name="__main__")
        """
        p = Project(self)
        p.build()
        late = p.dir / "late.json"
        build = ["build", "--profile", p.dir / "terms.toml", "--authority", p.dir / "authority.toml",
                 "--matcher", late]
        match = ["match", "--profile", p.dir / "terms.toml", "--matcher", p.dir / "matcher.json", "--sources",
                 p.write_sources(), "--source", "S1", "--report", late]
        for name in ("terms.py", "extract.py", "request.py", "reuse.py", "trace_claim.py"):
            for added, stopped in (("ADDED = 1\n", True), ("def (\n", True), ("\\0", True), ("", True),
                                   ("from a release without LOADED", True), ("# a comment\n", False)):
                if name == "terms.py" and "LOADED" in added:
                    continue        # it takes the version itself, so the two always come from one release
                for args in (build, match):
                    with self.subTest(name, added=added, command=args[0]), tempfile.TemporaryDirectory() as d:
                        copy = Path(d).resolve() / "scripts"
                        shutil.copytree(HERE, copy, ignore=shutil.ignore_patterns("__pycache__"))
                        done = subprocess.run([sys.executable, "-c", code, name, added, *map(str, args)], cwd=copy,
                                              capture_output=True, text=True, encoding="utf-8")
                        self.assertEqual("was updated while it started" in done.stderr, stopped, done.stderr)
                        if stopped:
                            self.assertEqual(done.returncode, 2, done.stderr)
                            self.assertFalse(late.exists())
                        late.unlink(missing_ok=True)

    def test_build_and_match_use_the_version_that_was_loaded(self):
        p = Project(self)
        p.build()
        profile, path = terms.read_profile(p.dir / "terms.toml"), p.dir / "matcher.json"
        terms.read_matcher(path, profile)
        with unittest.mock.patch.object(terms, "TOOL_SHA256", "f" * 64):
            self.assertEqual(terms.compiled(profile)["tool_sha256"], "f" * 64)
            with self.assertRaisesRegex(terms.Invalid, "another version of this tool"):
                terms.read_matcher(path, profile)

    def test_a_changed_profile_needs_a_new_matcher(self):
        p = Project(self)
        p.build()
        p.excluded.append({"concept": C + "exposure", "reason": "restricted to one team"})
        p.write_profile()
        code, out, report = p.match()
        self.assertEqual((code, report), (2, None), out)
        self.assertIn("another version of the profile", out)

    def test_a_matcher_with_a_wrong_shape_is_refused(self):
        p = Project(self)
        good = p.build()[2]
        for change in (lambda m: m.pop("vocabularies"), lambda m: m.update(entries=[]), lambda m: m.update(entries=[1]),
                       lambda m: m["entries"][0].pop("display"), lambda m: m["entries"][0].update(text=5),
                       lambda m: m["entries"][0].update(predicate="label"), lambda m: m.update(language=None),
                       lambda m: m.pop("rdflib"), lambda m: m.pop("left_out"), lambda m: m.update(more=1),
                       lambda m: m["left_out"].update({"excluded labels": True}),
                       lambda m: m["entries"][0].update(scheme=L + "none"), lambda m: m["entries"][0].update(scope="x"),
                       lambda m: m["entries"][0].update(text=""), lambda m: m["entries"][0].update(language="fr"),
                       lambda m: m["entries"][0].update(concept="no iri"),
                       lambda m: m["entries"][0].update(language="en--x"),
                       lambda m: next(e for e in m["entries"] if e["text"] == "PD").update(language="en-gb"),
                       lambda m: next(e for e in m["entries"] if e["text"] == "PD").update(text="PDX"),
                       lambda m: m["entries"][0].update(display="a\ud800"),
                        lambda m: m["entries"][0].update(display=""),
                       lambda m: m["entries"][0].update(scheme=C + "scheme", scope="natural hazards",
                                                        predicate="hiddenLabel")):
            m = json.loads(json.dumps(good))
            change(m)
            p.file("matcher.json", json.dumps({**m, "sha256": terms.sealed(m)}))
            code, out, report = p.match()
            self.assertEqual((code, report), (2, None), out)

    def test_an_abbreviation_matches_only_as_written(self):
        report = Project(self).both()[2]
        self.assertEqual([i["text"] for i in report["items"] if i["text"].lower() == "pd"], ["PD"])
        self.assertIn(("PD", "lending/default", ("abbreviation",)), found(report))

    def test_a_line_without_a_match_is_listed_not_dropped(self):
        code, out, report = Project(self).both()
        self.assertEqual(report["unmatched_lines"], [[1, 1], [6, 7]])
        self.assertTrue(any("no match" in line for line in report["to_review"]), out)
        self.assertNotIn("moratorium", json.dumps(report["items"]))

    def test_offsets_point_into_the_original_file(self):
        memo = "Le cafe\u0301 paid the amount\n owed.\n"
        p = Project(self, memo)
        report = p.both()[2]
        raw = (p.dir / "memo.md").read_bytes()
        for i in report["items"]:
            self.assertEqual(memo[slice(*i["chars"])], i["text"])
            self.assertEqual(raw[slice(*i["bytes"])].decode(), i["text"])
        self.assertIn("exposure", {c["display"] for i in report["items"] for c in i["candidates"]})

    def test_a_changed_vocabulary_needs_a_new_matcher(self):
        p = Project(self)
        p.build()
        changed = LENDING.replace('"amount owed"@en', '"sum owed"@en')
        p.file("lending.ttl", changed)
        code, out, report = p.match()
        self.assertEqual((code, report), (2, None))
        self.assertIn("build the matcher again", out)
        p.vocabularies[0]["sha256"] = te.sha(changed.encode())
        self.assertEqual(p.build("new.json")[0], 0)
        self.assertEqual(p.match()[0], 2)           # the old matcher stays refused after the steward's approval
        code, out, report = p.match("after.json", matcher="new.json")
        self.assertEqual(code, 1, out)
        self.assertNotIn("amount owed", {i["text"] for i in report["items"]})

    def test_an_edited_matcher_is_refused(self):
        p = Project(self)
        m = p.build()[2]
        m["entries"][0]["display"] = "something else"
        p.file("matcher.json", json.dumps(m))
        self.assertEqual(p.match()[0], 2)

    def test_restricted_lines_never_reach_spacy(self):
        p = Project(self)
        p.sources[0]["restricted_lines"] = [[2, 2]]
        p.build()
        code, out, report = p.match(env={"SPY": str(p.dir / "spy.txt")})
        self.assertNotIn("rose in May", (p.dir / "spy.txt").read_text(encoding="utf-8"))
        self.assertNotIn("expozure", {i["text"] for i in report["items"]})
        self.assertFalse(any(a <= 2 <= b for a, b in report["unmatched_lines"]))
        self.assertTrue(any("withheld" in line for line in report["skipped"]), out)

    def test_a_label_that_repeats_another_sources_restricted_text_is_refused(self):
        p = Project(self)
        long = "one two three four five six seven"
        for restricted in ({"text": "amount owed\n"}, {"text": "nothing alike\n", "title": "amount  owed"},
                           {"text": "nothing alike\n", "title": long.replace(" four", ", four")}):
            p = Project(self)
            p.abbreviations.append({"text": long, "concept": L + "default"})
            p.source("P1", "private.md", restricted.pop("text"), access="restricted", **restricted)
            p.build()
            (p.dir / "spy.txt").write_text("", encoding="utf-8", newline="\n")
            code, out, report = p.match(env={"SPY": str(p.dir / "spy.txt")})
            self.assertEqual((code, report), (2, None))
            self.assertNotIn("amount owed", out)
            self.assertEqual((p.dir / "spy.txt").read_text(encoding="utf-8"), "")       # refused before spaCy reads a label

    def test_no_report_or_matcher_is_replaced(self):
        p = Project(self)
        p.build()
        before = (p.dir / "matcher.json").read_bytes()
        self.assertEqual(p.build()[0], 2)
        self.assertEqual((p.dir / "matcher.json").read_bytes(), before)
        p.file("report.json", "keep me")
        code, out = p.call("match", "--profile", p.dir / "terms.toml", "--matcher", p.dir / "matcher.json",
                           "--sources", p.write_sources(), "--source", "S1", "--report", p.dir / "report.json")
        self.assertEqual(code, 2, out)
        self.assertEqual((p.dir / "report.json").read_text(encoding="utf-8"), "keep me")


def admitted_rule(deprecated: bool, accepted: bool, needs_acceptance: bool, excluded: bool) -> str:
    """Only an approved concept that is neither deprecated nor excluded enters the matcher.

    post: (__return__ == "") == (not deprecated and not excluded and (accepted or not needs_acceptance))
    post: not deprecated or __return__ == "deprecated concepts"
    """
    return terms.admitted(deprecated, accepted, needs_acceptance, excluded) or ""


class Rules(unittest.TestCase):
    def test_a_refusal_is_never_narrower_than_a_match(self):
        """Texts whose words match, case-folded, are equal to a refusal."""
        parts = ["a", "A", "\u00df", "SS", "-", " ", " - ", "\u00b2", "2", "\u0130", "i\u0307", "\ufb01", ".", "\u30ab",
                 "\uff76", "\uff9e", "\u3099", "\u0301", "\u00a8", "\u4e2d", "\u00ad"]
        seen = {}
        for n in (1, 2, 3):
            for combo in itertools.product(parts, repeat=n):
                text = terms.one_line("".join(combo))
                spans = terms.words(text)
                seen.setdefault(tuple(text[a:b].casefold() for a, b in spans), set()).add(text)
                self.assertEqual("".join(text[a:b] for a, b in spans), "".join(text.split()))
                for a, _ in spans:          # no word starts at a mark that belongs to the character before it
                    self.assertFalse(a and unicodedata.combining(text[a]) and not text[a - 1].isspace(), ascii(text))
        for texts in seen.values():
            self.assertEqual(len({terms.alike(t) for t in texts}), 1, texts)

    def test_only_an_approved_concept_enters(self):
        for d, a, n, x in itertools.product((False, True), repeat=4):
            expected = ("deprecated concepts" if d else "concepts not approved" if n and not a else
                        "excluded concepts" if x else "")
            self.assertEqual(admitted_rule(d, a, n, x), expected)

    def test_white_space_collapses_and_every_character_keeps_its_place(self):
        for n in range(7):
            for letters in itertools.product("ab \n", repeat=n):
                text = "".join(letters)
                out, places = terms.one_space(text)
                self.assertEqual(len(out), len(places))
                self.assertNotIn("  ", out)
                self.assertEqual(out.split(), text.split())
                for ch, i in zip(out, places):
                    self.assertTrue(text[i] == ch or (ch == " " and text[i].isspace()))


class Without(unittest.TestCase):
    def test_a_matcher_nested_too_deeply_is_refused(self):
        p = Project(self)
        profile = terms.read_profile(p.write_profile())
        for depth in (500, 900, 950, 990, 1200, 3000, 50000):
            def text(body):
                return json.dumps(body, sort_keys=True).replace('"@"', "[" * depth + "]" * depth)
            body = {"matcher": terms.MATCHER_VERSION, "more": "@"}
            path = p.file("deep.json", text({**body, "sha256": te.sha(text(body).encode())}))
            with self.assertRaises(terms.Invalid, msg=depth):
                terms.read_matcher(path, profile)

    def test_a_missing_rdflib_is_reported(self):
        code, out, m = Project(self).build(env={"BLOCK_RDFLIB": "1"})
        self.assertEqual((code, m), (3, None), out)
        self.assertIn("rdflib", out)

    @needs("rdflib")
    def test_a_missing_spacy_is_reported_and_finds_nothing(self):
        p = Project(self)
        p.build()
        code, out, report = p.match(env={"BLOCK_SPACY": "1"})
        self.assertEqual((code, report["matching"], report["items"]), (3, "skipped", []), out)
        self.assertIn("by hand", out)


if __name__ == "__main__":
    unittest.main()
