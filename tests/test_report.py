import pytest

from report import BidRecord, full_report, is_bluff, make_report, spoken_report
from rules import Bid, Card

K = 13
CARDS = [Card(K, "spades"), Card(9, "hearts"), Card(4, "diamonds")]
HONEST = Bid("pair", K)
BLUFF = Bid("pair", 7)


def honest(pause):
    return BidRecord(HONEST, CARDS, pause, caught=False)


def bluff(pause, caught=False):
    return BidRecord(BLUFF, CARDS, pause, caught)


def opening(bid, pause):
    return BidRecord(bid, CARDS, pause, caught=False, opening=True)


# --- bluff or honest ---


@pytest.mark.parametrize("bid, expected", [
    (Bid("pair", K), False),
    (Bid("pair", 7), True),
    (Bid("two_pair", 10, 4), False),  # one card helps, so it is honest
    (Bid("flush", 12, suit="spades"), True),  # the king of spades is too high to help
    (Bid("flush", 12, suit="hearts"), False),
])
def test_bluff_means_none_of_my_cards_help(bid, expected):
    assert is_bluff(BidRecord(bid, CARDS, 1.0, caught=False)) is expected


# --- counting ---


def test_counts_bids_bluffs_and_caught_bluffs():
    report = make_report([honest(1.0), bluff(2.0, caught=True), bluff(3.0)])
    assert report.bids == 3
    assert report.bluffs == 2
    assert report.caught == 1


def test_honest_bid_that_was_called_is_not_a_caught_bluff():
    report = make_report([BidRecord(HONEST, CARDS, 1.0, caught=True)])
    assert report.caught == 0


def test_pause_is_the_median_so_one_long_pause_does_not_change_it():
    records = [honest(1.0), honest(1.2), honest(30.0), bluff(2.0), bluff(2.4), bluff(2.2)]
    report = make_report(records)
    assert report.honest_pause == 1.2
    assert report.bluff_pause == 2.2


# --- never invent a pattern ---


@pytest.mark.parametrize("records", [
    [],
    [honest(1.0)] * 10 + [bluff(3.0)] * 2,
    [honest(1.0)] * 2 + [bluff(3.0)] * 10,
])
def test_no_pauses_until_three_bluffs_and_three_honest_bids(records):
    report = make_report(records)
    assert report.honest_pause is None
    assert report.bluff_pause is None
    for text in (spoken_report(report), full_report(report)):
        assert "not enough bids to tell, play again" in text.lower()
        assert "longer" not in text


@pytest.mark.parametrize("honest_pause, bluff_pause, expected", [
    (1.0, 2.0, "You paused longer before a bluff"),
    (2.0, 1.0, "You paused longer before an honest bid"),
    (1.0, 1.0, "You paused about the same"),
    (1.01, 1.04, "You paused about the same"),  # both are shown as 1.0 seconds
])
def test_says_which_pause_was_longer(honest_pause, bluff_pause, expected):
    report = make_report([honest(honest_pause)] * 3 + [bluff(bluff_pause)] * 3)
    assert expected in spoken_report(report)
    assert expected in full_report(report)


# --- opening bids: the human is also looking at new cards, so the pause is not fair ---


def test_opening_bid_is_counted_but_its_pause_is_left_out():
    records = [honest(1.0)] * 3 + [bluff(2.0)] * 3
    records += [opening(HONEST, 60.0)] * 5 + [opening(BLUFF, 90.0)] * 5
    report = make_report(records)
    assert report.bids == 16
    assert report.bluffs == 8
    assert report.honest_pause == 1.0
    assert report.bluff_pause == 2.0


def test_opening_bids_do_not_help_to_reach_three_bids():
    report = make_report([honest(1.0)] * 3 + [bluff(2.0)] * 2 + [opening(BLUFF, 2.0)])
    assert report.bluffs == 3
    assert report.bluff_pause is None


def test_bid_without_a_measured_pause_is_counted_but_not_compared():
    report = make_report([honest(1.0)] * 3 + [bluff(2.0)] * 2 + [bluff(None)])
    assert report.bluffs == 3
    assert report.bluff_pause is None


# --- the two texts ---

ENOUGH = [honest(1.0)] * 3 + [bluff(2.0, caught=True)] * 3


@pytest.mark.parametrize("records", [[], ENOUGH])
def test_spoken_report_has_two_lines(records):
    assert len(spoken_report(make_report(records)).splitlines()) == 2


@pytest.mark.parametrize("records", [[], ENOUGH])
def test_full_report_says_it_proves_nothing(records):
    text = full_report(make_report(records))
    assert "only this session" in text
    assert "does not prove anything" in text


def test_full_report_shows_every_number():
    text = full_report(make_report(ENOUGH))
    assert "Bids: 6" in text
    assert "Bluffs: 3" in text
    assert "Bluffs caught: 3" in text
    assert "Middle pause before a bluff: 2.0 seconds" in text
    assert "Middle pause before an honest bid: 1.0 seconds" in text
