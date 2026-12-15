import pytest

from rules import Bid, Card, is_higher, is_true, is_valid, make_deck

J, Q, K, A = 11, 12, 13, 14
RANKS = {"J": J, "Q": Q, "K": K, "A": A}
SUITS = {"s": "spades", "h": "hearts", "d": "diamonds", "c": "clubs"}


def cards(text):
    """cards("Ks 10h") is the king of spades and the ten of hearts."""
    return [Card(int(RANKS.get(c[:-1], c[:-1])), SUITS[c[-1]]) for c in text.split()]


# --- the deck ---


def test_deck_has_52_different_cards():
    deck = make_deck()
    assert len(deck) == 52
    assert len(set(deck)) == 52


def test_deck_has_every_rank_in_every_suit():
    assert set(make_deck()) == {Card(r, s) for r in range(2, 15) for s in SUITS.values()}


# --- what a bid must name (rule 12) ---


@pytest.mark.parametrize("bid", [
    Bid("high_card", K),
    Bid("pair", 9),
    Bid("two_pair", K, 3),
    Bid("three_of_a_kind", 9),
    Bid("straight", 5),
    Bid("flush", A, suit="spades"),
    Bid("full_house", 3, K),
    Bid("four_of_a_kind", 2),
    Bid("straight_flush", A, suit="hearts"),
])
def test_complete_bid_is_valid(bid):
    assert is_valid(bid)


@pytest.mark.parametrize("bid", [
    Bid("two_pair", K),
    Bid("full_house", K),
    Bid("flush", A),
    Bid("straight_flush", A),
])
def test_bid_with_a_missing_part_is_not_valid(bid):
    assert not is_valid(bid)


def test_two_pair_needs_two_different_ranks():
    assert not is_valid(Bid("two_pair", K, K))


def test_two_pair_names_the_higher_pair_first():
    assert not is_valid(Bid("two_pair", 3, K))


def test_full_house_needs_two_different_ranks():
    assert not is_valid(Bid("full_house", K, K))


def test_no_straight_has_a_top_card_below_five():
    assert not is_valid(Bid("straight", 4))
    assert not is_valid(Bid("straight_flush", 4, suit="clubs"))


# --- comparing bids (rules 5, 10, 12, 13) ---


@pytest.mark.parametrize("higher, lower", [
    # A weak bid of each hand beats the best bid of the hand below it.
    (Bid("pair", K), Bid("high_card", A)),
    (Bid("pair", 2), Bid("high_card", A)),
    (Bid("two_pair", 3, 2), Bid("pair", A)),
    (Bid("three_of_a_kind", 2), Bid("two_pair", A, K)),
    (Bid("straight", 5), Bid("three_of_a_kind", A)),
    (Bid("flush", 7, suit="clubs"), Bid("straight", A)),
    (Bid("full_house", 2, 3), Bid("flush", A, suit="spades")),
    (Bid("four_of_a_kind", 2), Bid("full_house", A, K)),
    (Bid("straight_flush", 5, suit="clubs"), Bid("four_of_a_kind", A)),
    # The same hand: compare the ranks.
    (Bid("pair", 10), Bid("pair", 9)),
    (Bid("two_pair", K, 3), Bid("two_pair", Q, J)),
    (Bid("two_pair", K, 4), Bid("two_pair", K, 3)),
    (Bid("full_house", 4, 2), Bid("full_house", 3, A)),
    (Bid("full_house", 4, 3), Bid("full_house", 4, 2)),
    (Bid("straight", 6), Bid("straight", 5)),
    (Bid("flush", A, suit="clubs"), Bid("flush", K, suit="spades")),
])
def test_higher_bid_beats_lower_bid(higher, lower):
    assert is_higher(higher, lower)
    assert not is_higher(lower, higher)


@pytest.mark.parametrize("hand", ["flush", "straight_flush"])
def test_all_suits_are_equal(hand):
    spades = Bid(hand, A, suit="spades")
    hearts = Bid(hand, A, suit="hearts")
    assert not is_higher(hearts, spades)
    assert not is_higher(spades, hearts)


@pytest.mark.parametrize("bid", [
    Bid("pair", K),
    Bid("two_pair", K, 3),
    Bid("flush", A, suit="spades"),
])
def test_same_bid_again_is_not_higher(bid):
    assert not is_higher(bid, bid)


# --- is the hand in the pool? ---


@pytest.mark.parametrize("bid, pool, expected", [
    # High card, fewer than 5 cards in play: every other card is lower and different.
    (Bid("high_card", K), "Ks 9h 4d", True),
    (Bid("high_card", K), "Ks Ah 4d", False),
    (Bid("high_card", K), "Ks 9h 9d", False),
    (Bid("high_card", K), "Ks Kh 4d", False),
    (Bid("high_card", K), "Qs 9h 4d", False),
    # High card, 5 or more: four lower cards of different ranks. Higher ones do not matter.
    (Bid("high_card", K), "As Ks 9h 7d 4d 2c", True),
    (Bid("high_card", K), "As Ks 9h 9d 4d 2c", False),
    (Bid("high_card", K), "As Qs 9h 7d 4d 2c", False),
    # Pair, three and four of a kind mean "at least".
    (Bid("pair", K), "Ks 9h 4d Kh 7c 2s", True),
    (Bid("pair", K), "Ks 9h 4d Kh Kc 2s", True),
    (Bid("pair", K), "Ks 9h 9d 8h 7c 2s", False),
    (Bid("three_of_a_kind", 9), "9s 9h 9d 9c 7c 2s", True),
    (Bid("three_of_a_kind", 9), "9s 9h 8d 8c 7c 2s", False),
    (Bid("four_of_a_kind", 9), "9s 9h 9d 9c 7c 2s", True),
    (Bid("four_of_a_kind", 9), "9s 9h 9d 8c 7c 2s", False),
    # Two pair.
    (Bid("two_pair", K, 3), "Ks Kh 3d 3c 7c 2s", True),
    (Bid("two_pair", K, 3), "Ks Kh 3d 4c 7c 2s", False),
    (Bid("two_pair", K, 3), "Ks Qh 3d 3c 7c 2s", False),
    # Full house: the three is named first.
    (Bid("full_house", K, 3), "Ks Kh Kd 3d 3c 7c", True),
    (Bid("full_house", K, 3), "Ks Kh 3h 3d 3c 7c", False),
    (Bid("full_house", K, 3), "Ks Kh Kd 3d 4c 7c", False),
    # Straight. The ace is low only in A-2-3-4-5.
    (Bid("straight", 9), "9s 8h 7d 6c 5c 2s", True),
    (Bid("straight", 9), "9s 8h 7d 6c 4c 2s", False),
    (Bid("straight", A), "As Kh Qd Jc 10c 2s", True),
    (Bid("straight", 5), "As 2h 3d 4c 5c 9s", True),
    (Bid("straight", 5), "2h 3d 4c 5c 6s 9s", False),
    # Flush: that exact card, with four lower cards of the same suit.
    (Bid("flush", Q, suit="hearts"), "Ah Qh 9h 7h 4h 2h", True),
    (Bid("flush", A, suit="hearts"), "Ah Qh 9h 7h 4h 2s", True),
    (Bid("flush", K, suit="hearts"), "Ah Qh 9h 7h 4h 2h", False),
    (Bid("flush", A, suit="spades"), "Ah Qh 9h 7h 4h 2h", False),
    (Bid("flush", A, suit="hearts"), "Ah Qh 9h 7h 4s 2s", False),
    # Only two hearts are lower than the queen.
    (Bid("flush", Q, suit="hearts"), "Ah Kh Qh Jh 10h", False),
    # Straight flush: all five cards are in the named suit.
    (Bid("straight_flush", 9, suit="clubs"), "9c 8c 7c 6c 5c 2s", True),
    (Bid("straight_flush", 9, suit="spades"), "9c 8c 7c 6c 5c 2s", False),
    (Bid("straight_flush", 5, suit="clubs"), "Ac 2c 3c 4c 5c 9s", True),
    # A clubs flush and a 9-high straight, but not in the same five cards.
    (Bid("straight_flush", 9, suit="clubs"), "9c 8c 7c 6c 5s 2c", False),
])
def test_is_the_hand_in_the_pool(bid, pool, expected):
    assert is_true(bid, cards(pool)) is expected


@pytest.mark.parametrize("top", [A, K, Q, 5])
def test_a_straight_cannot_go_round_the_ace(top):
    assert is_true(Bid("straight", top), cards("Qs Kh Ad 2c 3c")) is False


def test_pair_can_be_split_between_the_players():
    mine = cards("Ks 9h 4d")
    yours = cards("Kh 7c 2s")
    assert is_true(Bid("pair", K), mine + yours) is True
    assert is_true(Bid("pair", K), mine) is False
