"""Tests for replay.py. The offline ones ask a stand-in for Neo4j that holds the same nodes and relationships.

Set LPG_REPLAY_LIVE_ENV to the connection file of an EMPTY Neo4j database that nothing else uses to run LiveNeo4j too.
It fills that database with plain Cypher and empties it again.
"""
import contextlib
import copy
import io
import json
import logging
import os
from pathlib import Path
import tempfile
import tomllib
import unittest
from unittest import mock

from rdflib import Graph, Literal, URIRef
from rdflib.namespace import RDF, XSD

import build
import load_verify as lv
import replay
from test_engine_gate import earned_report

LIB = "https://id.example.org/library/"
CONFIG = {"rule4": "4a", "rule4_reason": "plain RDF", "own_namespaces": [LIB], "prefixes": {
    "lib": LIB, "rdf": str(RDF), "rdfs": "http://www.w3.org/2000/01/rdf-schema#", "xsd": str(XSD),
    "owl": "http://www.w3.org/2002/07/owl#"}}
RELEASE = f"""@prefix lib: <{LIB}> . @prefix xsd: <{XSD}> .
lib:central a lib:Branch ; lib:finePerDay 0.50 ; lib:hasAssignment lib:a1, lib:a2 .
lib:a1 a lib:Assignment ; lib:assignee lib:ada ; lib:startsOn "2026-01-01"^^xsd:date ;
  lib:endsOn "2026-03-31"^^xsd:date .
lib:a2 a lib:Assignment ; lib:assignee lib:ben ; lib:startsOn "2026-04-01"^^xsd:date .
lib:ada a lib:Person ; lib:name "Ada" . lib:ben a lib:Person ; lib:name "Ben"@en .
"""
ON_DATE = """PREFIX lib: <%s> PREFIX xsd: <http://www.w3.org/2001/XMLSchema#>
SELECT ?person WHERE { lib:central lib:hasAssignment ?a . ?a lib:assignee ?person ; lib:startsOn ?from .
  OPTIONAL { ?a lib:endsOn ?to }
  FILTER(?from <= "2026-05-01"^^xsd:date && (!BOUND(?to) || ?to >= "2026-05-01"^^xsd:date)) }""" % LIB
EVER = "PREFIX lib: <%s> SELECT ?person WHERE { lib:central lib:hasAssignment/lib:assignee ?person }" % LIB
FINE = "PREFIX lib: <%s> SELECT ?fine WHERE { lib:central lib:finePerDay ?fine }" % LIB
START = f"MATCH (:Resource {{uri: '{LIB}central'}})-[:lib__hasAssignment]->(a)-[:lib__assignee]->(person) "
ON_DATE_CYPHER = START + ("WHERE a.lib__startsOn <= date('2026-05-01') AND (a.lib__endsOn IS NULL "
                          "OR a.lib__endsOn >= date('2026-05-01')) RETURN person")
EVER_CYPHER = START + "RETURN person"
FINE_CYPHER = f"MATCH (b:Resource {{uri: '{LIB}central'}}) RETURN b.lib__finePerDay AS fine"


def verdict_rule(pinned: bool, answered: bool, broken: bool, unaccepted: bool, unnamed: bool) -> str:
    """
    post: (_ == "pass") == (pinned and answered and not (broken or unaccepted or unnamed))
    post: (_ == "blocked") == (not pinned and answered and not (broken or unaccepted or unnamed))
    post: _ in ("pass", "blocked", "fail")
    """
    return replay.verdict(pinned, answered, broken, unaccepted, unnamed)


class Date:
    """The driver's Date, as far as replay.py and the graph hash read it."""

    def __init__(self, text):
        self.text = text

    def iso_format(self):
        return self.text

    __str__ = iso_format


class DateTime(Date):
    """The driver's DateTime, as far as replay.py reads it."""


class Node(dict):
    labels = frozenset({"Resource"})


class Rows(list):
    def __init__(self, columns, rows):
        super().__init__(rows)
        self.columns = columns

    def keys(self):
        return self.columns

    def data(self):
        return list(self)


class Store:
    """What n10s makes of a graph, as nodes and relationships, with a stand-in session that answers from them."""

    def __init__(self, text, date=Date):
        self.nodes, self.edges, self.cypher, self.asked = {}, [], {}, []
        cfg = build.cpr.Config(CONFIG)
        for s, p, o in sorted(Graph().parse(data=text, format="turtle")):
            node = self.node(s)
            if p == RDF.type:
                node["labels"].append(build.shorten(o, cfg))
            elif isinstance(o, URIRef):
                self.node(o)
                self.edges.append({"s": str(s), "t": build.shorten(p, cfg), "o": str(o), "u": None, "props": {}})
            else:
                value = {XSD.decimal: float, XSD.integer: int, XSD.date: date}.get(o.datatype, str)(str(o))
                node["props"][build.shorten(p, cfg)] = f"{o}@{o.language}" if o.language else value

    def node(self, iri):
        iri = str(iri)
        return self.nodes.setdefault(iri, {"uri": iri, "labels": ["Resource"], "props": {"uri": iri}})

    def props(self, name):
        return self.nodes[LIB + name]["props"]

    def unlink(self, name, kind):
        self.edges = [e for e in self.edges if (e["s"], e["t"]) != (LIB + name, kind)]

    def assignments(self, day=None):
        for e in self.edges:
            if (e["s"], e["t"]) == (LIB + "central", "lib__hasAssignment"):
                p = self.nodes[e["o"]]["props"]
                start, end = (p.get(k) and str(p[k]) for k in ("lib__startsOn", "lib__endsOn"))
                if day is None or (start and start <= day and (not end or end >= day)):
                    yield from ({"person": Node(uri=x["o"])} for x in self.edges
                                if (x["s"], x["t"]) == (e["o"], "lib__assignee"))

    def run(self, query):
        query = str(getattr(query, "text", query))
        self.asked.append(query)
        if query.startswith("MATCH (n:Resource) RETURN n.uri"):
            return Rows(["uri", "labels", "props"], copy.deepcopy(list(self.nodes.values())))
        if query.startswith("MATCH (a:Resource)-[r]->(b:Resource)"):
            return Rows(["s", "t", "o", "u", "props"], copy.deepcopy(self.edges))
        if query in self.cypher:
            return self.cypher[query]()
        if "finePerDay" in query:
            return Rows(["fine"], [{"fine": self.props("central").get("lib__finePerDay")}])
        return Rows(["person"], list(self.assignments("2026-05-01" if "WHERE" in query else None)))


class Case(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.dir = Path(folder.name).resolve()
        self.store = Store(RELEASE)
        self.write("release.ttl", RELEASE)
        self.write("config.json", json.dumps(CONFIG))
        self.contract("on-date", "CQ1", ON_DATE, ON_DATE_CYPHER, "person", [f"<{LIB}ben>"])
        self.contract("ever", "CQ2", EVER, EVER_CYPHER, "person", [f"<{LIB}ada>", f"<{LIB}ben>"])
        self.contract("fine", "CQ3", FINE, FINE_CYPHER, "fine", [f'"0.50"^^<{XSD.decimal}>'])
        self.top = {"replay": replay.REPLAY, "release": ["release.ttl"], "projection_config": "config.json",
                    "projection_report": "report.json"}
        self.uses = [self.use("Roster", "on-date"), self.use("History", "ever"),
                     self.use("Fines", "fine", accepts={"lib:finePerDay": "two decimals"})]
        self.pin()

    def write(self, name, text):
        (self.dir / name).write_text(text, encoding="utf-8", newline="\n")

    def contract(self, name, question, sparql, cypher, variable, terms, **change):
        fields = {"contract": "answer-set/1", "question": question, "query": f"{name}.rq", "variables": [variable],
                  "expected": [[t] for t in terms], "multiplicity": "multiset", "order": "any",
                  "comparison": "rdf-term", "graph_scope": "default", "inference": "none", "basis": "Rota", **change}
        self.write(f"{name}.toml", "".join(f"{k} = {self.toml(v)}\n" for k, v in fields.items()))
        self.write(f"{name}.rq", sparql)
        self.write(f"{name}.cypher", cypher)

    def toml(self, value):
        if isinstance(value, dict):
            return "{" + ", ".join(f"{json.dumps(k)} = {self.toml(v)}" for k, v in value.items()) + "}"
        if isinstance(value, list):
            return "[" + ", ".join(map(self.toml, value)) + "]"
        return json.dumps(value)

    @staticmethod
    def use(name, *questions, **more):
        return {"name": name, **more,
                "questions": [{"contract": f"{q}.toml", "cypher": f"{q}.cypher"} for q in questions]}

    def pin(self):
        h = lv.hash_graph(self.store)[0]
        self.write("report.json", json.dumps(earned_report(determinism_hash_sorted=h, determinism_hash_shuffled=h)))

    def load(self):
        self.write("uses.toml", "".join(f"{k} = {self.toml(v)}\n" for k, v in {**self.top, "uses": self.uses}.items()))
        return replay.Uses(self.dir / "uses.toml")

    def replay(self):
        return replay.replay(self.load(), self.store)

    def results(self, report=None):
        return {u["use"]: u["result"] for u in (report or self.replay())["uses"]}

    def refused(self, text):
        with self.assertRaises(replay.BadInput) as caught:
            self.replay()
        self.assertIn(text, str(caught.exception))


class Replay(Case):
    ALL = {"Roster": "pass", "History": "pass", "Fines": "pass"}

    def test_a_whole_graph_passes_every_use(self):
        report = self.replay()
        self.assertEqual(self.results(report), self.ALL)
        self.assertTrue(report["graph"]["is_the_pinned_one"])
        self.assertEqual(report["terms"]["lib:endsOn"],
                         {"in_graph": "lib__endsOn", "counts": {"kept": 1}, "examples": {}, "changed_datatypes": [],
                          "is_class": False})

    def test_a_lost_role_date_fails_only_the_use_that_needs_it(self):
        del self.store.props("a1")["lib__endsOn"]
        self.pin()   # the graph is what the load verified, so nothing else would notice
        report = self.replay()
        self.assertEqual(self.results(report), {**self.ALL, "Roster": "fail"})
        roster = report["uses"][0]
        self.assertEqual(roster["lost_or_added"], ["lib:endsOn"])
        self.assertEqual(roster["questions"][0]["release"]["status"], "pass")
        self.assertEqual(roster["questions"][0]["graph"]["observed"], [[f"<{LIB}ada>"], [f"<{LIB}ben>"]])
        self.assertIn("2026-03-31", report["terms"]["lib:endsOn"]["examples"]["lost"][0])

    def test_a_loss_that_leaves_the_answer_right_still_fails_the_use(self):
        self.store.props("a1")["lib__startsOn"] = Date("2026-01-02")
        self.pin()
        report = self.replay()
        self.assertEqual(report["uses"][0]["questions"][0]["graph"]["status"], "pass")
        self.assertEqual(self.results(report), {**self.ALL, "Roster": "fail"})
        self.assertEqual(report["terms"]["lib:startsOn"]["counts"], {"kept": 1, "lost": 1, "added": 1})
        self.uses[0]["accepts"] = {"lib:startsOn": "a day does not matter"}
        self.assertEqual(self.results(), {**self.ALL, "Roster": "fail"})   # a reason never excuses a loss

    def test_a_needed_term_counts_though_no_question_reads_it(self):
        del self.store.props("ada")["lib__name"]
        self.pin()
        self.assertEqual(self.results(), self.ALL)
        self.uses[1]["needs"] = ["lib:name"]
        self.assertEqual(self.results(), {**self.ALL, "History": "fail"})

    def test_a_lost_relationship_or_class_fails_the_uses_that_read_it(self):
        self.store.unlink("a2", "lib__assignee")
        self.pin()
        self.assertEqual(self.results(), {"Roster": "fail", "History": "fail", "Fines": "pass"})
        self.store = Store(RELEASE)
        self.store.nodes[LIB + "ada"]["labels"].remove("lib__Person")
        self.pin()
        self.uses[2]["needs"] = ["lib:Person"]
        self.assertEqual(self.results(), {**self.ALL, "Fines": "fail"})

    def test_an_added_statement_fails_the_use(self):
        self.store.props("a2")["lib__endsOn"] = Date("2027-01-01")
        self.pin()
        report = self.replay()
        self.assertEqual(self.results(report), {**self.ALL, "Roster": "fail"})
        self.assertEqual(report["terms"]["lib:endsOn"]["counts"], {"kept": 1, "added": 1})

    def test_a_changed_datatype_needs_a_reason(self):
        self.assertTrue(self.replay()["uses"][2]["questions"][0]["compared_as_changed"])
        del self.uses[2]["accepts"]
        report = self.replay()
        self.assertEqual(self.results(report), {**self.ALL, "Fines": "fail"})
        self.assertEqual(report["uses"][2]["changed_without_a_reason"], ["lib:finePerDay"])
        self.assertEqual(report["uses"][2]["questions"][0]["graph"]["diagnostic"], "changed-value")

    def test_a_wrong_or_missing_value_is_no_changed_value(self):
        self.store.props("central")["lib__finePerDay"] = 0.75
        self.pin()
        self.assertEqual(self.results(), {**self.ALL, "Fines": "fail"})
        del self.store.props("central")["lib__finePerDay"]
        self.pin()
        self.assertEqual(self.results(), {**self.ALL, "Fines": "fail"})

    def test_an_inferred_statement_needs_a_reason(self):
        self.write("inferred.nt", f"<{LIB}ada> <{RDF.type}> <{LIB}Agent> .\n")
        self.store.nodes[LIB + "ada"]["labels"].append("lib__Agent")
        self.pin()
        self.uses[1]["needs"] = ["lib:Agent"]
        self.assertEqual(self.results(), {**self.ALL, "History": "fail"})   # added: nothing says that it was inferred
        self.top["inferred"] = "inferred.nt"
        report = self.replay()
        self.assertEqual(report["uses"][1]["changed_without_a_reason"], ["lib:Agent"])
        self.assertEqual(self.results(report), {**self.ALL, "History": "fail"})
        self.uses[1]["accepts"] = {"lib:Agent": "a person is an agent"}
        self.assertEqual(self.results(), self.ALL)

    def test_an_answer_that_only_the_graph_gives_fails(self):
        self.write("inferred.nt", f"<{LIB}ada> <{RDF.type}> <{LIB}Agent> .\n")
        self.top["inferred"] = "inferred.nt"
        self.store.nodes[LIB + "ada"]["labels"].append("lib__Agent")
        self.pin()
        cypher = "MATCH (person:lib__Agent) RETURN person"
        self.contract("ever", "CQ2", "SELECT ?person WHERE { ?person a <%sAgent> }" % LIB, cypher, "person",
                      [f"<{LIB}ada>"])
        self.store.cypher[cypher] = lambda: Rows(["person"], [{"person": Node(uri=LIB + "ada")}])
        self.uses[1]["accepts"] = {"lib:Agent": "a person is an agent"}
        report = self.replay()
        question = report["uses"][1]["questions"][0]
        self.assertEqual((question["release"]["status"], question["graph"]["status"]), ("fail", "pass"))
        self.assertEqual(self.results(report), {**self.ALL, "History": "fail"})

    def test_a_cypher_query_must_name_what_the_sparql_names(self):
        self.write("on-date.cypher", ON_DATE_CYPHER.replace("a.lib__endsOn", "a.lib__endsOnX") + " // lib__endsOn")
        report = self.replay()
        self.assertEqual(report["uses"][0]["not_named_in_cypher"], ["lib:endsOn"])
        self.assertEqual(self.results(report), {**self.ALL, "Roster": "fail"})
        self.uses[0]["accepts"] = {"lib:endsOn": "read through another name"}
        self.assertEqual(self.results(), self.ALL)

    def test_a_query_that_can_read_any_term_depends_on_every_term(self):
        del self.store.props("ada")["lib__name"]
        self.pin()
        for pattern in ("lib:central ?p ?x", "lib:central !lib:finePerDay ?x", "lib:central lib:y?/!lib:finePerDay ?x"):
            for clause in ("OPTIONAL { %s }", "FILTER EXISTS { %s }", "FILTER NOT EXISTS { ?a lib:x ?b . %s }",
                           "OPTIONAL { SELECT ?x { { %s } UNION { ?x lib:y ?z } } }"):
                with self.subTest(pattern=pattern, clause=clause):
                    self.write("ever.rq", EVER.replace("?person }", "?person %s }" % (clause % pattern)))
                    self.assertIn("lib:name", self.replay()["uses"][1]["lost_or_added"])

    def test_a_query_that_can_read_any_class_depends_on_every_class_only(self):
        self.store.nodes[LIB + "ada"]["labels"].remove("lib__Person")
        del self.store.props("ada")["lib__name"]
        self.pin()
        for pattern in ("?x a ?class", "?x a/<http://www.w3.org/2002/07/owl#sameAs>? ?class", "?class ^a lib:ada",
                        "?x (lib:y|a) ?class"):
            for clause in ("OPTIONAL { %s }", "FILTER EXISTS { %s }"):
                with self.subTest(pattern=pattern, clause=clause):
                    self.write("ever.rq", EVER.replace("?person }", "?person %s }" % (clause % pattern)))
                    self.assertEqual(self.replay()["uses"][1]["lost_or_added"], ["lib:Person"])
        for pattern in ("?x a lib:Branch", "lib:Branch ^a ?x"):
            for clause in ("OPTIONAL { %s }", "FILTER EXISTS { %s }"):
                with self.subTest(pattern=pattern, clause=clause):
                    self.write("ever.rq", EVER.replace("?person }", "?person %s }" % (clause % pattern)))
                    self.assertEqual(self.replay()["uses"][1]["lost_or_added"], [])

    def test_a_query_that_names_a_class_depends_on_it(self):
        self.store.nodes[LIB + "ada"]["labels"].remove("lib__Person")
        self.pin()
        self.write("ever.rq", EVER.replace("?person }", "?person FILTER EXISTS { ?x a lib:Person } }"))
        report = self.replay()
        self.assertEqual(report["uses"][1]["lost_or_added"], ["lib:Person"])
        self.assertEqual(report["uses"][1]["not_named_in_cypher"], ["lib:Person"])

    def test_a_property_that_nothing_uses_yet_must_be_named_too(self):
        self.write("ever.rq", EVER.replace("?person }", "?person FILTER NOT EXISTS { ?person lib:barredOn ?x } }"))
        self.assertEqual(self.replay()["uses"][1]["not_named_in_cypher"], ["lib:barredOn"])
        self.uses[1]["accepts"] = {"lib:barredOn": "nobody is barred yet"}
        self.assertEqual(self.results(), self.ALL)

    def test_a_query_that_can_read_any_term_must_still_name_its_own(self):
        self.write("ever.rq", EVER.replace("?person }", "?person OPTIONAL { ?person lib:name ?n ; ?p ?x } }"))
        self.uses[1]["accepts"] = {"lib:finePerDay": "two decimals"}
        self.assertEqual(self.replay()["uses"][1]["not_named_in_cypher"], ["lib:name"])

    def test_one_value_accounts_for_one_statement(self):
        both = RELEASE + "lib:central lib:finePerDay 5.0e-1 ."
        self.write("release.ttl", both)
        self.contract("fine", "CQ3", FINE, FINE_CYPHER, "fine",
                      [f'"0.50"^^<{XSD.decimal}>', f'"5.0e-1"^^<{XSD.double}>'])
        report = self.replay()
        self.assertEqual(report["terms"]["lib:finePerDay"]["counts"], {"kept": 1, "lost": 1})
        self.assertEqual(self.results(report), {**self.ALL, "Fines": "fail"})
        self.write("release.ttl", RELEASE + "lib:central lib:finePerDay 0.500 .")
        self.assertEqual(self.replay()["terms"]["lib:finePerDay"]["counts"], {"changed": 1, "lost": 1})
        self.write("release.ttl", both)
        self.store.props("central")["lib__finePerDay"] = [0.5, 0.5]
        self.pin()
        self.assertEqual(self.replay()["terms"]["lib:finePerDay"]["counts"], {"kept": 1, "changed": 1})

    def test_a_second_spelling_beside_the_right_value_is_added(self):
        self.store.props("a1")["lib__endsOn"] = [Date("2026-03-31"), "2026-03-31"]
        self.pin()
        self.assertEqual(self.replay()["terms"]["lib:endsOn"]["counts"], {"kept": 1, "added": 1})

    def test_a_reason_covers_only_its_own_datatypes(self):
        sparql = ("PREFIX lib: <%s> SELECT ?day WHERE { lib:a1 lib:startsOn ?day . "
                  "lib:central lib:finePerDay ?fine }") % LIB
        cypher = "RETURN toString(a.lib__startsOn) AS day, b.lib__finePerDay"
        as_text = sparql.replace("?day", "?d").replace("?d WHERE", "(STR(?d) AS ?day) WHERE")
        for query, right, given in ((sparql, f'"2026-01-01"^^<{XSD.date}>', "2026-01-01"),
                                    (as_text, '"2026-01-01"', Date("2026-01-01"))):
            self.contract("fine", "CQ3", query, cypher, "day", [right])
            self.store.cypher[cypher] = lambda given=given: Rows(["day"], [{"day": given}])
            report = self.replay()
            self.assertEqual([report["uses"][2]["questions"][0][side]["status"] for side in ("release", "graph")],
                             ["pass", "fail"])
            self.assertEqual(self.results(report), {**self.ALL, "Fines": "fail"})

    def test_two_reasons_do_not_add_up_to_a_third(self):
        stamp, token = f'"2026-01-01T00:00:00+02:00"^^<{XSD.dateTimeStamp}>', f'"valid"^^<{XSD.token}>'
        self.write("release.ttl", RELEASE + f"lib:a1 lib:madeAt {stamp} ; lib:state {token} .")
        self.store.props("a1").update(lib__madeAt=DateTime("2026-01-01T00:00:00+02:00"), lib__state="valid")
        self.pin()
        sparql = "PREFIX lib: <%s> SELECT ?at WHERE { ?a lib:madeAt ?at ; lib:state ?state }" % LIB
        cypher = "RETURN a.lib__madeAt AS at, a.lib__state"
        self.contract("fine", "CQ3", sparql, cypher, "at", [stamp])
        self.uses[2]["accepts"] = {"lib:madeAt": "the zone is kept", "lib:state": "a token is a string"}
        for given, result in ((DateTime("2026-01-01T00:00:00+02:00"), "pass"), ("2026-01-01T00:00:00+02:00", "fail")):
            self.store.cypher[cypher] = lambda given=given: Rows(["at"], [{"at": given}])
            report = self.replay()
            self.assertEqual(self.results(report), {**self.ALL, "Fines": result})
            self.assertNotIn("urn:x-stored-as", json.dumps(report["uses"][2]["questions"][0]["graph"]["observed"]))

    def test_a_time_that_lost_precision_or_its_zone_is_lost(self):
        fine = "2026-01-01T00:00:00.123456789Z"
        for text, datatype, stored, count in (
                (fine, XSD.dateTime, DateTime("2026-01-01T00:00:00.123456000+00:00"), "lost"),
                (fine, XSD.dateTime, DateTime("2026-01-01T00:00:00.123456789+00:00"), "kept"),
                ("2026-01-01T00:00:00.500Z", XSD.dateTime, DateTime("2026-01-01T00:00:00.500000000+00:00"), "kept"),
                ("2026-01-01+02:00", XSD.date, Date("2026-01-01"), "lost")):
            written = f'"{text}"^^<{datatype}>'
            with self.subTest(written=written, stored=str(stored)):
                self.write("release.ttl", RELEASE + f"lib:a1 lib:madeAt {written} .")
                self.store.props("a1")["lib__madeAt"] = stored
                self.pin()
                sparql = "PREFIX lib: <%s> SELECT ?at WHERE { ?a lib:madeAt ?at }" % LIB
                cypher = "RETURN a.lib__madeAt AS at"
                self.contract("ever", "CQ2", sparql, cypher, "at", [written])
                self.store.cypher[cypher] = lambda stored=stored: Rows(["at"], [{"at": stored}])
                report = self.replay()
                self.assertIn(count, report["terms"]["lib:madeAt"]["counts"])
                self.assertEqual(self.results(report)["History"], "pass" if count == "kept" else "fail")

    def test_a_reason_covers_a_computed_value(self):
        sparql = "PREFIX lib: <%s> SELECT (?f * 3 AS ?fine) WHERE { lib:central lib:finePerDay ?f }" % LIB
        cypher = "RETURN b.lib__finePerDay * 3 AS fine"
        self.contract("fine", "CQ3", sparql, cypher, "fine", [f'"1.50"^^<{XSD.decimal}>'])
        self.store.cypher[cypher] = lambda: Rows(["fine"], [{"fine": 1.5}])
        self.assertEqual(self.results(), self.ALL)

    def test_a_declared_term_without_statements_can_be_needed(self):
        self.write("release.ttl", RELEASE + "lib:closedOn a <http://www.w3.org/2002/07/owl#DatatypeProperty> .")
        self.store.nodes[LIB + "closedOn"] = {"uri": LIB + "closedOn", "labels": ["Resource", "owl__DatatypeProperty"],
                                              "props": {"uri": LIB + "closedOn"}}
        self.uses[1]["needs"] = ["lib:closedOn"]
        self.pin()
        self.assertEqual(self.results(), self.ALL)
        self.store.props("a1")["lib__closedOn"] = Date("2026-01-01")
        self.pin()
        self.assertEqual(self.results(), {**self.ALL, "History": "fail"})

    def test_an_input_that_changes_during_the_run_is_refused(self):
        for name in ("fine.rq", "fine.toml", "release.ttl"):
            with self.subTest(name=name):
                self.setUp()

                def edit(name=name):
                    self.write(name, (self.dir / name).read_text(encoding="utf-8") + "\n# edited\n")
                    return Rows(["person"], list(self.store.assignments()))
                self.store.cypher[EVER_CYPHER] = edit
                self.refused("changed while it was")

    def test_a_graph_that_is_not_the_pinned_one_blocks_what_would_pass(self):
        del self.store.props("a1")["lib__endsOn"]
        report = self.replay()
        self.assertEqual(self.results(report), {"Roster": "fail", "History": "blocked", "Fines": "blocked"})
        self.assertFalse(report["graph"]["is_the_pinned_one"])

    def test_a_release_that_gives_the_wrong_answer_fails(self):
        self.contract("ever", "CQ2", EVER, EVER_CYPHER, "person", [f"<{LIB}ada>"])
        report = self.replay()
        self.assertEqual(report["uses"][1]["questions"][0]["release"]["status"], "fail")
        self.assertEqual(self.results(report), {**self.ALL, "History": "fail"})

    def test_one_question_without_an_answer_leaves_the_others(self):
        for rows in (Rows(["who"], []), Rows(["person"], [{"person": object()}])):
            self.store.cypher[EVER_CYPHER] = lambda rows=rows: rows
            report = self.replay()
            self.assertEqual(report["uses"][1]["questions"][0]["graph"]["diagnostic"], "no-answer")
            self.assertEqual(self.results(report), {**self.ALL, "History": "fail"})

    def test_a_question_over_named_graphs_fails(self):
        self.contract("ever", "CQ2", EVER, EVER_CYPHER, "person", [], graph_scope="named", graphs=[f"<{LIB}g>"])
        report = self.replay()
        self.assertEqual(report["uses"][1]["questions"][0]["graph"]["diagnostic"], "named-graphs-not-kept")
        self.assertEqual(self.results(report), {**self.ALL, "History": "fail"})

    def test_a_graph_that_changes_while_it_is_read_is_refused(self):
        def change():
            self.store.props("ada")["lib__name"] = "Ida"
            return Rows(["person"], list(self.store.assignments()))
        self.store.cypher[EVER_CYPHER] = change
        self.refused("changed while it was read")

    def test_a_question_edited_and_restored_during_the_run_is_refused(self):
        def edit():
            self.write("fine.rq", FINE + "\n# edited\n")
            return Rows(["person"], list(self.store.assignments()))

        def restore():
            self.write("fine.rq", FINE)
            return Rows(["fine"], [{"fine": 0.5}])
        self.store.cypher.update({EVER_CYPHER: edit, FINE_CYPHER: restore})
        self.refused("changed while it was asked")

    def test_what_the_graph_cannot_say_stays_visible(self):
        self.write("more.ttl", f"<{LIB}Person> <http://www.w3.org/2000/01/rdf-schema#subClassOf> <{LIB}Agent> .")
        self.top["release"].append("more.ttl")
        self.store.edges.append({"s": LIB + "Person", "t": "rdfs__subClassOf", "o": LIB + "Agent", "u": None,
                                 "props": {}})
        self.store.node(LIB + "Person")
        self.store.node(LIB + "Agent")
        self.store.props("ada")["other"] = 1
        report = self.replay()
        said = " ".join(report["not_expressed"])
        self.assertNotIn("statements are kept", said)
        for words in ("Which release file", "lib:finePerDay", "rdfs:subClassOf"):
            self.assertIn(words, said)
        self.assertEqual(report["names_no_prefix_explains"], {"other": 1})


class Values(unittest.TestCase):
    def test_values_from_the_graph_become_terms(self):
        for value, term in ((True, Literal(True)), (7, Literal(7)), (0.5, Literal("0.5", datatype=XSD.double)),
                            ("x", Literal("x", datatype=XSD.string)), ("x@en", Literal("x", lang="en")), (None, None),
                            (Date("2026-01-01"), Literal("2026-01-01", datatype=XSD.date)),
                            (Node(uri=LIB + "a"), URIRef(LIB + "a"))):
            with self.subTest(value=value):
                got = replay.native_term(value)
                self.assertEqual((got, getattr(got, "datatype", None)), (term, getattr(term, "datatype", None)))
        with self.assertRaises(replay.NoAnswer):
            replay.native_term(["a list"])

    def test_only_equal_values_are_alike(self):
        logging.disable(logging.WARNING)   # rdflib logs a traceback for each date it cannot read
        self.addCleanup(logging.disable, logging.NOTSET)

        def alike(a, b):
            return replay.loose(Literal(a[0], datatype=a[1])) == replay.loose(Literal(b[0], datatype=b[1]))
        for a, b in ((("0.50", XSD.decimal), ("0.5", XSD.double)), (("5.0", XSD.decimal), ("5.0", XSD.double)),
                     (("2026-01-01T00:00:00Z", XSD.dateTimeStamp), ("2026-01-01T00:00:00+00:00", XSD.dateTime)),
                     (("x", XSD.token), ("x", XSD.string)), (("1", XSD.boolean), ("true", XSD.boolean))):
            self.assertTrue(alike(a, b), (a, b))
        for a, b in ((("0.1000000000000000055", XSD.decimal), ("0.1", XSD.double)),
                     (("5", XSD.integer), ("5", XSD.string)),
                     (("2026-01-01T00:00:00Z", XSD.dateTimeStamp), ("2026-01-02T00:00:00Z", XSD.dateTime)),
                     (("soon", XSD.date), ("later", XSD.date)), (("few", XSD.decimal), ("many", XSD.decimal)),
                     (("soon", XSD.dateTimeStamp), ("later", XSD.dateTimeStamp)),
                     (("2026-01-01", XSD.date), ("2026-01-02", XSD.date)),
                     (("100", XSD.decimal), ("1", XSD.double))):
            self.assertFalse(alike(a, b), (a, b))


class Input(Case):
    def test_the_template_has_the_fields_that_the_script_reads(self):
        raw = tomllib.loads((Path(__file__).parents[1] / "templates/projection-uses.toml").read_text(encoding="utf-8"))
        replay.table(raw, replay.TOP, replay.OPTIONAL, "the template")
        self.assertEqual(raw["replay"], replay.REPLAY)
        for use in raw["uses"]:
            replay.table(use, replay.USE, replay.USE_OPTIONAL, "a use")

    def test_input_that_cannot_be_used_is_refused(self):
        def top(**change):
            return lambda: self.top.update(change)
        cases = (
            (top(replay="projection-answers/2"), "replay must be"),
            (top(more="x"), "the uses file has an unknown field"),
            (top(release=[]), "release must be"), (top(release=["gone.ttl"]), "cannot read gone.ttl"),
            (top(release=["release.rdf"]), "must be a .ttl or .nt"), (top(reviewer="Ada"), "belong together"),
            (lambda: self.write("report.json", json.dumps(earned_report(passed=False))), "did not earn its pass"),
            (lambda: self.write("report.json", "[]"), "did not earn its pass"),
            (lambda: self.write("report.json", '{"compiled": [42], "fail_cases": [42]}'), "did not earn its pass"),
            (lambda: self.write("config.json", json.dumps({**CONFIG, "rule4": "4b"})), "Rule 4b"),
            (lambda: self.write("release.ttl", RELEASE + "[] a lib:Person ."), "blank node"),
            (lambda: self.uses.append(self.use("Roster", "ever")), "one name"),
            (lambda: self.uses[0].update(needs=["lib:nothing"]), "in neither the release nor the graph"),
            (lambda: self.uses[0].update(accepts={"lib:endsOn": " "}), "must hold texts"),
            (lambda: self.contract("ever", "CQ2", EVER + " ORDER BY ?person", EVER_CYPHER, "person",
                                   [f"<{LIB}ada>", f"<{LIB}ben>"], order="as-listed"), "needs ORDER BY"))
        for change, text in cases:
            with self.subTest(text=text):
                self.setUp()
                change()
                self.refused(text)


class Command(Case):
    """The command as a person runs it, with the driver replaced by the stand-in."""

    def setUp(self):
        super().setUp()
        self.top.update(reviewer="Desk head", permitted_by="Data owner")
        self.write("db.env", "NEO4J_URI=bolt://127.0.0.1:1\nNEO4J_USERNAME=neo4j\nNEO4J_PASSWORD=hidden-word\n")
        self.report = self.dir / "loss.json"

    def main(self, *more, load=True, error=None):
        if load:
            self.load()
        session = mock.MagicMock()
        session.__enter__.return_value = self.store
        driver = mock.MagicMock()
        driver.__enter__.return_value = driver
        driver.session.return_value = session
        module = mock.MagicMock()
        module.GraphDatabase.driver.return_value = driver
        module.GraphDatabase.driver.side_effect = error
        module.exceptions.Neo4jError = KeyError
        out = io.StringIO()
        with mock.patch.dict("sys.modules", {"neo4j": module, "neo4j.exceptions": module.exceptions}), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            code = replay.main([str(self.dir / "uses.toml"), "--env", str(self.dir / "db.env"), *more])
        self.driver = driver
        return code, out.getvalue()

    def test_exit_codes_and_a_read_only_session(self):
        self.assertEqual(self.main()[0], 0)
        self.assertEqual(self.driver.session.call_args.kwargs["default_access_mode"], "READ")
        del self.store.props("ada")["lib__name"]
        self.assertEqual(self.main()[0], 3)
        del self.store.props("a1")["lib__endsOn"]
        self.assertEqual(self.main()[0], 1)

    def test_the_output_keeps_what_was_lost_for_the_report(self):
        del self.store.props("a1")["lib__endsOn"]
        self.pin()
        code, out = self.main("--report", str(self.report))
        self.assertEqual(code, 1)
        for secret in ("endsOn", "2026-03-31", "ada", "hidden-word", LIB):
            self.assertNotIn(secret, out)
        self.assertIn("FAIL Roster", out)
        if os.name == "posix":
            self.assertEqual(self.report.stat().st_mode & 0o777, 0o600)
        report = json.loads(self.report.read_text(encoding="utf-8"))
        self.assertEqual((report["reviewer"], report["permitted_by"]), ("Desk head", "Data owner"))
        self.assertIn("lost", report["terms"]["lib:endsOn"]["counts"])
        self.assertNotIn("hidden-word", self.report.read_text(encoding="utf-8"))

    def test_no_report_without_a_permitted_reviewer(self):
        del self.top["reviewer"], self.top["permitted_by"]
        code, out = self.main("--report", str(self.report))
        self.assertEqual((code, self.report.exists()), (2, False))
        self.assertIn("reviewer and permitted_by", out)
        self.assertEqual(self.store.asked[2:], [])   # refused before the graph is read; setUp's pin asked twice

    def test_a_report_replaces_nothing_and_stays_out_of_repositories(self):
        self.report.write_text("mine", encoding="utf-8", newline="\n")
        self.assertEqual(self.main("--report", str(self.report))[0], 2)
        self.assertEqual(self.report.read_text(encoding="utf-8"), "mine")
        self.assertEqual(self.store.asked[2:], [])
        (self.dir / "repo" / "deep").mkdir(parents=True)
        (self.dir / "repo" / ".git").write_text("gitdir: elsewhere", encoding="utf-8", newline="\n")
        (self.dir / "link").symlink_to(self.dir / "repo" / "deep")
        for place in ("repo/deep/loss.json", "link/loss.json", "missing/loss.json"):
            self.assertEqual(self.main("--report", str(self.dir / place))[0], 2, place)
        self.assertEqual(list((self.dir / "repo" / "deep").iterdir()), [])

    def test_an_error_does_not_quote_the_input(self):
        secret = "draft-fine-value"
        self.load()
        self.contract("fine", "CQ3", FINE, FINE_CYPHER, "fine", [secret])
        code, out = self.main(load=False)
        self.assertEqual((code, secret in out), (2, False))
        self.assertIn("fine.toml", out)
        self.contract("fine", "CQ3", FINE, FINE_CYPHER, "fine", [f'"0.50"^^<{XSD.decimal}>'])
        self.write("release.ttl", RELEASE + f'lib:a2 lib:endsOn "{secret}"^^xsd:date .')
        self.assertNotIn(secret, self.main()[1])
        self.write("release.ttl", RELEASE)
        self.uses[2][f"lib:{secret}"] = "a reason without its heading"
        with self.assertRaises(replay.BadInput):
            self.load()
        code, out = self.main(load=False)
        self.assertEqual((code, secret in out, "unknown field" in out), (2, False, True))
        (self.dir / "uses.toml").write_text(f'reviewer = "a"\n{secret}\n', encoding="utf-8", newline="\n")
        code, out = self.main(load=False)
        self.assertEqual((code, secret in out, "line 2" in out), (2, False, True))

    def test_without_the_validation_skill_it_exits_2(self):
        with mock.patch.object(replay, "checker", side_effect=replay.BadInput("needs the skill")):
            self.assertEqual(self.main(load=False)[0], 2)

    def test_an_unreachable_graph_and_wrong_arguments_exit_2(self):
        code, out = self.main(error=OSError("bolt://neo4j:hidden-word@host"))
        self.assertEqual(code, 2)
        self.assertNotIn("hidden-word", out)
        self.assertEqual(self.main("--reprot", "x")[0], 2)

    def test_a_query_the_server_refuses_fails_its_question_only(self):
        class Refused(KeyError):
            code = "Neo.ClientError.Statement.SyntaxError"

        def refuse():
            raise Refused()
        self.store.cypher[EVER_CYPHER] = refuse
        code, out = self.main("--report", str(self.report))
        self.assertEqual(code, 1)
        self.assertIn("PASS Roster", out)
        self.assertIn("SyntaxError", self.report.read_text(encoding="utf-8"))


@unittest.skipUnless(os.environ.get("LPG_REPLAY_LIVE_ENV"),
                     "set LPG_REPLAY_LIVE_ENV to an empty Neo4j's connection file")
class LiveNeo4j(Case):
    """The same nodes and relationships in a real database, asked with the real Cypher."""

    def setUp(self):
        from neo4j import GraphDatabase
        from neo4j.time import Date as Real
        from copy_graph import read_env_file
        super().setUp()
        self.env = os.environ["LPG_REPLAY_LIVE_ENV"]
        v = read_env_file(self.env)
        driver = GraphDatabase.driver(v["NEO4J_URI"], auth=(v["NEO4J_USERNAME"], v["NEO4J_PASSWORD"]),
                                      notifications_min_severity="OFF")
        self.addCleanup(driver.close)
        self.session = driver.session(database=v.get("NEO4J_DATABASE"))
        self.addCleanup(self.session.close)
        if self.session.run("MATCH (n) RETURN count(n) AS n").single()["n"]:
            self.fail("the live database is not empty; this test fills and empties its database")
        self.addCleanup(lambda: self.session.run("MATCH (n) DETACH DELETE n").consume())
        self.store = Store(RELEASE, Real.from_iso_format)

    def fill(self):
        import copy_graph
        self.session.run(copy_graph.WRITE_NODES, rows=list(self.store.nodes.values())).consume()
        self.session.run(copy_graph.WRITE_EDGES, rows=self.store.edges).consume()
        h = lv.hash_graph(self.session)[0]
        self.write("report.json", json.dumps(earned_report(determinism_hash_sorted=h, determinism_hash_shuffled=h)))
        self.load()
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            return replay.main([str(self.dir / "uses.toml"), "--env", self.env]), out.getvalue()

    def test_a_whole_graph_passes(self):
        code, out = self.fill()
        self.assertEqual(code, 0, out)

    def test_a_lost_role_date_fails_only_its_use(self):
        del self.store.props("a1")["lib__endsOn"]
        code, out = self.fill()
        self.assertEqual(code, 1)
        for line in ("FAIL Roster", "PASS History", "PASS Fines"):
            self.assertIn(line, out)

    def test_a_name_that_the_graph_lacks_is_not_printed(self):
        self.write("ever.cypher", EVER_CYPHER.replace("RETURN", "WHERE a.lib__neverThere IS NULL RETURN"))
        code, out = self.fill()
        self.assertEqual(code, 0, out)
        self.assertNotIn("neverThere", out)

    def test_wrong_cypher_and_a_write_fail_their_question_only(self):
        self.write("ever.cypher", "MATCH (person RETURN person // lib__hasAssignment lib__assignee")
        self.write("fine.cypher", "CREATE (b:X {lib__finePerDay: 0.5}) RETURN b.lib__finePerDay AS fine")
        code, out = self.fill()
        self.assertEqual(code, 1)
        for line in ("PASS Roster", "FAIL History", "FAIL Fines"):
            self.assertIn(line, out)
        self.assertEqual(self.session.run("MATCH (n:X) RETURN count(n) AS n").single()["n"], 0)


if __name__ == "__main__":
    unittest.main()
