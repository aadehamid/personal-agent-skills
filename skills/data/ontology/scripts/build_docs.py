#!/usr/bin/env python3
"""Step 10: build a released package's documentation pages with Widoco, beside the package
(references/release.md, "Documentation pages").

Run: uv run --no-project python build_docs.py --jar <widoco.jar> --releases <releases folder> --docs <docs folder>
         [--package <module>/<version>]... [--java <path to java>]

--java names the Java program that runs Widoco; it defaults to `java` on PATH. Give the full path when Java is
installed but not on PATH.

For each package (every released one, or each --package), the builder first checks the package against its
manifest: every file the manifest lists, <module>.ttl among them, has the SHA-256 the manifest records. Only then
does Widoco read releases/<module>/<version>/<module>.ttl, into a temporary folder beside <docs>/<module>/<version>/.
When Widoco succeeds, docs-source.json records the module, the version, the SHA-256 of the package's manifest.json
and the Widoco jar's file name, and the new folder replaces the old one; when anything fails, the old pages stay as
they were. check_docs.py can then tell when the pages no longer describe the package. Widoco runs locally (Java);
nothing leaves the machine.

Exit 0 on success, 1 when a package does not match its manifest or Widoco fails on it, 2 when an input is missing
or the arguments are wrong.
"""
import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile

from check_docs import packages, read_manifest, sha256


def package_problems(package, module):
    """Why the package does not match its manifest: a missing or changed file, or no Turtle listed."""
    try:
        files = read_manifest(os.path.join(package, "manifest.json")).get("files")
    except (OSError, ValueError):
        return ["its manifest.json cannot be read"]
    if not isinstance(files, dict) or f"{module}.ttl" not in files:
        return [f"its manifest lists no {module}.ttl"]
    problems = []
    for name, expected in sorted(files.items()):
        path = os.path.join(package, name)
        if not os.path.isfile(path):
            problems.append(f"{name} is missing")
        elif sha256(path) != expected:
            problems.append(f"{name} does not match the SHA-256 in its manifest")
    return problems


def build(jar, releases, docs, module, version, java="java"):
    package = os.path.join(releases, module, version)
    problems = package_problems(package, module)
    if problems:
        print(f"FAIL package: {module} {version}: {'; '.join(problems)}")
        return False
    out = os.path.join(docs, module, version)
    os.makedirs(os.path.dirname(out), exist_ok=True)
    staging = tempfile.mkdtemp(prefix=f".{version}.building-", dir=os.path.dirname(out))
    try:
        run = subprocess.run([java, "-jar", jar, "-ontFile", os.path.join(package, f"{module}.ttl"), "-outFolder",
                              staging, "-rewriteAll", "-noPlaceHolderText", "-lang", "en"],
                             capture_output=True, text=True, stdin=subprocess.DEVNULL, encoding="utf-8",
                             errors="replace")   # Java writes in the computer's own character set
        if run.returncode != 0 or not os.path.isfile(os.path.join(staging, "index-en.html")):
            print(f"FAIL widoco: {module} {version}: {(run.stdout + run.stderr).strip()[-500:]}")
            return False
        with open(os.path.join(staging, "docs-source.json"), "w", encoding="utf-8", newline="\n") as f:
            json.dump({"module": module, "version": version,
                       "manifest_sha256": sha256(os.path.join(package, "manifest.json")),
                       "built_with": os.path.basename(jar)}, f, indent=2, sort_keys=True)
            f.write("\n")
        old = None
        if os.path.isdir(out):
            old = staging + ".old"
            os.rename(out, old)
        try:
            os.rename(staging, out)
        except OSError as exc:
            if old:
                try:
                    os.rename(old, out)   # the previous pages go back where check_docs.py looks for them
                except OSError as restore:
                    # Leave the previous pages where they are and say where, so a person can move them back.
                    kept, place = (p.replace(os.sep, "/") for p in (old, out))
                    print(f"FAIL promote: {module} {version}: {exc}; restoring the previous pages also failed "
                          f"({restore}); they are at {kept}: move that folder back to {place}")
                    return False
            print(f"FAIL promote: {module} {version}: {exc}; the previous pages are unchanged")
            return False
        staging = None
        if old:
            shutil.rmtree(old)
    finally:
        if staging and os.path.isdir(staging):
            shutil.rmtree(staging)
    print(f"built {out.replace(os.sep, '/')}")
    return True


def main(argv):
    p = argparse.ArgumentParser(prog="build_docs.py")
    p.add_argument("--jar", required=True)
    p.add_argument("--releases", required=True)
    p.add_argument("--docs", required=True)
    p.add_argument("--package", action="append", default=[])
    p.add_argument("--java", default="java")
    try:
        args = p.parse_args(argv)
    except SystemExit:
        return 2
    if not os.path.isfile(args.jar) or not os.path.isdir(args.releases):
        print("ERROR give an existing --jar and --releases folder", file=sys.stderr)
        return 2
    if shutil.which(args.java) is None:
        print(f"ERROR no Java program at {args.java!r}: install Java or give its path with --java", file=sys.stderr)
        return 2
    released = packages(args.releases)
    wanted = sorted(tuple(x.split("/", 1)) for x in args.package) if args.package else sorted(released)
    missing = [package for package in wanted if package not in released]
    if missing:
        print(f"ERROR not a released package: {missing}", file=sys.stderr)
        return 2
    ok = all([build(args.jar, args.releases, args.docs, m, v, args.java) for m, v in wanted])
    return 0 if ok else 1


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):   # the same bytes on every computer
        stream.reconfigure(encoding="utf-8", errors=stream.errors)
    sys.exit(main(sys.argv[1:]))
