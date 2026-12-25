"""Check that every Python command the data skills give runs through uv without the calling project.

The one form is `uv run --no-project [--python <version>] [--with <package>]... python <script or -m/-c>`; uv's `-q`, `--with=` and
`--` spellings, options in any order and backslash-continued lines count as the same form. Each line is split
into shell commands at backticks and, outside quotes, at ; | & && || ( ), and each command is judged by its words
as the shell reads them, so interpreter flags do not matter. An interpreter word fails only where it runs
something (a script, -m, -c or standard input), so prose that names `python3` passes. `--no-project` keeps uv
from installing a project the agent happens to stand in, and `python` is the name uv gives the interpreter on
every system, where `python3` does not exist on a default Windows install. The check reads every file Git
tracks under the data skills, so a SKILL.md, reference, README, template, docstring or test that brings back
another form fails here.

The check is a best-effort guard on how the data skills in SKILLS write run commands. It is tested on the forms
the skills use and the forms reviewers have raised; an unusual shell form it misses is a review matter, not a
defect in the check. It reads commands as a person types them in a document. A command inside another program's string (a
`sh -c '...'` argument, a string passed to subprocess or os.system, a command held in a YAML or JSON value) is
one quoted word to it and is not read.

Run from the repository root: python3 -m unittest discover -s scripts -p test_skill_run_commands.py
"""
import html
from pathlib import Path
import re
import shlex
import subprocess
import unittest

REPO = Path(__file__).resolve().parent.parent
SKILLS = ("ontology", "ontology-change", "ontology-discovery", "ontology-engineering", "ontology-lifecycle", "ontology-validation", "rdf-store", "ontology-to-lpg", "ontology-visualization")
TEXT = {".md", ".py", ".sh", ".yaml", ".yml", ".ttl", ".html", ".json", ".toml", ".txt"}

# These commands need tomllib directly or through a sibling module. Staged
# skills run without the Home check script's UV_PYTHON default.
TOML_MODULES = """check_request check_answer demo check_readiness verify_guards answer_set readiness
                  compare_routes resume route trace_claim extract documents score workbook reconcile terms reuse
                  views qualifiers identities conclusions release_gate deliver replay measure reader
                  claim_view guide impact assurance reading rollout watch""".split()
TOML_SCRIPTS = {name + ".py" for name in TOML_MODULES}
TOML_TESTS = {"test_" + name for name in TOML_MODULES}
# tokens() keeps quotes when prose on an HTML line prevents shell parsing.
TOML_PYTHON = {flag + "=" + version for flag in ("--python", "-p")
               for version in (">=3.11", '">=3.11"', "'>=3.11'")}

# Where one shell command ends and another starts, on one line: ; | & && || ( ) $( outside quotes, and a
# backtick anywhere, since a backtick also opens and closes inline code in Markdown.
BOUNDARY = re.compile(r"&&|\|\||[;|&()]")
UV = re.compile(r"(?:\S*/)?uv(?:\.exe)?")   # uv by name or by the path it is installed at
INTERPRETER = re.compile(r"python(?:3(?:\.\d+)?)?")


def logical_lines(text):
    """Each command line with its backslash-newline continuations joined, as (text, starts): starts maps each
    offset in the joined text where a physical line begins to that line's number, counted from 1."""
    joined, starts = "", []
    for number, line in enumerate(text.splitlines(), 1):
        starts.append((len(joined), number))
        if line.endswith("\\"):
            joined += line[:-1] + " "
            continue
        yield joined + line, starts
        joined, starts = "", []
    if starts:
        yield joined, starts


def line_at(starts, offset):
    return max(number for start, number in starts if start <= offset)


def spaced(segment):
    """The segment with a space either side of each run of < or > outside quotes, so a redirection stuck to a word
    (`python3<x.py`) stands apart from it, and for each character of the result its index in the segment."""
    text, where, quote = [], [], None
    for i, c in enumerate(segment):
        if quote:
            quote = None if c == quote else quote
        elif c in "'\"":
            quote = c
        elif c in "<>":
            if text and text[-1] not in "<> \t":
                text.append(" "); where.append(i)
            text.append(c); where.append(i)
            if i + 1 < len(segment) and segment[i + 1] not in "<> \t":
                text.append(" "); where.append(i)
            continue
        text.append(c); where.append(i)
    return "".join(text), where


def tokens(segment, offset):
    """The segment's words as a shell reads them, each with its offset in the line. A segment the shell could
    not read (prose with an apostrophe, code cut at a parenthesis) is split at whitespace instead."""
    text, where = spaced(segment)
    try:
        words = shlex.split(text)
    except ValueError:
        words = text.split()
    found, cursor = [], 0
    for word in words:
        at = text.find(word, cursor)
        if at >= 0:
            cursor = at + len(word)
        at = at if at >= 0 else min(cursor, len(text) - 1)
        found.append((word, offset + (where[at] if where else 0)))
    return found


def runs_a_script(words, i):
    """True when the interpreter at words[i] is given a script, a module, inline code or standard input (`-`, or
    a `<` or `<<` redirection), after any interpreter flags. A -c or -m value may be attached (`-munittest`)."""
    i += 1
    while i < len(words) and words[i].startswith("-") and words[i] not in ("-m", "-c", "-"):
        if re.match(r"-[cm][^-]", words[i]):
            return True
        i += 2 if words[i] in ("-X", "-W") else 1
    return i < len(words) and (words[i] in ("-m", "-c", "-") or words[i].startswith("<")
                               or re.search(r"\.py\b", words[i]) is not None)


def uv_options(words, i):
    """uv's own options after `uv run` at words[i], as (options, index of the program): the options stop at
    the first word that is not one, and --with/-w and --python/-p take their values with them."""
    options, i = [], i + 2
    while i < len(words) and words[i].startswith("-"):
        if words[i] == "--":
            i += 1
            break
        if words[i] in ("--with", "-w", "--python", "-p"):
            options.append(words[i] + "=" + (words[i + 1] if i + 1 < len(words) else ""))
            i += 2
        else:
            options.append(words[i])
            i += 1
    return options, i


def judge(words, line_of):
    """What is wrong with each command in one segment's words, as (line, why) pairs."""
    python, uv, judged = [], [], set()
    for i, word in enumerate(words):
        if UV.fullmatch(word) and i + 1 < len(words) and words[i + 1] == "run":
            options, program = uv_options(words, i)
            if "--no-project" not in options and (options or program < len(words)):
                uv.append((line_of(i), "uv run without --no-project"))
            if program >= len(words):
                continue   # `uv run` and its options named in prose, with the program left to the reader
            name = words[program]
            judged.update(range(program + 1, len(words)))   # the program's own arguments
            if INTERPRETER.fullmatch(name):
                judged.add(program)
                if any(Path(arg).name in TOML_SCRIPTS or arg in TOML_TESTS for arg in words[program + 1:]):
                    if TOML_PYTHON.isdisjoint(options):
                        uv.append((line_of(i), 'TOML command needs --python=">=3.11"'))
                if name != "python":
                    python.append((line_of(program), f"{name} instead of python"))
                elif "--no-project" not in options:
                    python.append((line_of(program), "python without `uv run --no-project` before it"))
            else:
                uv.append((line_of(i), f"uv run runs {name}, not python"))
    for i, word in enumerate(words):
        if i in judged or not INTERPRETER.fullmatch(word) or not runs_a_script(words, i):
            continue
        why = f"{word} instead of python" if word != "python" else "python without `uv run --no-project` before it"
        python.append((line_of(i), why))
    return python + uv


def segments(line):
    """The line's shell commands, each with its offset in the line. A backtick always ends one; ; | & && || ( )
    end one only outside single and double quotes. Quotes start afresh after each backtick, so an apostrophe in
    prose cannot run on past the next inline code span."""
    found, start, quote, i = [], 0, None, 0
    while i < len(line):
        c = line[i]
        if c == "`":
            found.append((line[start:i], start))
            start, quote, i = i + 1, None, i + 1
            continue
        if quote == '"' and c == "\\":
            i += 2   # an escaped character inside double quotes, such as \", stays inside them
            continue
        if quote:
            quote = None if c == quote else quote
        elif c in "'\"":
            quote = c
        else:
            boundary = BOUNDARY.match(line, i)
            if boundary:
                found.append((line[start:i], start))
                i = start = boundary.end()
                continue
        i += 1
    found.append((line[start:], start))
    return found


def problems(text):
    """Each physical line, numbered from 1, that gives a Python command in another form, with what is wrong."""
    found = []
    for line, starts in logical_lines(text):
        for segment, offset in segments(line):
            words = tokens(segment, offset)
            found += judge([w for w, _ in words], lambda i: line_at(starts, words[i][1]))
    return found


def page_text(page):
    """An HTML page's text line by line, tags removed and entities decoded. A decoded character that splitlines
    reads as a line break becomes a space, so the page's line numbers stay the same."""
    return "\n".join(" ".join(html.unescape(re.sub(r"<[^<>]*>", "", line)).splitlines())
                     for line in page.splitlines())


def tracked_files():
    listing = subprocess.run(["git", "ls-files", "-z", "--", *(f"skills/data/{s}" for s in SKILLS)], cwd=REPO,
                             stdin=subprocess.DEVNULL, capture_output=True, check=True)
    return [REPO / name for name in listing.stdout.decode().split("\0") if name]


class RunCommands(unittest.TestCase):
    def test_every_data_skill_command_uses_the_one_form(self):
        files = [p for p in tracked_files() if p.suffix in TEXT]
        self.assertTrue(files, "no data skill files found")
        report = []
        for p in files:
            text = p.read_text(encoding="utf-8")
            text = page_text(text) if p.suffix == ".html" else text
            report += [f"{p.relative_to(REPO)}:{n}: {why}" for n, why in problems(text)]
        self.assertEqual(report, [], "\n" + "\n".join(report))

    def test_standalone_toml_commands_select_python_with_tomllib(self):
        for tail in ("scripts/replay.py uses.toml", "compare_routes.py", "-m unittest test_views test_terms"):
            command = "uv run --no-project --with rdflib "
            self.assertEqual(problems(command + "python " + tail), [(1, 'TOML command needs --python=">=3.11"')])
            self.assertEqual(problems(command + '--python=">=3.11" python ' + tail), [])
        html = """Run the contract's <code>uv run --no-project --python="&gt;=3.11" python replay.py x</code>."""
        self.assertEqual(problems(page_text(html)), [])
        self.assertTrue(problems(page_text(html.replace(' --python="&gt;=3.11"', ''))))

    def test_the_one_form_passes(self):
        for line in ("uv run --no-project --with rdflib python scripts/check_taxonomy.py x.ttl",
                     "`uv run --no-project python -m unittest test_docs`",
                     "uv run -q --no-project --with pyoxigraph --with x==1.2 python rdfstore.py pack",
                     "  uv run --no-project python - <<'PY'",
                     "#!/usr/bin/env python3",
                     "the interpreter is python on Windows",
                     "`uv run` alone, named in prose",
                     "Use `python3` on Windows",
                     "Use `python` on Windows",
                     "python is the name uv gives the interpreter",
                     "uv run --no-project --with 'uvloop; platform_system != \"Windows\"' python x.py",
                     'uv run --no-project --with "a|b & c (d)" python x.py',
                     'uv run --no-project --with "pkg\\"; python y.py" python x.py',
                     "~/.local/bin/uv run --no-project python x.py",
                     "/usr/bin/uv run --no-project --with rdflib python -m unittest test_x",
                     "C:/Users/me/.local/bin/uv.exe run --no-project python x.py",
                     "uv run --no-project python - <<'PY'",
                     "uv run --no-project python <<'PY'",
                     "python --version",
                     "uv run --no-project python<x.py",
                     "uv run --no-project python main.py /usr/bin/env python helper.py",
                     "run each with `uv run --no-project --with rdflib`",
                     'self.assertIn(pin, line) if "uv run" in line else None'):
            self.assertEqual(problems(line), [], line)

    def test_each_allowed_spelling_passes(self):
        for text in ("uv run --no-project --with=rdflib python x.py",
                     'uv run --no-project --python ">=3.11" --with rdflib python x.py',
                     'uv run --no-project --python=">=3.11" python x.py',
                     "uv run -p 3.12 --no-project python x.py",
                     "uv run --no-project -q python x.py",
                     "uv run --quiet --no-project python x.py",
                     "uv run --with rdflib --no-project python x.py",
                     "uv run --no-project -- python x.py",
                     "uv run --no-project --with rdflib -- python -m unittest test_x",
                     "uv run\t--no-project\t--with rdflib\tpython\tx.py",
                     "uv run --no-project python -B x.py",
                     "uv run --no-project python -X utf8 -m unittest test_x",
                     "uv run --no-project python -P -m unittest test_x",
                     "uv run --no-project -w rdflib python x.py",
                     "NAME=value uv run --no-project python x.py",
                     "[ -n x ] || uv run --no-project --with pyyaml python x.py \"${a[@]}\"",
                     "uv run --no-project \\\n  --with rdflib \\\n  python scripts/x.py \\\n  --config c.json"):
            self.assertEqual(problems(text), [], text)

    def test_each_other_form_fails(self):
        for line, why in (("python3 check_docs.py --releases r", "python3 instead of python"),
                          ("uv run --no-project --with rdflib python3 build.py", "python3 instead of python"),
                          ("curl -s url | python3 -c 'print(1)'", "python3 instead of python"),
                          ("python -m pytest tests/", "python without `uv run --no-project` before it"),
                          ("run `python scripts/x.py`", "python without `uv run --no-project` before it"),
                          ("uv run --with rdflib python x.py", "uv run without --no-project"),
                          ("uv run --with=rdflib python x.py", "uv run without --no-project"),
                          ("uv run -q python x.py", "uv run without --no-project"),
                          ("python3.11 scripts/x.py", "python3.11 instead of python"),
                          ("python3.12 -m pytest", "python3.12 instead of python"),
                          ("uv run --no-project python3.11 scripts/x.py", "python3.11 instead of python"),
                          ("python -B scripts/x.py", "python without `uv run --no-project` before it"),
                          ("python -O -m unittest", "python without `uv run --no-project` before it"),
                          ("python -X utf8 scripts/x.py", "python without `uv run --no-project` before it"),
                          ("python3 -X utf8 scripts/x.py", "python3 instead of python"),
                          ("python\tscripts/x.py", "python without `uv run --no-project` before it"),
                          ("python - <<'PY'", "python without `uv run --no-project` before it"),
                          ("python3 < x.py", "python3 instead of python"),
                          ("python3<x.py", "python3 instead of python"),
                          ("python<<'PY'", "python without `uv run --no-project` before it"),
                          ("sudo python3 < x.py", "python3 instead of python"),
                          ("python3 <<'PY'", "python3 instead of python"),
                          ("python -B <<PY", "python without `uv run --no-project` before it"),
                          ("python3 -c'print(1)'", "python3 instead of python"),
                          ('python3 -c"print(1)"', "python3 instead of python"),
                          ("python3 -munittest test_x", "python3 instead of python"),
                          ("python -B -munittest", "python without `uv run --no-project` before it"),
                          ("~/.local/bin/uv run --with rdflib python x.py", "uv run without --no-project"),
                          ("python -P scripts/x.py", "python without `uv run --no-project` before it"),
                          ("python -P -m unittest", "python without `uv run --no-project` before it"),
                          ("uv run --no-project --with=rdflib; python x.py",
                           "python without `uv run --no-project` before it"),
                          ("uv run --no-project --with rdflib|python x.py",
                           "python without `uv run --no-project` before it"),
                          ("uv run --python --no-project python x.py", "uv run without --no-project"),
                          ("uv run -p --no-project python x.py", "uv run without --no-project"),
                          ("uv run --no-project --python 3.12 python3 x.py", "python3 instead of python"),
                          ('uv run --no-project --python=">=3.11" python3 x.py', "python3 instead of python"),
                          ("uv run --with --no-project python x.py", "uv run without --no-project"),
                          ("uv run --with --no-project python x.py",
                           "python without `uv run --no-project` before it"),
                          ("run them with `uv run --with rdflib`", "uv run without --no-project"),
                          ("uv run --no-project --with pytest pytest -q tests/", "uv run runs pytest, not python"),
                          ("NAME=value python x.py", "python without `uv run --no-project` before it"),
                          ("x=$(python3 -c 'print(1)')", "python3 instead of python")):
            self.assertIn(why, [w for _, w in problems(line)], line)

    def test_an_html_page_is_read_as_its_text(self):
        page = '<p>Run:</p>\n<pre><code class="lang-sh">uv run --no-project --with rdflib python x.py &amp;&amp; \\\n' \
               '  python3 y.py &lt;files&gt;</code></pre>\n'
        self.assertEqual(problems(page_text(page)), [(3, "python3 instead of python")])

    def test_a_line_break_entity_keeps_the_page_lines(self):
        page = "<p>one&#10;two&NewLine;three</p>\n<pre>python3 x.py</pre>\n"
        self.assertEqual(problems(page_text(page)), [(2, "python3 instead of python")])
        for entity in ("&#13;", "&#11;", "&#12;", "&#28;", "&#29;", "&#30;", "&#133;", "&#8232;", "&#8233;"):
            page = f"<p>ok {entity} still</p>\npython3 x.py\n"
            self.assertEqual(problems(page_text(page)), [(2, "python3 instead of python")], entity)

    def test_a_redirection_keeps_the_line_of_a_continued_command(self):
        self.assertEqual(problems("uv run --no-project \\\n  python3<x.py"), [(2, "python3 instead of python")])

    def test_a_continued_command_is_read_whole_and_reported_on_its_own_line(self):
        text = "intro\nuv run --with rdflib \\\n  python scripts/x.py \\\n  --config c.json\nafter\n"
        self.assertEqual(problems(text), [(3, "python without `uv run --no-project` before it"),
                                          (2, "uv run without --no-project")])
        text = "intro\n\nuv run --no-project \\\n  --with rdflib \\\n  python3 scripts/x.py\n"
        self.assertEqual(problems(text), [(5, "python3 instead of python")])
        self.assertEqual(problems("uv run --no-project \\\n  python3 x.py \\"), [(2, "python3 instead of python")])


if __name__ == "__main__":
    unittest.main()
