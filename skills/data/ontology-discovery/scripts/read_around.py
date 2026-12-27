#!/usr/bin/env python3
"""Print the text around each passage that a claim cites, so that a drafter or a reviewer reads the same context. It reads
the files, writes none, and judges nothing.

    uv run --no-project --python=">=3.11" python read_around.py --sources SOURCES.toml --claims PATH [PATH ...]
    a PDF source also needs: --with pypdf==7.4.2

SOURCES and the claims are those of trace_claim.py. For each claim it prints the statement, the inference and the
exception, then each passage with its status and these lines of its source:
  - the ten lines before the passage, the passage (marked >) and the fifteen lines after it;
  - in a text file, the headings above it (lines that start with #) and the first paragraph of its section;
  - in a table, the first row, the whole row, and the paragraph under the table. A table is one in a Word or PowerPoint
    file, or lines of a text file that start with |.
Blank lines are not printed. What it cannot find is left to the reader: the headings and tables of a PDF, the headings of
a Word file, and the footnotes and endnotes that belong to the lines.

A line is not printed when it is restricted, repeats restricted text or a restricted name, or cannot be read. Then the
lines of that passage have no numbers, and a note says that some are missing but not which. A withheld passage prints
no line and no source. Nor do the lines around a passage print when the file is not the one recorded, the lines run past
its end or cannot be read, or a compiled copy differs from its original. A claim whose own words repeat restricted
material is refused, as in trace_claim.py.

Exit codes: 0 every line around every passage is printed; 1 some are not, and the output says for which passages; 2
invalid input: only the errors are printed.
"""
import re
import sys
from pathlib import Path

if str(Path(__file__).parent) not in sys.path:     # also when this file is run or loaded by its path
    sys.path.insert(0, str(Path(__file__).parent))
import extract as ex  # noqa: E402
import trace_claim as tc  # noqa: E402

BEFORE, AFTER = 10, 15
CELL = re.compile(r"(.*?table \d+), row (\d+), column \d+")
MISSING = ("  Some lines here are withheld or cannot be read, so these lines have no numbers. Write in open_points that not "
           "all of the text around the passage was read.")


class Lines:
    """A document as extract.repeating_lines reads it: line n, from 1, with its unreadable bytes as spaces."""

    def __init__(self, doc):
        self.line = lambda n: doc.loose[n - 1]


def hidden_lines(doc, source, names, runs):
    """The lines that may not be printed or cannot be read."""
    hidden = {n for n, line in enumerate(doc.lines, 1) if line is None or tc.overlaps((n, n), source["ranges"])}
    name_runs = {tuple(tc.words(name)) for _, name in names} - {()}
    for first, last in ex.permitted_runs(len(doc.lines), source["ranges"]):
        hidden |= ex.repeating_lines(Lines(doc), first, last, runs | name_runs, names)
    return hidden


def paragraph(lines, n):
    """The lines of the paragraph that starts at the first line with text from n on, at most AFTER lines."""
    while n <= len(lines) and lines[n - 1] is not None and not lines[n - 1].strip():
        n += 1
    out = []
    while n <= len(lines) and len(out) < AFTER and (lines[n - 1] is None or lines[n - 1].strip()):
        if out and lines[n - 1] is not None and ex.HEADING.match(lines[n - 1]):
            break
        out.append(n)
        n += 1
    return out


def section(lines, first):
    """The headings above a line, and the first paragraph under the nearest one."""
    out, level = [], 7
    for n in range(first, 0, -1):
        line = lines[n - 1]
        if line is not None and ex.HEADING.match(line):
            depth = len(line.strip()) - len(line.strip().lstrip("#"))
            if depth < level:
                out += [n] if out else [n, *paragraph(lines, n + 1)]
                level = depth
    return out


def tables(doc, first, last):
    """For each table that the passage touches: its first row, the rows of the passage and the paragraph under it."""
    out, lines = set(), doc.lines
    if not doc.places:
        for n in range(first, last + 1):
            if (lines[n - 1] or "").lstrip().startswith("|"):
                top = end = n
                while top > 1 and (lines[top - 2] or "").lstrip().startswith("|"):
                    top -= 1
                while end < len(lines) and (lines[end] or "").lstrip().startswith("|"):
                    end += 1
                out |= {top, n, *paragraph(lines, end + 1)}
        return out
    cells = {n: found.groups() for n, place in enumerate(doc.places, 1) if place and (found := CELL.match(place))}
    for table, row in {cells[n] for n in range(first, last + 1) if n in cells}:
        inside = [n for n, cell in cells.items() if cell[0] == table]
        top = min(int(cells[n][1]) for n in inside)
        out |= {n for n in inside if cells[n][1] in (row, str(top))}
        out.update(paragraph(lines, inside[-1] + 1))
    return out


def around(doc, first, last):
    """The numbers of the lines to print for a passage."""
    near = range(max(1, first - BEFORE), min(len(doc.lines), last + AFTER) + 1)
    headed = [] if doc.places else section(doc.lines, first)
    return sorted({*near, *headed, *tables(doc, first, last)})


def passage_text(where, item, doc, hidden, names, runs):
    """The printed lines of one passage, and whether all of them could be printed."""
    if item["status"] == "withheld":
        return [f"{where}: withheld; nothing is printed"], False
    first, last = item["locator"]["lines"]
    out = [f"{where}: {item['locator']['source']}, lines {first}-{last}, {item['status']}"]
    if item["status"] not in ("verified", "mismatch"):
        return [*out, f"  The text around it is not printed: {item['reason']}"], False
    wanted = around(doc, first, last)
    shown = [n for n in wanted if n not in hidden and doc.lines[n - 1].strip()]
    if tc.repeated(" ".join(doc.lines[n - 1] for n in shown), names, runs):    # words that meet once a line is left out
        return [*out, "  The text around it is not printed: a person with access must read it."], False
    whole = hidden.isdisjoint(wanted)
    previous = None
    for n in shown:
        place = doc.places[n - 1] if whole and doc.places else None
        if place and place != previous:
            out.append(f"         [{place}]")
        previous = place
        out.append(f"  {'>' if first <= n <= last else ' '} {f'{n:5}  ' if whole else ''}{doc.lines[n - 1]}")
    return (out if whole else [*out, MISSING]), whole


def run(sources_path, claim_paths):
    sources = tc.read_sources(sources_path)
    files, errors = tc.claim_files(claim_paths)
    claims = []
    for i, path in enumerate(files, 1):
        try:
            claims.append((i, tc.read_claim(path, sources)))
        except tc.Invalid as exc:
            errors.append(f"claim {i} of {len(files)}: {exc}")
    docs = {sid: tc.Document(s) for sid, s in sources.items()}
    names, runs = tc.restricted_material(sources, docs)
    out, complete, hidden = [], True, {}
    for i, claim in claims:
        try:
            packet = tc.examine(claim, sources, docs, names, runs)
        except tc.Invalid as exc:
            errors.append(f"claim {i} of {len(files)}: {exc}")
            continue
        out.append(f"CLAIM {claim['id']}: {claim['statement']}")
        if claim["inference"]:
            out.append(f"inference: {claim['inference']}")
        if claim["exception"]:
            out.append(f"exception: {claim['exception']['statement']}")
        for where, item in tc.passages(packet):
            sid = item["locator"]["source"] if "locator" in item else None
            if sid and sid not in hidden:
                hidden[sid] = hidden_lines(docs[sid], sources[sid], names, runs)
            lines, whole = passage_text(where, item, docs.get(sid), hidden.get(sid), names, runs)
            out += ["", *lines]
            complete = complete and whole
        out.append("")
    if errors:
        raise tc.Invalid("\n".join([*errors, "claims are counted in the order given, the files of a folder by name"]))
    text = "".join(tc.visible(line) + "\n" for line in out)
    tc.refuse_repeats("text", [text], names, runs)
    return (0 if complete else 1), text


class Arguments(tc.Arguments):
    needs = "--sources with one path and --claims with one or more"


def main(argv=None):
    parser = Arguments(description=__doc__.splitlines()[0])
    parser.add_argument("--sources", required=True)
    parser.add_argument("--claims", nargs="+", action="extend", required=True)
    for stream in (sys.stdout, sys.stderr):   # the same bytes on every host
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="backslashreplace")
    args = parser.parse_args(argv)
    try:
        code, text = run(args.sources, args.claims)
    except tc.Invalid as exc:
        for line in str(exc).split("\n"):
            print(f"ERROR {tc.visible(line)}", file=sys.stderr)
        return 2
    sys.stdout.write(text)
    return code


if __name__ == "__main__":
    sys.exit(main())
