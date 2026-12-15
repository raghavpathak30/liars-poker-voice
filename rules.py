"""Cards, bids, comparing bids, and "is this hand in the pool?"."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Card:
    rank: int  # 2 to 14. Jack 11, queen 12, king 13, ace 14
    suit: str  # "spades", "hearts", "diamonds", "clubs"


@dataclass(frozen=True)
class Bid:
    # One of these names, low to high (rule 10):
    # "high_card", "pair", "two_pair", "three_of_a_kind", "straight", "flush",
    # "full_house", "four_of_a_kind", "straight_flush"
    hand: str
    rank: int  # the top card, or the higher pair, or the three in a full house
    second_rank: int | None = None  # only two pair (lower pair) and full house (the pair)
    suit: str | None = None  # only flush and straight flush


def make_deck() -> list[Card]:
    """All 52 cards, in any order. Shuffling happens in game.py."""
    raise NotImplementedError


def is_valid(bid: Bid) -> bool:
    """Does the bid name everything its hand needs (rule 12)?

    This is not about whether the bid is likely, or higher than the last one.
    """
    raise NotImplementedError


def is_higher(new: Bid, last: Bid) -> bool:
    """Is the new bid strictly higher than the last one (rules 5, 10, 12, 13)?"""
    raise NotImplementedError


def is_true(bid: Bid, pool: list[Card]) -> bool:
    """Can the claimed hand be made from the pool, which is everyone's cards together?

    See rules 11, 12 and 14.
    """
    raise NotImplementedError
