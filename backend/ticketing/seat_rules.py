"""Which selections are allowed. Pure functions, so the rules are easy to test and to reuse
for the hold, the live quote and the "find me seats" suggestion."""

from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass

MAX_SEATS = "MAX_SEATS"
LONELY_SEAT = "LONELY_SEAT"
SEAT_TAKEN = "SEAT_TAKEN"
UNKNOWN_SEAT = "UNKNOWN_SEAT"
NO_SEATS = "NO_SEATS"


@dataclass(frozen=True)
class Violation:
    rule: str
    seats: list[str]
    message: str


# One physical row: (label, position), ordered by position. A gap in positions is a wall.
Row = Sequence[tuple[str, int]]


def free_runs(row: Row, occupied: set[str]) -> list[list[str]]:
    """Groups of neighbouring free seats. A lonely seat is a run of length one."""
    runs: list[list[str]] = []
    last: int | None = None
    for label, position in row:
        if label in occupied:
            last = None
            continue
        if last is not None and position == last + 1:
            runs[-1].append(label)
        else:
            runs.append([label])
        last = position
    return runs


def lonely(row: Row, occupied: set[str]) -> set[str]:
    return {run[0] for run in free_runs(row, occupied) if len(run) == 1}


def check_selection(
    selected: set[str],
    rows: Iterable[Row],
    taken: set[str],
    max_seats: int,
    section_runs: Callable[[], list[list[str]]] | None = None,
) -> list[Violation]:
    """All rule violations of `selected`, not just the first.

    rows: the rows that contain the selected seats.
    section_runs: free runs of the whole section, only asked for when a single seat was
        chosen and is about to be refused (decision D2).
    """
    found: list[Violation] = []
    if not selected:
        return [Violation(NO_SEATS, [], "Choose at least one seat.")]
    if len(selected) > max_seats:
        found.append(
            Violation(
                MAX_SEATS,
                sorted(selected),
                f"A booking can have at most {max_seats} seats. You chose {len(selected)}.",
            )
        )
    alone: list[str] = []
    for row in rows:
        new = lonely(row, taken | selected) - lonely(row, taken)
        alone += [label for label, _ in row if label in new]

    if alone and len(selected) == 1 and section_runs is not None:
        if only_pairs_left(section_runs()):
            alone = []
    found += [
        Violation(
            LONELY_SEAT,
            [label],
            f"Seat {label} would be left on its own. Add it, or move your seats by one.",
        )
        for label in alone
    ]
    return found


def only_pairs_left(runs: list[list[str]]) -> bool:
    """Decision D2. A single seat can always be sold from a run of one, or from the end of a
    run of three or more. So a single customer is stuck exactly when every free run in the
    section is a pair, and only then may they split one."""
    return bool(runs) and all(len(run) == 2 for run in runs)


def suggest(
    rows: Sequence[Row],
    taken: set[str],
    count: int,
    max_seats: int,
    section_runs: Callable[[], list[list[str]]] | None = None,
) -> list[list[str]]:
    """Seats side by side that pass every rule, best first: front row first, then centre."""
    options: list[tuple[float, list[str]]] = []
    for depth, row in enumerate(rows):
        if not row:
            continue
        where = dict(row)
        centre = (row[0][1] + row[-1][1]) / 2
        for run in free_runs(row, taken):
            for i in range(len(run) - count + 1):
                pick = run[i : i + count]
                if check_selection(set(pick), [row], taken, max_seats, section_runs):
                    continue
                offset = abs((where[pick[0]] + where[pick[-1]]) / 2 - centre)
                # One row further back costs as much as one and a half seats off centre.
                options.append((depth * 1.5 + offset, pick))
    options.sort(key=lambda o: o[0])
    return [pick for _, pick in options]
