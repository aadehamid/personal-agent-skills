"""Tests for retire.py: a bakery retires a term, and a library retires a whole release.

Run: uv run --no-project --python=">=3.11" --with rdflib --with pyshacl python -m unittest test_retire
"""
import contextlib
import io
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
import retire  # noqa: E402
from test_impact import BREAD, B, Bakery, field, sha  # noqa: E402

DAY = date(2026, 12, 23)
PRICE, NEW = B + "price", B + "listPrice"
MARKED = f"b:price owl:deprecated true ; dcterms:isReplacedBy <{NEW}> .\n"
TEMPLATE = HERE.parent / "templates" / "retirement.toml"


def ground_rule(kinds: list[str]) -> bool:
    """
    pre: len(kinds) <= 3 and all(k in ("replaced", "inactive") for k in kinds)
    post: __return__ == ("replaced" in kinds)
    """
    return retire.grounded(kinds)


def settled_rule(uses_it: bool, attested_after_notice: bool, risk_accepted: bool) -> bool:
    """
    post: not __return__ or risk_accepted or not uses_it
    post: not __return__ or risk_accepted or attested_after_notice
    post: __return__ or not risk_accepted
    post: __return__ or uses_it or not attested_after_notice
    """
    return retire.settled(uses_it, attested_after_notice, risk_accepted)


def notice_rule(told: int, end: int, needed: int) -> bool:
    """
    pre: needed >= 0
    post: __return__ == (told + needed <= end)
    """
    return retire.notice_long_enough(told, end, needed)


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
                (BREAD + "b:price owl:deprecated true .\n", "names no successor"),
                (BREAD + MARKED.replace("listPrice", "cost"), f"names {B}cost")):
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
        self.refused("has to be 30 days before the end", "unsupported")
        text = (self.home / "retirement.toml").read_text()
        start, end = text.index("[[notice]]"), text.index("# A consumer that goes on")
        self.write("retirement.toml", text[:start] + text[end:])
        self.edit("register/till.toml", (f'"{NEW}"', f'"{PRICE}"'))
        self.refused("till was not told", "unsupported")

    def test_a_user_that_is_still_there_stops_it(self):
        self.edit("register/till.toml", (f'"{NEW}"', f'"{PRICE}"'))
        self.allowed("unsupported")
        self.refused("till still relies on it")
        self.edit("register/till.toml", (f'terms = ["{B}weight", "{PRICE}"]', "terms = []"))
        self.refused("till still relies on it")   # it lists nothing, so nobody knows

    def test_a_user_has_to_say_after_the_notice_that_it_left(self):
        self.edit("register/till.toml", ("attested_on = 2026-12-12", "attested_on = 2026-10-20"))
        self.refused("has not said since the notice")

    def test_only_its_owner_accepts_the_risk_and_only_until_a_day(self):
        self.edit("register/till.toml", (f'"{NEW}"', f'"{PRICE}"'))
        risk = ('[[accepted_risk]]\nconsumer = "till"\nby = "till owner"\non = 2026-12-01\nuntil = 2026-12-31\n'
                'words = "Old receipts."\n')
        self.edit("retirement.toml", ("# Questions that the old", risk + "# Questions that the old"))
        self.allowed()
        self.allowed("retired", date(2026, 12, 31))
        self.refused("not for today", "retired", date(2027, 1, 1))
        self.edit("retirement.toml", ("on = 2026-12-01\nuntil = 2026", "on = 2026-12-24\nuntil = 2026"))
        self.refused("not for today")
        self.edit("retirement.toml", ("on = 2026-12-24\n", "on = 2026-12-01\n"),
                  ('by = "till owner"\non', 'by = "bread steward"\non'))
        self.refused("not its owner's")
        self.edit("retirement.toml", (
            'consumer = "till"\nby = "bread steward"\non', 'consumer = "kiosk"\nby = "x"\non'))
        self.refused("kiosk, which is not in the register", only=False)

    def test_a_retired_user_needs_nothing_more(self):
        self.package("releases", "shop", "1.0.0", "b:pays rdfs:subPropertyOf b:price .\n", needs={"bread": "1.0.0"})
        self.package("releases", "shop", "2.0.0", "", needs={"bread": "2.0.0"})
        self.edit("register/till.toml", (f'"{NEW}"', f'"{PRICE}"'),
                  ('status = "active"  ', 'retired_on = 2026-11-01\nstatus = "retired"  '))
        with open(self.home / "register/till.toml", "a") as f:
            f.write('shop = { deployed = "1.0.0", supported = ["1.0.0"] }\n')
        self.allowed()
        text = (self.home / "retirement.toml").read_text()   # and nobody has to tell a user that was gone before
        self.write("retirement.toml",
                   text[:text.index("[[notice]]")] + text[text.index("# A consumer that goes on"):])
        self.allowed()

    def test_an_older_release_that_somebody_may_still_run_does_not_stop_it(self):
        self.package("releases", "bread", "1.0.0", BREAD + "b:net rdfs:subPropertyOf b:price .\n")
        self.repin()
        self.edit("register/till.toml", ('deployed = "2.0.0"', 'deployed = "1.0.0"'))
        self.allowed()   # the till says itself which terms of it it uses

    def test_another_deprecated_term_may_go_on_naming_it(self):
        self.package("releases", "bread", "2.0.0", BREAD + MARKED + field("listPrice")
                     + "b:net rdfs:subPropertyOf b:price ; owl:deprecated true .\n")
        self.repin()
        self.allowed()

    def test_a_term_that_is_used_as_a_predicate_is_used(self):
        self.package("releases", "bread", "2.0.0", BREAD + MARKED + field("listPrice") + 'b:Loaf b:price 3 .\n')
        self.repin()
        self.refused(f"{B}Loaf still uses a term")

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

    def test_the_register_has_to_be_complete_and_fresh(self):
        self.allowed("retired", date(2027, 3, 10))
        self.refused("attested on 2026-12-12", "retired", date(2027, 3, 13), only=False)
        self.edit("register/register.toml", ("on = 2026-12-10", "on = 2026-01-10"))
        self.refused("the list is stale")
        text = (self.home / "register/register.toml").read_text()
        self.write("register/register.toml", text[:text.index("[[coverage]]")])
        self.refused("the list is unknown")

    def test_a_package_that_uses_the_term_stops_it(self):
        self.package("releases", "shop", "1.0.0", "b:pays rdfs:subPropertyOf b:price .\n", needs={"bread": "1.0.0"})
        self.refused(f"shop 1.0.0: {B}pays still uses a term")
        self.package("releases", "shop", "2.0.0", "b:pays rdfs:subPropertyOf b:listPrice .\n", needs={"bread": "2.0.0"})
        self.allowed()
        with open(self.home / "register/till.toml", "a") as f:
            f.write('shop = { deployed = "1.0.0", supported = ["1.0.0"] }\n')   # and the till runs the old one
        self.refused(f"shop 1.0.0: {B}pays still uses a term")

    def test_a_shape_counts_and_a_pointer_from_the_successor_does_not(self):
        body = BREAD + MARKED + field("listPrice") + "b:listPrice dcterms:replaces b:price ; rdfs:seeAlso b:price .\n"
        self.package("releases", "bread", "2.0.0", body)
        self.repin()
        self.allowed()
        self.package("releases", "bread", "2.0.0", body,
                     "b:LoafShape a sh:NodeShape ; sh:targetClass b:Loaf ; sh:property [ sh:path b:price ] .\n")
        self.repin()
        self.refused("a shape or restriction still uses a term")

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
        text = (self.home / "retirement.toml").read_text()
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
                kept = (self.home / name).read_text()
                self.write(name, kept + "\n# Said otherwise.\n")
                code, out = self.check(approve=False)
                self.assertEqual((code, out.count("is for another plan, or a file"), out.count("NO ")),
                                 (1, stale, stale), out)
                self.write(name, kept)
        self.approve()
        query = next((self.home / "contracts").glob("*.rq"))
        query.write_text(query.read_text() + "\n# the same question\n")
        self.refused("the approval of retired is for another plan", approve=False)

    def test_every_field_of_a_plan_is_covered_by_an_approval(self):
        plan = retire.read_plan(retire.Inputs(self.home), self.home / "retirement.toml")
        self.assertEqual(sorted(f for fields in retire.COVERS.values() for f in fields),
                         sorted(set(plan) - {"retirement"}))

    def test_who_still_asks_a_question_that_needs_the_term_relies_on_it(self):
        self.edit("register/till.toml", ("questions = []", 'questions = ["CQ1"]'))
        self.refused("till still relies on it")
        self.edit("register/till.toml", ('questions = ["CQ1"]', 'questions = ["CQ7"]'))
        self.allowed()
        self.edit("register/till.toml", ('questions = ["CQ7"]', 'questions = ["CQ1"]'))
        self.edit("contracts/cq1.toml", (f"['<{B}weight>'], ['<{PRICE}>']", f"['<{B}weight>']"))
        self.query(f"SELECT ?field WHERE {{ VALUES ?field {{ <{B}weight> }} ?field ?p ?o }} GROUP BY ?field")
        self.refused(f"no history question depends on {PRICE}")   # and the till, which asks it, stands in nobody's way

    def test_a_successor_that_is_going_too_is_none(self):
        self.edit("retirement.toml", (f'"{PRICE}" = "{NEW}"', f'"{PRICE}" = "{PRICE}"'))
        self.assertEqual(self.check("deprecated")[0], 2)
        self.edit("retirement.toml", (f'"{PRICE}" = "{PRICE}"', f'"{PRICE}" = "{NEW}"'))
        self.package("releases", "bread", "2.1.0", BREAD + MARKED + field("listPrice")
                     + "b:listPrice owl:deprecated true .\n")
        self.refused(f"bread 2.1.0 marks the successor {NEW} as deprecated too", "deprecated")

    def test_what_a_consumer_runs_has_to_be_there_to_be_looked_at(self):
        with open(self.home / "register/till.toml", "a") as f:
            f.write('shop = { deployed = "0.9.0", supported = ["0.9.0"] }\n')
        self.refused("till runs shop 0.9.0, which is not in the releases folder")

    def test_the_owner_answers_for_what_the_consumer_runs_and_not_for_a_newest_release(self):
        self.package("releases", "shop", "1.0.0", "b:pays rdfs:subPropertyOf b:price .\n", needs={"bread": "1.0.0"})
        self.package("releases", "shop", "2.0.0", "", needs={"bread": "2.0.0"})
        with open(self.home / "register/till.toml", "a") as f:
            f.write('shop = { deployed = "1.0.0", supported = ["1.0.0"] }\n')
        self.refused(f"shop 1.0.0: {B}pays still uses a term")
        self.edit("retirement.toml", ("# Questions that the old", (
            '[[accepted_risk]]\nconsumer = "till"\nby = "till owner"\non = 2026-12-01\nuntil = 2026-12-31\n'
            'words = "Old receipts."\n# Questions that the old')))
        self.allowed()
        self.package("releases", "shop", "3.0.0", "b:pays rdfs:subPropertyOf b:price .\n", needs={"bread": "2.0.0"})
        self.refused(f"shop 3.0.0: {B}pays still uses a term")

    def test_a_plan_that_says_nothing_clear_is_refused(self):
        for old, new in (("retire_on = 2026-12-20", "retire_on = 2026-11-19"), ('kind = "replaced"\n', 'kind = "x"\n'),
                         (f'terms = {{ "{PRICE}"', f'terms = {{ "{B}weight"'), ("notice_days = 30", "notice_days = -1"),
                         ("# Questions that the old", '[[notice]]\nconsumer = "till"\ntold_on = 2026-10-01\nby = "x"\n'
                                                      'evidence = "notice.md"\n# Questions that the old')):
            with self.subTest(new):
                before = (self.home / "retirement.toml").read_text()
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
        self.refused("shop 1.0.0 requires bread 1.0.0", only=False)
        self.edit("register/till.toml", ('shop = { deployed = "1.0.0"', 'shop = { deployed = "1.1.0"'))
        self.allowed()

    def test_the_newest_release_of_another_module_may_not_require_it(self):
        self.package("releases", "shop", "1.0.0", "", needs={"bread": "1.0.0"})
        self.package("releases", "street", "1.0.0", "", needs={"shop": "1.0.0"})
        self.refused("street 1.0.0 requires bread 1.0.0", only=False)


if __name__ == "__main__":
    unittest.main()
