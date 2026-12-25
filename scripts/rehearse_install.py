#!/usr/bin/env python3
"""Install a release candidate on this computer the way a receiver does, and use it: from Git and from the ZIP, without
the checkout, without a network, after a move, an upgrade, a failed upgrade, a way back and a removal.

    python3 scripts/rehearse_install.py WORK --old COMMIT [--remove-source] [--upstream NAME=CLONE ...] [--quick]

WORK is a new folder; everything is written there, with a home folder of its own, so no personal setting of this
computer is read. The candidate is the commit that is checked out. COMMIT is an older one, for the upgrade.
--remove-source deletes the checkout and the clones after staging: use it on a computer that is thrown away afterwards,
never on yours. It runs only where CI=true. Without it, macOS denies the reading of them, and on Linux the report says that they were there.
--upstream names a clone for the discovery and the formal profile. A profile without its clone is NOT_RUN.
--quick runs one short suite instead of every skill's, and lists the others as NOT_RUN.

It needs uv, git and Python 3.11 or later. It downloads Python 3.12 and the pinned packages once. After that every
step runs with the network denied (sandbox-exec on macOS, a network namespace on Linux, which needs sudo or root), and
the denial itself is tested. Java, Node 22.18 or later and TLA2TOOLS are used when they are there.

Results: PASSED, FAILED or NOT_RUN with the reason, on the console and in WORK/result.json. Exit codes: 0 nothing
failed; 1 something failed; 2 the rehearsal could not start. A NOT_RUN is not a pass.
"""
import argparse
from dataclasses import dataclass, field
import hashlib
import json
import os
import platform
import re
import shutil
import subprocess
import sys
from pathlib import Path
import zipfile

ROOT = Path(__file__).resolve().parents[1]
# Each profile, and the upstream repository it needs a clone of.
PROFILES = {"core": None, "local-nlp": None, "discovery": "mattpocock-skills", "formal": "cursor-plugins"}
SKILLS = ("ontology", "ontology-change", "ontology-discovery", "ontology-engineering", "ontology-lifecycle",
          "ontology-to-lpg", "ontology-validation", "ontology-visualization", "rdf-store")
# Two optional packages are not in the core, so what needs them cannot run there: the one test, and what it has to say.
KNOWN = {"ontology-to-lpg": ("test_it_agrees_with_the_pinned_mcp_package", "No module named 'mcp_neo4j_data_modeling'"),
         "ontology-visualization": ("test_guide", "guide.py needs markdown-it-py")}
INSTALLED = "and the installed copy of"
SPACY = "spacy==3.8.21"       # as the commands in ontology-discovery's SKILL.md name it
MAC = """(version 1)
(allow default)
(deny network*)
(allow network-bind (local ip "localhost:*"))
(allow network-inbound (local ip "localhost:*"))
(allow network-outbound (remote ip "localhost:*"))
"""
# A new network namespace has nothing but a loopback that is down. Put it up, as tests talk to their own servers.
LINUX = """import fcntl, os, socket, struct, sys
with socket.socket() as s:
    fcntl.ioctl(s, 0x8914, struct.pack("16sh22x", b"lo", 1))
os.execvp(sys.argv[1], sys.argv[1:])
"""
REACH = """import socket, sys
for host in ("pypi.org", "1.1.1.1"):
    try:
        socket.create_connection((host, 443), 5).close()
    except OSError:
        continue
    sys.exit(f"reached {host}")
"""
RULES = "# Loans\n\nA loan above one million dollars needs two approvals.\nA loan to a relief fund needs one approval.\n"
MODEL = """---- MODULE Release ----
VARIABLES state, approved
CONSTANT Guarded
Init == state = "draft" /\\ approved = FALSE
Approve == state = "draft" /\\ approved' = TRUE /\\ UNCHANGED state
Edit == state = "draft" /\\ approved' = FALSE /\\ UNCHANGED state
Release == state = "draft" /\\ (approved \\/ ~Guarded) /\\ state' = "released" /\\ UNCHANGED approved
Next == Approve \\/ Edit \\/ Release
OnlyApproved == state = "released" => approved
====
"""


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def tree(folder):
    """Every file under a folder with its digest."""
    return {p.relative_to(folder).as_posix(): digest(p) for p in sorted(Path(folder).rglob("*")) if p.is_file()}


class CannotStart(Exception):
    pass


@dataclass
class Route:
    """One way to get the candidate, Git or ZIP, with copies, an environment and an agent's skills folder of its own."""
    name: str
    skills: Path
    places: dict = field(default_factory=dict)     # {("new" or "old", profile): folder}
    environment: Path = None
    first: tuple = None                            # the first answer
    tests: dict = None

    @property
    def core(self):
        return self.places["new", "core"]


class Rehearsal:
    def __init__(self, work, args):
        self.work, self.args, self.results = work, args, []
        self.home = work / "home"
        self.home.mkdir()
        (work / "bin").mkdir()       # these programs alone, not what else stands in their folders
        for name in ("uv", "git", "node"):
            if found := shutil.which(name):
                (work / "bin" / name).symlink_to(os.path.realpath(found))
        self.env = {"HOME": str(self.home), "PATH": os.pathsep.join([str(work / "bin"), "/usr/bin", "/bin", "/usr/sbin", "/sbin"]),
                    "LANG": "en_US.UTF-8", "UV_CACHE_DIR": str(work / "cache"), "UV_PYTHON_INSTALL_DIR": str(work / "python"),
                    "UV_NO_CONFIG": "1", "PYTHONDONTWRITEBYTECODE": "1", "GIT_CONFIG_NOSYSTEM": "1", "TMPDIR": str(work / "tmp")}
        (work / "tmp").mkdir()
        for name in ("TLA2TOOLS", "JAVA_HOME"):
            if os.environ.get(name):
                self.env[name] = os.environ[name]
        self.closed = MAC
        self.python = None
        self.asked = 0

    # --- running

    def run(self, *command, cwd=None, online=False, **env):
        """(exit code, output). Without a network, unless online."""
        env = self.env | {k: str(v) for k, v in env.items()}
        command = [str(c) for c in command]
        if not online:
            env |= {"UV_OFFLINE": "1", "UV_PYTHON_DOWNLOADS": "never"}
            if platform.system() == "Darwin":
                command = ["/usr/bin/sandbox-exec", "-p", self.closed, *command]
            else:
                # Only root may make a network namespace. The command itself runs as the user again.
                root = [] if os.getuid() == 0 else ["sudo", "-n"]
                command = [*root, "unshare", "--net", str(self.python), "-c", LINUX, "setpriv",
                           f"--reuid={os.getuid()}", f"--regid={os.getgid()}", "--clear-groups", "env", "-i",
                           *(f"{k}={v}" for k, v in env.items()), *command]
        r = subprocess.run(command, cwd=cwd or self.work, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                           stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace")
        return r.returncode, r.stdout

    def note(self, name, state, detail=""):
        self.results.append({"check": name, "result": state, "detail": detail})
        print(f"{state:8} {name}" + (f": {detail}" if detail else ""), flush=True)

    def expect(self, name, got, code, *words, absent=()):
        """PASSED when a run ended with this exit code and said these words."""
        exit_code, out = got
        missing = [w for w in words if w not in out] + [f"not: {w}" for w in absent if w in out]
        ok = exit_code == code and not missing
        self.note(name, "PASSED" if ok else "FAILED",
                  "" if ok else f"exit {exit_code}, expected {code}; missing {missing}; {out.strip()[-1500:]}")
        return ok

    def same(self, name, a, b):
        ok = a == b
        detail = "" if ok else f"{str(a)[:600]} against {str(b)[:600]}"
        self.note(name, "PASSED" if ok else "FAILED", detail)
        return ok

    def must(self, *command, **options):
        code, out = self.run(*command, online=True, **options)
        if code:
            raise CannotStart(f"{' '.join(map(str, command))}\n{out[-3000:]}")
        return out

    # --- the parts

    def stage(self, label, commit, upstream):
        """Each profile of this commit as a folder and as a ZIP: {profile: (folder, zip, digest)}."""
        made, tool = {}, ROOT / "scripts/release_candidate.py"
        for profile, clone in PROFILES.items():
            if clone and clone not in upstream:
                continue
            base = self.work / "staged" / label
            base.mkdir(parents=True, exist_ok=True)
            lock, more = base / f"{profile}.json", ["--upstream", f"{clone}={upstream[clone]}"] if clone else []
            modes = [x for m in {"discovery": ["interview", "decision-map"], "formal": ["formal", "observed-behavior"]}.get(profile, [])
                     for x in ("--mode", m)]
            self.must(self.python, tool, "lock", profile, "--source", ROOT, "--commit", commit, "--no-private-terms", "--out", lock, *modes, *more)
            self.must(self.python, tool, "stage", "--lock", lock, "--source", ROOT, "--reviewed", digest(lock), "--no-private-terms",
                      "--out", base / profile, "--zip", base / f"{profile}.zip", *more)
            made[profile] = (base / profile, base / f"{profile}.zip", digest(lock))
        return made

    def unpack(self, archive, folder):
        with zipfile.ZipFile(archive) as z:
            for item in z.infolist():
                z.extract(item, folder)
                os.chmod(folder / item.filename, item.external_attr >> 16 & 0o777)
        return folder

    def tool(self, core, *arguments, **env):
        return self.run(self.python, core / "tools/release_candidate.py", *arguments, **env)

    def environment(self, name, requirements, wheels):
        """A Python environment from saved packages alone."""
        place = self.work / "environments" / name
        code, out = self.run("uv", "venv", "-q", "--python", self.python, place)
        if not code:
            code, out = self.run("uv", "pip", "sync", "-q", "--require-hashes", "--no-index", "--find-links", wheels, requirements,
                                 VIRTUAL_ENV=place)
        self.expect(f"{name}: the pinned packages install from saved files alone", (code, out), 0)
        return place

    def suite(self, folder, environment, *command):
        code, out = self.run("uv", "run", "-q", "--no-project", *command, cwd=folder, VIRTUAL_ENV=environment)
        ran, end = re.search(r"^Ran (\d+) tests?", out, re.M), re.search(r"^(?:OK|FAILED)(?: \((.*)\))?$", out, re.M)
        bad = [m[1] for m in re.finditer(r"^(?:ERROR|FAIL): (\w+)", out, re.M)]
        counts = [c for c in (end[1] or "").split(", ") if c] if end else ["no result"]
        return {"code": code, "tests": int(ran[1]) if ran else 0, "bad": bad, "out": out, "counts": ", ".join([f"{ran[1] if ran else 0} tests", *counts]),
                "one error": [c for c in counts if not c.startswith("skipped=")] == ["errors=1"]}

    def suites(self, route):
        """The tests of every skill, as {skill: number of tests}."""
        found = {}
        for skill in SKILLS:
            if self.args.quick and skill != "ontology-validation":
                self.note(f"{route.name}: tests of {skill}", "NOT_RUN", "left out by --quick")
                continue
            r = self.suite(route.core / "skills" / skill / "scripts", route.environment, "--with", "rdflib", "--with", "pyyaml", "--with",
                           "pyshacl", "--with", "owlrl", "python", "-W", "ignore", "-m", "unittest", "discover", "-p", "test_*.py")
            gap, reason = KNOWN.get(skill, (None, None))
            expected = r["one error"] and r["bad"] == [gap] and reason in r["out"] if gap else r["code"] == 0 and not r["bad"]
            ok = r["tests"] > 0 and expected
            self.note(f"{route.name}: tests of {skill}", "PASSED" if ok else "FAILED",
                      r["counts"] + (f"; {gap} cannot run: {reason}" if gap else "") if ok else f"{r['counts']} {r['bad']} {r['out'][-1200:]}")
            found[skill] = r["tests"]
        return found

    def project(self, place):
        """A small project of the receiver: a source, its record and a claim."""
        place.mkdir(parents=True)
        (place / "rules.md").write_text(RULES, encoding="utf-8", newline="\n")
        (place / "sources.toml").write_text(
            f'sources = "ontology-sources/1"\n\n[[source]]\nid = "S1"\npath = "rules.md"\nsha256 = "{digest(place / "rules.md")}"\n'
            'version = "1"\ntitle = "Loan rules"\nkind = "original"\naccess = "permitted"\n', encoding="utf-8", newline="\n")
        (place / "claim.toml").write_text(
            'claim = "ontology-claim/1"\nid = "C1"\nstatement = "A loan above one million dollars needs two approvals."\ndisposition = "open"\n\n'
            '[[basis]]\nsource = "S1"\nlines = [3, 3]\nquote = "A loan above one million dollars needs two approvals."\n', encoding="utf-8", newline="\n")
        (place / "patterns.toml").write_text(
            'patterns = "ontology-patterns/1"\nlanguage = "en"\napproved_by = "a loan officer"\n\n'
            '[[pattern]]\nid = "P1"\nlabel = "term"\nphrase = "relief fund"\n', encoding="utf-8", newline="\n")
        return place

    def answer(self, name, skills, environment, like=None):
        """Ask the skill that the agent finds in its skills folder one question about the project, and check the answer:
        the quote is verified, and the output and the report are the same as an earlier answer's."""
        self.asked += 1
        report = self.work / f"answer-{self.asked}.json"
        code, out = self.run("uv", "run", "-q", "--no-project", "python", skills / "ontology-discovery/scripts/trace_claim.py", "--sources",
                             self.files / "sources.toml", "--claim", self.files / "claim.toml", "--report", report, VIRTUAL_ENV=environment)
        text = report.read_text(encoding="utf-8") if report.exists() else ""
        got = out.replace(str(report), "REPORT"), text
        verified = code == 0 and bool(text) and [b["status"] for b in json.loads(text)["basis"]] == ["verified"]
        ok = verified and like in (None, got)
        self.note(name, "PASSED" if ok else "FAILED", "" if ok else f"exit {code}; the same: {like in (None, got)}; {out.strip()[-1200:]}")
        return got

    # --- the rehearsal

    def go(self):
        args, work = self.args, self.work
        self.must("uv", "python", "install", "-q", "3.12")
        self.python = Path(self.must("uv", "python", "find", "--managed-python", "3.12").strip())
        head, older = self.must("git", "-c", f"safe.directory={ROOT}", "-C", ROOT, "rev-parse", "HEAD^{commit}", f"{args.old}^{{commit}}").split()
        self.about = {"commit": head, "old": older, "system": platform.platform(), "machine": platform.machine(),
                      "python": self.must(self.python, "-V").strip(), "uv": self.must("uv", "--version").strip()}
        print(json.dumps(self.about), flush=True)
        staged = {"new": self.stage("new", head, args.upstream), "old": self.stage("old", older, args.upstream)}
        self.reviewed = {(label, name): made[2] for label, profiles in staged.items() for name, made in profiles.items()}
        self.differs = {name: tree(staged["new"][name][0] / "skills") != tree(staged["old"][name][0] / "skills")
                        for name in staged["new"] if (staged["new"][name][0] / "skills").is_dir()}
        if not self.differs["core"]:
            raise CannotStart("the skills of --old are the same as those of the candidate, so there is no upgrade to try")
        for (label, profiles), name in ((x, y) for x in staged.items() for y in ("core", "local-nlp")):
            self.must("uv", "run", "-q", "--no-project", "--python", self.python, "--with", "pip==26.2", "python", "-m", "pip", "download", "-q",
                      "--disable-pip-version-check", "--no-deps", "--require-hashes", "--only-binary", ":all:", "-r",
                      profiles[name][0] / "requirements.txt", "-d", self.wheels(label, name))
        routes = [self.receive(route, staged) for route in ("Git", "ZIP")]
        for folder in ("cache", "staged"):      # what was made or fetched on the way must not help later
            shutil.rmtree(work / folder, ignore_errors=True)

        self.leave_the_sources()
        self.files = self.project(work / "project")
        records = tree(self.files)
        for route in routes:
            self.core(route)
        git, packed = routes
        for key in git.places:
            self.same(f"{key[0]} {key[1]}: Git and ZIP hold the same files", tree(git.places[key]), tree(packed.places[key]))
        self.answer("Git and ZIP give the same answer", packed.skills, packed.environment, like=git.first)
        self.same("Git and ZIP run the same number of tests", git.tests, packed.tests)
        for route in routes:
            self.moved(route)
            self.upgrade(route)
            self.language(route)
            self.formal(route)
            self.interview(route)
            self.expect(f"{route.name}: after all of it, the core is unchanged", self.check(route, "new", "core"), 0, "SAME")
            self.remove(route, records)
        self.same("the project's own files are unchanged", tree(self.files), records)
        self.note("the new home folder", "PASSED", "it holds " + ", ".join(sorted(p.name for p in self.home.iterdir())))

    def leave_the_sources(self):
        """From here on there is no checkout, no clone and no network."""
        sources = [ROOT, *self.args.upstream.values()]
        if self.args.remove_source:
            os.chdir(self.work)
            for folder in sources:
                shutil.rmtree(folder)
            self.same("the checkout and the clones are gone", [str(f) for f in sources if f.exists()], [])
        elif platform.system() == "Darwin":
            self.closed += "".join(f'(deny file-read* (subpath "{f}"))\n' for f in sources)
            for folder in sources:
                self.expect(f"{folder.name} cannot be read", self.run("/bin/ls", folder), 1, "Operation not permitted")
        else:
            self.note("the checkout is gone", "NOT_RUN", "it was still there and could be read; use --remove-source")
        code, out = self.run("/bin/echo", "ready")
        if (code, out) != (0, "ready\n"):
            raise CannotStart(f"a command without a network does not run here\n{out[-3000:]}")
        self.expect("without the denial, the network is there", self.run(self.python, "-c", REACH, online=True), 1, "reached")
        self.expect("with it, no other computer can be reached", self.run(self.python, "-c", REACH), 0)

    def wheels(self, label, name):
        return self.work / "wheels" / f"{label}-{name}"

    def receive(self, name, staged):
        """Everything a receiver gets, in a place of this route's own: copies of the folders, or the unpacked ZIPs."""
        route = Route(name, self.home / f"agent-{name}" / "skills")
        for label, profiles in staged.items():
            for profile, (folder, archive, _) in profiles.items():
                place = route.places[label, profile] = self.work / f"from-{name}" / label / profile
                shutil.copytree(folder, place) if name == "Git" else self.unpack(archive, place)
        return route

    def check(self, route, label, name, installed=None, folder=None):
        folder = folder or route.places[label, name]
        return self.tool(route.core, "check", folder, "--reviewed", self.reviewed[label, name], *(["--installed", installed] if installed else []))

    def core(self, route):
        name, core = route.name, route.core
        self.expect(f"{name}: every file is as reviewed", self.check(route, "new", "core"), 0, "SAME")
        self.expect(f"{name}: before the packages, the missing ones are named", self.tool(core, "tools", core), 3, "BLOCKED", "rdflib")
        route.environment = self.environment(name, core / "requirements.txt", self.wheels("new", "core"))
        self.expect(f"{name}: then it is ready", self.tool(core, "tools", core, "--python", route.environment / "bin/python", "--wheels",
                                                         self.wheels("new", "core")), 0, "READY")
        self.link(core, route.skills)
        self.expect(f"{name}: the installed skills are as reviewed", self.check(route, "new", "core", route.skills), 0, INSTALLED)
        route.tests = self.suites(route)
        route.first = self.answer(f"{name}: the project's question gets its answer", route.skills, route.environment)
        broken, lost = self.work / f"broken-{name}", "skills/ontology-discovery/scripts/trace_claim.py"
        shutil.copytree(core, broken)
        (broken / lost).unlink()
        self.expect(f"{name}: a missing file is refused by name", self.check(route, "new", "core", folder=broken), 1, lost)
        shutil.rmtree(broken)

    def link(self, folder, skills):
        """As INSTALL.md says: one link for each skill, and nothing else in the agent's folder is touched."""
        skills.mkdir(parents=True, exist_ok=True)
        for skill in sorted((folder / "skills").iterdir()):
            place = skills / skill.name
            if place.is_symlink():
                place.unlink()
            place.symlink_to(skill)

    def moved(self, route):
        """The candidate goes to another folder and stays there. The links have to be made again."""
        place = self.work / f"another place \u00e9 {route.name}" / "core"
        place.parent.mkdir()
        route.core.rename(place)
        route.places["new", "core"] = place
        self.expect(f"{route.name}: moved, every file is as reviewed", self.check(route, "new", "core"), 0, "SAME")
        self.expect(f"{route.name}: moved, the old links are refused", self.check(route, "new", "core", route.skills), 1, "REFUSED")
        self.link(place, route.skills)
        self.expect(f"{route.name}: moved, new links are as reviewed", self.check(route, "new", "core", route.skills), 0, INSTALLED)
        self.answer(f"{route.name}: moved, the same answer", route.skills, route.environment, like=route.first)

    def version(self, route, skills, name="core"):
        """Which version of a profile the agent's skills folder holds."""
        held = [label for label in ("old", "new") if self.check(route, label, name, skills)[0] == 0]
        return " and ".join(held) or "neither"

    def upgrade(self, route):
        """An agent's skills folder with the old version, and a skill of the person's own beside it."""
        skills, own, say = self.home / f"other-agent-{route.name}" / "skills", "a-skill-of-my-own", route.name
        (skills / own).mkdir(parents=True)
        (skills / own / "SKILL.md").write_text("mine\n", encoding="utf-8")
        before, after = route.places["old", "core"], route.core
        environment = self.environment(f"old-{say}", before / "requirements.txt", self.wheels("old", "core"))
        self.link(before, skills)
        self.same(f"{say}: before the upgrade, the old version is installed", self.version(route, skills), "old")
        first = self.answer(f"{say}: the old version answers", skills, environment)
        damaged = self.work / f"damaged-{say}"
        shutil.copytree(after, damaged)
        with (damaged / "skills/ontology/SKILL.md").open("a", encoding="utf-8") as f:
            f.write("x")
        self.expect(f"{say}: failed upgrade, a damaged version is refused before it is linked", self.check(route, "new", "core", folder=damaged), 1,
                    "skills/ontology/SKILL.md")
        shutil.rmtree(damaged)
        self.same(f"{say}: failed upgrade, the old version is still installed", self.version(route, skills), "old")
        self.link(after, skills)
        self.same(f"{say}: upgrade, the new version is installed", self.version(route, skills), "new")
        self.answer(f"{say}: upgrade, the new version answers", skills, route.environment, like=route.first)
        self.link(before, skills)
        self.same(f"{say}: way back, the old version is installed", self.version(route, skills), "old")
        self.answer(f"{say}: way back, the old answer again", skills, environment, like=first)
        for place in [p for p in skills.iterdir() if p.is_symlink()]:
            place.unlink()
        self.same(f"{say}: links removed, only the person's own skill is left", tree(skills), {f"{own}/SKILL.md": hashlib.sha256(b"mine\n").hexdigest()})

    def remove(self, route, records):
        """As INSTALL.md says: the links, the folder and the environment of each version."""
        for place in [p for p in route.skills.iterdir() if p.is_symlink()]:
            place.unlink()
        for folder in (route.core.parent, self.work / f"from-{route.name}", route.environment, self.work / "environments" / f"old-{route.name}"):
            shutil.rmtree(folder)
        # Looked for on the disk: the list above would not show what it forgot.
        left = [p for p in self.work.rglob("*") if p.name in ("SKILL.md", "pyvenv.cfg") and self.home not in p.parents
                and any(part.endswith(route.name) for part in p.relative_to(self.work).parts)]
        self.same(f"{route.name}: removal, no link, folder or environment of a version is left", [str(p) for p in (*route.skills.iterdir(), *left)], [])
        self.same(f"{route.name}: removal, the project's files are unchanged", tree(self.files), records)

    def beside(self, route, name):
        """Install, upgrade and remove an optional profile that is nothing but skill folders, beside the core's."""
        say, skills = f"{name} from {route.name}", route.skills
        before = sorted(p.name for p in skills.iterdir())
        for label, step in (("old", "the old version"), ("new", "upgrade"), ("old", "way back"), ("new", "the new version")):
            if not self.differs[name] and step != "the new version":
                self.note(f"{say}: {step}", "NOT_RUN", "both versions hold the same skills")
                continue
            self.link(route.places[label, name], skills)
            self.same(f"{say}: {step} is installed", self.version(route, skills, name), label if self.differs[name] else "old and new")
        for skill in (route.places["new", name] / "skills").iterdir():
            (skills / skill.name).unlink()
        self.same(f"{say}: after its removal, the core's skills are left", sorted(p.name for p in skills.iterdir()), before)
        self.expect(f"{say}: after its removal, they are as reviewed", self.check(route, "new", "core", skills), 0, INSTALLED)

    def language(self, route):
        """The optional language rules: blank English and a list of phrases, no model."""
        say, profile, scripts = f"language rules from {route.name}", route.places["new", "local-nlp"], route.skills / "ontology-discovery/scripts"
        self.expect(f"{say}: every file is as reviewed", self.check(route, "new", "local-nlp"), 0, "SAME")
        environment = self.environment(f"language-{route.name}", profile / "requirements.txt", self.wheels("new", "local-nlp"))

        def tests(place, *names):
            r = self.suite(scripts, place, "python", "-W", "ignore", "-m", "unittest", *names)
            return r["code"], r["out"]

        def extract(name, place, *command):
            report = self.work / f"found-{route.name}-{name}.json"
            got = self.run("uv", "run", "-q", "--no-project", *(command or ("--with", SPACY, "python")), scripts / "extract.py", "--sources", self.files / "sources.toml", "--patterns",
                           self.files / "patterns.toml", "--source", "S1", "--report", report, VIRTUAL_ENV=place)
            return got[0], got[1] + (report.read_text(encoding="utf-8") if report.exists() else "")
        found = 1, '"text": "relief fund"', "no claim candidate was found"
        self.expect(f"{say}: their tests pass", tests(environment, "test_extract", "test_views.Phrases"), 0, "OK", absent=("skipped",))
        self.expect(f"{say}: the project's phrase is found", extract("new", environment), *found)
        self.expect(f"{say}: and it stands where the report says",
                    self.run("uv", "run", "-q", "--no-project", "--with", SPACY, "python", scripts / "extract.py", "--replay", self.work / f"found-{route.name}-new.json",
                             "--sources", self.files / "sources.toml", VIRTUAL_ENV=environment), 0)
        english, aside = next(environment.glob("lib/python*/site-packages/spacy/lang/en")), self.work / f"english-{route.name}"
        english.rename(aside)
        self.expect(f"{say}: without the English files, the tool says what is missing", extract("none", environment), 3,
                    "spaCy has no language data for 'en'")
        aside.rename(english)
        earlier = self.environment(f"old-language-{route.name}", route.places["old", "local-nlp"] / "requirements.txt", self.wheels("old", "local-nlp"))
        self.expect(f"{say}: way back, the phrase is found with the old packages", extract("old", earlier), *found)
        for folder in (environment, earlier, profile, route.places["old", "local-nlp"]):
            shutil.rmtree(folder)
        self.expect(f"{say}: after their removal, the skill's command stops at uv, which names spaCy", extract("removed", route.environment), 1, "spacy")
        self.expect(f"{say}: after their removal, the tool alone says what is missing", extract("alone", route.environment, "python"), 3,
                    "spaCy is not installed")
        self.expect(f"{say}: after their removal, document intake still works", tests(route.environment, "test_trace_claim", "test_check_request"), 0, "OK")

    def formal(self, route):
        say = f"formal checks from {route.name}"
        if ("new", "formal") not in route.places:
            return self.note(say, "NOT_RUN", "no clone of cursor-plugins was given")
        self.expect(f"{say}: every file is as reviewed", self.check(route, "new", "formal"), 0, "SAME")
        self.beside(route, "formal")
        java = Path(os.environ.get("JAVA_HOME", "/none")) / "bin/java"
        if not (java.exists() and (self.work / "bin/node").exists() and os.environ.get("TLA2TOOLS")):
            return self.note(f"{say}: the models", "NOT_RUN", "they need JAVA_HOME, node and TLA2TOOLS")
        self.link(route.places["new", "formal"], route.skills)

        def chart(folder, out, **env):
            return self.run(route.skills / "statechart/scripts/statechart", folder / "Release.tla", "--config", folder / "Release.cfg", "--out",
                            folder / out, cwd=folder, JAVA=java, **env)
        for name, guarded, code, words in (("Broken", "FALSE", 1, "OnlyApproved breaks"), ("Good", "TRUE", 0, "OnlyApproved")):
            folder = self.work / "model" / route.name / name
            folder.mkdir(parents=True)
            (folder / "Release.tla").write_text(MODEL, encoding="utf-8", newline="\n")
            (folder / "Release.cfg").write_text(f"INIT Init\nNEXT Next\nINVARIANT OnlyApproved\nCONSTANT Guarded = {guarded}\nCHECK_DEADLOCK FALSE\n",
                                                encoding="utf-8", newline="\n")
            self.expect(f"{say}: the {name.lower()} model gets the right verdict", chart(folder, "chart"), code, words)
        self.expect(f"{say}: without TLC, the tool says what is missing", chart(folder, "none", TLA2TOOLS=""), 2, "Cannot find TLC")
        for skill in (route.places["new", "formal"] / "skills").iterdir():
            (route.skills / skill.name).unlink()

    def interview(self, route):
        say = f"interview skills from {route.name}"
        if ("new", "discovery") not in route.places:
            return self.note(say, "NOT_RUN", "no clone of mattpocock-skills was given")
        self.expect(f"{say}: every file is as reviewed", self.check(route, "new", "discovery"), 0, "SAME")
        self.beside(route, "discovery")
        self.note(f"{say}: a session with an agent", "NOT_RUN", "it needs a person and an agent that is signed in")


def clones(values, work):
    """{name: folder} from NAME=CLONE. A folder has to be a clone of its own, because --remove-source deletes it."""
    known, found = {c for c in PROFILES.values() if c}, {}
    for value in values:
        name, _, place = value.partition("=")
        folder = Path(os.path.abspath(place))
        if name not in known or name in found:
            raise CannotStart(f"--upstream takes each of these names once: {', '.join(sorted(known))}")
        # Where ".." leads depends on the links before it, so a path that has one is refused.
        if not place or ".." in Path(place).parts or folder != Path(os.path.realpath(place)) or not (folder / ".git").is_dir():
            raise CannotStart(f"--upstream {name} has to be the folder of a clone, not a link, not a folder within one and not a path with .. in it")
        if any(a in (b, *b.parents) for a, b in ((folder, ROOT), (ROOT, folder), (folder, work), (work, folder), (folder, Path.home()))):
            raise CannotStart(f"--upstream {name} must not hold the checkout, WORK or your home folder, or lie in one of the first two")
        found[name] = folder
    return found


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("work", type=Path)
    parser.add_argument("--old", required=True, metavar="COMMIT")
    parser.add_argument("--remove-source", action="store_true")
    parser.add_argument("--upstream", action="append", default=[], metavar="NAME=CLONE")
    parser.add_argument("--quick", action="store_true")
    args = parser.parse_args()
    work = args.work.resolve()
    try:
        if work.exists() or work in ROOT.parents or ROOT in (work, *work.parents) or platform.system() not in ("Darwin", "Linux"):
            raise CannotStart("WORK must be a new folder outside the checkout, on macOS or Linux")
        if args.remove_source and os.environ.get("CI") != "true":
            raise CannotStart("--remove-source deletes the checkout and the clones, so it runs only where CI=true")
        args.upstream = clones(args.upstream, work)
        work.mkdir(parents=True)
        rehearsal = Rehearsal(work, args)
        try:
            rehearsal.go()
        except CannotStart:
            raise
        except Exception as exc:       # a step that all the others need went wrong; the report has to say so
            rehearsal.note("the rehearsal reached its end", "FAILED", f"{type(exc).__name__}: {exc}")
    except CannotStart as exc:
        print(f"cannot start: {exc}", file=sys.stderr)
        return 2
    counts = {s: sum(r["result"] == s for r in rehearsal.results) for s in ("PASSED", "FAILED", "NOT_RUN")}
    (work / "result.json").write_text(json.dumps({"rehearsal": "ontology-install-rehearsal/1", **rehearsal.about, "counts": counts,
                                                  "checks": rehearsal.results}, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
    print(json.dumps(counts))
    return 1 if counts["FAILED"] else 0


if __name__ == "__main__":
    sys.exit(main())
