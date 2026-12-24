#!/usr/bin/env python3
"""Install a release candidate on this computer the way a receiver does, and use it: from Git and from the ZIP, without
the checkout, without a network, after a move, an upgrade, a failed upgrade, a way back and a removal.

    python3 scripts/rehearse_install.py WORK --old COMMIT [--remove-source] [--upstream NAME=CLONE ...] [--quick]

WORK is a new folder; everything is written there, with a home folder of its own, so no personal setting of this
computer is read. The candidate is the commit that is checked out. COMMIT is an older one, for the upgrade.
--remove-source deletes the checkout and the clones after staging: use it on a computer that is thrown away afterwards,
never on yours. It runs only where CI=true. Without it, macOS denies the reading of them, and on Linux the report says that they were there.
--upstream names a clone for the discovery and the formal profile. A profile without its clone is NOT_RUN.
--quick runs one short suite instead of every skill's.

It needs uv, git and Python 3.11 or later. It downloads Python 3.12 and the pinned packages once. After that every
step runs with the network denied (sandbox-exec on macOS, a network namespace on Linux, which needs sudo or root), and
the denial itself is tested. Java, Node 22.18 or later and TLA2TOOLS are used when they are there.

Results: PASSED, FAILED or NOT_RUN with the reason, on the console and in WORK/result.json. Exit codes: 0 nothing
failed; 1 something failed; 2 the rehearsal could not start. A NOT_RUN is not a pass.
"""
import argparse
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
# Two optional packages are not in the core, so what needs them cannot run there. core.toml names both.
KNOWN = {"ontology-to-lpg": ["test_it_agrees_with_the_pinned_mcp_package"],     # mcp-neo4j-data-modeling
         "ontology-visualization": ["test_guide"]}                             # markdown-it-py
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

    def suite(self, name, folder, environment, *command, cwd=None):
        code, out = self.run("uv", "run", "-q", "--no-project", *command, cwd=cwd or folder, VIRTUAL_ENV=environment)
        ran, end = re.search(r"^Ran (\d+) tests?", out, re.M), re.search(r"^(OK|FAILED)(.*)$", out, re.M)
        bad = sorted({m[1] for m in re.finditer(r"^(?:ERROR|FAIL): (\w+)", out, re.M)})
        counts = f"{ran[1] if ran else 0} tests{end[2] if end else ''}"
        return {"code": code, "tests": int(ran[1]) if ran else 0, "bad": bad, "counts": counts, "out": out}

    def suites(self, label, core, environment):
        found = {}
        for skill in (("ontology-validation",) if self.args.quick else SKILLS):
            r = self.suite(skill, core / "skills" / skill / "scripts", environment, "--with", "rdflib", "--with", "pyyaml", "--with",
                           "pyshacl", "--with", "owlrl", "python", "-W", "ignore", "-m", "unittest", "discover", "-p", "test_*.py")
            ok = r["tests"] > 0 and r["bad"] == KNOWN.get(skill, []) and (r["code"] == 0 or bool(r["bad"]))
            known = f", with the known gap {', '.join(r['bad'])}" if ok and r["bad"] else ""
            self.note(f"{label}: tests of {skill}", "PASSED" if ok else "FAILED",
                      r["counts"] + known if ok else f"{r['counts']} {r['bad']} {r['out'][-1200:]}")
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

    def ask(self, core, environment, project, name):
        """The answer of the installed skill to one question of the project, as the bytes of its report."""
        script, report = core / "skills/ontology-discovery/scripts/trace_claim.py", self.work / f"{name}.json"
        code, out = self.run("uv", "run", "-q", "--no-project", "python", script, "--sources", project / "sources.toml", "--claim",
                             project / "claim.toml", "--report", report, VIRTUAL_ENV=environment)
        return code, out.replace(str(self.work), "WORK"), report.read_text(encoding="utf-8") if report.exists() else None

    # --- the rehearsal

    def go(self):
        args, work = self.args, self.work
        self.must("uv", "python", "install", "-q", "3.12")
        self.python = Path(self.must("uv", "python", "find", "--managed-python", "3.12").strip())
        head, older = self.must("git", "-c", f"safe.directory={ROOT}", "-C", ROOT, "rev-parse", "HEAD^{commit}", f"{args.old}^{{commit}}").split()
        self.about = {"commit": head, "old": older, "system": platform.platform(), "machine": platform.machine(),
                      "python": self.must(self.python, "-V").strip(), "uv": self.must("uv", "--version").strip()}
        print(json.dumps(self.about))
        new = self.stage("new", head, args.upstream)
        old = self.stage("old", older, args.upstream)
        wheels = {}
        for profile in ("core", "local-nlp"):
            for label, made in (("new", new), ("old", old)):
                folder = wheels[label, profile] = work / "wheels" / f"{label}-{profile}"
                self.must("uv", "run", "-q", "--no-project", "--python", self.python, "--with", "pip==26.2", "python", "-m", "pip", "download", "-q",
                          "--disable-pip-version-check", "--no-deps", "--require-hashes", "--only-binary", ":all:", "-r",
                          made[profile][0] / "requirements.txt", "-d", folder)
        shutil.rmtree(work / "cache", ignore_errors=True)      # what was fetched before must not help later

        sources = [ROOT, *(Path(clone).resolve() for clone in args.upstream.values())]
        if args.remove_source:
            os.chdir(work)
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

        project = self.project(work / "project")
        records = tree(project)
        answers, tests = {}, {}
        for route in ("Git", "ZIP"):
            place = work / f"from-{route}" / "core"
            shutil.copytree(new["core"][0], place) if route == "Git" else self.unpack(new["core"][1], place)
            answers[route], tests[route] = self.core(route, place, new, wheels["new", "core"], project)
        self.same("Git and ZIP hold the same files", tree(work / "from-Git/core"), tree(work / "from-ZIP/core"))
        self.same("Git and ZIP give the same answer", answers["Git"], answers["ZIP"])
        self.same("Git and ZIP run the same number of tests", tests["Git"], tests["ZIP"])
        core, environment = work / "from-ZIP/core", work / "environments" / "ZIP"
        self.moved(core, environment, project, new, answers["ZIP"])
        self.upgrade(new, old, wheels, project, answers["ZIP"])
        for route in ("Git", "ZIP"):
            self.language(route, core, new, old, wheels, project)
            self.formal(route, core, new, old)
        self.interview(core, new, old)
        self.expect("after all of it, the core is unchanged", self.tool(core, "check", core, "--reviewed", new["core"][2]), 0, "SAME")
        self.same("the project's own files are unchanged", tree(project), records)
        personal = sorted(p.name for p in self.home.iterdir())
        self.note("what is in the new home folder afterwards", "PASSED", ", ".join(personal) or "nothing")

    def core(self, route, core, new, wheels, project):
        reviewed = new["core"][2]
        self.expect(f"{route}: every file is as reviewed", self.tool(core, "check", core, "--reviewed", reviewed), 0, "SAME")
        self.expect(f"{route}: before the packages, the missing ones are named", self.tool(core, "tools", core), 3, "BLOCKED", "rdflib")
        environment = self.environment(route, core / "requirements.txt", wheels)
        self.expect(f"{route}: then it is ready", self.tool(core, "tools", core, "--python", environment / "bin/python", "--wheels", wheels), 0, "READY")
        skills = self.home / f"agent-{route}" / "skills"
        self.link(core, skills)
        self.expect(f"{route}: the installed skills are as reviewed", self.tool(core, "check", core, "--reviewed", reviewed, "--installed", skills), 0,
                    "and the installed copy of")
        tests = self.suites(route, core, environment)
        answer = self.ask(core, environment, project, f"answer-{route}")
        self.same(f"{route}: the project's question gets its answer", (answer[0], '"verified"' in (answer[2] or "") or "VERIFIED" in answer[1]), (0, True))
        broken = self.work / f"broken-{route}"
        shutil.copytree(core, broken)
        lost = "skills/ontology-discovery/scripts/trace_claim.py"
        (broken / lost).unlink()
        self.expect(f"{route}: a missing file is refused by name", self.tool(broken, "check", broken, "--reviewed", reviewed), 1, lost)
        shutil.rmtree(broken)
        return (answer[0], answer[1].replace(f"answer-{route}", "answer"), answer[2]), tests

    def link(self, core, skills):
        """As INSTALL.md says: one link for each skill, and nothing else in the agent's folder is touched."""
        skills.mkdir(parents=True, exist_ok=True)
        for folder in sorted((core / "skills").iterdir()):
            place = skills / folder.name
            if place.is_symlink():
                place.unlink()
            place.symlink_to(folder)

    def moved(self, core, environment, project, new, answer):
        place = self.work / "another place \u00e9" / "core"
        place.parent.mkdir()
        core.rename(place)
        self.expect("moved: every file is as reviewed", self.tool(place, "check", place, "--reviewed", new["core"][2]), 0, "SAME")
        got = self.ask(place, environment, project, "answer-moved")
        self.same("moved: the same answer", (got[0], got[1].replace("answer-moved", "answer"), got[2]), answer)
        place.rename(core)

    def upgrade(self, new, old, wheels, project, answer):
        """An agent's skills folder with the old version, and a skill of the person's own beside it."""
        skills, own = self.home / "agent" / "skills", "a-skill-of-my-own"
        (skills / own).mkdir(parents=True)
        (skills / own / "SKILL.md").write_text("mine\n", encoding="utf-8")
        before, after = old["core"], new["core"]
        env = {"old": self.environment("old", before[0] / "requirements.txt", wheels["old", "core"]), "new": self.work / "environments/ZIP"}

        def state():
            for name, made in (("old", before), ("new", after)):
                if self.tool(after[0], "check", made[0], "--reviewed", made[2], "--installed", skills)[0] == 0:
                    return name
            return "neither"
        self.link(before[0], skills)
        self.same("upgrade: the old version is installed", state(), "old")
        first = self.ask(before[0], env["old"], project, "answer-old")
        self.same("upgrade: the old version answers", first[0], 0)
        damaged = self.work / "damaged"
        shutil.copytree(after[0], damaged)
        with (damaged / "skills/ontology/SKILL.md").open("a", encoding="utf-8") as f:
            f.write("x")
        self.expect("failed upgrade: a damaged version is refused before it is linked", self.tool(damaged, "check", damaged, "--reviewed", after[2]), 1,
                    "skills/ontology/SKILL.md")
        self.same("failed upgrade: the old version is still installed", state(), "old")
        self.link(after[0], skills)
        self.same("upgrade: the new version is installed", state(), "new")
        self.link(before[0], skills)
        self.same("way back: the old version is installed again", state(), "old")
        again = self.ask(before[0], env["old"], project, "answer-back")
        self.same("way back: the old answer again", (again[0], again[2]), (first[0], first[2]))
        for place in [p for p in skills.iterdir() if p.is_symlink()]:
            place.unlink()
        self.same("removal: only the person's own skill is left", tree(skills), {f"{own}/SKILL.md": hashlib.sha256(b"mine\n").hexdigest()})

    def profile(self, name, route, core, made):
        """An optional profile as its receiver gets it: a copy of the folder, or the unpacked ZIP."""
        place = self.work / f"from-{route}" / name
        shutil.copytree(made[name][0], place) if route == "Git" else self.unpack(made[name][1], place)
        self.expect(f"{name} from {route}: every file is as reviewed", self.tool(core, "check", place, "--reviewed", made[name][2]), 0, "SAME")
        return place

    def swapped(self, name, route, core, new, old):
        """Upgrade, way back and removal of an optional profile that is nothing but skill folders, beside the core's."""
        skills = self.home / f"agent-{route}" / "skills"
        before = sorted(p.name for p in skills.iterdir())
        for label, made in (("the old version", old), ("upgrade", new), ("way back", old)):
            self.link(made[name][0], skills)
            self.expect(f"{name} from {route}: {label} is installed",
                        self.tool(core, "check", made[name][0], "--reviewed", made[name][2], "--installed", skills), 0, "and the installed copy of")
        for folder in (new[name][0] / "skills").iterdir():
            (skills / folder.name).unlink()
        self.same(f"{name} from {route}: after its removal, the core's skills are left", sorted(p.name for p in skills.iterdir()), before)
        self.expect(f"{name} from {route}: and they are as reviewed", self.tool(core, "check", self.work / f"from-{route}/core", "--reviewed", new["core"][2],
                                                                             "--installed", skills), 0, "and the installed copy of")

    def language(self, route, core, new, old, wheels, project):
        """The optional language rules: blank English and a list of phrases, no model."""
        profile = self.profile("local-nlp", route, core, new)
        environment = self.environment(f"language-{route}", profile / "requirements.txt", wheels["new", "local-nlp"])
        scripts = core / "skills/ontology-discovery/scripts"

        def rules(place, *names):
            r = self.suite("language", scripts, place, "python", "-W", "ignore", "-m", "unittest", *names)
            return r["code"], r["out"]
        self.expect(f"language rules from {route}: their tests pass", rules(environment, "test_extract", "test_views.Phrases"), 0, "OK", absent=("skipped",))
        words = tree(project)

        def extract(name):
            report = self.work / f"found-{route}-{name}.json"
            got = self.run("uv", "run", "-q", "--no-project", "python", scripts / "extract.py", "--sources", project / "sources.toml", "--patterns",
                           project / "patterns.toml", "--source", "S1", "--report", report, VIRTUAL_ENV=environment)
            return got[0], got[1] + (report.read_text(encoding="utf-8") if report.exists() else "")
        self.expect(f"language rules from {route}: the project's phrase is found", extract("all"), 1, '"text": "relief fund"', "no claim candidate was found")
        self.expect(f"language rules from {route}: and it stands where the report says",
                    self.run("uv", "run", "-q", "--no-project", "python", scripts / "extract.py", "--replay", self.work / f"found-{route}-all.json",
                             "--sources", project / "sources.toml", VIRTUAL_ENV=environment), 0)
        place, aside = next(environment.glob("lib/python*/site-packages/spacy/lang/en")), self.work / f"english-{route}"
        place.rename(aside)
        self.expect(f"language rules from {route}: without the English files, the tool says what is missing", extract("none"), 3,
                    "spaCy has no language data for 'en'")
        aside.rename(place)
        earlier = self.environment(f"language-old-{route}", old["local-nlp"][0] / "requirements.txt", wheels["old", "local-nlp"])
        self.expect(f"language rules from {route}: the old version still works", self.run(earlier / "bin/python", "-c", "import spacy; print(len(spacy.blank('en')('a b')))"), 0, "2")
        shutil.rmtree(profile)
        shutil.rmtree(environment)
        plain = self.work / "environments/ZIP"
        self.expect(f"language rules from {route} removed: document intake still works", rules(plain, "test_trace_claim", "test_check_request"), 0, "OK")
        self.same(f"language rules from {route} removed: the project's words are still there", tree(project), words)

    def formal(self, route, core, new, old):
        if "formal" not in new:
            return self.note("formal checks", "NOT_RUN", "no clone of cursor-plugins was given")
        java = os.environ.get("JAVA_HOME") and Path(os.environ["JAVA_HOME"]) / "bin/java"
        node = (self.work / "bin/node").exists()
        ready = java and java.exists() and node and os.environ.get("TLA2TOOLS")
        if not ready:
            return self.note("formal checks", "NOT_RUN", "they need JAVA_HOME, node and TLA2TOOLS")
        chart = self.profile("formal", route, core, new) / "skills/statechart/scripts/statechart"
        for name, guarded, code, words in (("Good", "TRUE", 0, "OnlyApproved"), ("Broken", "FALSE", 1, "OnlyApproved breaks")):
            folder = self.work / "model" / route / name
            folder.mkdir(parents=True)
            (folder / "Release.tla").write_text(MODEL, encoding="utf-8", newline="\n")
            (folder / "Release.cfg").write_text(f"INIT Init\nNEXT Next\nINVARIANT OnlyApproved\nCONSTANT Guarded = {guarded}\nCHECK_DEADLOCK FALSE\n",
                                                encoding="utf-8", newline="\n")
            self.expect(f"formal checks from {route}: the {name.lower()} model gives the right verdict",
                        self.run(chart, folder / "Release.tla", "--config", folder / "Release.cfg", "--out", folder / "chart", cwd=folder, JAVA=java), code, words)
        env = {k: v for k, v in self.env.items() if k not in ("TLA2TOOLS", "JAVA_HOME")}
        kept, self.env = self.env, env
        folder = self.work / "model" / route / "Good"
        self.expect(f"formal checks from {route}: without TLC, it stops and downloads nothing", self.run(chart, folder / "Release.tla", "--out", folder / "none", cwd=folder), 2)
        self.env = kept
        self.swapped("formal", route, core, new, old)

    def interview(self, core, new, old):
        if "discovery" not in new:
            return self.note("interview skills", "NOT_RUN", "no clone of mattpocock-skills was given")
        self.same("interview skills: Git and ZIP hold the same files", *(tree(self.profile("discovery", route, core, new)) for route in ("Git", "ZIP")))
        self.swapped("discovery", "ZIP", core, new, old)
        self.note("interview skills: a session with an agent", "NOT_RUN", "it needs a person and an agent that is signed in")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("work", type=Path)
    parser.add_argument("--old", required=True, metavar="COMMIT")
    parser.add_argument("--remove-source", action="store_true")
    parser.add_argument("--upstream", action="append", default=[], metavar="NAME=CLONE")
    parser.add_argument("--quick", action="store_true")
    args = parser.parse_args()
    args.upstream = dict(value.split("=", 1) for value in args.upstream)
    work = args.work.resolve()
    if work.exists() or ROOT in (work, *work.parents) or platform.system() not in ("Darwin", "Linux"):
        print("cannot start: WORK must be a new folder outside the checkout, on macOS or Linux", file=sys.stderr)
        return 2
    if args.remove_source and os.environ.get("CI") != "true":
        print("cannot start: --remove-source deletes the checkout and the clones, so it runs only where CI=true", file=sys.stderr)
        return 2
    work.mkdir(parents=True)
    rehearsal = Rehearsal(work, args)
    try:
        rehearsal.go()
    except CannotStart as exc:
        print(f"cannot start: {exc}", file=sys.stderr)
        return 2
    except Exception as exc:       # a step that all the others need went wrong; the report has to say so
        rehearsal.note("the rehearsal reached its end", "FAILED", f"{type(exc).__name__}: {exc}")
    counts = {s: sum(r["result"] == s for r in rehearsal.results) for s in ("PASSED", "FAILED", "NOT_RUN")}
    (work / "result.json").write_text(json.dumps({"rehearsal": "ontology-install-rehearsal/1", **rehearsal.about, "counts": counts,
                                                  "checks": rehearsal.results}, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
    print(json.dumps(counts))
    return 1 if counts["FAILED"] else 0


if __name__ == "__main__":
    sys.exit(main())
