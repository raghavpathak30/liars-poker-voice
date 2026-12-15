import pytest

from play import parse_bid
from rules import Bid

K, A = 13, 14


@pytest.mark.parametrize("text, bid", [
    ("high k", Bid("high_card", K)),
    ("Pair 10", Bid("pair", 10)),
    ("twopair k 3", Bid("two_pair", K, 3)),
    ("flush A spades", Bid("flush", A, suit="spades")),
    ("fullhouse 3 k", Bid("full_house", 3, K)),
])
def test_parse_bid(text, bid):
    assert parse_bid(text) == bid


@pytest.mark.parametrize("text", ["", "hello", "pair", "pair x", "pair 1", "pair 9 9 9", "flush A cups"])
def test_unclear_bid_is_refused_and_never_guessed(text):
    with pytest.raises(ValueError):
        parse_bid(text)
