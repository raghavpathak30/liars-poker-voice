"""Tests for the two small helpers in rules.py that came with Step 2."""

import pytest

from rules import Bid, Card, describe, helps

J, Q, K, A = 11, 12, 13, 14


@pytest.mark.parametrize("bid, text", [
    (Bid("high_card", K), "king high"),
    (Bid("pair", 9), "pair of nines"),
    (Bid("pair", 6), "pair of sixes"),
    (Bid("two_pair", K, 3), "two pair, kings and threes"),
    (Bid("three_of_a_kind", 9), "three of a kind, nines"),
    (Bid("straight", 9), "nine high straight"),
    (Bid("flush", A, suit="spades"), "ace high, spades flush"),
    (Bid("full_house", K, 3), "full house, three kings and two threes"),
    (Bid("four_of_a_kind", 2), "four of a kind, twos"),
    (Bid("straight_flush", 9, suit="clubs"), "nine high, clubs straight flush"),
])
def test_describe(bid, text):
    assert describe(bid) == text


@pytest.mark.parametrize("card, bid, expected", [
    (Card(K, "spades"), Bid("pair", K), True),
    (Card(Q, "spades"), Bid("pair", K), False),
    (Card(K, "spades"), Bid("high_card", K), True),
    (Card(4, "spades"), Bid("high_card", K), False),
    (Card(3, "spades"), Bid("two_pair", K, 3), True),
    (Card(3, "spades"), Bid("full_house", K, 3), True),
    (Card(7, "spades"), Bid("straight", 9), True),
    (Card(4, "spades"), Bid("straight", 9), False),
    (Card(A, "spades"), Bid("straight", 5), True),
    (Card(4, "spades"), Bid("flush", Q, suit="spades"), True),
    (Card(4, "hearts"), Bid("flush", Q, suit="spades"), False),
    (Card(K, "spades"), Bid("flush", Q, suit="spades"), False),
    (Card(7, "clubs"), Bid("straight_flush", 9, suit="clubs"), True),
    (Card(7, "hearts"), Bid("straight_flush", 9, suit="clubs"), False),
    (Card(2, "clubs"), Bid("straight_flush", 9, suit="clubs"), False),
])
def test_does_the_card_help_the_bid(card, bid, expected):
    assert helps(card, bid) is expected
