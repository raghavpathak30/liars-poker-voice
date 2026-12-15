import random

import pytest

import bot
from bot import all_bids, chance, choose_move, deal_weight, random_deals
from rules import Bid, Card, is_higher, is_valid

J, Q, K, A = 11, 12, 13, 14


@pytest.fixture(autouse=True)
def same_random_numbers_every_run():
    random.seed(1)


@pytest.fixture
def never_bluff(monkeypatch):
    monkeypatch.setattr(bot, "BLUFF_RATE", 0)


@pytest.fixture
def always_bluff(monkeypatch):
    monkeypatch.setattr(bot, "BLUFF_RATE", 1)


TWO_KINGS = [Card(K, "spades"), Card(K, "hearts"), Card(4, "diamonds")]
LOW_CARDS = [Card(2, "spades"), Card(4, "hearts"), Card(7, "diamonds")]


# --- all the bids ---


def test_all_bids_are_valid_and_in_order():
    bids = all_bids()
    assert all(is_valid(bid) for bid in bids)
    assert len(bids) == len(set(bids))
    for lower, higher in zip(bids, bids[1:]):
        assert not is_higher(lower, higher)


def test_all_bids_has_every_bid():
    # 13 high cards, pairs, threes and fours. 78 two pairs (13 x 12 / 2).
    # 10 straights, 13 x 4 flushes, 13 x 12 full houses, 10 x 4 straight flushes.
    assert len(all_bids()) == 13 * 4 + 78 + 10 + 52 + 156 + 40


# --- dealing the unknown cards ---


def test_random_deals_never_use_my_own_cards():
    deals = random_deals(TWO_KINGS, 4)
    assert len(deals) == bot.DEALS
    for deal in deals:
        assert len(deal) == 4
        assert not set(deal) & set(TWO_KINGS)


# --- reading the human's bid ---


@pytest.mark.parametrize("deal, weight", [
    ([Card(9, "spades"), Card(8, "clubs")], 1),
    ([Card(K, "spades"), Card(8, "clubs")], 4),
    ([Card(K, "spades"), Card(K, "clubs")], 7),
    ([Card(K, "spades"), Card(K, "clubs"), Card(K, "hearts")], 7),
])
def test_deals_that_help_the_human_bid_count_more(deal, weight):
    assert deal_weight(deal, Bid("pair", K)) == weight


def test_every_deal_counts_once_before_the_human_bids():
    assert deal_weight([Card(K, "spades")], None) == 1


def test_chance_uses_the_weights():
    king, nine = [Card(K, "clubs")], [Card(9, "clubs")]
    mine = [Card(K, "spades"), Card(4, "hearts")]
    assert chance(Bid("pair", K), mine, [king, nine], [1, 1]) == 0.5
    assert chance(Bid("pair", K), mine, [king, nine], [4, 1]) == 0.8


# --- choosing a move ---


def test_opening_move_is_a_bid():
    assert isinstance(choose_move(LOW_CARDS, 3, []), Bid)


def test_raises_to_the_highest_bid_it_believes(never_bluff):
    # A pair of kings is certain here, so a lower bid would be too careful.
    move = choose_move(TWO_KINGS, 3, [])
    assert not is_higher(Bid("pair", K), move)


def test_every_raise_is_higher_than_the_last_bid():
    last = Bid("pair", 9)
    for _ in range(20):
        move = choose_move(TWO_KINGS, 3, [last])
        assert move is None or is_higher(move, last)


def test_calls_liar_on_a_very_unlikely_bid(never_bluff):
    assert choose_move(LOW_CARDS, 3, [Bid("four_of_a_kind", A)]) is None


def test_does_not_call_liar_on_a_bid_it_knows_is_true(never_bluff):
    assert choose_move(TWO_KINGS, 3, [Bid("pair", Q)]) is not None
    assert choose_move(TWO_KINGS, 3, [Bid("high_card", 5)]) is not None


def test_calls_liar_when_no_higher_bid_exists():
    best = Bid("straight_flush", A, suit="spades")
    assert choose_move(LOW_CARDS, 5, [best]) is None


def test_bluff_is_a_bid_that_is_20_to_50_percent_likely(always_bluff, monkeypatch):
    # Fix the chances, so that exactly one bid is in the bluffing range.
    def fixed_chance(bid, *_):
        return {Bid("pair", 9): 0.9, Bid("pair", J): 0.3}.get(bid, 0.0)

    monkeypatch.setattr(bot, "chance", fixed_chance)
    assert choose_move(LOW_CARDS, 3, []) == Bid("pair", J)


@pytest.mark.parametrize("last_bid_chance, calls", [(0.64, True), (0.66, False)])
def test_when_nothing_is_likely_it_calls_at_35_percent_doubt(
    never_bluff, monkeypatch, last_bid_chance, calls
):
    last = Bid("pair", 9)

    def fixed_chance(bid, *_):
        return {last: last_bid_chance, Bid("pair", J): 0.4}.get(bid, 0.1)

    monkeypatch.setattr(bot, "chance", fixed_chance)
    move = choose_move(LOW_CARDS, 3, [last])
    assert move == (None if calls else Bid("pair", J))


@pytest.mark.parametrize("last_bid_chance, calls", [(0.3, True), (0.5, False)])
def test_calls_when_last_bid_is_more_likely_false_than_its_raise_is_true(
    never_bluff, monkeypatch, last_bid_chance, calls
):
    last = Bid("pair", 9)

    def fixed_chance(bid, *_):
        return {last: last_bid_chance, Bid("pair", J): 0.6}.get(bid, 0.0)

    monkeypatch.setattr(bot, "chance", fixed_chance)
    move = choose_move(LOW_CARDS, 3, [last])
    assert move == (None if calls else Bid("pair", J))
