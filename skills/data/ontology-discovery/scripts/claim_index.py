#!/usr/bin/env python3
"""Write a project's index of claims from the report of a trace, so that no sentence about the claims is kept by hand.
Nothing here approves anything.

    uv run --no-project --python=">=3.11" python claim_index.py --packets PACKETS.json
    uv run --no-project --python=">=3.11" python claim_index.py --packets PACKETS.json --write INDEX.md
    uv run --no-project --python=">=3.11" python claim_index.py --packets PACKETS.json --check INDEX.md

PACKETS is the report that trace_claim.py writes with --claims (ontology-traces/1). Trace every claim of the project
first, to a new report each time: the index is as current as that report, and as complete as the claims it was given.

The index is Markdown. It gives:
  - the number of claims with each disposition, and which they are;
  - each claim with its disposition, who marked it, the sources it cites, and whether it has an exception or contrary
    evidence, a passage that is withheld, or one that is not verified;
  - each source with the claims that cite it, and the claims that cite it as contrary evidence. For a PDF and a
    PowerPoint file it gives the pages or slides that hold a cited passage. The file's chapters are not in the report.
A compiled copy also names its original. A withheld passage names no source, here as in the packet. A mark that is not
for what the packet shows is given as out of date.

Without an option the index is printed. --write writes it to a new file, or over an earlier index that this tool wrote.
--check compares a file with the index and writes nothing; line ends do not count.

Exit codes: 0 done, or the file is the current index; 1 the file is not the current index; 2 invalid input, a file that
cannot be read or written, or one that this tool did not write: nothing is replaced.
"""
import json
import os
import re
import sys
import tempfile
from pathlib import Path

if str(Path(__file__).parent) not in sys.path:     # also when this file is run or loaded by its path
    sys.path.insert(0, str(Path(__file__).parent))
import trace_claim as tc  # noqa: E402

FIRST = "<!-- Written by claim_index.py from the claim files. Do not edit it: write it again. -->"
LIMIT = 256 << 20
PAGE = re.compile(r"(page|slide) (\d+)\b")


def plain(text):
    """A text as one line of Markdown that shows its characters as they are."""
    return re.sub(r"([\\`*_\[\]<>|&#~])", r"\\\1", tc.visible(" ".join(text.split())))


def listed(ids):
    return ", ".join(ids) or "none"


def spans(numbers):
    """1, 2, 3, 7 as "1-3, 7"."""
    out = []
    for n in sorted(numbers):
        if out and n == out[-1][1] + 1:
            out[-1][1] = n
        else:
            out.append([n, n])
    return ", ".join(str(a) if a == b else f"{a}-{b}" for a, b in out)


def table(head, rows):
    return ["| " + " | ".join(head) + " |", "|" + " --- |" * len(head), *("| " + " | ".join(r) + " |" for r in rows)]


def index(packets):
    """The lines of the index."""
    by, rows, sources = {d: [] for d in tc.DISPOSITIONS}, [], {}
    for packet in packets:
        claim, passages = packet["claim"], tc.passages(packet)
        cid, mark = claim["id"], claim.get("mark")
        by[claim["disposition"]].append(cid)
        cited = {}
        for where, item in passages:
            if item["status"] == "withheld":
                continue
            loc, against = item["locator"], where.startswith("contrary")
            source = sources.setdefault(loc["source"], {"for": {}, "against": {}, "places": {}})
            source |= {"title": loc["title"], "version": loc["version"], "from": item.get("compiled_from", {}).get("source")}
            source["against" if against else "for"][cid] = cited[loc["source"]] = True
            for place in loc.get("places", ()):
                found = PAGE.match(place)
                if found:
                    source["places"].setdefault(found[1], set()).add(int(found[2]))
        bad = sum(item["status"] not in ("verified", "withheld") for _, item in passages)
        rows.append([cid, claim["disposition"],
                     plain(mark["by"]) + f", {mark['date']}" + ("" if mark["current"] else " (out of date)") if mark else "nobody",
                     listed(cited), "yes" if packet["exception"] else "no", str(len(packet["contrary"])),
                     str(packet["withheld"]), str(bad)])
    out = [FIRST, "# Claims", "", f"{len(packets)} claim{'s' * (len(packets) != 1)}. This index approves none of them.", "",
           "## By disposition", "", *table(["Disposition", "Claims", "Which"], [[d, str(len(ids)), listed(ids)] for d, ids in by.items()]),
           "", "## Each claim", "",
           *table(["Claim", "Disposition", "Marked by", "Sources", "Exception", "Contrary passages", "Withheld passages",
                   "Passages not verified"], rows), "", "## By source", ""]
    if not sources:
        return [*out, "No passage of a source is shown."]
    return out + table(["Source", "Title", "Version", "Cited by", "Cited as contrary evidence by", "Pages or slides cited"], [
        [sid + (f" (a copy of {s['from']})" if s["from"] else ""), plain(s["title"]), plain(s["version"]), listed(s["for"]),
         listed(s["against"]), "; ".join(f"{kind}s {spans(n)}" for kind, n in s["places"].items()) or "-"]
        for sid, s in sorted(sources.items())])


def read(path, what):
    try:
        return tc.read_regular(path, LIMIT).decode("utf-8")
    except (OSError, ValueError):
        raise tc.Invalid(f"the {what} cannot be read") from None


def read_packets(path):
    try:
        report = json.loads(read(path, "report of the trace"))
        if report["report"] != tc.PACKETS_VERSION:
            raise ValueError
        return index(report["claims"])
    except (ValueError, KeyError, TypeError, AttributeError, RecursionError):
        raise tc.Invalid("the report is not one that trace_claim.py writes with --claims") from None


def write(path, text):
    """Replace an index of this tool, or make a new file. A failed write leaves the earlier index as it was."""
    if os.path.lexists(path) and not read(path, "index").startswith(FIRST):
        raise tc.Invalid("the file to write exists and is not an index that this tool wrote; nothing is replaced")
    made = None
    try:
        with tempfile.NamedTemporaryFile("wb", dir=os.path.dirname(os.path.abspath(path)), delete=False) as f:
            made = f.name
            f.write(text.encode("utf-8"))
        os.chmod(made, 0o644)
        os.replace(made, path)
    except OSError:
        if made and os.path.exists(made):
            os.unlink(made)
        raise tc.Invalid("the index cannot be written; nothing is replaced") from None


class Arguments(tc.Arguments):
    needs = "--packets with one path, and at most one of --write and --check with one path"


def main(argv=None):
    parser = Arguments(description=__doc__.splitlines()[0])
    parser.add_argument("--packets", required=True)
    which = parser.add_mutually_exclusive_group()
    which.add_argument("--write")
    which.add_argument("--check")
    for stream in (sys.stdout, sys.stderr):   # the same bytes on every host
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="backslashreplace")
    args = parser.parse_args(argv)
    try:
        lines = read_packets(args.packets)
        text = "".join(line + "\n" for line in lines)
        if args.write:
            write(args.write, text)
            print("the index is written")
        elif args.check:
            if tc.split_lines(read(args.check, "index")) != lines:
                print("OUT OF DATE: the file is not the index of these claims; write it again with --write")
                return 1
            print("the index is current")
        else:
            sys.stdout.write(text)
    except tc.Invalid as exc:
        print(f"ERROR {tc.visible(str(exc))}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
