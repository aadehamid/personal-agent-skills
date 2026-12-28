r"""Tests for reader.py on its running service. The bakery, its suppliers and every secret are made up.

Run: uv run --no-project --python=">=3.11" --with rdflib --with owlrl python -m unittest test_reader
The TLC model check runs when TLA2TOOLS names tla2tools.jar (and JAVA a java binary, default java); without them
it is skipped, which is not a pass. With REQUIRE_TLC=1, as CI sets it, a missing TLA2TOOLS fails the check instead.
"""
from collections import OrderedDict
import contextlib
import hashlib
import http.client
import io
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock
import urllib.parse

from rdflib import Dataset, URIRef
from rdflib.plugins.stores.sparqlstore import SPARQLStore

import portable
import reader
from test_budget import TLC_SHA256

FORMAL = Path(__file__).resolve().parent.parent / "formal"
B = "https://id.example.org/bakery/"
MENU, CONTRACTS, REVIEW = B + "menu/1", B + "contracts/1", B + "review/1"
PREFIXES = f"""@prefix b: <{B}> .
@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .
@prefix xsd: <http://www.w3.org/2001/XMLSchema#> .
"""
FILES = {
    "menu.ttl": 'b:rye a b:Bread ; rdfs:label "Rye loaf"@en ; b:weight "0800"^^xsd:integer ; b:flourFrom b:mill7 .\n',
    "contracts.ttl": 'b:mill7 a b:SuspendedSupplier ; rdfs:label "Harbour Mill"@en ; b:endsOn "2027-01-31" .\n'
                     'b:SuspendedSupplier rdfs:subClassOf b:SupplierUnderReview .\n',
    "review.ttl": 'b:rye b:atRisk "Its mill is under review" .\n',
}
NOTES = "Rye bread, baked on Mondays.\nFlour arrives on Fridays.\nThe oven code is 4471.\nCrust: dark.\n"
LETTER = "Harbour Mill stays suspended until its scales are certified again.\n"
SELECT = f"PREFIX b: <{B}> SELECT ?day WHERE {{ b:mill7 b:endsOn ?day }}"
KIND = f"PREFIX b: <{B}> SELECT ?s WHERE {{ ?s a b:SupplierUnderReview }}"
ALL = ["query", "infer", "search", "excerpt", "export", "about", "suggest"]
SECRETS = {name: f"secret-of-{name}" for name in ("agent", "client", "waiter")}
# Each way to the closed graph or passage: interface, parameters, and what an answer to a permitted caller holds.
WAYS = [
    ("query", {"query": SELECT}, "2027-01-31"),
    ("query", {"query": f"SELECT (COUNT(*) AS ?n) {{ GRAPH <{CONTRACTS}> {{ ?s ?p ?o }} }}"}, '"4"'),
    ("infer", {"query": KIND}, B + "mill7"),
    ("search", {"text": "harbour"}, "Harbour Mill"),
    ("excerpt", {"source": "letter", "first": "1", "last": "1"}, "stays suspended"),
    ("export", {}, "endsOn"),
    ("about", {}, CONTRACTS),
]


def sha(data):
    return hashlib.sha256(data.encode() if isinstance(data, str) else data).hexdigest()


def one_role_at_a_time(p0: bool, i0: bool, g0: bool, p1: bool, i1: bool, g1: bool) -> bool:
    """Two roles, each with or without the purpose, the interface and the graph, checked by CrossHair.

    post: __return__ == ((p0 and i0 and g0) or (p1 and i1 and g1))
    """
    roles = [{"purposes": ["p"] if p else [], "interfaces": ["i"] if i else [], "graphs": ["g"] if g else []}
             for p, i, g in ((p0, i0, g0), (p1, i1, g1))]
    return "g" in reader.reach(roles, "p", "i", "graphs")


def premises_up_to_three(h0: bool, h1: bool, h2: bool, e10: bool, e20: bool, e21: bool) -> int:
    """Three graphs, held or not, each drawn from any of those before it, checked by CrossHair. Bit n: n is open.

    post: bool(__return__ & 1) == h0
    post: bool(__return__ & 2) == (h1 and (h0 or not e10))
    post: bool(__return__ & 4) == (h2 and (h0 or not e20) and (bool(__return__ & 2) or not e21))
    """
    held = {n for n, h in enumerate((h0, h1, h2)) if h}
    derived = {1: [0] if e10 else [], 2: ([0] if e20 else []) + ([1] if e21 else [])}
    return sum(1 << n for n in reader.without_closed(held, derived))


class Case(unittest.TestCase):
    """A running service with an agent, a SPARQL client that may read the same, and a waiter who may not."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.dir = Path(folder.name).resolve()
        self.state = self.dir / "state"
        (self.dir / "intake").mkdir()
        for name, body in FILES.items():
            (self.dir / name).write_text(PREFIXES + body, encoding="utf-8", newline="\n")
        (self.dir / "notes.txt").write_text(NOTES, encoding="utf-8", newline="\n")
        (self.dir / "letter.txt").write_text(LETTER, encoding="utf-8", newline="\n")
        self.sources()
        self.graphs = [(MENU, "menu.ttl", []), (CONTRACTS, "contracts.ttl", [])]
        self.roles = {
            "buyer": (["buy"], ALL, [MENU, CONTRACTS], ["notes", "letter"]),
            "server": (["serve", "buy"], ALL, [MENU], ["notes"]),
        }
        self.callers = {"agent": ["buyer"], "client": ["buyer"], "waiter": ["server"]}
        self.revision = 0
        self.apply()
        self.reader = reader.Reader(self.state)
        server = reader.Server(self.reader, 0)
        server.daemon_threads = False   # server_close then waits until the last answer has let go of its lock files
        self.port = server.server_address[1]
        thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.02})
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(thread.join)
        self.addCleanup(server.shutdown)

    def sources(self, notes="restricted_lines = [[3, 3]]", letter=""):
        record = "sources = 'ontology-sources/1'\n" + "".join(
            f"[[source]]\nid = '{sid}'\npath = '{sid}.txt'\n"
            f"sha256 = '{sha((self.dir / (sid + '.txt')).read_bytes())}'\n"
            f"version = 'v1'\ntitle = '{title}'\nkind = 'original'\naccess = 'permitted'\n{more}\n"
            for sid, title, more in (("notes", "Baking notes", notes), ("letter", "Letter to the mill", letter)))
        (self.dir / "sources.toml").write_text(record, encoding="utf-8", newline="\n")

    def access(self):
        def names(values):
            return json.dumps(list(values))
        out = [f'access = "ontology-access/1"\nrevision = {self.revision}\nintake = "intake"\n'
               f'[sources]\nfile = "sources.toml"\nsha256 = "{sha((self.dir / "sources.toml").read_bytes())}"\n']
        for iri, file, premises in self.graphs:
            digest = sha((self.dir / file).read_bytes())
            out.append(f'[[graph]]\niri = "{iri}"\nfile = "{file}"\nsha256 = "{digest}"\n'
                       f'derived_from = {names(premises)}\n')
        for name, (purposes, interfaces, graphs, sources) in self.roles.items():
            out.append(f'[[role]]\nname = "{name}"\npurposes = {names(purposes)}\ninterfaces = {names(interfaces)}\n'
                       f'graphs = {names(graphs)}\nsources = {names(sources)}\n')
        for name, roles in self.callers.items():
            out.append(f'[[caller]]\nid = "{name}"\ntoken_sha256 = "{sha(SECRETS[name])}"\nroles = {names(roles)}\n')
        return "".join(out)

    def apply(self):
        self.revision += 1
        (self.dir / "access.toml").write_text(self.access(), encoding="utf-8", newline="\n")
        return reader.apply(self.dir / "access.toml", self.state)

    def revoke(self, name="agent"):
        self.callers[name] = []
        self.apply()

    def send(self, who, path, method="GET", body=None, headers=()):
        """The status and the whole reply but for its date, as the caller's side of the connection sees it."""
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=20)
        with contextlib.closing(connection):
            secret = {"Authorization": f"Bearer {SECRETS.get(who, who)}"} if who else {}
            connection.request(method, path, body, {**secret, **dict(headers)})
            reply = connection.getresponse()
            kept = sorted((k, v) for k, v in reply.getheaders() if k != "Date")
            return reply.status, kept, reply.read().decode("utf-8")

    def ask(self, who, interface, purpose="buy", **fields):
        return self.send(who, f"/{purpose}/{interface}?{urllib.parse.urlencode(fields, doseq=True)}")

    def suggest(self, who, purpose="buy", **fields):
        given = {"about": B + "rye", "change": "Call it dark rye", "reason": "Guests ask", **fields}
        return self.send(who, f"/{purpose}/suggest", "POST", json.dumps(given), {"Content-Type": "application/json"})

    def refusal(self):
        reply = self.send("nobody", "/no-purpose/no-interface")
        self.assertEqual((reply[0], reply[2]), (403, '{"error": "refused"}\n'))
        return reply


class Revocation(Case):
    def test_after_a_revocation_no_way_leads_to_a_kept_answer(self):
        before = {}
        for interface, fields, holds in WAYS:
            for who in ("agent", "client"):
                status, _, body = before[who, interface, str(fields)] = self.ask(who, interface, **fields)
                self.assertEqual(status, 200, body)
                self.assertIn(holds, body)
        self.assertTrue(self.reader.kept)
        self.revoke()
        refusal = self.refusal()
        for interface, fields, _ in WAYS:
            with self.subTest(interface=interface, fields=fields):
                self.assertEqual(self.ask("agent", interface, **fields), refusal)
                self.assertEqual(self.ask("client", interface, **fields), before["client", interface, str(fields)])
        self.assertEqual(self.suggest("agent"), refusal)
        self.assertEqual(self.suggest("client")[0], 200)

    def test_an_answer_kept_again_by_another_caller_stays_closed(self):
        self.revoke()
        self.assertIn("2027-01-31", self.ask("client", "query", query=SELECT)[2])
        self.assertEqual(self.ask("agent", "query", query=SELECT), self.refusal())

    def test_who_loses_one_graph_reads_as_if_it_never_was(self):
        self.ask("agent", "query", query=SELECT)
        self.callers["agent"] = ["server"]
        self.apply()
        never = [(i, {k: v.replace("contracts/1", "never/1").replace("mill7", "mill8").replace("harbour", "nothing")
                      .replace("SupplierUnderReview", "Nothing").replace("letter", "never") for k, v in f.items()})
                 for i, f, _ in WAYS]
        for (interface, fields, holds), (_, other) in zip(WAYS, never):
            with self.subTest(interface=interface, fields=fields):
                reply = self.ask("agent", interface, **fields)
                self.assertNotIn(holds, reply[2])
                self.assertEqual(reply, self.ask("agent", interface, **other))
        self.assertIn("Rye loaf", self.ask("agent", "search", text="RYE")[2])

    def test_an_answer_that_is_kept_late_is_found_only_by_its_own_view(self):
        """A slow builder can keep its answer after a change has emptied the memory."""
        class Late(OrderedDict):
            def clear(self):
                pass
        self.reader.kept = Late()
        self.roles["reader"] = (["buy"], ALL, [MENU], ["notes", "letter"])
        letter = {"source": "letter", "first": "1", "last": "1"}
        self.ask("agent", "search", text="harbour")
        self.ask("agent", "excerpt", **letter)
        self.callers["agent"] = ["reader"]      # other graphs, the same sources
        self.apply()
        self.assertIn('"found": []', self.ask("agent", "search", text="harbour")[2])
        self.assertEqual(self.ask("agent", "excerpt", **letter)[0], 200)
        self.callers["agent"] = ["server"]      # the same graphs, other sources
        self.apply()
        self.assertEqual(self.ask("agent", "excerpt", **letter), self.refusal())
        self.assertEqual(self.ask("client", "excerpt", **letter)[0], 200)
        self.sources(letter="restricted_lines = [[1, 1]]")      # the same names, another record
        self.apply()
        self.assertEqual(self.ask("client", "excerpt", **letter), self.refusal())

    def test_a_change_empties_the_memory(self):
        self.ask("agent", "query", query=SELECT)
        self.revoke()
        self.ask("client", "about")
        self.assertEqual(len(self.reader.kept), 1)

    def test_a_restored_role_answers_again(self):
        self.revoke()
        self.callers["agent"] = ["buyer"]
        self.apply()
        self.assertIn("2027-01-31", self.ask("agent", "query", query=SELECT)[2])

    def test_a_missing_file_does_not_hold_up_a_revocation(self):
        self.callers["agent"] = []
        text = self.access().replace("revision = 1", "revision = 2")
        (self.dir / "access.toml").write_text(text, encoding="utf-8", newline="\n")
        (self.dir / "contracts.ttl").unlink()
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = reader.main(["apply", str(self.dir / "access.toml"), "--state", str(self.state)])
        self.assertEqual(code, 1)
        self.assertIn("IN FORCE revision 2\nNOT AVAILABLE 'contracts.ttl'", out.getvalue())
        self.assertEqual(self.ask("agent", "query", query=SELECT), self.refusal())


class Order(Case):
    """The model's three counterexamples on the running service, each with and without its safeguard."""

    def paused(self, where, interface="query", **fields):
        """Start the agent's request, stop it where the model's trace stops, and return how to let it go on."""
        reached, go, replies = threading.Event(), threading.Event(), []
        real = getattr(*where)

        def wait(*args, **kwargs):
            try:
                return real(*args, **kwargs) if where[1] == "build" else None
            finally:
                if not reached.is_set():
                    reached.set()
                    go.wait(20)
                if where[1] != "build":
                    real(*args, **kwargs)
        patch = mock.patch.object(*where, wait)
        patch.start()
        self.addCleanup(patch.stop)
        caller = threading.Thread(target=lambda: replies.append(self.ask("agent", interface, **fields)))
        caller.start()
        self.addCleanup(caller.join)
        self.addCleanup(go.set)
        self.assertTrue(reached.wait(20))

        def finish():
            go.set()
            caller.join(20)
            return replies[0]
        return finish

    def test_a_revocation_while_the_answer_is_built(self):
        for interface, fields, _ in WAYS:
            with self.subTest(interface=interface, fields=fields):
                finish = self.paused((self.reader, "build"), interface, **fields)
                self.revoke()
                self.assertEqual(finish(), self.refusal())
                self.assertEqual(self.ask("client", interface, **fields)[0], 200)
                self.callers["agent"] = ["buyer"]
                self.apply()

    def test_a_revocation_while_an_error_is_found(self):
        """An error tells of the view too: here, that one of its files is another one."""
        (self.dir / "contracts.ttl").write_text("# another file", encoding="utf-8", newline="\n")
        for query, status in ((SELECT, 503), ("SELECT", 400)):
            with self.subTest(status=status):
                self.assertEqual(self.ask("client", "query", query=query)[0], status)
                finish = self.paused((self.reader, "build"), query=query)
                self.callers["agent"] = []
                self.change()
                self.assertEqual(finish(), self.refusal())
                self.callers["agent"] = ["buyer"]
                self.change()

    def change(self):
        """Put new roles in force with the digests that are in force, whatever the files hold now."""
        found = [sha for _, sha in reader.Policy(*reader.in_force(self.state)).graphs.values()]
        self.revision += 1
        text = self.access()
        for (_, file, _), sha256 in zip(self.graphs, found):
            text = text.replace(sha((self.dir / file).read_bytes()), sha256)
        (self.dir / "access.toml").write_text(text, encoding="utf-8", newline="\n")
        reader.apply(self.dir / "access.toml", self.state)

    def test_without_the_last_look_that_answer_leaves(self):
        def answer(secret, purpose, interface, request, hand_over):
            policy = self.reader.current()
            view = policy.view(secret, purpose, interface)
            return hand_over(self.reader.build(policy, view, interface, request()))
        with mock.patch.object(self.reader, "answer", answer):
            finish = self.paused((self.reader, "build"), query=SELECT)
            self.revoke()
            self.assertIn("2027-01-31", finish()[2])

    def test_a_question_is_not_enough_to_find_a_kept_answer(self):
        self.assertIn("2027-01-31", self.ask("agent", "query", query=SELECT)[2])
        self.assertNotIn("2027-01-31", self.ask("waiter", "query", query=SELECT)[2])

    def test_kept_under_the_question_alone_it_reaches_another_caller(self):
        class OneKey(dict):
            def move_to_end(self, key):
                pass

            def __contains__(self, key):
                return super().__contains__(key[-1])

            def __getitem__(self, key):
                return super().__getitem__(key[-1])

            def __setitem__(self, key, value):
                super().__setitem__(key[-1], value)
        self.reader.kept = OneKey()
        self.ask("agent", "query", query=SELECT)
        self.assertIn("2027-01-31", self.ask("waiter", "query", query=SELECT)[2])

    def late(self):
        """Whether a revocation came back while an answer that it closes was still being handed over."""
        finish = self.paused((reader.Handler, "reply"), query=SELECT)
        done = threading.Event()

        def withdraw():
            self.revoke()
            done.set()
        owner = threading.Thread(target=withdraw)
        owner.start()
        self.addCleanup(owner.join)
        early = done.wait(1)
        self.assertIn("2027-01-31", finish()[2])
        self.assertTrue(done.wait(20))
        self.assertEqual(self.ask("agent", "query", query=SELECT), self.refusal())
        return early

    def test_a_revocation_waits_for_an_answer_on_its_way_out(self):
        self.assertFalse(self.late())

    def test_without_the_lock_it_comes_back_too_early(self):
        with mock.patch.object(reader, "handing_over", lambda state: contextlib.nullcontext()):
            self.assertTrue(self.late())

    def test_a_suggestion_goes_to_the_intake_that_is_in_force(self):
        (self.dir / "new").mkdir()
        real, changed = reader.handing_over, []

        def change_first(state):
            if not changed:
                changed.append(True)
                self.revision += 1
                text = self.access().replace('intake = "intake"', 'intake = "new"')
                (self.dir / "access.toml").write_text(text, encoding="utf-8", newline="\n")
                reader.apply(self.dir / "access.toml", self.state)
            return real(state)
        with mock.patch.object(reader, "handing_over", change_first):
            self.assertEqual(self.suggest("agent")[0], 200)
        self.assertEqual([len(list((self.dir / name).iterdir())) for name in ("intake", "new")], [0, 1])

    def test_a_revocation_is_not_held_up_by_new_questions(self):
        stop = threading.Event()

        def keep_asking():
            while not stop.is_set():
                self.ask("client", "about")
        askers = [threading.Thread(target=keep_asking) for _ in range(6)]
        for t in askers:
            t.start()
        try:
            started = time.monotonic()
            for _ in range(5):
                self.apply()
            self.assertLess(time.monotonic() - started, 10)
        finally:
            stop.set()
            for t in askers:
                t.join()

    def test_a_caller_who_does_not_read_cannot_hold_up_a_revocation(self):
        rows = "".join(f'b:s{i} b:note "{"x" * 200}" .\n' for i in range(40000))
        (self.dir / "contracts.ttl").write_text(PREFIXES + rows, encoding="utf-8", newline="\n")
        self.apply()
        with mock.patch.object(reader, "SEND_SECONDS", 1), socket.socket() as slow:
            slow.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 4096)
            slow.connect(("127.0.0.1", self.port))
            reached = threading.Event()
            real = reader.Handler.reply

            def reply(*args):
                reached.set()
                return real(*args)
            with mock.patch.object(reader.Handler, "reply", reply):
                slow.sendall(f"GET /buy/export HTTP/1.0\r\nAuthorization: Bearer {SECRETS['agent']}\r\n\r\n".encode())
                self.assertTrue(reached.wait(60))
                started = time.monotonic()
                self.revoke()
                self.assertLess(time.monotonic() - started, 5)


class Refusals(Case):
    def test_every_refusal_is_the_same(self):
        refusal = self.refusal()
        letter = {"source": "letter", "first": "1", "last": "1"}
        for reply in (
            self.send(None, f"/buy/query?query={urllib.parse.quote(SELECT)}"),
            self.ask("wrong", "query", query=SELECT),
            self.ask("agent", "query", purpose="serve", query=SELECT),
            self.ask("agent", "query", purpose="never", query=SELECT),
            self.ask("agent", "delete"),
            self.ask("agent", "build"),
            self.ask("wrong", "query", query="not a query"),
            self.ask("waiter", "excerpt", **letter),
            self.ask("waiter", "excerpt", **{**letter, "source": "never"}),
            self.ask("agent", "excerpt", source="notes", first="2", last="3"),
            self.send("agent", "/buy/suggest"),
            self.send("agent", "/buy/search?text=rye", "POST", ""),
            self.send("agent", "/"),
            self.send("agent", "/buy/query/more"),
            self.send("wrong", "/buy/suggest", "POST", "x" * 70000),
        ):
            self.assertEqual(reply, refusal)

    def test_roles_do_not_combine(self):
        self.roles["auditor"] = (["audit"], ["query"], [CONTRACTS], [])
        self.roles["finder"] = (["buy"], ["search"], [CONTRACTS], [])
        self.callers["waiter"] = ["server", "auditor", "finder"]
        self.apply()
        self.assertNotIn("2027", self.ask("waiter", "query", query=SELECT)[2])
        self.assertIn("2027", self.ask("waiter", "query", purpose="audit", query=SELECT)[2])
        self.assertIn("Harbour", self.ask("waiter", "search", text="harbour")[2])
        self.assertEqual(self.ask("waiter", "search", purpose="audit", text="harbour"), self.refusal())

    def test_conclusions_are_closed_with_what_they_were_drawn_from(self):
        self.graphs.append((REVIEW, "review.ttl", [MENU, CONTRACTS]))
        for name in ("buyer", "server"):
            self.roles[name][2].append(REVIEW)
        self.apply()
        self.assertIn("under review", self.ask("agent", "search", text="mill is")[2])
        self.assertIn('"found": []', self.ask("waiter", "search", text="mill is")[2])
        self.assertNotIn(REVIEW, self.ask("waiter", "about")[2])

    def test_a_query_reaches_nothing_outside(self):
        with socket.create_server(("127.0.0.1", 0)) as trap:
            trap.settimeout(0.3)
            url = f"http://127.0.0.1:{trap.getsockname()[1]}/x"
            for query in (
                f"SELECT * FROM <{(self.dir / 'contracts.ttl').as_uri()}> {{ ?s ?p ?o }}",
                f"SELECT * FROM NAMED <{url}> {{ GRAPH ?g {{ ?s ?p ?o }} }}",
                f"SELECT * {{ SERVICE <{url}> {{ ?s ?p ?o }} }}",
                f"SELECT * {{ ?s ?p ?o FILTER EXISTS {{ SELECT * {{ SERVICE SILENT <{url}> {{ ?a ?b ?c }} }} }} }}",
                "INSERT DATA { <urn:a> <urn:b> <urn:c> }",
                f"LOAD <{url}>",
            ):
                with self.subTest(query=query):
                    for interface in ("query", "infer"):
                        self.assertEqual(self.ask("waiter", interface, query=query)[0], 400)
            with self.assertRaises(TimeoutError):
                trap.accept()

    def test_requests_that_cannot_be_answered(self):
        for path in ("query", "query?query=SELECT", "query?query=ASK%7B%7D&query=ASK%7B%7D",
                     "query?query=ASK%7B%7D&x=1", "search", "search?text=+", "export?graph=x",
                     "excerpt?source=notes&first=2&last=1",
                     "excerpt?source=notes&first=0&last=1", "excerpt?source=notes&first=4&last=9", "about?accept=x"):
            with self.subTest(path=path):
                self.assertEqual(self.send("agent", f"/buy/{path}")[0], 400)
        self.assertEqual(self.send("agent", "/buy/query?query=ASK%7B%7D", "POST", "x" * 70000)[0], 400)

    def test_a_changed_file_gives_no_answer(self):
        with (self.dir / "contracts.ttl").open("a", encoding="utf-8", newline="\n") as f:
            f.write('b:mill7 b:note "written over" .\n')
        status, _, body = self.ask("agent", "query", query=SELECT)
        self.assertEqual((status, body), (503, '{"error": "not available"}\n'))
        self.assertEqual(self.ask("waiter", "query", query=SELECT)[0], 200)
        (self.dir / "letter.txt").write_text("other", encoding="utf-8", newline="\n")
        self.assertEqual(self.ask("agent", "excerpt", source="letter", first="1", last="1")[0], 503)
        self.assertEqual(self.ask("agent", "excerpt", source="notes", first="1", last="1")[0], 200)
        self.sources()
        self.reader.kept.clear()
        self.assertEqual(self.ask("agent", "excerpt", source="notes", first="1", last="1")[0], 503)

    def test_a_loaded_graph_goes_on_answering_from_the_approved_file(self):
        self.ask("agent", "query", query=SELECT)
        (self.dir / "contracts.ttl").write_text("# another file", encoding="utf-8", newline="\n")
        self.assertIn("mill7", self.ask("agent", "query", query=f"SELECT ?s {{ ?s <{B}endsOn> ?day }}")[2])
        self.reader.loaded.clear()
        self.assertEqual(self.ask("agent", "export")[0], 503)

    def test_a_closed_source_that_cannot_be_read_stops_every_passage(self):
        notes = {"source": "notes", "first": "1", "last": "1"}
        (self.dir / "letter.txt").unlink()
        closed = self.ask("waiter", "excerpt", **notes)
        self.assertEqual(closed[0], 503)
        (self.dir / "letter.txt").write_text(LETTER, encoding="utf-8", newline="\n")
        self.assertEqual(self.ask("waiter", "excerpt", **notes)[0], 200)
        self.reader.kept.clear()
        (self.dir / "notes.txt").write_text("another file", encoding="utf-8", newline="\n")
        self.assertEqual(self.ask("waiter", "excerpt", **notes), closed)

    def test_the_sources_record_is_read_once(self):
        """A record that is swapped between two readings could be checked in one form and used in another."""
        real, seen = reader.discovery().read_regular, []

        def once(path, limit):
            seen.append(Path(path).name)
            return real(path, limit)
        with mock.patch.object(reader.discovery(), "read_regular", once), \
                mock.patch.object(reader.Policy, "read", side_effect=AssertionError("a second reading")):
            self.assertEqual(self.ask("agent", "excerpt", source="notes", first="1", last="1")[0], 200)
        self.assertEqual(seen.count("sources.toml"), 1)

    def test_a_passage_is_not_kept(self):
        notes = {"source": "notes", "first": "1", "last": "1"}
        self.assertEqual(self.ask("waiter", "excerpt", **notes)[0], 200)
        (self.dir / "letter.txt").unlink()
        self.assertEqual(self.ask("waiter", "excerpt", **notes)[0], 503)

    def test_a_graph_that_is_not_asked_for_is_not_needed(self):
        (self.dir / "contracts.ttl").unlink()
        rows = "SELECT ?s { ?s ?p ?o }"
        for interface in ("query", "infer"):
            self.assertIn("rye", self.ask("agent", interface, query=rows, **{"default-graph-uri": MENU})[2])
            self.assertEqual(self.ask("agent", interface, query=rows)[0], 503)

    def test_an_unreadable_access_file_refuses_everybody(self):
        self.ask("agent", "query", query=SELECT)
        for damage in ("", "{}", '{"state": "ontology-access-state/1", "folder": "/", "content": "x"}', "[" * 99999):
            (self.state / "active.json").write_text(damage, encoding="utf-8", newline="\n")
            with self.subTest(damage=damage[:20]):
                self.assertEqual(self.ask("agent", "query", query=SELECT)[0], 403)
        (self.state / "active.json").unlink()
        self.assertEqual(self.ask("agent", "query", query=SELECT)[0], 403)


class Answers(Case):
    def test_a_sparql_client_is_a_caller_like_the_agent(self):
        """rdflib's own client for the SPARQL Protocol, which knows nothing about this service."""
        def rows(who, query):
            store = SPARQLStore(f"http://127.0.0.1:{self.port}/buy/query", returnFormat=form,
                                headers={"Authorization": f"Bearer {SECRETS[who]}"})
            return [tuple(map(str, row)) for row in Dataset(store, default_union=True).query(query)]
        for form in ("json", "xml"):
            self.assertEqual(rows("client", SELECT), [("2027-01-31",)])
        self.assertEqual(rows("waiter", SELECT), [])
        self.revoke("client")
        with self.assertRaises(ValueError) as caught:   # rdflib's words for a refusal
            rows("client", SELECT)
        self.assertIn("You did something wrong", str(caught.exception))

    def test_the_three_ways_to_send_a_query(self):
        form = {"Content-Type": "application/x-www-form-urlencoded"}
        got = self.ask("agent", "query", query=SELECT)
        direct = {"Content-Type": "application/sparql-query"}
        self.assertEqual(self.send("agent", "/buy/query", "POST", urllib.parse.urlencode({"query": SELECT}), form), got)
        self.assertEqual(self.send("agent", "/buy/query", "POST", SELECT, direct), got)

    def test_the_graphs_that_a_client_names_never_add_one(self):
        count = "SELECT (COUNT(*) AS ?n) { ?s ?p ?o }"

        def n(who, query=count, **fields):
            return json.loads(self.ask(who, "query", query=query, **fields)[2])["results"]["bindings"][0]["n"]["value"]
        both = {"default-graph-uri": [MENU, CONTRACTS]}
        self.assertEqual([n("agent"), n("agent", **both), n("agent", **{"default-graph-uri": MENU})], ["8", "8", "4"])
        self.assertEqual([n("waiter"), n("waiter", **both), n("waiter", **{"default-graph-uri": CONTRACTS})],
                         ["4", "4", "0"])
        named = "SELECT (COUNT(*) AS ?n) { GRAPH ?g { ?s ?p ?o } }"
        self.assertEqual(n("agent", named, **{"named-graph-uri": CONTRACTS}), "4")
        self.assertEqual(n("agent", count, **{"named-graph-uri": CONTRACTS}), "0")
        self.assertEqual(n("waiter", named, **{"named-graph-uri": CONTRACTS}), "0")
        self.assertEqual(n("agent", named, **{"default-graph-uri": CONTRACTS}), "0")

    def test_conclusions_come_from_the_permitted_graphs(self):
        self.assertNotIn("mill7", self.ask("agent", "query", query=KIND)[2])
        self.assertIn("mill7", self.ask("agent", "infer", query=KIND)[2])
        self.assertNotIn("mill7", self.ask("waiter", "infer", query=KIND)[2])
        self.assertIn("mill7", self.ask("agent", "infer", query=KIND, **{"default-graph-uri": CONTRACTS})[2])
        self.assertNotIn("mill7", self.ask("agent", "infer", query=KIND, **{"default-graph-uri": MENU})[2])
        self.assertNotIn("mill7", self.ask("agent", "infer", query=KIND, **{"named-graph-uri": CONTRACTS})[2])
        literal = self.ask("agent", "infer", query="ASK { ?s ?p ?o FILTER(isLiteral(?s)) }")[2]
        self.assertIn('"boolean": false', literal)

    def test_each_named_graph_has_its_own_conclusions(self):
        def inside(graph, who="agent", **fields):
            query = f"ASK {{ GRAPH <{graph}> {{ <{B}mill7> a <{B}SupplierUnderReview> }} }}"
            return json.loads(self.ask(who, "infer", query=query, **fields)[2])["boolean"]
        self.assertEqual([inside(CONTRACTS), inside(MENU), inside(CONTRACTS, "waiter")], [True, False, False])
        self.assertTrue(inside(CONTRACTS, **{"named-graph-uri": CONTRACTS}))
        # The type is in one graph and the subclass in another: only both together give the conclusion.
        parts = FILES["contracts.ttl"].splitlines(keepends=True)
        (self.dir / "contracts.ttl").write_text(PREFIXES + parts[0], encoding="utf-8", newline="\n")
        (self.dir / "menu.ttl").write_text(PREFIXES + parts[1], encoding="utf-8", newline="\n")
        self.apply()
        self.assertEqual([inside(CONTRACTS), inside(MENU)], [False, False])
        self.assertIn("mill7", self.ask("agent", "infer", query=KIND)[2])

    def test_a_graph_with_a_new_name_is_read_again(self):
        (self.dir / "menu.ttl").write_text('<item> <urn:p> "Open loaf" .', encoding="utf-8", newline="\n")
        self.apply()
        query = "SELECT ?s { ?s <urn:p> ?o }"
        self.assertIn(B + "menu/item", self.ask("waiter", "query", query=query)[2])
        new = B + "card/1"
        self.graphs[0] = (new, "menu.ttl", [])
        for role in ("buyer", "server"):
            self.roles[role][2][0] = new
        self.apply()
        for interface, fields in (("query", {"query": query}), ("infer", {"query": query}), ("export", {}),
                                  ("search", {"text": "loaf"})):
            body = self.ask("waiter", interface, **fields)[2]
            self.assertIn(B + "card/item", body)
            self.assertNotIn(B + "menu/item", body)

    def test_an_empty_graph_is_still_a_graph(self):
        (self.dir / "menu.ttl").write_text("# nothing yet\n", encoding="utf-8", newline="\n")
        self.apply()
        for interface in ("query", "infer"):
            found, fewer = (json.loads(self.ask(who, interface, query="SELECT ?g { GRAPH ?g {} }")[2])
                            for who in ("agent", "waiter"))
            self.assertEqual({row["g"]["value"] for row in found["results"]["bindings"]}, {MENU, CONTRACTS})
            self.assertEqual({row["g"]["value"] for row in fewer["results"]["bindings"]}, {MENU})

    def test_a_graph_that_is_not_there_has_no_solutions(self):
        def ask(graph, who="agent", interface="query", start="", inside=""):
            query = f"ASK {{ {start} GRAPH {graph} {{ {inside} }} }}"
            return json.loads(self.ask(who, interface, query=query)[2])["boolean"]
        for interface in ("query", "infer"):
            self.assertTrue(ask(f"<{CONTRACTS}>", interface=interface))
            for who, graph in (("agent", B + "never/1"), ("waiter", CONTRACTS), ("agent", "urn:x-rdflib:default")):
                self.assertFalse(ask(f"<{graph}>", who, interface))
                self.assertFalse(ask("?g", who, interface, f"VALUES ?g {{ <{graph}> }}"))
                self.assertFalse(ask(f"<{graph}>", who, interface, inside="<urn:a> <urn:p>* <urn:a>"))
        self.assertTrue(ask("?g", start=f"VALUES ?g {{ <{CONTRACTS}> }}"))
        never = f"ASK {{ FILTER NOT EXISTS {{ GRAPH <{B}never/1> {{}} }} }}"
        self.assertIn("true", self.ask("agent", "query", query=never)[2])

    def test_an_export_holds_each_value_as_written(self):
        status, headers, body = self.ask("agent", "export")
        self.assertIn('"0800"^^<http://www.w3.org/2001/XMLSchema#integer>', body)
        got, wanted = Dataset(), Dataset()
        got.parse(data=body, format="nquads")
        for iri, file, _ in self.graphs:
            wanted.graph(URIRef(iri)).parse(self.dir / file, format="turtle")
        self.assertEqual(set(got.quads()), set(wanted.quads()))
        self.assertEqual(dict(headers)["Cache-Control"], "no-store")
        self.assertEqual(dict(headers)["Access-Covers"], json.loads(self.ask("agent", "about")[2])["covers"])

    def test_graph_results(self):
        self.assertIn("Harbour Mill", self.ask("agent", "query", query=f"DESCRIBE <{B}mill7>")[2])
        body = self.ask("waiter", "query", query="CONSTRUCT { ?s ?p ?o } { ?s ?p ?o }")[2]
        self.assertEqual((len(body.splitlines()), "Harbour" in body), (4, False))

    def test_an_answer_that_changes_with_time_is_not_kept(self):
        for call in ("NOW()", "RAND()", "STRUUID()"):
            self.ask("agent", "query", query=f"SELECT ({call} AS ?x) {{}}")
        self.assertFalse(self.reader.kept)

    def test_a_search_says_when_there_is_more(self):
        rows = "".join(f'b:s{i} rdfs:label "Bun {i}" .\n' for i in range(60))
        (self.dir / "menu.ttl").write_text(PREFIXES + rows, encoding="utf-8", newline="\n")
        self.apply()
        found = json.loads(self.ask("waiter", "search", text="bun")[2])
        self.assertEqual((len(found["found"]), found["more"]), (50, True))
        self.assertEqual(found["graphs"][0]["graph"], MENU)

    def test_a_passage_follows_the_sources_record(self):
        got = json.loads(self.ask("waiter", "excerpt", source="notes", first="1", last="2")[2])
        self.assertEqual(got["text"], NOTES.splitlines()[:2])
        self.assertEqual((got["title"], got["version"]), ("Baking notes", "v1"))
        for first, last in (("3", "3"), ("1", "4")):
            self.assertEqual(self.ask("agent", "excerpt", source="notes", first=first, last=last)[0], 403)
        (self.dir / "sources.toml").write_text((self.dir / "sources.toml").read_text(encoding="utf-8").replace(
            "title = 'Letter to the mill'\nkind = 'original'\naccess = 'permitted'",
            "title = 'Letter to the mill'\nkind = 'original'\naccess = 'restricted'"), encoding="utf-8", newline="\n")
        self.apply()
        self.assertEqual(self.ask("agent", "excerpt", source="letter", first="1", last="1"), self.refusal())

    def test_a_passage_that_names_a_closed_source_is_refused(self):
        (self.dir / "notes.txt").write_text("Dark crust, see the Letter to the Mill.\n", encoding="utf-8", newline="\n")
        self.sources(notes="")
        self.apply()
        ask = {"source": "notes", "first": "1", "last": "1"}
        self.assertEqual(self.ask("agent", "excerpt", **ask)[0], 200)
        self.assertEqual(self.ask("waiter", "excerpt", **ask), self.refusal())

    def test_a_closed_workbook_does_not_show_that_it_is_one(self):
        (self.dir / "letter.txt").rename(self.dir / "letter.xlsx")
        (self.dir / "letter.txt").write_text(LETTER, encoding="utf-8", newline="\n")
        self.sources()
        record = self.dir / "sources.toml"
        first, second = record.read_text(encoding="utf-8").split("[[source]]\nid = 'letter'")
        second = second.replace("letter.txt", "letter.xlsx").replace("'original'", "'workbook'")
        record.write_text(first + "[[source]]\nid = 'letter'" + second, encoding="utf-8", newline="\n")
        self.apply()
        ask = {"source": "letter", "first": "1", "last": "1"}
        self.assertEqual(self.ask("agent", "excerpt", **ask)[0], 400)
        self.assertEqual(self.ask("waiter", "excerpt", **ask), self.refusal())

    def test_a_compiled_copy_is_shown_only_while_it_matches_its_original(self):
        copy = {"source": "copy", "first": "1", "last": "1"}
        self.roles["buyer"][3].append("copy")
        self.roles["server"][3].append("copy")
        for words, status in (("Rye bread, baked on  Mondays. Flour arrives on Fridays.", 200),
                              ("Rye bread, baked on Tuesdays. Flour arrives on Fridays.", 503)):
            (self.dir / "notes.txt").write_text("Rye bread, baked on Mondays.\nFlour arrives on Fridays.\n", encoding="utf-8", newline="\n")
            (self.dir / "copy.txt").write_text(words, encoding="utf-8", newline="\n")
            self.sources(notes="")
            with (self.dir / "sources.toml").open("a", encoding="utf-8", newline="\n") as f:
                f.write(f"[[source]]\nid = 'copy'\npath = 'copy.txt'\nsha256 = '{sha(words)}'\nversion = 'v1'\n"
                        "title = 'Notes on one line'\nkind = 'compiled'\ncompiled_from = 'notes'\nmethod = 'joined'\n"
                        "access = 'permitted'\n")
            self.apply()
            got = self.ask("agent", "excerpt", **copy)
            self.assertEqual(got[0], status)
            if status == 200:
                shown = json.loads(got[2])
                self.assertEqual((shown["text"], shown["compiled_by"]), ([words], "joined"))
                self.assertEqual(shown["compiled_from"], {"source": "notes", "version": "v1", "title": "Baking notes"})
        self.roles["server"][3].remove("notes")   # a copy is closed with its original
        self.apply()
        self.assertEqual(self.ask("waiter", "excerpt", **copy), self.refusal())

    def test_a_closed_line_without_words_is_closed_too(self):
        (self.dir / "notes.txt").write_text(NOTES.replace("The oven code is 4471.", "* * *"), encoding="utf-8", newline="\n")
        (self.dir / "letter.txt").write_text("- - -\n", encoding="utf-8", newline="\n")
        self.sources()
        self.apply()
        self.assertEqual(self.ask("agent", "excerpt", source="notes", first="3", last="3"), self.refusal())
        self.assertEqual(self.ask("waiter", "excerpt", source="letter", first="1", last="1"), self.refusal())

    def test_a_passage_that_repeats_a_closed_source_is_refused(self):
        (self.dir / "notes.txt").write_text("Dark crust.\nNote: Harbour Mill stays suspended until its scales pass.\n", encoding="utf-8", newline="\n")
        self.sources(notes="")
        self.apply()
        ask = {"source": "notes", "first": "1", "last": "2"}
        self.assertEqual(self.ask("agent", "excerpt", **ask)[0], 200)
        self.assertEqual(self.ask("waiter", "excerpt", **ask), self.refusal())
        self.assertEqual(self.ask("waiter", "excerpt", **{**ask, "last": "1"})[0], 200)

    def test_a_suggestion_reaches_the_intake_and_nothing_else(self):
        def files():
            return {p: p.read_bytes() for p in self.dir.rglob("*") if p.is_file() and p.parent.name != "intake"}
        before = files()
        status, _, body = self.suggest("waiter", change="Delete b:rye", about=CONTRACTS)
        self.assertEqual(status, 200)
        (note,) = (self.dir / "intake").iterdir()
        kept = json.loads(note.read_text(encoding="utf-8"))
        self.assertEqual((note.stem, portable.private(note)), (json.loads(body)["received"], True))
        self.assertEqual((kept["from"], kept["purpose"], kept["change"]), ("waiter", "buy", "Delete b:rye"))
        self.assertEqual(files(), before)
        for bad in ({"change": ""}, {"more": "x"}, {"reason": 5}):
            self.assertEqual(self.suggest("waiter", **bad)[0], 400)
        self.assertEqual(len(list((self.dir / "intake").iterdir())), 1)


class Files(Case):
    def refused(self, text, path=None):
        with self.assertRaisesRegex(reader.Invalid, text):
            reader.apply(path or self.dir / "access.toml", self.state)

    def test_access_files_that_are_not_valid(self):
        good = self.access().replace("revision = 1", "revision = 9")
        digest = sha((self.dir / "menu.ttl").read_bytes())
        for old, new, text in (
            ("ontology-access/1", "ontology-access/2", "access must be"),
            ("revision = 9", "revision = 0", "whole number"),
            ("revision = 9", "revision = true", "whole number"),
            ("revision = 9", "revision = 9\nowner = 'x'", "unknown field"),
            ('intake = "intake"\n', "", "no intake folder"),
            (f'iri = "{CONTRACTS}"', f'iri = "{MENU}"', "one iri"),
            (sha((self.dir / "contracts.ttl").read_bytes()), digest, "one sha256"),
            (f'iri = "{MENU}"', 'iri = "urn:x-rdflib:default"', "default graph"),
            ("menu.ttl", "menu.trig", "must be .ttl or .nt"),
            ("derived_from = []", f'derived_from = ["{B}never"]', "no table, or goes round"),
            ("derived_from = []", f'derived_from = ["{MENU}"]', "goes round"),
            (f'graphs = ["{MENU}"]', f'graphs = ["{B}never"]', "graph that has no table"),
            ('"suggest"]', '"write"]', "interfaces must be among"),
            ('name = "server"', 'name = "buyer"', "two roles"),
            ('id = "client"', 'id = "agent"', "one id or one secret"),
            (sha(SECRETS["client"]), sha(SECRETS["agent"]), "one id or one secret"),
            ('roles = ["server"]', 'roles = ["owner"]', "role that has no table"),
            ("[[caller]]", "[caller]", "not TOML|must be written"),
        ):
            with self.subTest(new=new):
                self.assertIn(old, good)
                (self.dir / "access.toml").write_text(good.replace(old, new, 1), encoding="utf-8", newline="\n")
                self.refused(text)
        self.assertEqual(self.ask("agent", "query", query=SELECT)[0], 200)
        self.refused("cannot be read", self.dir / "never.toml")

    def test_the_service_asks_no_name_server(self):
        with mock.patch.object(socket, "getfqdn", side_effect=AssertionError("a DNS question")):
            reader.Server(self.reader, 0).server_close()

    def test_a_revision_only_goes_up(self):
        reader.apply(self.dir / "access.toml", self.state)   # the same file again changes nothing
        old = self.access()
        self.revoke()
        (self.dir / "access.toml").write_text(old, encoding="utf-8", newline="\n")
        self.refused("revision 1 is not above revision 2")
        self.assertEqual(self.ask("agent", "query", query=SELECT)[0], 403)

    def test_the_state_folder_is_private(self):
        self.assertEqual({portable.private(p) for p in (self.state, *self.state.iterdir())}, {True})
        if portable.WINDOWS:
            subprocess.run(["icacls", str(self.state), "/grant", "*S-1-1-0:(OI)(CI)R"], check=True, capture_output=True)
        else:
            self.state.chmod(0o755)
        self.refused("open to its owner only")

    def test_what_is_made_in_a_shared_folder_is_private(self):
        """The first apply makes the state folder, and token makes a secret, in a folder that others can read."""
        shared = self.dir / "shared"
        shared.mkdir()
        if portable.WINDOWS:
            subprocess.run(["icacls", str(shared), "/grant", "*S-1-1-0:(OI)(CI)R"], check=True, capture_output=True)
        reader.apply(self.dir / "access.toml", shared / "state")
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(reader.main(["token", "--out", str(shared / "secret")]), 0)
        self.assertEqual({portable.private(p) for p in (shared / "secret", shared / "state", *(shared / "state").iterdir())}, {True})
        (shared / "file").write_text("", encoding="utf-8", newline="\n")
        with self.assertRaises(FileExistsError):
            reader.apply(self.dir / "access.toml", shared / "file")

    def test_the_commands_in_processes_of_their_own(self):
        def run(*args):
            return subprocess.run([sys.executable, reader.__file__, *map(str, args)], capture_output=True, text=True, encoding="utf-8")
        made = run("token", "--out", self.dir / "agent.secret")
        SECRETS["agent"], old = (self.dir / "agent.secret").read_text(encoding="utf-8"), SECRETS["agent"]
        self.addCleanup(SECRETS.update, agent=old)
        self.assertEqual(made.stdout, f'token_sha256 = "{sha(SECRETS["agent"])}"\n')
        self.assertTrue(portable.private(self.dir / "agent.secret"))
        self.assertEqual(run("token", "--out", self.dir / "agent.secret").returncode, 2)
        self.assertEqual(run("serve", "--state", self.dir / "never").returncode, 2)
        self.revision = 2
        (self.dir / "access.toml").write_text(self.access(), encoding="utf-8", newline="\n")
        self.assertEqual(run("apply", self.dir / "access.toml", "--state", self.state).stdout, "IN FORCE revision 2\n")
        command = [sys.executable, reader.__file__, "serve", "--state", str(self.state), "--port", "0"]
        service = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8")
        try:
            self.port = int(service.stdout.readline().rsplit(":", 1)[1])
            self.assertIn("2027-01-31", self.ask("agent", "query", query=SELECT)[2])
            self.callers["agent"], self.revision = [], 3
            (self.dir / "access.toml").write_text(self.access(), encoding="utf-8", newline="\n")
            self.assertEqual(run("apply", self.dir / "access.toml", "--state", self.state).returncode, 0)
            self.assertEqual(self.ask("agent", "query", query=SELECT), self.refusal())
            self.assertIn("2027-01-31", self.ask("client", "query", query=SELECT)[2])
        finally:
            service.terminate()
            out, err = service.communicate(timeout=20)
        self.assertEqual((out, err), ("", ""))


class Rules(unittest.TestCase):
    def test_what_crosshair_confirms_holds_for_every_case(self):
        for n in range(64):
            bits = [bool(n >> i & 1) for i in range(6)]
            p0, i0, g0, p1, i1, g1 = bits
            self.assertEqual(one_role_at_a_time(*bits), (p0 and i0 and g0) or (p1 and i1 and g1))
            self.assertEqual(bool(premises_up_to_three(*bits) & 1), bits[0])


@unittest.skipUnless(os.environ.get("TLA2TOOLS") or os.environ.get("REQUIRE_TLC") == "1",
                     "TLC is not installed (set TLA2TOOLS); this is not a pass")
class Model(unittest.TestCase):
    """TLC checks Access.tla: nothing closed leaves, and each safeguard is needed for that."""

    def tlc(self, config):
        if not os.environ.get("TLA2TOOLS"):
            self.fail("REQUIRE_TLC=1 needs TLA2TOOLS to name tla2tools.jar 1.7.4")
        jar = os.environ["TLA2TOOLS"]
        self.assertEqual(sha(Path(jar).read_bytes()), TLC_SHA256, f"{jar} is not tla2tools.jar 1.7.4")
        with tempfile.TemporaryDirectory() as work:
            for name in ("Access.tla", config):
                shutil.copy(FORMAL / name, work)
            java = [os.environ.get("JAVA", "java"), f"-Djava.io.tmpdir={work}", "-XX:+UseParallelGC", "-cp", jar]
            r = subprocess.run([*java, "tlc2.TLC", "-config", config, "-workers", "1", "-deadlock", "Access.tla"],
                               capture_output=True, text=True, cwd=work, timeout=600, encoding="utf-8")
        steps = [line.split("<")[1].split(" ")[0] for line in r.stdout.splitlines() if line.startswith("State ")]
        return r.returncode, r.stdout, steps[1:]

    def test_nothing_closed_leaves(self):
        code, out, _ = self.tlc("Access.cfg")
        self.assertEqual(code, 0, out)
        self.assertIn("15018 distinct states found, 0 states left on queue", out)

    def test_each_safeguard_is_needed(self):
        for config, steps in (
            ("AccessNoLastLook.cfg", ["Ask", "Make", "Keep", "Change", "Look", "Hand"]),
            ("AccessOneKey.cfg", ["Ask", "Make", "Keep", "Ask", "Find", "Look", "Hand"]),
            ("AccessNoLock.cfg", ["Ask", "Make", "Keep", "Look", "Change", "Hand"]),
        ):
            with self.subTest(config=config):
                code, out, found = self.tlc(config)
                self.assertEqual((code, found), (12, steps), out)
                self.assertIn("Invariant NothingClosedLeaves is violated", out)

    def test_a_permitted_caller_is_served(self):
        code, out, found = self.tlc("AccessServed.cfg")
        self.assertEqual((code, found), (12, ["Ask", "Make", "Keep", "Look", "Hand"]), out)


if __name__ == "__main__":
    unittest.main()
