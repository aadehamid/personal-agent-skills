"""Tests for retire.py: a bakery retires a term, and a library retires a whole release.

Run: uv run --no-project --python=">=3.11" --with rdflib --with pyshacl python -m unittest test_retire
"""
import contextlib
import io
import json
import os
import re
import shutil
import sys
import unittest
from datetime import date, timedelta
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.dont_write_bytecode = True
sys.path[:0] = [str(HERE), str(HERE.parents[1] / "ontology-change" / "scripts")]
import rdflib  # noqa: E402
import retire  # noqa: E402
from test_impact import BAD_HEADERS, BREAD, B, Bakery, field, sha  # noqa: E402

DAY = date(2026, 12, 23)
PRICE, NEW = B + "price", B + "listPrice"
LABEL = "http://www.w3.org/2000/01/rdf-schema#label"
DEFINITION = "http://www.w3.org/2004/02/skos/core#definition"
MARKED = f"b:price owl:deprecated true ; dcterms:isReplacedBy <{NEW}> .\n"
TEMPLATE = HERE.parent / "templates" / "retirement.toml"


def ground_rule(kinds: list[str]) -> bool:
    """
    pre: len(kinds) <= 3 and all(k in ("replaced", "inactive") for k in kinds)
    post: __return__ == ("replaced" in kinds)
    """
    return retire.grounded(kinds)


def settled_rule(relies: bool, attested_after_notice: bool, risk_accepted: bool) -> bool:
    """
    post: not __return__ or risk_accepted or not relies
    post: not __return__ or risk_accepted or attested_after_notice
    post: __return__ or not risk_accepted
    post: __return__ or relies or not attested_after_notice
    """
    return retire.settled(relies, attested_after_notice, risk_accepted)


def notice_rule(told_on: int, end: int, needed: int, relies: bool, attested_after_notice: bool) -> bool:
    """
    pre: needed >= 0
    post: __return__ or told_on + needed > end
    post: not __return__ or told_on + needed <= end or (attested_after_notice and not relies)
    post: __return__ or relies or not attested_after_notice
    """
    return retire.told_in_time(told_on, end, needed, relies, attested_after_notice)


def left_rule(retired: bool, retired_on: int, attested_on: int, as_of: int) -> bool:
    """
    post: not __return__ or (retired and retired_on <= as_of and attested_on <= as_of)
    post: not __return__ or attested_on >= retired_on
    post: __return__ or not retired or attested_on > as_of or attested_on < retired_on
    """
    return retire.has_left(retired, retired_on, attested_on, as_of)


class Plan(Bakery):
    """The template as a working project: the till moved from price to listPrice after it was told."""

    def setUp(self):
        super().setUp()
        self.package("releases", "bread", "2.0.0", BREAD + MARKED + field("listPrice"))
        shutil.copy(TEMPLATE, self.home / "retirement.toml")
        for name in ("decision.md", "moving.md", "notice.md"):
            self.write(name, "Said and agreed.\n")
        self.repin()
        self.edit("retirement.toml", ("told_on = 2026-10-15", "told_on = 2026-10-20"))
        till = ("register/till.toml",)
        self.edit(*till, ('questions = ["CQ1"]', "questions = []"), (', question = "CQ1" }', " }"))
        self.edit(*till, (f'"{PRICE}"', f'"{NEW}"'), ("attested_on = 2026-12-10", "attested_on = 2026-12-12"),
                  ('deployed = "1.0.0", supported = ["1.0.0"]', 'deployed = "2.0.0", supported = ["2.0.0"]'))

    def edit(self, name, *changes):
        text = (self.home / name).read_text(encoding="utf-8")
        for old, new in changes:
            self.assertEqual(text.count(old), 1, (name, old))
            text = text.replace(old, new)
        self.write(name, text)

    def repin(self):
        text = (self.home / "retirement.toml").read_text(encoding="utf-8")
        for version in re.findall(r'version = "([^"]+)", manifest', text):
            pin = sha(self.home / "releases/bread" / version / "manifest.json")
            text = re.sub(rf'(version = "{re.escape(version)}", manifest = )"[^"]*"', rf'\1"{pin}"', text)
        self.write("retirement.toml", text)

    def run_(self, *args):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            code = retire.main([str(a) for a in args])
        return code, out.getvalue()

    def digest(self, stage):
        said = self.run_("digest", self.home / "retirement.toml", "--stage", stage)[1].strip()
        return said if len(said) == 64 else "0" * 64   # the check says itself what it cannot read

    def approve(self, stages=retire.STAGES, by="bakery owner", on=date(2026, 10, 1), digest=None):
        digests = {s: digest or self.digest(s) for s in stages}
        self.write("approvals.toml", 'approvals = "retirement-approvals/1"\n' + "".join(
            f'[[approval]]\nstage = "{s}"\ndigest = "{digests[s]}"\nby = "{by}"\non = {on}\nwords = "Yes."\n'
            for s in stages))

    def check(self, stage="retired", as_of=DAY, approve=True):
        if approve:
            self.approve()
        return self.run_("check", self.home / "retirement.toml", "--stage", stage, "--as-of", as_of, "--approvals",
                         self.home / "approvals.toml")

    def untold(self):
        text = (self.home / "retirement.toml").read_text(encoding="utf-8")
        self.write("retirement.toml", text[:text.index("[[notice]]")] + text[text.index("# A consumer that goes on"):])

    def accept(self):
        """The owner of the till accepts what the check lists as its reasons."""
        covers = re.search("accept this, as ([0-9a-f]{64})", self.check()[1])[1]
        self.edit("retirement.toml", ("# Questions that the old", (
            '[[accepted_risk]]\nconsumer = "till"\nby = "till owner"\non = 2026-12-01\nuntil = 2026-12-31\n'
            f'covers = "{covers}"\nwords = "Old receipts."\n# Questions that the old')))

    def let(self, *passes_on):
        """The approver lets every mention that the check lists stay, those of these terms with a use passed on."""
        listed = re.findall("NO (.*?) (?:still names|gets|is).*in still_named, as ([0-9a-f]{64})", self.check()[1])
        self.assertTrue(listed)
        self.edit("retirement.toml", ("# Questions that the old", "".join(
            f'[[still_named]]\ncovers = "{covers}"\nwords = "It stays."\n'
            f'passes_on = {str(any(line.endswith(B + t) for t in passes_on)).lower()}\n'
            for line, covers in listed) + "# Questions that the old"))

    def refused(self, because, *args, only=True, **how):
        code, out = self.check(*args, **how)
        self.assertEqual(code, 1, out)
        self.assertIn(because, out)
        if only:
            self.assertEqual(out.count("NO "), 1, out)

    def allowed(self, *args, **how):
        code, out = self.check(*args, **how)
        self.assertEqual(code, 0, out)
        self.assertRegex(out.splitlines()[-1], "may be (deprecated|unsupported|retired) on 202[67]-")


class Terms(Plan):
    def test_the_three_stages_come_one_after_the_other(self):
        self.allowed("deprecated", date(2026, 10, 2))
        self.refused("support ends on 2026-11-20", "unsupported", date(2026, 11, 19))
        self.allowed("unsupported", date(2026, 11, 20))
        self.refused("the day of retirement is 2026-12-20", "retired", date(2026, 12, 19))
        self.allowed("retired", date(2026, 12, 20))

    def test_a_quiet_log_alone_retires_nothing(self):
        self.edit("retirement.toml", ('kind = "replaced"\nwords', 'kind = "inactive"\nwords'))
        for stage in retire.STAGES:
            self.refused("the only ground is inactivity", stage)
        self.edit("retirement.toml", ("# Either what to use", '[[ground]]\nkind = "wrong"\nwords = "No currency."\n'
                                                              'evidence = "decision.md"\n# Either what to use'))
        self.allowed()

    def test_evidence_has_to_be_there(self):
        for name in ("decision.md", "moving.md", "notice.md"):
            with self.subTest(name):
                self.write(name, "\n")
                self.refused(f"{name} is empty")
                (self.home / name).unlink()
                self.assertEqual(self.check()[0], 2)
                self.write(name, "Said and agreed.\n")

    def test_the_identifier_keeps_everything_that_was_said_about_it(self):
        for body, because in (
                (BREAD.replace(field("price"), "") + field("listPrice"), "dropped or changed"),
                (BREAD.replace(field("price"), field("price", "The price with tax.")) + MARKED, "dropped or changed 1"),
                (BREAD + field("listPrice"), "does not mark"),
                (BREAD + "b:price rdfs:seeAlso [ owl:deprecated true ] .\n", "does not mark"),
                (BREAD + "b:price owl:deprecated true .\n", "names no successor"),
                (BREAD + MARKED.replace("listPrice", "cost"), f"names <{B}cost>"),
                (BREAD + MARKED.replace(f"<{NEW}>", f'"{NEW}"'), f'names "{NEW}"'),
                (BREAD + MARKED + "b:price owl:deprecated false .\n", "does not mark"),
                (BREAD + MARKED + "b:price rdfs:range b:Money .\n", "adds http://www.w3.org/2000/01/rdf-schema#range"),
                (BREAD + MARKED + "b:price owl:sameAs b:weight .\n", "adds http://www.w3.org/2002/07/owl#sameAs"),
                (BREAD + MARKED + 'b:price skos:definition "A weight."@en .\n', "adds http://www.w3.org/2004/02/skos/")):
            with self.subTest(because):
                self.package("releases", "bread", "2.0.0", body)
                self.repin()
                self.refused(because, "deprecated", only=False)

    def test_a_later_release_may_not_give_the_identifier_another_meaning(self):
        self.package("releases", "bread", "2.1.0", BREAD + MARKED + field("listPrice"))
        self.allowed()
        self.package("releases", "bread", "2.1.0", BREAD.replace("A field.", "A colour.") + field("listPrice"))
        self.refused("bread 2.1.0 dropped or changed", only=False)

    def test_the_old_release_stays_as_it_was(self):
        self.write("releases/bread/1.0.0/bread.ttl", "")
        self.refused("bread.ttl", "deprecated", only=False)
        self.package("releases", "bread", "1.0.0", BREAD + field("crust"))
        self.refused("bread 1.0.0 is not the package that the plan names", "deprecated")
        shutil.rmtree(self.home / "releases/bread/1.0.0")
        self.refused("there is no package bread 1.0.0", only=False)

    def test_there_is_a_successor_or_a_reason_why_not(self):
        terms = f'terms = {{ "{PRICE}" = "{NEW}" }}\n'
        self.edit("retirement.toml", (terms, ""))
        self.refused("names no successor", "deprecated", only=False)
        self.edit("retirement.toml", ('guidance = "moving.md"\n', 'none_because = "Nobody sells by the piece."\n'))
        self.package("releases", "bread", "2.0.0", BREAD + "b:price owl:deprecated true .\n" + field("listPrice"))
        self.repin()
        self.allowed()
        self.edit("retirement.toml", ('none_because = "Nobody sells by the piece."\n', ""))
        self.assertEqual(self.check()[0], 2)

    def test_every_user_is_told_in_time(self):
        self.edit("retirement.toml", ("told_on = 2026-10-20", "told_on = 2026-10-22"))
        self.allowed("unsupported")   # late, and the till has said since that it does not use it
        self.edit("register/till.toml", (f'"{NEW}"', f'"{PRICE}"'))
        self.refused("has to be 30 days before the end", "unsupported")
        self.edit("register/till.toml", (f'"{PRICE}"', f'"{NEW}"'),
                  ("attested_on = 2026-12-12", "attested_on = 2026-10-22"))
        self.refused("has to be 30 days before the end", "unsupported")
        self.edit("retirement.toml", ("told_on = 2026-10-22", "told_on = 2026-12-24"))
        self.refused("the notice to till is of a day to come", "unsupported")

    def test_everybody_who_runs_the_module_is_told_also_who_moved_already(self):
        self.untold()
        self.refused("till was not told", "unsupported")
        self.refused("till was not told", only=False)
        self.package("releases", "shop", "1.0.0", "b:pays rdfs:subPropertyOf b:listPrice .\n", needs={"bread": "2.0.0"})
        self.edit("register/till.toml", ("bread = {", "shop = {"), ('"2.0.0", supported = ["2.0.0"]',
                                                                    '"1.0.0", supported = ["1.0.0"]'))
        self.refused("till was not told", "unsupported")   # it runs the module through another one
        self.package("releases", "shop", "1.0.0", "b:pays rdfs:label \"Pays\"@en .\n")
        self.allowed("unsupported")

    def test_an_accepted_risk_replaces_no_notice(self):
        self.edit("register/till.toml", (f'"{NEW}"', f'"{PRICE}"'))
        self.accept()
        self.allowed()
        self.untold()
        for stage in ("unsupported", "retired"):
            self.refused("till was not told", stage)

    def test_a_user_that_is_still_there_stops_it(self):
        self.edit("register/till.toml", (f'"{NEW}"', f'"{PRICE}"'))
        self.allowed("unsupported")
        self.refused("till still relies on it")
        self.edit("register/till.toml", (f'terms = ["{B}weight", "{PRICE}"]', "terms = []"))
        self.refused("till still relies on it")   # it lists nothing, so nobody knows

    def test_a_user_has_to_say_after_the_notice_that_it_left(self):
        self.edit("register/till.toml", ("attested_on = 2026-12-12", "attested_on = 2026-10-20"))
        self.refused("has not said since its notice")

    def test_only_its_owner_accepts_the_risk_and_only_until_a_day(self):
        self.edit("register/till.toml", (f'"{NEW}"', f'"{PRICE}"'))
        self.accept()
        self.allowed()
        self.allowed("retired", date(2026, 12, 31))
        self.refused("it is not for today", "retired", date(2027, 1, 1))
        self.edit("retirement.toml", ("on = 2026-12-01\nuntil = 2026", "on = 2026-12-24\nuntil = 2026"))
        self.refused("it is not for today")
        self.edit("retirement.toml", ("on = 2026-12-24\n", "on = 2026-12-01\n"),
                  ('by = "till owner"\non', 'by = "bread steward"\non'))
        self.refused("only till owner may accept it")
        self.edit("retirement.toml", (
            'consumer = "till"\nby = "bread steward"\non', 'consumer = "kiosk"\nby = "x"\non'))
        self.refused("kiosk, which is not in the register", only=False)

    def test_a_retired_user_needs_nothing_more(self):
        self.package("releases", "shop", "1.0.0", "b:pays rdfs:subPropertyOf b:price .\n", needs={"bread": "1.0.0"})
        self.package("releases", "shop", "2.0.0", "", needs={"bread": "2.0.0"})
        self.edit("register/till.toml", (f'"{NEW}"', f'"{PRICE}"'),
                  ('status = "active"  ', 'retired_on = 2026-11-01\nstatus = "retired"  '))
        with open(self.home / "register/till.toml", "a", encoding="utf-8", newline="\n") as f:
            f.write('shop = { deployed = "1.0.0", supported = ["1.0.0"] }\n')
        self.allowed()
        self.untold()   # and nobody has to tell a user that was gone before
        self.allowed()
        self.edit("register/till.toml", ("retired_on = 2026-11-01", "retired_on = 2026-12-13"))
        self.refused("till still relies on it", only=False)   # attested before the day on which it was to end
        self.edit("register/till.toml", ("retired_on = 2026-12-13", "retired_on = 2027-02-01"))
        self.refused("till was not told", only=False)

    def test_who_was_still_there_when_support_ended_should_have_been_told(self):
        self.edit("register/till.toml", ('status = "active"  ', 'retired_on = 2026-12-10\nstatus = "retired"  '))
        self.allowed()
        self.untold()
        self.refused("till was not told")
        self.edit("register/till.toml", ("retired_on = 2026-12-10", "retired_on = 2026-11-20"))   # the last day
        self.allowed()

    def test_a_late_notice_does_no_harm_to_who_has_left_since(self):
        self.edit("register/till.toml", ('status = "active"  ', 'retired_on = 2026-12-10\nstatus = "retired"  '),
                  (f'"{NEW}"', f'"{PRICE}"'))
        self.edit("retirement.toml", ("told_on = 2026-10-20", "told_on = 2026-10-22"))
        self.allowed()

    def test_an_older_release_that_a_consumer_runs_counts_with_what_uses_the_term_in_it(self):
        self.edit("register/till.toml", ('deployed = "2.0.0"', 'deployed = "1.0.0"'), (f'"{NEW}"', f'"{B}net"'))
        self.allowed()   # nothing in the old release uses it
        self.package("releases", "bread", "1.0.0", BREAD + "b:net rdfs:subPropertyOf b:price .\n")
        self.package("releases", "bread", "2.0.0", BREAD + MARKED + field("listPrice")
                     + "b:net rdfs:subPropertyOf b:price ; owl:deprecated true .\n")
        self.repin()
        self.let("net")
        self.refused(f"it lists {B}net, which rests on it; it runs bread 1.0.0: {B}net still names")
        self.edit("register/till.toml", ('deployed = "1.0.0"', 'deployed = "2.0.0"'))
        self.refused(f"it lists {B}net, which rests on it.")   # it may stay, and yet the till reads prices through it

    def test_what_names_the_term_may_stay_when_the_approver_says_so(self):
        """Whether a statement does harm depends on what it means. The check lists it, and a person decides."""
        net = "b:net rdfs:subPropertyOf b:price ; rdfs:range [ a owl:Class ] ; owl:deprecated true%s .\n"
        body = BREAD + MARKED + field("listPrice") + net
        self.package("releases", "bread", "2.0.0", body % "")
        self.repin()
        self.refused(f"NO bread 2.0.0: {B}net still names {PRICE}. If it may stay", only=False)
        self.let()
        self.allowed()
        self.edit("register/till.toml", (f'"{NEW}"', f'"{NEW}", "{B}net"'))
        self.allowed()   # the approver says that it passes no use on
        self.package("releases", "shop", "1.0.0", net % "", needs={"bread": "2.0.0"})
        self.refused(f"NO shop 1.0.0: {B}net still names {PRICE}")   # another module, and another owner perhaps
        shutil.rmtree(self.home / "releases/shop")
        self.package("releases", "bread", "2.1.0", body % "")   # said again in a later release
        self.allowed()
        self.package("releases", "bread", "2.1.0", body % " ; rdfs:label \"Net\"@en")   # now it says something else
        self.refused(f"NO bread 2.1.0: {B}net still names {PRICE}")
        shutil.rmtree(self.home / "releases/bread/2.1.0")
        text = (self.home / "retirement.toml").read_text(encoding="utf-8")
        self.approve()
        self.write("retirement.toml", text.replace("passes_on = false", "passes_on = true"))
        code, out = self.check(approve=False)
        self.assertEqual((code, out.count("is for another plan")), (1, 2), out)   # who has to be told rests on it too

    def test_a_shape_counts_until_the_approver_says_otherwise(self):
        """Also one that is switched off, because an active shape can share a part with it."""
        self.package("releases", "shop", "1.0.0", """
            b:Off a sh:NodeShape ; owl:deprecated true ; sh:deactivated true ; sh:property _:shared .
            b:On a sh:NodeShape ; sh:targetClass b:Loaf ; sh:property _:shared .
            _:shared a sh:PropertyShape ; sh:path b:price ; sh:maxCount 1 .\n""", needs={"bread": "2.0.0"})
        code, out = self.check()
        self.assertEqual((code, [f"NO shop 1.0.0: {B}{n} still names {PRICE}" in out for n in ("Off", "On")]),
                         (1, [True, True]), out)

    def test_a_query_that_means_another_term_now_is_not_what_was_let_stay(self):
        """The query keeps its words, and the prefix that it takes from elsewhere leads to the term."""
        names = ('b:Names sh:declare [ sh:prefix "q" ; sh:namespace "%s"^^<http://www.w3.org/2001/XMLSchema#anyURI> ], '
                 '[ sh:prefix "r" ; sh:namespace "%s"^^<http://www.w3.org/2001/XMLSchema#anyURI> ] .\n')
        shape = "b:Check a sh:NodeShape ; sh:sparql [ sh:select 'SELECT $this { $this q:price ?p ; r:price ?o }' ; " \
                "sh:prefixes b:Names ] .\n"
        self.package("releases", "shop", "1.0.0", shape + names % (B, "urn:x:"), needs={"bread": "2.0.0"})
        self.let()
        self.allowed()
        self.package("releases", "shop", "1.0.0", shape + names % ("urn:x:", B), needs={"bread": "2.0.0"})
        self.refused(f"NO shop 1.0.0: {B}Check still names {PRICE}")   # the same two terms, each in the other place
        self.package("releases", "shop", "1.0.0", shape + names % (B, "urn:y:"), needs={"bread": "2.0.0"})
        self.refused(f"NO shop 1.0.0: {B}Check still names {PRICE}")

    def test_a_term_in_a_query_or_a_datatype_is_used(self):
        def shape(query, more=""):
            return f"b:Check a sh:NodeShape ; sh:sparql [ sh:select '{query}' {more}] .\n"

        declared = "; sh:prefixes b:Names ] . b:Names owl:imports b:More . b:More sh:declare " \
                   f'[ sh:prefix "q" ; sh:namespace "{B}"^^<http://www.w3.org/2001/XMLSchema#anyURI> '
        for body in (shape(f"SELECT $this {{ $this <{PRICE}> ?p }}"), 'b:Loaf skos:example "3"^^<%s> .\n' % PRICE,
                     shape(f"PREFIX q: <{B}pr> SELECT $this {{ $this q:ice ?p }}"),
                     shape(f"PREFIX q: <{B}> SELECT $this {{ $this $PATH/q:price ?p }}".replace("$PATH/", "")),
                     shape("SELECT $this { $this q:price ?p }", declared),
                     shape(f'SELECT $this {{ $this ?p "3"^^<{PRICE}> }}')):
            with self.subTest(body):
                self.package("releases", "shop", "1.0.0", body, needs={"bread": "2.0.0"})
                self.refused("still names ", only=False)
                for word in ("price", "q:ice"):
                    if word in body:
                        other = body.replace(word, word + "s")
                        self.package("releases", "shop", "1.0.0", other, needs={"bread": "2.0.0"})
                        self.allowed()
        self.package("releases", "shop", "1.0.0", shape("SELECT $this { $this q:weight ?p }"), needs={"bread": "2.0.0"})
        self.refused("NO shop 1.0.0: the query of a shape cannot be read")
        self.package("releases", "shop", "1.0.0", 'b:Loaf sh:select "SELEKT" .\n', needs={"bread": "2.0.0"})
        self.refused("NO shop 1.0.0: the query of a shape cannot be read")   # nobody lets stay what nobody can read

    def test_a_term_that_passes_a_use_on_hides_nobody(self):
        """total rests on net, and net on price. The till of another module can stand at the end of the chain."""
        net = "b:net a owl:DatatypeProperty ; rdfs:subPropertyOf b:price ; owl:deprecated true .\n"
        new, plan = BREAD + MARKED + field("listPrice") + net, (self.home / "retirement.toml").read_text(encoding="utf-8")
        for more, also in (("b:total rdfs:subPropertyOf b:net .\n", ()),
                           ("b:total owl:equivalentProperty b:net .\n", ()),
                           ("b:net owl:equivalentProperty b:total .\n", ()),
                           ("b:mid rdfs:subPropertyOf b:net ; owl:deprecated true .\n"
                            "b:total rdfs:subPropertyOf b:mid .\n", ("mid",))):
            with self.subTest(more):
                self.package("releases", "bread", "2.0.0", new + more)
                self.write("retirement.toml", plan)
                self.repin()
                self.let("net")
                for name in also:
                    self.let(name)
                self.refused(f"NO bread 2.0.0: {B}total still names {B}", only=False)
        self.package("releases", "bread", "2.0.0", new)
        self.write("retirement.toml", plan)
        self.repin()
        self.let("net")
        self.allowed()
        for needs in ({"bread": "2.0.0"}, None):   # also when its manifest does not say where net comes from
            for body in ("b:total rdfs:subPropertyOf b:net .\n", "b:net a sh:NodeShape ; sh:targetClass b:Loaf .\n"):
                self.package("releases", "shop", "1.0.0", body, needs=needs)
                self.refused("NO shop 1.0.0: ")
        self.package("releases", "shop", "1.0.0", "")
        self.asks(f"VALUES ?field {{ <{B}net> }} ?field a ?o", B + "net")
        self.refused(f"it asks RUN, which needs {B}net")
        self.asks(f"VALUES ?field {{ <{NEW}> }} ?field a ?o MINUS {{ ?field <{B}net> ?p }}", NEW)
        self.refused(f"it asks RUN, which needs {B}net")   # it names it, and gets the same answer without it
        self.asks(f'?field <{LABEL}> "Net"@en', B + "net")
        self.package("releases", "bread", "2.0.0", new + 'b:net rdfs:label "Net"@en .\n')
        self.write("retirement.toml", plan)
        self.repin()
        self.let("net")
        self.refused(f"it asks RUN, which needs {B}net")   # it finds it by its label
        two = new + 'b:net rdfs:label "Due"@en . b:tax rdfs:subPropertyOf b:price ; rdfs:label "Due"@en .\n'
        self.package("releases", "bread", "2.0.0", two)
        self.write("retirement.toml", plan)
        self.repin()
        self.let("net", "tax")
        self.asks("", B + "Loaf")
        self.write("contracts/RUN.rq", f'SELECT DISTINCT ?field WHERE {{ ?x <{LABEL}> "Due"@en '
                                       f'BIND(<{B}Loaf> AS ?field) }}')
        self.refused(f"it asks RUN, which needs one of {B}net, {PRICE}, {B}tax")   # each of two does for the other
        self.edit("register/till.toml", ('questions = ["RUN"]', "questions = []"))
        self.allowed()
        self.package("releases", "bread", "2.0.0", new + 'b:net rdfs:label "Net"@en .\n')
        self.write("retirement.toml", plan)
        self.repin()
        self.let("net")
        self.moved("shop", "", "net")
        self.refused(f"it lists {B}net, which rests on it")

    def test_the_prefixes_of_one_package_say_nothing_in_another(self):
        shape = "b:%s a sh:NodeShape ; sh:sparql [ sh:select 'SELECT $this { $this q:weight ?p }' %s] .\n"
        names = f'b:Names sh:declare b:Q . b:Q sh:prefix "q" ; sh:namespace "{B}" .\n'
        self.package("releases", "shop", "1.0.0", shape % ("Mine", "; sh:prefixes b:Names ") + names)
        self.allowed()
        self.package("releases", "market", "1.0.0", shape % ("Yours", ""), needs={"shop": "1.0.0"})
        self.refused("NO market 1.0.0: the query of a shape cannot be read")

    def test_a_query_takes_its_prefixes_from_the_release_that_it_is_in(self):
        """shop 2.0.0 gives the prefix another meaning, and market still leads to shop 1.0.0."""
        shape = "b:Check a sh:NodeShape ; sh:sparql [ sh:select 'SELECT $this { $this q:price ?p }' ; " \
                "sh:prefixes b:Names ] . b:Names sh:declare b:Q%s .\n"
        q = 'b:Q%s sh:prefix "q" ; sh:namespace "%s" .\n'
        self.package("releases", "shop", "1.0.0", shape % "" + q % ("", B))
        self.package("releases", "shop", "2.0.0", shape % "" + q % ("", "urn:x:"))
        self.allowed()
        self.package("releases", "market", "1.0.0", "", needs={"shop": "1.0.0"})
        for _ in range(3):
            self.refused(f"NO shop 1.0.0: {B}Check still names {PRICE}")
        self.package("releases", "shop", "1.0.0", q % ("", B) + "b:Names sh:declare b:Q .\n")
        self.package("releases", "market", "1.0.0", shape % "", needs={"shop": "1.0.0"})
        self.refused(f"NO market 1.0.0: {B}Check still names {PRICE}")   # it takes them from what it requires
        self.package("releases", "shop", "2.0.0", shape % ", b:R" + q % ("", "urn:x:") + q.replace("Q", "R") % ("", B))
        self.refused("NO shop 2.0.0: the query of a shape cannot be read", only=False)   # one prefix with two meanings

    def test_each_thing_without_a_name_has_to_be_let_stay(self):
        record = "[] b:price 17 .\n"
        self.package("releases", "shop", "1.0.0", record)
        self.let()
        self.allowed()
        self.package("releases", "shop", "1.0.0", record * 2)
        self.refused("NO shop 1.0.0: something without a name still names ")   # the first one still may
        self.package("releases", "shop", "1.0.0", record * 3)
        code, out = self.check()
        self.assertEqual((code, len(set(re.findall("still_named, as (.*)", out)))), (1, 2), out)
        self.let()
        self.allowed()

    def test_each_query_of_a_shape_has_its_own_prefixes(self):
        """Two parts of one shape ask the same words. When their prefixes change places, sales are no longer checked."""
        def names(sale, refund):
            return "".join(f'b:{n} sh:declare [ sh:prefix "q" ; sh:namespace "{ns}" ] .\n'
                           for n, ns in (("Sale", sale), ("Refund", refund)))

        part = "sh:property [ sh:path b:%s ; sh:sparql [ sh:prefixes b:%s ; " \
               "sh:select 'SELECT $this { $this $PATH ?v . ?v q:price ?p }' ] ]"
        shape = f"b:Check a sh:NodeShape ; {part % ('sale', 'Sale')} ; {part % ('refund', 'Refund')} .\n"
        self.package("releases", "shop", "1.0.0", names(B, "urn:x:"), shape)
        self.let()
        self.allowed()
        self.package("releases", "shop", "1.0.0", names("urn:x:", B), shape)
        self.refused(f"NO shop 1.0.0: {B}Check still names {PRICE}")

    def test_a_shape_is_read_with_the_packages_that_a_consumer_loads(self):
        """shop asks for the bread in which the prefix is harmless, and the till runs a later one beside it."""
        shape = "b:Check a sh:NodeShape ; sh:sparql [ sh:select 'SELECT $this { $this q:price ?p }' ; " \
                "sh:prefixes b:Names ] .\n"
        names = 'b:Names sh:declare [ sh:prefix "q" ; sh:namespace "%s" ] .\n'
        for old, new in (("urn:x:", B), (B, "urn:x:")):
            with self.subTest(new):
                self.package("releases", "bread", "1.0.0", BREAD + names % old)
                self.package("releases", "bread", "2.0.0", BREAD + MARKED + field("listPrice") + names % new)
                self.repin()
                self.package("releases", "shop", "1.0.0", shape, needs={"bread": "1.0.0"})
                self.package("releases", "shop", "2.0.0", "")
                self.allowed()
                record = (self.home / "register/till.toml").read_text(encoding="utf-8")
                with open(self.home / "register/till.toml", "a", encoding="utf-8", newline="\n") as f:
                    f.write('shop = { deployed = "1.0.0", supported = ["1.0.0"] }\n')
                self.refused(f"it runs shop 1.0.0: {B}Check still names {PRICE}")
                self.write("register/till.toml", record)
                self.package("releases", "market", "1.0.0", "", needs={"shop": "1.0.0", "bread": "2.0.0"})
                self.refused(f"NO shop 1.0.0: {B}Check still names {PRICE}")
                shutil.rmtree(self.home / "releases/market")

    def beside(self, module, version, name, text):
        """One more file in a package, and in its manifest."""
        folder = self.home / "releases" / module / version
        self.write(f"releases/{module}/{version}/{name}", text)
        manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
        manifest["files"][name] = sha(folder / name)
        self.write(f"releases/{module}/{version}/manifest.json", json.dumps(manifest))

    def test_every_rdf_file_of_a_package_is_read(self):
        said = f"<{B}Receipt> <{PRICE}> <{B}Ten> .\n"
        for name in ("model.ttl", "model.NT", "model.nq", "model.trig", "model.n3"):
            with self.subTest(name):
                self.package("releases", "shop", "1.0.0", "")
                self.beside("shop", "1.0.0", name, said)
                self.refused(f"NO shop 1.0.0: {B}Receipt still names {PRICE}")
        self.package("releases", "shop", "1.0.0", "")
        self.beside("shop", "1.0.0", "CHANGELOG.md", f"No {PRICE} any more.\n")
        self.beside("shop", "1.0.0", "shop.jsonld", "[]")   # the copy that the package builder makes
        self.allowed()
        self.beside("shop", "1.0.0", "model.jsonld", "[]")
        self.refused("NO shop 1.0.0 holds model.jsonld, and JSON-LD cannot be looked at here")
        shutil.rmtree(self.home / "releases/shop")
        self.beside("bread", "1.0.0", "model.ttl", f"<{PRICE}> <{LABEL}> 'Cost' .\n")
        self.repin()
        self.refused("bread 2.0.0 dropped or changed 1 statements", "deprecated")

    def test_a_candidate_is_no_release(self):
        rc = BREAD + MARKED + field("listPrice")
        shutil.rmtree(self.home / "releases/bread/2.0.0")
        self.package("releases", "bread", "2.0.0-rc.1", rc)
        self.edit("retirement.toml", ('now = { version = "2.0.0"', 'now = { version = "2.0.0-rc.1"'))
        self.edit("register/till.toml", ('deployed = "2.0.0", supported = ["2.0.0"]',
                                         'deployed = "1.0.0", supported = ["1.0.0"]'))
        self.repin()
        self.refused("NO bread 2.0.0-rc.1 is a candidate", "deprecated", only=False)
        self.edit("retirement.toml", ('now = { version = "2.0.0-rc.1"', 'now = { version = "2.0.0"'))
        self.package("releases", "bread", "2.0.0", BREAD + MARKED)
        self.package("releases", "bread", "2.1.0-rc.1", rc)
        self.repin()
        self.edit("register/till.toml", (f', "{NEW}"', ""))
        self.refused(f"no newest release of a module says anything about the successor {NEW}", "deprecated")

    def test_a_dependency_that_cannot_be_read_is_named(self):
        self.package("releases", "shop", "1.0.0", "", needs={"grain": "1.0.0"})
        self.package("releases", "grain", "1.0.0", "b:rye b:rye")
        self.refused("NO grain 1.0.0: cannot parse", only=False)
        (self.home / "releases/grain/1.0.0/grain.ttl").unlink()
        self.refused("grain.ttl is in the manifest but missing", only=False)

    def test_a_retired_shape_is_switched_off(self):
        shape = "b:price a sh:PropertyShape ; sh:targetClass b:Loaf ; sh:path b:weight .\n"
        self.package("releases", "bread", "1.0.0", BREAD, shape)
        for more, refused in (("", True), ("b:price sh:deactivated true .\n", False)):
            self.package("releases", "bread", "2.0.0", BREAD + MARKED + field("listPrice"), shape + more)
            self.repin()
            if refused:
                self.refused(f"NO bread 2.0.0: {PRICE} is itself a shape that still checks", only=False)
            else:
                self.allowed()

    def test_a_consumer_is_told_only_of_what_it_runs(self):
        """The newest bread still checks with the term. That stops the retirement, and is no reliance of the till."""
        self.package("releases", "bread", "2.0.0", BREAD + MARKED + field("listPrice"),
                     "b:price a sh:PropertyShape ; sh:targetClass b:Loaf ; sh:path b:weight .\n"
                     "[] a sh:PropertyShape ; sh:targetClass b:Loaf ; sh:path b:price .\n")
        self.repin()
        self.moved("shop", "", "pays")
        code, out = self.check()
        self.assertEqual((code, "till still relies" in out, out.count("NO bread 2.0.0: ")), (1, False, 2), out)

    def test_an_axiom_that_is_written_from_the_other_side_belongs_to_the_meaning(self):
        new = BREAD + MARKED + field("listPrice")
        self.edit("register/till.toml", (f'"{B}weight", ', ""))
        apart = "[] a owl:AllDisjointProperties ; owl:members ( b:price b:%s ) .\n"
        for axiom in ("b:weight owl:equivalentProperty b:price .\n", "b:amount owl:inverseOf b:price .\n",
                      "b:weight skos:exactMatch b:price .\n", apart % "weight",
                      "[ owl:onProperty b:price ; owl:minCardinality 1 ] rdfs:subClassOf b:Loaf .\n"):
            with self.subTest(axiom):
                self.package("releases", "bread", "1.0.0", BREAD + axiom)   # it is lost
                self.package("releases", "bread", "2.0.0", new)
                self.repin()
                self.refused("bread 2.0.0 dropped or changed", "deprecated")
                self.package("releases", "bread", "2.0.0", new + axiom)   # it stays, and is no use of the term
                self.repin()
                self.allowed("unsupported")
                self.package("releases", "bread", "1.0.0", BREAD)   # it is new, here or in between
                self.repin()
                self.refused("bread 2.0.0 adds ", "deprecated", only=False)
                self.package("releases", "bread", "2.0.0", new)
                self.package("releases", "bread", "1.5.0", BREAD + axiom)
                self.repin()
                self.refused("bread 1.5.0 adds ", "deprecated", only=False)
                shutil.rmtree(self.home / "releases/bread/1.5.0")
        self.package("releases", "bread", "1.0.0", BREAD + "b:weight owl:equivalentProperty b:price .\n")
        self.package("releases", "bread", "2.0.0", new + "b:price owl:equivalentProperty b:weight .\n")
        self.repin()   # the same axiom, written the other way
        self.refused(f"NO bread 2.0.0: {B}weight still names {PRICE}", only=False)
        self.let("weight")
        self.allowed()
        self.edit("register/till.toml", (f'terms = ["{NEW}"', f'terms = ["{NEW}", "{B}weight"'))
        self.refused(f"it lists {B}weight, which rests on it")

    def test_another_module_may_not_say_more_about_the_term(self):
        self.package("releases", "shop", "1.0.0", "b:price rdfs:range b:Money .\n", needs={"bread": "2.0.0"})
        self.refused(f"NO shop 1.0.0: {PRICE} gets more said about it here than a mark")
        self.package("releases", "shop", "1.0.0", "b:price owl:deprecated true .\n", needs={"bread": "2.0.0"})
        self.allowed()   # to repeat the mark is no use

    def test_a_record_without_a_name_uses_the_term(self):
        for record in ("[] a b:Loaf ; b:price 10 .\n", "[] a b:price, owl:NamedIndividual .\n",
                       "[] b:costs b:price .\n", "[] a owl:NamedIndividual ; b:price 10 .\n",
                       "[] a b:Receipt, owl:Thing ; b:about b:price .\n",
                       "_:a b:about b:price ; b:next _:b . _:b b:next _:a .\n",
                       "[] sh:path b:price ; sh:class owl:Thing .\n"):
            with self.subTest(record):
                self.package("releases", "bread", "1.0.0", BREAD + record)
                self.package("releases", "bread", "2.0.0", BREAD + MARKED + field("listPrice") + record)
                self.repin()
                self.refused("NO bread 2.0.0: something without a name still names ", only=False)
                self.package("releases", "bread", "1.0.0", BREAD)
                self.repin()
                self.allowed("unsupported")   # a new record says nothing about what the term means

    def test_another_term_with_nameless_parts_changes_nothing(self):
        """The name that such a part gets in one file says nothing in another file."""
        union = "b:%s rdfs:range [ a owl:Class ; owl:unionOf ( b:%s b:%s ) ] .\n"
        old = BREAD + union % ("price", "Euro", "Dollar")
        self.package("releases", "bread", "1.0.0", old)
        self.package("releases", "bread", "2.0.0", old + MARKED + field("listPrice") + union % ("other", "Box", "Bag"))
        self.repin()
        self.allowed()
        self.package("releases", "bread", "2.0.0", BREAD + union % ("price", "Euro", "Pound") + MARKED
                     + field("listPrice"))
        self.repin()
        self.refused("dropped or changed 1 statements", only=False)

    def test_what_is_said_about_the_term_is_compared_as_it_is_written(self):
        def two(old, new, *says):
            self.package("releases", "bread", "1.0.0", BREAD + old)
            self.package("releases", "bread", "2.0.0", BREAD + MARKED + field("listPrice") + new)
            self.repin()
            self.refused(*says, "deprecated", only=False) if says else self.allowed("unsupported")

        code = 'b:price b:code "%s"^^<http://www.w3.org/2001/XMLSchema#integer> .\n'
        two(code % "001", code % "001")
        two(code % "001", code % "1", "bread 2.0.0 dropped or changed 1 statements")   # one number, and two answers
        unit = "b:price b:paidIn %s ; b:givenIn %s . "
        coin = '%s a b:Currency ; b:code "USD" .\n'
        one = unit % ("_:a", "_:a") + coin % "_:a"
        two(one, one.replace("_:a", "_:z"))
        split = unit % ("_:a", "_:b") + coin % "_:a" + coin % "_:b"
        two(one, split, "bread 2.0.0 dropped or changed 1 statements")   # one thing became two
        two(split, one, "bread 2.0.0 dropped or changed 2 statements")
        self.assertTrue(rdflib.NORMALIZE_LITERALS)   # only this reading keeps the values as they are written
        two("b:price owl:deprecated false .\n", "")   # what it was before the mark
        two("", "[] a owl:AllDisjointProperties ; owl:members ( b:weight b:listPrice ) .\n")   # about others
        two("b:price skos:historyNote \"Old.\"@en .\n", "", "bread 2.0.0 dropped or changed 1 statements")
        note = 'b:price skos:historyNote [ rdfs:label "%s"@en ] .\n'
        two(note % "2020", note % "2020" + note % "2026")
        two(note % "2020", note % "2026", "bread 2.0.0 dropped or changed 1 statements")
        two(note % "2020" * 2, note % "2020" * 2 + note % "2026")
        two(note % "2020" * 2, note % "2020", "bread 2.0.0 dropped or changed 1 statements")   # two notes, alike
        same = "b:price skos:historyNote [ b:by %s ; b:readBy %s ] . "
        two(same % ("_:a", "_:a") + "_:a a b:Baker .\n", same % ("_:a", "_:b") + "_:a a b:Baker . _:b a b:Baker .\n",
            "bread 2.0.0 dropped or changed 1 statements")   # one baker, and then two
        # an axiom without a name, also when something leads to it or when it names the term as a datatype
        apart = "b:List b:entry _:x . _:x a owl:AllDisjointProperties ; owl:members ( b:%s b:weight ) .\n"
        two(apart % "price", apart % "listPrice", "bread 2.0.0 dropped or changed")
        denied = '[] a owl:NegativePropertyAssertion ; owl:targetValue "3"^^b:price .\n'
        two(denied, denied)
        two(denied, "", "bread 2.0.0 dropped or changed")
        yes = MARKED.replace("true", '"1"^^<http://www.w3.org/2001/XMLSchema#boolean>')
        self.package("releases", "bread", "2.0.0", BREAD + yes + field("listPrice"))
        self.package("releases", "bread", "1.0.0", BREAD)
        self.repin()
        self.allowed()
        self.package("releases", "bread", "2.0.0", BREAD + yes.replace("boolean", "integer") + field("listPrice"))
        self.repin()
        self.refused(f"bread 2.0.0 does not mark {PRICE} as deprecated")

    def test_a_successor_has_to_be_there(self):
        self.package("releases", "bread", "2.0.0", BREAD + MARKED)
        self.repin()
        self.edit("register/till.toml", (f', "{NEW}"', ""))
        self.refused(f"no newest release of a module says anything about the successor {NEW}", "deprecated")
        self.package("releases", "money", "1.0.0", field("listPrice"))   # another module may hold it
        self.allowed()
        for yes in ("true", '"1"^^<http://www.w3.org/2001/XMLSchema#boolean>'):
            self.package("releases", "money", "1.0.0", field("listPrice") + f"b:listPrice owl:deprecated {yes} .\n")
            self.refused(f"NO money 1.0.0 marks the successor {NEW} as deprecated too", "deprecated")

    def test_a_term_that_is_used_as_a_predicate_is_used(self):
        for value in ("3", "b:Euro"):
            self.package("releases", "bread", "2.0.0", BREAD + MARKED + field("listPrice")
                         + f"b:Loaf b:price {value} .\n")
            self.repin()
            self.refused(f"NO bread 2.0.0: {B}Loaf still names ", only=False)

    def test_a_term_that_the_old_release_never_had_is_a_mistake(self):
        self.edit("retirement.toml", (f'terms = ["{PRICE}"]', f'terms = ["{PRICE}", "{B}prize"]'))
        self.refused(f"bread 1.0.0 says nothing about {B}prize", "deprecated", only=False)

    def test_the_present_release_is_a_later_one(self):
        self.edit("retirement.toml", ('now = { version = "2.0.0"', 'now = { version = "1.0.0"'))
        self.repin()
        self.refused("1.0.0 is not later than 1.0.0", "deprecated")

    def test_a_user_that_was_told_stays_in_the_register(self):
        (self.home / "register/till.toml").unlink()
        self.refused("till was told and is not in the register", "unsupported")

    def test_who_was_told_answers_also_when_it_has_moved_away(self):
        self.moved("shop", "b:receipt rdfs:label \"Receipt\"@en .\n", "receipt")
        self.allowed()
        self.edit("register/till.toml", ("attested_on = 2026-12-12", "attested_on = 2026-10-19"))
        self.refused("till has not said since its notice")
        self.edit("retirement.toml", ("told_on = 2026-10-20", "told_on = 2026-10-22"))
        self.refused("till was told on 2026-10-22, and it has to be 30 days before the end", "unsupported")

    def test_the_register_has_to_be_complete_and_fresh(self):
        self.allowed("retired", date(2027, 3, 10))
        self.refused("attested on 2026-12-12", "retired", date(2027, 3, 13), only=False)
        self.edit("register/register.toml", ("on = 2026-12-10", "on = 2026-01-10"))
        self.refused("the list is stale")
        text = (self.home / "register/register.toml").read_text(encoding="utf-8")
        self.write("register/register.toml", text[:text.index("[[coverage]]")])
        self.refused("the list is unknown")

    def test_a_package_that_uses_the_term_stops_it(self):
        self.package("releases", "shop", "1.0.0", "b:pays rdfs:subPropertyOf b:price .\n", needs={"bread": "1.0.0"})
        self.refused(f"shop 1.0.0: {B}pays still names {PRICE}")
        self.package("releases", "shop", "2.0.0", "b:pays rdfs:subPropertyOf b:listPrice .\n", needs={"bread": "2.0.0"})
        self.allowed()
        old = "b:pays rdfs:subPropertyOf b:price .\n"
        self.package("releases", "shop", "3.0.0-rc.1", old, needs={"bread": "2.0.0"})
        self.refused(f"shop 3.0.0-rc.1: {B}pays still names {PRICE}")
        self.package("releases", "shop", "2.0.0", old, needs={"bread": "2.0.0"})
        self.package("releases", "shop", "3.0.0-rc.1", "", needs={"bread": "2.0.0"})
        self.refused(f"shop 2.0.0: {B}pays still names {PRICE}")   # a candidate does not stand in for the release
        self.package("releases", "shop", "2.0.0", "", needs={"bread": "2.0.0"})
        with open(self.home / "register/till.toml", "a", encoding="utf-8", newline="\n") as f:
            f.write('shop = { deployed = "1.0.0", supported = ["1.0.0"] }\n')   # and the till runs the old one
        self.refused(f"shop 1.0.0: {B}pays still names {PRICE}")

    def test_a_shape_counts_and_a_pointer_from_the_successor_does_not(self):
        body = BREAD + MARKED + field("listPrice") + "b:listPrice dcterms:replaces b:price ; rdfs:seeAlso b:price .\n"
        self.package("releases", "bread", "2.0.0", body)
        self.repin()
        self.allowed()
        self.package("releases", "bread", "2.0.0", body,
                     "b:LoafShape a sh:NodeShape ; sh:targetClass b:Loaf ; sh:property [ sh:path b:price ] .\n")
        self.repin()
        self.refused(f"NO bread 2.0.0: {B}LoafShape still names ", only=False)

    def test_the_past_can_still_be_read(self):
        self.edit("contracts/cq1.toml", (f"['<{PRICE}>']", f"['<{B}tax>']"))
        self.refused("no longer answers CQ1", only=False)
        self.edit("contracts/cq1.toml", (f"['<{B}weight>'], ['<{B}tax>']", f"['<{B}weight>']"))
        self.query(f"SELECT ?field WHERE {{ VALUES ?field {{ <{B}weight> }} ?field ?p ?o }} GROUP BY ?field")
        self.refused(f"no history question depends on {PRICE}")
        self.package("releases", "grain", "1.0.0", field("rye"))
        self.package("releases", "bread", "1.0.0", BREAD, needs={"grain": "1.0.0"})
        self.repin()
        self.query(f"SELECT ?field WHERE {{ VALUES ?field {{ <{B}weight> }} <{B}rye> ?p ?o . <{PRICE}> ?q ?r }} "
                   "GROUP BY ?field")
        self.allowed()   # it also reads the package that the old release requires
        self.approve()
        self.package("releases", "grain", "1.0.0", field("rye", "A wholesale unit."))
        self.refused("the approval of retired is for another plan", approve=False)   # another package, same version
        self.write("releases/grain/1.0.0/grain.ttl", "")
        self.refused("grain.ttl does not match its manifest hash", only=False)
        self.package("releases", "grain", "1.0.0", field("rye"))
        self.package("releases", "grain", "2.0.0", field("wheat"))
        self.package("releases", "supplier", "1.0.0", "", needs={"grain": "2.0.0"})
        self.package("releases", "bread", "1.0.0", BREAD, needs={"grain": "1.0.0", "supplier": "1.0.0"})
        self.repin()
        self.refused("the old release no longer answers CQ1", only=False)   # it loads grain 2.0.0, without rye
        text = (self.home / "retirement.toml").read_text(encoding="utf-8")
        self.write("retirement.toml", text[:text.index("[[history]]")])
        self.refused("no question shows that the old release still answers")

    def test_each_stage_needs_its_own_approval_of_exactly_this_plan(self):
        for stage in retire.STAGES:
            with self.subTest(stage):
                self.approve([s for s in retire.STAGES if s != stage])
                self.refused(f"{stage} was not approved", approve=False)
        self.approve(by="bread steward")
        self.refused("only bakery owner may", "deprecated", approve=False)
        self.approve(on=DAY + timedelta(days=1))
        self.refused("is of a day to come", "deprecated", approve=False)
        self.approve(["deprecated", "deprecated"])
        self.assertEqual(self.check("deprecated", approve=False)[0], 2)
        self.approve()
        self.edit("retirement.toml", ("notice_days = 30", "notice_days = 1"))
        self.allowed("deprecated", approve=False)   # the days of the notice are no part of it
        self.refused("the approval of unsupported is for another plan", "unsupported", approve=False)
        self.assertEqual(self.run_("check", self.home / "retirement.toml", "--stage", "deprecated", "--as-of", DAY)[0],
                         1)

    def test_an_approval_is_of_the_files_that_its_stage_names(self):
        for name, stale in (("decision.md", 3), ("moving.md", 3), ("notice.md", 2), ("contracts/cq1.toml", 1)):
            with self.subTest(name):
                self.approve()
                kept = (self.home / name).read_text(encoding="utf-8")
                self.write(name, kept + "\n# Said otherwise.\n")
                code, out = self.check(approve=False)
                self.assertEqual((code, out.count("is for another plan, or a file or"), out.count("NO ")),
                                 (1, stale, stale), out)
                self.write(name, kept)
        self.approve()
        query = next((self.home / "contracts").glob("*.rq"))
        query.write_text(query.read_text(encoding="utf-8") + "\n# the same question\n", encoding="utf-8", newline="\n")
        self.refused("the approval of retired is for another plan", approve=False)

    def test_every_field_of_a_plan_is_covered_by_an_approval(self):
        plan = retire.read_plan(retire.Inputs(self.home), self.home / "retirement.toml")
        self.assertEqual(sorted(f for fields in retire.COVERS.values() for f in fields),
                         sorted(set(plan) - {"retirement"}))

    def test_who_still_asks_a_question_that_needs_the_term_relies_on_it(self):
        """The catalogue says what a consumer asks, whatever the plan calls its history."""
        def ask(name, query, *answer):
            self.write(f"contracts/{name}.toml", (self.home / "contracts/cq1.toml").read_text(encoding="utf-8").replace(
                "'CQ1'", f"'{name}'").replace("'cq1.rq'", f"'{name}.rq'").replace(
                f"['<{B}weight>'], ['<{PRICE}>']", ", ".join(f"['<{a}>']" for a in answer)))
            self.write(f"contracts/{name}.rq", f"SELECT ?field WHERE {{ {query} }}")
            with open(self.home / "questions.toml", "a", encoding="utf-8", newline="\n") as f:
                f.write(f'[[question]]\nid = "{name}"\ntext = "?"\ncontract = "contracts/{name}.toml"\n')

        ask("KEPT", f"VALUES ?field {{ <{B}weight> }} ?field <{LABEL}> ?o", B + "weight")
        ask("GONE", f'?field <{LABEL}> "price"@en', PRICE)
        ask("NAMED", f"VALUES ?field {{ <{B}weight> }} ?field <{LABEL}> ?o MINUS {{ ?field <{PRICE}> ?o }}",
            B + "weight")
        ask("WRONG", f'?field <{LABEL}> "price"@en', B + "weight")
        asks = "questions = []"
        for name, because in (("KEPT", ""), ("GONE", f"it asks GONE, which needs {PRICE}"),
                              ("NAMED", f"it asks NAMED, which needs {PRICE}"),
                              ("WRONG", "it asks WRONG, which what it runs does not answer as agreed"),
                              ("CQ2", "what till uses cannot be looked at: it asks CQ2, which has no contract"),
                              ("CQ7", "what till uses cannot be looked at: it asks CQ7, which has no contract")):
            self.edit("register/till.toml", (asks, asks := f'questions = ["{name}"]'))
            with self.subTest(name):
                self.refused(because) if because else self.allowed()

    def test_a_successor_that_is_going_too_is_none(self):
        self.edit("retirement.toml", (f'"{PRICE}" = "{NEW}"', f'"{PRICE}" = "{PRICE}"'))
        self.assertEqual(self.check("deprecated")[0], 2)
        self.edit("retirement.toml", (f'"{PRICE}" = "{PRICE}"', f'"{PRICE}" = "{NEW}"'))
        self.package("releases", "bread", "2.1.0", BREAD + MARKED + field("listPrice")
                     + "b:listPrice owl:deprecated true .\n")
        self.refused(f"bread 2.1.0 marks the successor {NEW} as deprecated too", "deprecated")

    def asks(self, query, answer, name="RUN"):
        self.write(f"contracts/{name}.toml", (self.home / "contracts/cq1.toml").read_text(encoding="utf-8").replace(
            "'CQ1'", f"'{name}'").replace("'cq1.rq'", f"'{name}.rq'").replace(
            f"['<{B}weight>'], ['<{PRICE}>']", f"['<{answer}>']"))
        self.write(f"contracts/{name}.rq", f"SELECT ?field WHERE {{ {query} }}")
        if f'id = "{name}"' not in (self.home / "questions.toml").read_text(encoding="utf-8"):
            with open(self.home / "questions.toml", "a", encoding="utf-8", newline="\n") as f:
                f.write(f'[[question]]\nid = "{name}"\ntext = "?"\ncontract = "contracts/{name}.toml"\n')
            self.edit("register/till.toml", ("questions = []", f'questions = ["{name}"]'))

    def moved(self, module, body, term, needs=None):
        """The till runs an old release of another module only. The newest one has nothing to do with the term."""
        self.package("releases", module, "1.0.0", body, needs=needs)
        self.package("releases", module, "2.0.0", "")
        self.edit("register/till.toml", ('bread = { deployed = "2.0.0", supported = ["2.0.0"] }',
                                         f'{module} = {{ deployed = "1.0.0", supported = ["1.0.0"] }}'),
                  (f'"{B}weight", "{NEW}"', f'"{B}{term}"' if term else ""))

    def test_who_does_not_run_the_module_can_still_rely_on_the_term(self):
        self.moved("shop", "b:receipt rdfs:label \"Receipt\"@en .\n", "receipt")
        self.untold()
        self.allowed()   # it has nothing to do with it
        self.asks(f"VALUES ?field {{ <{B}receipt> }} ?field <{LABEL}> ?o", B + "receipt")
        self.allowed()
        self.asks(f"VALUES ?field {{ <{B}receipt> }} ?field <{LABEL}> ?o MINUS {{ ?field <{PRICE}> ?p }}",
                  B + "receipt")
        self.refused("till was not told", "unsupported")
        self.refused(f"it asks RUN, which needs {PRICE}", only=False)
        self.asks(f"VALUES ?field {{ <{B}weight> }} ?field <{LABEL}> ?o", B + "weight")
        self.allowed()   # it is not answered, and that has nothing to do with the term
        self.package("releases", "shop", "1.0.0", "b:receipt rdfs:subPropertyOf b:price .\n")
        self.refused("till was not told", "unsupported")
        self.refused(f"it runs shop 1.0.0: {B}receipt still names ", only=False)
        self.refused("which what it runs does not answer as agreed", only=False)

    def test_who_runs_the_module_through_another_has_to_list_something(self):
        self.moved("shop", "", "", needs={"bread": "2.0.0"})
        self.refused("it lists no term of shop, so nobody can say what of it it uses")
        self.edit("register/till.toml", ("terms = []", f'terms = ["{B}weight"]'))
        self.allowed()

    def test_an_accepted_risk_is_of_the_question_as_it_was(self):
        self.asks(f"VALUES ?field {{ <{PRICE}> }} ?field <{LABEL}> ?o", PRICE)
        self.accept()
        self.allowed()
        self.asks(f"VALUES ?field {{ <{PRICE}> }} ?field <http://www.w3.org/2000/01/rdf-schema#domain> ?o", PRICE)
        self.refused("The accepted risk does not count: it covers something else")

    def test_an_accepted_risk_is_of_the_term_that_it_was_accepted_for(self):
        self.package("releases", "bread", "2.0.0", BREAD + field("listPrice") + MARKED
                     + MARKED.replace("b:price", "b:weight"))
        self.repin()
        self.moved("shop", "", "", needs={"bread": "2.0.0"})   # it lists nothing, and no reason names the term
        self.accept()
        self.allowed()
        text = (self.home / "retirement.toml").read_text(encoding="utf-8")
        self.write("retirement.toml", text.replace(PRICE, f"{B}weight"))
        self.edit("contracts/cq1.toml", (f"['<{B}weight>'], ['<{PRICE}>']", f"['<{B}weight>']"))
        self.query(f"SELECT ?field WHERE {{ VALUES ?field {{ <{B}weight> }} ?field <{LABEL}> ?o }}")
        self.refused("The accepted risk does not count: it covers something else")

    def test_nobody_accepts_a_query_that_cannot_be_read(self):
        query = "SELECT $this { $this q:x ?p }"
        self.moved("shop", f"b:Check a sh:NodeShape ; sh:sparql [ sh:select '{query}' ] .\n", "pays")
        self.refused("what till uses cannot be looked at: shop 1.0.0: the query of a shape cannot be read")
        self.edit("register/till.toml", (f'"{B}pays"', f'"{PRICE}"'))
        self.accept()
        self.refused("what till uses cannot be looked at: shop 1.0.0: the query of a shape cannot be read")

    def test_a_late_notice_will_not_do_when_nobody_can_look(self):
        self.edit("retirement.toml", ("told_on = 2026-10-20", "told_on = 2026-10-22"))
        self.allowed("unsupported")
        with open(self.home / "register/till.toml", "a", encoding="utf-8", newline="\n") as f:
            f.write('shop = { deployed = "0.9.0", supported = ["0.9.0"] }\n')
        self.refused("has to be 30 days before the end", "unsupported", only=False)

    def test_nobody_accepts_what_cannot_be_looked_at(self):
        self.edit("register/till.toml", (f'"{NEW}"', f'"{PRICE}"'))
        with open(self.home / "register/till.toml", "a", encoding="utf-8", newline="\n") as f:
            f.write('shop = { deployed = "0.9.0", supported = ["0.9.0"] }\n')
        self.accept()
        self.refused("what till uses cannot be looked at: there is no package shop 0.9.0")

    def test_a_question_of_the_history_can_rest_on_a_datatype(self):
        self.package("releases", "bread", "1.0.0", BREAD + f'b:Receipt b:total "3"^^<{PRICE}> .\n')
        self.repin()
        self.edit("contracts/cq1.toml", (f"['<{B}weight>'], ['<{PRICE}>']", f"['<{B}total>']"))
        self.query(f"SELECT ?field WHERE {{ <{B}Receipt> ?field ?o }}")
        self.allowed()

    def test_a_consumer_runs_one_release_of_each_module(self):
        """The till runs bread 2.0.0, and shop asks for 1.0.0, where the label of weight is another one."""
        self.package("releases", "shop", "1.0.0", "b:receipt rdfs:label \"Receipt\"@en .\n", needs={"bread": "1.0.0"})
        self.package("releases", "shop", "2.0.0", "", needs={"bread": "2.0.0"})
        self.package("releases", "bread", "1.0.0", BREAD.replace(field("weight"), field("weight", "In pounds.")))
        self.repin()
        with open(self.home / "register/till.toml", "a", encoding="utf-8", newline="\n") as f:
            f.write('shop = { deployed = "1.0.0", supported = ["1.0.0"] }\n')
        self.edit("register/till.toml", (f'terms = ["{B}weight"', f'terms = ["{B}receipt", "{B}weight"'))
        self.asks(f"VALUES ?field {{ <{B}weight> }} ?field <{DEFINITION}> ?o", B + "weight")
        self.allowed()

    def test_a_question_of_the_history_has_to_fail_without_the_term(self):
        self.edit("contracts/cq1.toml", (f"['<{B}weight>'], ['<{PRICE}>']", f"['<{B}weight>']"))
        self.query(f"SELECT ?field WHERE {{ VALUES ?field {{ <{B}weight> }} ?field <{LABEL}> ?o "
                   f"MINUS {{ ?field <{PRICE}> ?p }} }}")
        self.refused(f"no history question depends on {PRICE}")

    def test_a_file_and_a_package_of_the_same_name_both_count(self):
        self.package("releases", "grain", "1.0.0", 'b:rye rdfs:label "Rye"@en .\n')
        self.package("releases", "bread", "1.0.0", BREAD, needs={"grain": "1.0.0"})
        self.repin()
        query = (self.home / "contracts/cq1.rq").read_text(encoding="utf-8")
        self.write("grain 1.0.0", query)
        self.write("history.toml", (self.home / "contracts/cq1.toml").read_text(encoding="utf-8").replace("'cq1.rq'", "'grain 1.0.0'"))
        self.edit("retirement.toml", ('contract = "contracts/cq1.toml"', 'contract = "history.toml"'))
        self.allowed()
        self.write("grain 1.0.0", query + "\n# changed\n")
        self.refused("the approval of retired is for another plan", approve=False)

    def test_what_a_consumer_runs_has_to_be_there_to_be_looked_at(self):
        with open(self.home / "register/till.toml", "a", encoding="utf-8", newline="\n") as f:
            f.write('shop = { deployed = "0.9.0", supported = ["0.9.0"] }\n')
        self.refused("what till uses cannot be looked at: there is no package shop 0.9.0")
        self.edit("register/till.toml", ('bread = { deployed = "2.0.0", supported = ["2.0.0"] }\n', ""))
        self.refused("what till uses cannot be looked at: there is no package shop 0.9.0")   # also when it runs no more
        self.untold()
        self.refused("till was not told", "unsupported", only=False)

    def test_what_cannot_be_looked_at_stops_the_end_of_support_too(self):
        with open(self.home / "register/till.toml", "a", encoding="utf-8", newline="\n") as f:
            f.write('market = { deployed = "1.0.0", supported = ["1.0.0"] }\n')
        self.package("releases", "market", "1.0.0", "", needs={"shop": "1.0.0"})
        self.package("releases", "market", "2.0.0", "")
        self.package("releases", "shop", "1.0.0", "", needs={"helper": "1.0.0"})
        self.package("releases", "shop", "2.0.0", "")
        self.refused("what till uses cannot be looked at: there is no package helper 1.0.0", "unsupported", only=False)
        self.allowed("deprecated")   # that rests on the module alone
        self.edit("register/till.toml", ('status = "active"  ', 'retired_on = 2026-11-01\nstatus = "retired"  '))
        self.allowed()   # whoever is gone runs nothing

    def test_a_question_that_the_answer_checker_does_not_run_is_not_a_risk_to_accept(self):
        self.edit("register/till.toml", ('deployed = "2.0.0"', 'deployed = "1.0.0"'))
        self.asks(f'?field <{LABEL}> "price"@en', PRICE)
        self.edit("contracts/RUN.toml", ("inference = 'none'", "inference = 'owlrl'"))
        for stage in ("unsupported", "retired"):
            self.refused("what till uses cannot be looked at: it asks RUN, which cannot be checked: "
                         "unsupported-inference", stage, only=False)
        self.assertNotIn("accept this", self.check()[1])
        self.edit("register/till.toml", ('deployed = "1.0.0"', 'deployed = "2.0.0"'))
        self.moved("shop", "", "")
        self.allowed()   # what it runs now has nothing to do with the term

    def test_the_owner_answers_for_what_the_consumer_runs_and_not_for_a_newest_release(self):
        self.package("releases", "shop", "1.0.0", "b:pays rdfs:subPropertyOf b:price .\n", needs={"bread": "1.0.0"})
        self.package("releases", "shop", "2.0.0", "", needs={"bread": "2.0.0"})
        with open(self.home / "register/till.toml", "a", encoding="utf-8", newline="\n") as f:
            f.write('shop = { deployed = "1.0.0", supported = ["1.0.0"] }\n')
        self.refused(f"shop 1.0.0: {B}pays still names {PRICE}")
        self.accept()
        self.allowed()
        self.package("releases", "shop", "1.1.0", "b:refund rdfs:subPropertyOf b:price .\n", needs={"bread": "1.0.0"})
        self.edit("register/till.toml", ('"1.0.0", supported = ["1.0.0"]', '"1.1.0", supported = ["1.1.0"]'))
        self.refused("The accepted risk does not count: it covers something else")
        self.edit("register/till.toml", ('"1.1.0", supported = ["1.1.0"]', '"1.0.0", supported = ["1.0.0"]'))
        self.allowed()
        self.package("releases", "shop", "1.0.0", "b:pays rdfs:subPropertyOf b:price ; rdfs:label \"Pays\"@en .\n",
                     needs={"bread": "1.0.0"})
        self.refused("The accepted risk does not count: it covers something else")   # another package, same reasons
        self.package("releases", "shop", "1.0.0", "b:pays rdfs:subPropertyOf b:price .\n", needs={"bread": "1.0.0"})
        self.allowed()
        self.edit("register/till.toml", (f'"{NEW}"', f'"{PRICE}"'))
        self.refused("The accepted risk does not count: it covers something else")   # same packages, another reason
        self.edit("register/till.toml", (f'"{PRICE}"', f'"{NEW}"'))
        self.package("releases", "shop", "3.0.0", "b:pays rdfs:subPropertyOf b:price .\n", needs={"bread": "2.0.0"})
        self.refused(f"shop 3.0.0: {B}pays still names {PRICE}")

    def test_a_plan_that_says_nothing_clear_is_refused(self):
        for old, new in (("retire_on = 2026-12-20", "retire_on = 2026-11-19"), ('kind = "replaced"\n', 'kind = "x"\n'),
                         (f'terms = {{ "{PRICE}"', f'terms = {{ "{B}weight"'),
                         (f'"{PRICE}" = "{NEW}"', f'"{PRICE}" = ["{NEW}"]'), ("notice_days = 30", "notice_days = -1"),
                         ("# Questions that the old", '[[notice]]\nconsumer = "till"\ntold_on = 2026-10-01\nby = "x"\n'
                                                      'evidence = "notice.md"\n# Questions that the old')):
            with self.subTest(new):
                before = (self.home / "retirement.toml").read_text(encoding="utf-8")
                self.edit("retirement.toml", (old, new))
                self.assertEqual(self.check()[0], 2)
                self.write("retirement.toml", before)

    def test_a_file_that_changes_during_the_check_gives_no_answer(self):
        def approved(plan, digest, approvals, stage, as_of):   # the last thing that the check asks for
            return [self.write("decision.md", "No.\n")][:0] if stage == "retired" else []

        with mock.patch.object(retire, "approved", approved):
            code, out = self.check()
        self.assertEqual(code, 2)
        self.assertIn("decision.md changed while it was being read", out)

    def test_a_manifest_or_a_consumer_that_comes_during_the_check_gives_no_answer(self):
        folder = self.package("releases", "shop", "1.0.0", "", needs={"bread": "2.0.0"})
        till, manifest = (self.home / "register/till.toml").read_text(encoding="utf-8"), (folder / "manifest.json").read_text(encoding="utf-8")
        for name, text in (("releases/shop/1.0.0/manifest.json", manifest.replace("2.0.0", "1.0.0")),
                           ("register/kiosk.toml", till.replace('"till"', '"kiosk"')),
                           ("releases/shop/1.1.0/manifest.json", manifest)):
            def approved(plan, digest, approvals, stage, as_of):
                return [self.write(name, text)][:0] if stage == "retired" else []

            with self.subTest(name), mock.patch.object(retire, "approved", approved):
                code, out = self.check()
                self.assertEqual(code, 2)
                self.assertIn("changed while it was being read", out)
            (self.home / name).unlink()
            self.write("releases/shop/1.0.0/manifest.json", manifest)
            shutil.rmtree(self.home / "releases/shop/1.1.0", ignore_errors=True)

    def test_a_link_that_leads_to_another_file_during_the_check_gives_no_answer(self):
        till = self.home / "register/till.toml"
        self.write("old.txt", till.read_text(encoding="utf-8"))
        self.write("new.txt", till.read_text(encoding="utf-8").replace(f'"{NEW}"', f'"{PRICE}"'))
        till.unlink()
        till.symlink_to(self.home / "old.txt")

        def approved(plan, digest, approvals, stage, as_of):
            if stage == "retired":
                till.unlink()
                till.symlink_to(self.home / "new.txt")
            return []

        with mock.patch.object(retire, "approved", approved):
            code, out = self.check()
        self.assertEqual(code, 2)
        self.assertIn("old.txt changed while it was being read", out)

    def test_a_plan_that_becomes_another_one_during_the_check_gives_no_answer(self):
        plan = self.home / "retirement.toml"
        plan.rename(self.home / "plan-1.toml")
        self.write("plan-2.toml", (self.home / "plan-1.toml").read_text(encoding="utf-8").replace('"replaced"', '"inactive"'))
        plan.symlink_to(self.home / "plan-1.toml")
        self.allowed()

        def approved(*args):
            plan.unlink(missing_ok=True)
            plan.symlink_to(self.home / "plan-2.toml")
            return []

        with mock.patch.object(retire, "approved", approved):
            self.assertEqual(self.check(approve=False)[0], 2)

    @unittest.skipIf(not hasattr(os, "geteuid") or os.geteuid() == 0, "root, and Windows, look into a folder whatever its mode")
    def test_a_folder_that_is_closed_is_not_passed_over(self):
        for name in ("register/market", "releases/shop"):
            with self.subTest(name):
                (self.home / name).mkdir()
                (self.home / name).chmod(0)
                try:
                    code, out = self.check()
                finally:
                    (self.home / name).chmod(0o700)
                    (self.home / name).rmdir()
                self.assertEqual(code, 2)
                self.assertIn(f"cannot look into {self.home.resolve() / name}", out)

    def test_a_folder_behind_a_link_is_not_passed_over(self):
        (self.home / "elsewhere").mkdir()
        for name, part in (("register/market", "is a link to a folder"), ("releases/shop", "is a link to a folder")):
            with self.subTest(name):
                (self.home / name).symlink_to(self.home / "elsewhere")
                code, out = self.check()
                self.assertEqual(code, 2)
                self.assertIn(part, out)
                (self.home / name).unlink()

    def test_a_package_that_cannot_be_looked_at_stops_it(self):
        self.package("releases", "shop", "1.0.0", "b:pays rdfs:label \"Pays\"@en .\n", needs={"bread": "2.0.0"})
        self.package("releases", "shop", "2.0.0", "", needs={"bread": "2.0.0"})
        self.allowed()
        for name, because in (("shop.ttl", "shop.ttl is in the manifest but missing"),
                              ("manifest.json", "no readable")):
            with self.subTest(name):
                kept = (self.home / "releases/shop/2.0.0" / name).read_text(encoding="utf-8")
                (self.home / "releases/shop/2.0.0" / name).unlink()
                self.refused(f"NO shop 2.0.0: {because}", only=False)
                self.write(f"releases/shop/2.0.0/{name}", kept)

    def test_a_newest_release_answers_for_what_it_leads_to(self):
        self.package("releases", "helper", "1.0.0", "b:net rdfs:subPropertyOf b:price .\n", needs={"bread": "1.0.0"})
        self.package("releases", "helper", "2.0.0", "b:net rdfs:subPropertyOf b:listPrice .\n",
                     needs={"bread": "2.0.0"})
        self.allowed()
        self.package("releases", "shop", "1.0.0", "b:total rdfs:subPropertyOf b:net .\n", needs={"helper": "1.0.0"})
        self.refused(f"NO helper 1.0.0: {B}net still names {PRICE}")

    def test_a_release_in_between_keeps_the_meaning_too(self):
        self.package("releases", "bread", "1.5.0", BREAD)
        self.allowed()
        self.package("releases", "bread", "1.5.0", BREAD.replace(field("price"), field("price", "Number of staff.")))
        self.refused("bread 1.5.0 dropped or changed", "deprecated", only=False)

    def test_a_consumer_that_lists_nothing_of_the_module_may_use_all_of_it(self):
        self.edit("register/till.toml", (f'terms = ["{B}weight", "{NEW}"]', f'terms = ["{B}pays"]'))
        self.refused("it lists no term of bread")
        self.package("releases", "grain", "1.0.0", field("rye"))
        self.package("releases", "bread", "2.0.0", BREAD + MARKED + field("listPrice"), needs={"grain": "1.0.0"})
        self.repin()
        self.edit("register/till.toml", (f'"{B}pays"', f'"{B}rye"'))
        self.refused("it lists no term of bread")   # a term of what bread requires says nothing about bread

    def test_a_module_from_elsewhere_is_no_package_here(self):
        with open(self.home / "register/till.toml", "a", encoding="utf-8", newline="\n") as f:
            f.write('foaf = { deployed = "0.99", supported = ["0.99"] }\n')
        self.refused("there is no package foaf 0.99")
        with open(self.home / "register/register.toml", "a", encoding="utf-8", newline="\n") as f:
            f.write('[independent]\nfoaf = "It imports nothing of ours."\n')
        self.allowed()

    def test_nothing_is_written(self):
        self.approve()
        before = {p: p.read_bytes() for p in self.home.rglob("*") if p.is_file()}
        self.allowed(approve=False)
        self.assertEqual(before, {p: p.read_bytes() for p in self.home.rglob("*") if p.is_file()})


class Release(Plan):
    """The whole release 1.0.0 is retired. The identifiers live on in 2.0.0."""

    def setUp(self):
        super().setUp()
        self.edit("retirement.toml", (f'terms = ["{PRICE}"]', "terms = []"),
                  (f'terms = {{ "{PRICE}" = "{NEW}" }}\n', ""))

    def test_a_release_is_retired_when_nobody_runs_it(self):
        self.allowed()

    def test_who_runs_it_or_something_that_requires_it_is_a_user(self):
        self.edit("register/till.toml", ('deployed = "2.0.0"', 'deployed = "1.0.0"'))
        self.refused("till still relies on it")
        self.edit("register/till.toml", ('bread = { deployed = "1.0.0"', 'shop = { deployed = "1.0.0"'))
        self.package("releases", "shop", "1.0.0", "", needs={"bread": "1.0.0"})
        self.package("releases", "shop", "1.1.0", "", needs={"bread": "2.0.0"})
        self.refused("till still relies on it", only=False)
        self.refused("what it runs leads to bread 1.0.0")
        self.edit("register/till.toml", ('shop = { deployed = "1.0.0"', 'shop = { deployed = "1.1.0"'))
        self.allowed()

    def test_a_package_that_is_missing_on_the_way_stops_it(self):
        self.package("releases", "shop", "1.0.0", "", needs={"helper": "1.0.0"})
        self.refused("there is no package helper 1.0.0", only=False)

    def test_the_newest_release_of_another_module_may_not_require_it(self):
        self.package("releases", "shop", "1.0.0", "", needs={"bread": "1.0.0"})
        self.package("releases", "street", "1.0.0", "", needs={"shop": "1.0.0"})
        self.refused("street 1.0.0 leads to bread 1.0.0", only=False)

    def test_a_package_says_the_same_in_its_header_and_in_its_manifest(self):
        self.package("releases", "shop", "1.0.0", "", header={"bread": "1.0.0"})
        self.refused("NO shop 1.0.0 requires other versions in its header than in its manifest")
        said = f"b:receipt dcterms:requires <{B}bread/2.0.0> .\n"   # a record, and no header
        self.package("releases", "shop", "1.0.0", said, needs={"bread": "2.0.0"}, header={"paper": "1.0.0"})
        self.refused("NO shop 1.0.0 requires other versions in its header than in its manifest")
        self.package("releases", "shop", "1.0.0", "b:receipt dcterms:requires b:paper .\n", needs={"bread": "2.0.0"})
        self.allowed()
        said = f"b:other a owl:Ontology ; dcterms:requires <{B}bread/2.0.0> .\n"
        self.package("releases", "shop", "1.0.0", said, needs={"bread": "2.0.0"}, header={"paper": "1.0.0"})
        self.refused("NO shop 1.0.0 describes 2 ontologies in shop.ttl")

    def test_a_package_without_one_proper_header_is_refused(self):
        self.package("releases", "shop", "1.0.0", "", needs={"cake": "1.0.0"})
        record = f'b:receipt owl:versionIRI <{B}cake/1.0.0> ; owl:versionInfo "1.0.0" .\n'   # a record, and no header
        for top, said in BAD_HEADERS:
            with self.subTest(said, top=top):
                self.package("releases", "cake", "1.0.0", record, top=top.replace("bread", "cake"))
                self.refused(f"NO cake 1.0.0 {said.replace('bread', 'cake')}", only=False)
                self.refused("NO shop 1.0.0 requires cake 1.0.0, without a proper header", only=False)
                self.assertNotIn("requires other versions", self.check()[1])


if __name__ == "__main__":
    unittest.main()
