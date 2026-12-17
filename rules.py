"""Cards, bids, comparing bids, "is this hand in the pool?", and a bid in words."""

from dataclasses import dataclass

SUITS = ["spades", "hearts", "diamonds", "clubs"]

# Low to high (rule 10).
HANDS = [
    "high_card",
    "pair",
    "two_pair",
    "three_of_a_kind",
    "straight",
    "flush",
    "full_house",
    "four_of_a_kind",
    "straight_flush",
]

RANK_NAMES = {
    2: "two", 3: "three", 4: "four", 5: "five", 6: "six", 7: "seven", 8: "eight",
    9: "nine", 10: "ten", 11: "jack", 12: "queen", 13: "king", 14: "ace",
}


@dataclass(frozen=True)
class Card:
    rank: int  # 2 to 14. Jack 11, queen 12, king 13, ace 14
    suit: str  # one of SUITS


@dataclass(frozen=True)
class Bid:
    hand: str  # one of HANDS
    rank: int  # the top card, or the higher pair, or the three in a full house
    second_rank: int | None = None  # only two pair (lower pair) and full house (the pair)
    suit: str | None = None  # only flush and straight flush


def make_deck() -> list[Card]:
    """All 52 cards, in order. Shuffling happens in game.py."""
    deck = []
    for suit in SUITS:
        for rank in range(2, 15):
            deck.append(Card(rank, suit))
    return deck


def is_valid(bid: Bid) -> bool:
    """Does the bid name everything its hand needs (rule 12)?

    This is not about whether the bid is likely, or higher than the last one.
    """
    if bid.hand == "two_pair":
        return bid.second_rank is not None and bid.second_rank < bid.rank
    if bid.hand == "full_house":
        return bid.second_rank is not None and bid.second_rank != bid.rank
    if bid.hand == "straight":
        return bid.rank >= 5
    if bid.hand == "flush":
        return bid.suit is not None
    if bid.hand == "straight_flush":
        return bid.suit is not None and bid.rank >= 5
    return True


def is_higher(new: Bid, last: Bid) -> bool:
    """Is the new bid strictly higher than the last one (rules 5, 10, 12, 13)?

    Suits are never compared, because all suits are equal.
    """
    if new.hand != last.hand:
        return HANDS.index(new.hand) > HANDS.index(last.hand)
    if new.rank != last.rank:
        return new.rank > last.rank
    if new.hand in ("two_pair", "full_house"):
        return new.second_rank > last.second_rank
    return False


def straight_ranks(top: int) -> list[int]:
    """The five ranks of a straight. The ace is low only when the top card is 5."""
    if top == 5:
        return [14, 2, 3, 4, 5]
    return [top - 4, top - 3, top - 2, top - 1, top]


def is_true(bid: Bid, pool: list[Card]) -> bool:
    """Can the claimed hand be made from the pool, which is everyone's cards together?

    See rules 11, 12 and 14.
    """
    ranks = [card.rank for card in pool]

    if bid.hand == "high_card":
        lower_ranks = {rank for rank in ranks if rank < bid.rank}  # a set, so no repeats
        if len(pool) < 5:
            return bid.rank in ranks and len(lower_ranks) == len(pool) - 1
        return bid.rank in ranks and len(lower_ranks) >= 4

    if bid.hand == "pair":
        return ranks.count(bid.rank) >= 2
    if bid.hand == "two_pair":
        return ranks.count(bid.rank) >= 2 and ranks.count(bid.second_rank) >= 2
    if bid.hand == "three_of_a_kind":
        return ranks.count(bid.rank) >= 3
    if bid.hand == "full_house":
        return ranks.count(bid.rank) >= 3 and ranks.count(bid.second_rank) >= 2
    if bid.hand == "four_of_a_kind":
        return ranks.count(bid.rank) == 4

    if bid.hand == "straight":
        return all(rank in ranks for rank in straight_ranks(bid.rank))

    # Only flush and straight flush are left, so look only at the named suit.
    suit_ranks = [card.rank for card in pool if card.suit == bid.suit]
    if bid.hand == "flush":
        lower_cards = [rank for rank in suit_ranks if rank < bid.rank]
        return bid.rank in suit_ranks and len(lower_cards) >= 4
    return all(rank in suit_ranks for rank in straight_ranks(bid.rank))


def helps(card: Card, bid: Bid) -> bool:
    """Is this card part of the claimed hand?

    The bot uses it to read a bid. The tell report has its own, stricter rule for a bluff.
    """
    if bid.hand == "straight":
        return card.rank in straight_ranks(bid.rank)
    if bid.hand == "flush":
        return card.suit == bid.suit and card.rank <= bid.rank
    if bid.hand == "straight_flush":
        return card.suit == bid.suit and card.rank in straight_ranks(bid.rank)
    return card.rank in (bid.rank, bid.second_rank)


def plural(rank: int) -> str:
    return "sixes" if rank == 6 else RANK_NAMES[rank] + "s"


def describe(bid: Bid) -> str:
    """The bid in words. The screen and the voice both use this text."""
    top = RANK_NAMES[bid.rank]
    if bid.hand == "high_card":
        return f"{top} high"
    if bid.hand == "pair":
        return f"pair of {plural(bid.rank)}"
    if bid.hand == "two_pair":
        return f"two pair, {plural(bid.rank)} and {plural(bid.second_rank)}"
    if bid.hand == "three_of_a_kind":
        return f"three of a kind, {plural(bid.rank)}"
    if bid.hand == "straight":
        return f"{top} high straight"
    if bid.hand == "flush":
        return f"{top} high, {bid.suit} flush"
    if bid.hand == "full_house":
        return f"full house, three {plural(bid.rank)} and two {plural(bid.second_rank)}"
    if bid.hand == "four_of_a_kind":
        return f"four of a kind, {plural(bid.rank)}"
    return f"{top} high, {bid.suit} straight flush"
