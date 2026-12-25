"""The pure part of an answer-set check: compare one cell, pair expected rows with observed rows, choose the verdict.

It reads no RDF. check_answer.py reads the terms, builds the cells and calls these functions. A term is
(lexical form, kind) as check_answer.py builds it; an observed cell is None where the variable is unbound.
"""
from decimal import Decimal, InvalidOperation
from fractions import Fraction
from typing import Callable, Optional

Term = tuple[str, str]
Row = list[Optional[Term]]


def within(expected: str, observed: str, tolerance: Fraction) -> Optional[bool]:
    """Whether two numeric lexical forms differ by at most the tolerance, in exact rational arithmetic.

    A value that is not finite matches only the same value: NaN matches NaN, whatever case rdflib writes it in, and
    an infinity matches the infinity of the same sign. None when either form is not a number. Exact arithmetic keeps
    the boundary exact: 10.005 against 10.00 within 0.005 passes, where binary floating point can round either way.
    """
    try:
        e, o = Decimal(expected), Decimal(observed)
    except InvalidOperation:
        return None
    if not (e.is_finite() and o.is_finite()):
        return (e.is_nan() and o.is_nan()) or (e.is_infinite() and e == o)
    return abs(Fraction(o) - Fraction(e)) <= tolerance


def cell_diagnostic(expected: Term, observed: Optional[Term], tolerance: Optional[Fraction],
                    unit: bool) -> Optional[str]:
    """None when the observed cell satisfies the expected one, else the diagnostic for the difference.

    Without a tolerance, cells compare as RDF terms. With one, the datatype must be the same and the values within
    the tolerance. A difference in a unit column is a wrong unit, whatever kind of difference it is.
    """
    if observed is None:
        return "unbound"
    if tolerance is None or observed[1] != expected[1]:
        if observed == expected:
            return None
        verdict = "wrong-datatype" if tolerance is not None or observed[0] == expected[0] else "wrong-value"
    else:
        close = within(expected[0], observed[0], tolerance)
        if close is None:
            verdict = None if observed == expected else "wrong-value"
        else:
            verdict = None if close else "outside-tolerance"
    return "wrong-unit" if unit and verdict else verdict


def match(n_expected: int, accepts: list[list[int]]) -> dict[int, int]:
    """A maximum one-to-one pairing of expected rows with observed rows: {observed index: expected index}.

    accepts[i] lists the observed rows that expected row i accepts. A tolerance makes acceptance non-transitive, so
    pairing each expected row with its first acceptable row can strand a later one; this searches for an augmenting
    path from each expected row instead (Kuhn's algorithm, breadth first, without recursion).
    """
    owner: dict[int, int] = {}       # observed -> expected
    partner: dict[int, int] = {}     # expected -> observed
    for start in range(n_expected):
        reached_from: dict[int, int] = {}   # observed -> the expected row that reached it
        frontier, seen, free = [start], {start}, None
        while frontier and free is None:
            following = []
            for i in frontier:
                for j in accepts[i]:
                    if j in reached_from:
                        continue
                    reached_from[j] = i
                    if j not in owner:
                        free = j
                        break
                    if owner[j] not in seen:
                        seen.add(owner[j])
                        following.append(owner[j])
                if free is not None:
                    break
            frontier = following
        j = free
        while j is not None:   # flip the path: each expected row on it takes the observed row it reached
            i = reached_from[j]
            previous = partner.get(i)
            owner[j], partner[i] = i, j
            j = previous
    return owner


Cells = Callable[[Row, Row], list[tuple[int, Optional[str]]]]


def judge_set(expected: list[Row], observed: list[Row], cells: Cells,
              ordered: bool) -> tuple[str, Optional[str], dict]:
    """The verdict for one multiset contract: (status, diagnostic, detail).

    cells(expected_row, observed_row) gives (column, diagnostic or None) for each column, in the order the columns
    are checked. detail names the rows (0-based) and the column the diagnostic is about. The diagnostics, in the
    order they are chosen: missing (no rows), unbound, duplicate (an observed row repeats an expected row that is
    already paired), the first difference between the first unpaired expected row and the unpaired observed row
    most like it, missing-row, unexpected-row, and wrong-order when every row pairs but not in the listed order.
    """
    def first_difference(e, o):
        return next(((c, d) for c, d in cells(e, o) if d is not None), None)

    if expected and not observed:
        return "fail", "missing", {"expected_row": 0}
    for j, row in enumerate(observed):
        for c, cell in enumerate(row):
            if cell is None:
                return "fail", "unbound", {"observed_row": j, "column": c}
    accepts = [[j for j, o in enumerate(observed) if first_difference(e, o) is None] for e in expected]
    owner = match(len(expected), accepts)
    paired = set(owner.values())
    lost = [i for i in range(len(expected)) if i not in paired]
    extra = [j for j in range(len(observed)) if j not in owner]
    if not lost and not extra:
        if ordered:
            for k, (e, o) in enumerate(zip(expected, observed)):
                if first_difference(e, o) is not None:
                    return "fail", "wrong-order", {"expected_row": k, "observed_row": k}
        return "pass", None, {}
    for j in extra:
        repeated = next((i for i in range(len(expected)) if j in accepts[i]), None)
        if repeated is not None:
            return "fail", "duplicate", {"expected_row": repeated, "observed_row": j}
    if lost and extra:
        i = lost[0]
        j = max(extra, key=lambda j: (sum(d is None for _, d in cells(expected[i], observed[j])), -j))
        column, diagnostic = first_difference(expected[i], observed[j])
        return "fail", diagnostic, {"expected_row": i, "observed_row": j, "column": column}
    if lost:
        return "fail", "missing-row", {"expected_row": lost[0]}
    return "fail", "unexpected-row", {"observed_row": extra[0]}
