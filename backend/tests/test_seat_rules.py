"""TC-01 to TC-04 and the D2 exception, without a database."""

from ticketing.seat_rules import check_selection, free_runs, suggest


def row(name: str, size: int, aisle_after: int | None = None):
    return [
        (f"{name}-{n}", n + (1 if aisle_after and n > aisle_after else 0))
        for n in range(1, size + 1)
    ]


def check(name, size, taken, selected, **kw):
    r = row(name, size)
    return check_selection(
        set(selected), [r], set(taken), 6, lambda: free_runs(r, set(taken)), **kw
    )


def summary(violations):
    return [(v.rule, v.seats) for v in violations]


def test_tc01_seven_seats():
    chosen = [f"C-{n}" for n in range(1, 8)]
    assert [v.rule for v in check("C", 12, [], chosen)] == ["MAX_SEATS"]


def test_tc02_leaves_one_alone():
    sold = ["C-1", "C-2", "C-3", "C-4"]
    assert summary(check("C", 12, sold, ["C-6", "C-7"])) == [("LONELY_SEAT", ["C-5"])]
    assert check("C", 12, sold, ["C-5", "C-6"]) == []


def test_tc03_both_listed():
    assert summary(check("D", 12, [], ["D-2", "D-3", "D-5"])) == [
        ("LONELY_SEAT", ["D-1"]),
        ("LONELY_SEAT", ["D-4"]),
    ]


def test_tc04_already_alone_is_bookable():
    assert check("F", 12, ["F-1", "F-3"], ["F-2"]) == []


def test_all_violations_come_together():
    chosen = [f"C-{n}" for n in range(2, 9)]
    assert summary(check("C", 12, [], chosen)) == [
        ("MAX_SEATS", sorted(chosen)),
        ("LONELY_SEAT", ["C-1"]),
    ]


def test_an_aisle_is_a_wall():
    r = row("AA", 8, aisle_after=4)
    # Without the aisle, taking 5 and 6 would be fine for 4; with it, 4 has 3 beside it. Taking
    # 1 to 3 leaves 4 against the aisle.
    assert check_selection({"AA-5", "AA-6"}, [r], set(), 6) == []
    assert summary(check_selection({"AA-1", "AA-2", "AA-3"}, [r], set(), 6)) == [
        ("LONELY_SEAT", ["AA-4"])
    ]


def test_d2_single_customer_may_split_the_last_pair():
    others = [f"E-{n}" for n in range(1, 11)]
    assert check("E", 12, others, ["E-11"]) == []


def test_d2_but_not_while_another_single_seat_is_possible():
    # 11-12 is a pair, 1-3 is a run of three: a single customer can take E-1 or E-3.
    taken = [f"E-{n}" for n in range(4, 11)]
    assert summary(check("E", 12, taken, ["E-11"])) == [("LONELY_SEAT", ["E-12"])]


def test_d2_never_helps_a_group():
    taken = [f"E-{n}" for n in range(1, 10)]  # three seats left, two wanted
    assert summary(check("E", 12, taken, ["E-10", "E-11"])) == [("LONELY_SEAT", ["E-12"])]


def test_suggestion_is_central_and_legal():
    rows = [row("A", 10), row("B", 10)]
    assert suggest(rows, set(), 2, 6)[0] == ["A-5", "A-6"]
    best = suggest(rows, {"A-5", "A-6"}, 2, 6)[0]
    assert best == ["B-5", "B-6"]
