import pytest

from report import BidRecord, full_report, is_bluff, make_report, spoken_report
from rules import Bid, Card

J, Q, K, A = 11, 12, 13, 14
CARDS = [Card(K, "spades"), Card(9, "hearts"), Card(4, "diamonds")]
HONEST = Bid("pair", K)
BLUFF = Bid("pair", 7)
NOT_ENOUGH = "Not enough bids to compare your pauses. Play again."


def honest(pause):
    return BidRecord(HONEST, CARDS, pause, caught=False)


def bluff(pause, caught=False):
    return BidRecord(BLUFF, CARDS, pause, caught)


def opening(bid, pause):
    return BidRecord(bid, CARDS, pause, caught=False, opening=True)


# --- bluff or honest ---

ACE_HAND = [Card(A, "hearts"), Card(9, "hearts"), Card(7, "clubs"), Card(6, "spades"), Card(4, "hearts")]
KING_HAND = [Card(K, "clubs"), Card(10, "spades"), Card(7, "hearts"), Card(7, "clubs"), Card(5, "diamonds")]


@pytest.mark.parametrize("cards, bid, bluff", [
    (ACE_HAND, Bid("high_card", K), True),  # the first three are real bids from Raghav
    (ACE_HAND, Bid("flush", A, suit="hearts"), False),
    (KING_HAND, Bid("two_pair", 9, 7), False),
    (ACE_HAND, Bid("pair", 9), False),
    (ACE_HAND, Bid("three_of_a_kind", K), True),
    (ACE_HAND, Bid("four_of_a_kind", 4), False),
    (KING_HAND, Bid("two_pair", 9, 8), True),
    (KING_HAND, Bid("full_house", 7, 2), False),  # only the three
    (KING_HAND, Bid("full_house", 2, 7), False),  # only the pair
    (KING_HAND, Bid("straight", 10), False),
    (ACE_HAND, Bid("straight", 10), True),  # 9, 7 and 6 are in the straight, but the 10 was named
    (ACE_HAND, Bid("flush", A, suit="spades"), True),  # the right rank, the wrong suit
    (ACE_HAND, Bid("flush", K, suit="hearts"), True),  # the right suit, the wrong rank
    (ACE_HAND, Bid("straight_flush", 9, suit="hearts"), False),
    (ACE_HAND, Bid("straight_flush", 9, suit="clubs"), True),
])
def test_bluff_means_i_hold_none_of_the_cards_i_named(cards, bid, bluff):
    assert is_bluff(BidRecord(bid, cards, 1.0, caught=False)) is bluff


# --- counting ---


def test_counts_bids_bluffs_and_caught_bluffs():
    report = make_report([honest(1.0), bluff(2.0, caught=True), bluff(3.0)])
    assert (report.bids, report.bluffs, report.caught) == (3, 2, 1)


def test_honest_bid_that_was_called_is_not_a_caught_bluff():
    assert make_report([BidRecord(HONEST, CARDS, 1.0, caught=True)]).caught == 0


def test_pause_is_the_median_so_one_long_pause_does_not_change_it():
    report = make_report([honest(1.0), honest(1.2), honest(30.0), bluff(2.0), bluff(2.4), bluff(2.2)])
    assert report.honest_pause == 1.2
    assert report.bluff_pause == 2.2


def test_bid_without_a_pause_is_counted_but_is_not_in_the_pause_numbers():
    report = make_report([honest(1.0)] * 3 + [bluff(2.0)] * 3 + [bluff(None), honest(None)])
    assert (report.bids, report.bluffs) == (8, 4)
    assert (report.honest_count, report.bluff_count) == (3, 3)


def test_opening_bid_is_counted_but_its_pause_is_left_out():
    """The player is also looking at new cards, so that pause is not fair."""
    report = make_report([honest(1.0)] * 3 + [bluff(2.0)] * 3 + [opening(HONEST, 60.0), opening(BLUFF, 90.0)])
    assert (report.bids, report.bluffs) == (8, 4)
    assert (report.honest_pause, report.bluff_pause) == (1.0, 2.0)
    assert report.longest.pause == 2.0


# --- too few bids ---


@pytest.mark.parametrize("records", [
    [],
    [honest(1.0)] * 10 + [bluff(3.0)] * 2,
    [honest(1.0)] * 2 + [bluff(3.0)] * 10,
    [honest(1.0)] * 3 + [bluff(3.0)] * 2 + [bluff(None)],  # three bluffs, but only two pauses
    [honest(1.0)] * 3 + [bluff(3.0)] * 2 + [opening(BLUFF, 3.0)],
])
def test_too_few_bids_show_the_counts_but_no_pause(records):
    report = make_report(records)
    for text in (spoken_report(report), full_report(report)):
        assert NOT_ENOUGH in text
        assert "pause before" not in text and "middle pause was" not in text
    assert f"Bids: {len(records)}" in full_report(report)
    assert f"You bluffed {report.bluffs} times" in spoken_report(report)


def test_longest_pause_is_shown_even_with_too_few_bids():
    text = full_report(make_report([honest(1.0), bluff(4.2), opening(BLUFF, 60.0)]))
    assert text.splitlines()[4:6] == [NOT_ENOUGH, "Longest pause: 4.2 seconds, then pair of sevens (a bluff)"]


@pytest.mark.parametrize("records", [[], [bluff(None)], [opening(HONEST, 5.0)]])
def test_no_longest_pause_without_a_fair_pause(records):
    assert "Longest" not in full_report(make_report(records))


# --- the two texts ---

ENOUGH = [honest(1.6)] * 3 + [bluff(2.1, caught=True)] * 2 + [bluff(2.1), bluff(6.34)]


def test_spoken_report():
    assert spoken_report(make_report(ENOUGH)).splitlines() == [
        "You bluffed 4 times and I caught 2. "
        "Your middle pause was 2.1 seconds before bluffs and 1.6 before honest bids.",
        "That is only this session. It does not show when you are lying.",
    ]


def test_spoken_report_with_one_bluff():
    assert spoken_report(make_report([bluff(1.0)])).startswith("You bluffed 1 time and I caught 0. ")


def test_full_report():
    assert full_report(make_report(ENOUGH)).splitlines() == [
        "Tell report",
        "Bids: 7",
        "Bluffs: 4",
        "Bluffs caught: 2",
        "Middle pause before bluffs: 2.1 seconds (4 bids)",
        "Middle pause before honest bids: 1.6 seconds (3 bids)",
        "Longest pause: 6.3 seconds, then pair of sevens (a bluff)",
        "That is only this session. It does not show when you are lying.",
    ]


def test_longest_pause_may_be_before_an_honest_bid():
    text = full_report(make_report(ENOUGH + [honest(9.0)]))
    assert "Longest pause: 9.0 seconds, then pair of kings (honest)" in text


@pytest.mark.parametrize("records", [[], ENOUGH])
def test_report_never_says_that_it_finds_lies(records):
    report = make_report(records)
    for text in (spoken_report(report), full_report(report)):
        assert "detects lies" not in text.lower()
        assert "your tell" not in text.lower()
