"""The bot's choice of move.

The bot sees only its own cards, how many cards the human holds, and the bids.
The idea of reading the human's bids, and the numbers 4 and 7, come from
Kushagra Garg's Liar's Poker website. The code here is new.
"""

import random

from rules import HANDS, SUITS, Bid, Card, helps, is_higher, is_true, is_valid, make_deck

DEALS = 400  # how many random deals to count
WEIGHT_ONE_CARD = 4  # the human holds 1 card that helps their bid
WEIGHT_TWO_CARDS = 7  # the human holds 2 or more
BELIEVE = 0.50  # raise to the highest bid that is at least this likely
BLUFF_RATE = 0.10  # how often a raise is a bluff
BLUFF_LOW = 0.20  # a bluff is at least this likely, and less than BELIEVE
CALL_DOUBT = 0.35  # with no bid to believe in, call if the last bid is this doubtful


def all_bids() -> list[Bid]:
    """Every bid in the game, low to high."""
    bids = []
    for hand in HANDS:
        for rank in range(2, 15):
            if hand in ("two_pair", "full_house"):
                options = [Bid(hand, rank, second) for second in range(2, 15)]
            elif hand in ("flush", "straight_flush"):
                options = [Bid(hand, rank, suit=suit) for suit in SUITS]
            else:
                options = [Bid(hand, rank)]
            bids += [bid for bid in options if is_valid(bid)]
    return bids


def random_deals(my_cards: list[Card], human_count: int) -> list[list[Card]]:
    """Guess the human's cards many times, from the cards I cannot see."""
    unknown = [card for card in make_deck() if card not in my_cards]
    return [random.sample(unknown, human_count) for _ in range(DEALS)]


def deal_weight(human_cards: list[Card], human_bid: Bid | None) -> int:
    """How many times a deal counts. It counts more if it fits what the human said."""
    if human_bid is None:
        return 1
    helping = sum(helps(card, human_bid) for card in human_cards)
    if helping == 0:
        return 1
    if helping == 1:
        return WEIGHT_ONE_CARD
    return WEIGHT_TWO_CARDS


def chance(bid: Bid, my_cards: list[Card], deals: list[list[Card]], weights: list[int]) -> float:
    """How likely the bid is to be true, from 0 to 1."""
    true_weight = 0
    for human_cards, weight in zip(deals, weights):
        if is_true(bid, my_cards + human_cards):
            true_weight += weight
    return true_weight / sum(weights)


def choose_move(my_cards: list[Card], human_count: int, bids: list[Bid]) -> Bid | None:
    """Return the bot's next bid, or None to call "liar"."""
    last = bids[-1] if bids else None  # with two players, this is always the human's bid
    deals = random_deals(my_cards, human_count)
    weights = [deal_weight(deal, last) for deal in deals]

    raises = [bid for bid in all_bids() if last is None or is_higher(bid, last)]
    if not raises:
        return None
    chances = {bid: chance(bid, my_cards, deals, weights) for bid in raises}

    believed = [bid for bid in raises if chances[bid] >= BELIEVE]
    if believed:
        choice = believed[-1]  # the highest one, because raises go low to high
    else:
        choice = max(raises, key=chances.get)  # the most likely one

    if last is not None:
        doubt = 1 - chance(last, my_cards, deals, weights)
        if believed and doubt > chances[choice]:
            return None
        if not believed and doubt >= CALL_DOUBT:
            return None

    bluffs = [bid for bid in raises if BLUFF_LOW <= chances[bid] < BELIEVE]
    if bluffs and random.random() < BLUFF_RATE:
        return random.choice(bluffs)
    return choice
