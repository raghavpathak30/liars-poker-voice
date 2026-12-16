import random

import pytest

import bot
from bot import all_bids, chance, choose_move, deal_weight, random_deals, useful_cards
from rules import Bid, Card, is_higher, is_valid

J, Q, K, A = 11, 12, 13, 14


@pytest.fixture(autouse=True)
def same_random_numbers_every_run():
    random.seed(1)


@pytest.fixture
def never_bluff(monkeypatch):
    monkeypatch.setattr(bot, "BLUFF_RATE", 0)
    monkeypatch.setattr(bot, "BLUFF_INSTEAD_OF_CALL", 0)


@pytest.fixture
def always_bluff(monkeypatch):
    monkeypatch.setattr(bot, "BLUFF_RATE", 1)
    monkeypatch.setattr(bot, "BLUFF_INSTEAD_OF_CALL", 1)


def move_for(my_cards, human_count, bids):
    """Only the move, without how likely the bot thought the last bid was."""
    move, _ = choose_move(my_cards, human_count, bids)
    return move


def fix_chances(monkeypatch, chances, everything_else=0.0):
    monkeypatch.setattr(bot, "chance", lambda bid, *_: chances.get(bid, everything_else))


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


# --- reading the human's bids ---


def cards(*ranks, suit="spades"):
    return [Card(rank, suit) for rank in ranks]


@pytest.mark.parametrize("human_cards, bid, count", [
    (cards(9, 8), Bid("pair", K), 0),
    (cards(K, 8), Bid("pair", K), 1),
    (cards(K, K, K), Bid("pair", K), 2),  # a pair needs only two
    (cards(K, K, 4), Bid("high_card", K), 1),
    (cards(Q, Q, 8), Bid("two_pair", Q, 8), 3),
    (cards(Q, Q, Q, 8), Bid("two_pair", Q, 8), 3),
    (cards(K, K, K, K), Bid("three_of_a_kind", K), 3),
    (cards(K, K, K, K), Bid("four_of_a_kind", K), 4),
    (cards(K, K, K, 3, 3), Bid("full_house", K, 3), 5),
    (cards(K, 3, 3, 3), Bid("full_house", K, 3), 3),  # one king and two threes
    (cards(9, 9, 8), Bid("straight", 9), 2),  # a straight needs only one nine
    (cards(A, 2, 3, 4, 5), Bid("straight", 5), 5),
    (cards(A, K, 9, 4, 2), Bid("flush", A, suit="spades"), 5),
    (cards(A, K, 9, 4, 2), Bid("flush", A, suit="hearts"), 0),
    (cards(9, 8, 2), Bid("straight_flush", 9, suit="spades"), 2),
])
def test_useful_cards_counts_only_cards_the_bid_needs(human_cards, bid, count):
    assert useful_cards(human_cards, bid) == count


def test_queen_queen_eight_weighs_64_for_queens_and_eights():
    human_cards = [Card(Q, "spades"), Card(Q, "hearts"), Card(8, "clubs")]
    assert deal_weight(human_cards, [Bid("two_pair", Q, 8)]) == 64


def test_two_bids_in_one_round_multiply():
    human_cards = [Card(Q, "spades"), Card(Q, "hearts"), Card(8, "clubs")]
    # The pair of queens gives 16, and queens and eights gives 64.
    assert deal_weight(human_cards, [Bid("pair", Q), Bid("two_pair", Q, 8)]) == 16 * 64


def test_every_deal_counts_once_before_the_human_bids():
    assert deal_weight([Card(K, "spades")], []) == 1


@pytest.mark.parametrize("bids, human_bids", [
    # The human opened.
    ([Bid("pair", 2), Bid("pair", 3), Bid("pair", 4)], {Bid("pair", 2), Bid("pair", 4)}),
    # The bot opened.
    ([Bid("pair", 2), Bid("pair", 3), Bid("pair", 4), Bid("pair", 5)], {Bid("pair", 3), Bid("pair", 5)}),
])
def test_bot_reads_all_the_human_bids_but_not_its_own(monkeypatch, bids, human_bids):
    seen = []

    def remember(human_cards, bids_read):
        seen.append(set(bids_read))
        return 1

    monkeypatch.setattr(bot, "deal_weight", remember)
    choose_move(LOW_CARDS, 3, bids)
    assert seen[0] == human_bids


def test_chance_uses_the_weights():
    king, nine = [Card(K, "clubs")], [Card(9, "clubs")]
    mine = [Card(K, "spades"), Card(4, "hearts")]
    assert chance(Bid("pair", K), mine, [king, nine], [1, 1]) == 0.5
    assert chance(Bid("pair", K), mine, [king, nine], [4, 1]) == 0.8


# --- choosing a move ---


def test_opening_move_is_a_bid():
    assert isinstance(move_for(LOW_CARDS, 3, []), Bid)


def test_raises_to_the_highest_bid_it_believes(never_bluff):
    # A pair of kings is certain here, so a lower bid would be too careful.
    move = move_for(TWO_KINGS, 3, [])
    assert not is_higher(Bid("pair", K), move)


def test_every_raise_is_higher_than_the_last_bid():
    last = Bid("pair", 9)
    for _ in range(20):
        move = move_for(TWO_KINGS, 3, [last])
        assert move is None or is_higher(move, last)


def test_calls_liar_on_a_very_unlikely_bid(never_bluff):
    assert move_for(LOW_CARDS, 3, [Bid("four_of_a_kind", A)]) is None


def test_does_not_call_liar_on_a_bid_it_knows_is_true(never_bluff):
    assert move_for(TWO_KINGS, 3, [Bid("pair", Q)]) is not None
    assert move_for(TWO_KINGS, 3, [Bid("high_card", 5)]) is not None


def test_calls_liar_when_no_higher_bid_exists():
    best = Bid("straight_flush", A, suit="spades")
    assert move_for(LOW_CARDS, 5, [best]) is None


def test_bluff_is_a_bid_that_is_20_to_50_percent_likely(always_bluff, monkeypatch):
    # Fix the chances, so that exactly one bid is in the bluffing range.
    fix_chances(monkeypatch, {Bid("pair", 9): 0.9, Bid("pair", J): 0.3})
    assert move_for(LOW_CARDS, 3, []) == Bid("pair", J)


@pytest.mark.parametrize("last_bid_chance, calls", [(0.64, True), (0.66, False)])
def test_when_nothing_is_likely_it_calls_at_35_percent_doubt(
    never_bluff, monkeypatch, last_bid_chance, calls
):
    last = Bid("pair", 9)

    fix_chances(monkeypatch, {last: last_bid_chance, Bid("pair", J): 0.4}, everything_else=0.1)
    move = move_for(LOW_CARDS, 3, [last])
    assert move == (None if calls else Bid("pair", J))


@pytest.mark.parametrize("last_bid_chance, calls", [(0.3, True), (0.5, False)])
def test_calls_when_last_bid_is_more_likely_false_than_its_raise_is_true(
    never_bluff, monkeypatch, last_bid_chance, calls
):
    last = Bid("pair", 9)
    fix_chances(monkeypatch, {last: last_bid_chance, Bid("pair", J): 0.6})
    move = move_for(LOW_CARDS, 3, [last])
    assert move == (None if calls else Bid("pair", J))


# --- bluffing instead of calling ---


@pytest.mark.parametrize("last_bid_chance, bluffs", [(0.2, True), (0.1, False)])
def test_bluffs_instead_of_calling_unless_it_is_a_sure_lie(
    always_bluff, monkeypatch, last_bid_chance, bluffs
):
    last = Bid("pair", 9)
    fix_chances(monkeypatch, {last: last_bid_chance, Bid("pair", J): 0.3})
    assert move_for(LOW_CARDS, 3, [last]) == (Bid("pair", J) if bluffs else None)


def test_calls_when_there_is_no_bid_to_bluff_with(always_bluff, monkeypatch):
    last = Bid("pair", 9)
    fix_chances(monkeypatch, {last: 0.3}, everything_else=0.1)
    assert move_for(LOW_CARDS, 3, [last]) is None


def test_bluffs_instead_of_calling_about_30_percent_of_the_time(monkeypatch):
    last = Bid("pair", 9)
    fix_chances(monkeypatch, {last: 0.3, Bid("pair", J): 0.3})
    moves = [move_for(LOW_CARDS, 3, [last]) for _ in range(200)]
    assert 40 <= moves.count(Bid("pair", J)) <= 80


# --- what it tells the screen ---


def test_also_returns_how_likely_the_last_bid_was(never_bluff, monkeypatch):
    last = Bid("pair", 9)
    fix_chances(monkeypatch, {last: 0.1})
    assert choose_move(LOW_CARDS, 3, [last]) == (None, 0.1)


def test_there_is_no_last_bid_to_judge_on_the_opening_move():
    _, last_chance = choose_move(LOW_CARDS, 3, [])
    assert last_chance is None
