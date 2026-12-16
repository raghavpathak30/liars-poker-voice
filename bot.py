"""The bot's choice of move.

The bot sees only its own cards, how many cards the human holds, and the bids.
The idea of reading the human's bids comes from Kushagra Garg's Liar's Poker
website. The weights and the code here are different.
"""

import random

from rules import HANDS, SUITS, Bid, Card, helps, is_higher, is_true, is_valid, make_deck

DEALS = 400  # how many random deals to count
USEFUL_CARD = 4  # a deal counts 4 times more for each card the human's bid needs
BELIEVE = 0.50  # raise to the highest bid that is at least this likely
BLUFF_RATE = 0.10  # how often a raise is a bluff
BLUFF_LOW = 0.20  # a bluff is at least this likely, and less than BELIEVE
CALL_DOUBT = 0.65  # with no bid to believe in, call if the last bid is this doubtful
BLUFF_INSTEAD_OF_CALL = 0.30  # how often the bot bluffs when it was about to call
SURE_LIE = 0.85  # but if the last bid is this likely to be false, it always calls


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


def useful_cards(human_cards: list[Card], bid: Bid) -> int:
    """How many of the human's cards the bid needs. Extra cards do not count."""
    helping = [card.rank for card in human_cards if helps(card, bid)]
    if bid.hand in ("straight", "straight_flush"):
        return len(set(helping))  # one card of each rank, so at most 5
    if bid.hand == "flush":
        return min(len(helping), 5)

    needed = {"high_card": 1, "pair": 2, "two_pair": 2, "three_of_a_kind": 3,
              "full_house": 3, "four_of_a_kind": 4}
    first = min(helping.count(bid.rank), needed[bid.hand])
    second = min(helping.count(bid.second_rank), 2)  # 0 when there is no second rank
    return first + second


def deal_weight(human_cards: list[Card], human_bids: list[Bid]) -> int:
    """How many times a deal counts. It counts more if it fits what the human said."""
    weight = 1
    for bid in human_bids:
        weight *= USEFUL_CARD ** useful_cards(human_cards, bid)
    return weight


def chance(bid: Bid, my_cards: list[Card], deals: list[list[Card]], weights: list[int]) -> float:
    """How likely the bid is to be true, from 0 to 1."""
    true_weight = 0
    for human_cards, weight in zip(deals, weights):
        if is_true(bid, my_cards + human_cards):
            true_weight += weight
    return true_weight / sum(weights)


def choose_move(
    my_cards: list[Card], human_count: int, bids: list[Bid]
) -> tuple[Bid | None, float | None]:
    """Return the bot's move, and how likely it thinks the last bid is to be true.

    The move is the next bid, or None to call "liar".
    """
    human_bids = bids[::-2]  # the last bid is the human's, then every second one back
    deals = random_deals(my_cards, human_count)
    weights = [deal_weight(deal, human_bids) for deal in deals]

    last = bids[-1] if bids else None
    last_chance = chance(last, my_cards, deals, weights) if last else None

    raises = [bid for bid in all_bids() if last is None or is_higher(bid, last)]
    if not raises:
        return None, last_chance
    chances = {bid: chance(bid, my_cards, deals, weights) for bid in raises}
    bluffs = [bid for bid in raises if BLUFF_LOW <= chances[bid] < BELIEVE]

    believed = [bid for bid in raises if chances[bid] >= BELIEVE]
    if believed:
        choice = believed[-1]  # the highest one, because raises go low to high
    else:
        choice = max(raises, key=chances.get)  # the most likely one

    if last is not None:
        doubt = 1 - last_chance
        if believed:
            call = doubt > chances[choice]
        else:
            call = doubt >= CALL_DOUBT
        if call:
            if bluffs and doubt < SURE_LIE and random.random() < BLUFF_INSTEAD_OF_CALL:
                return random.choice(bluffs), last_chance
            return None, last_chance

    if bluffs and random.random() < BLUFF_RATE:
        return random.choice(bluffs), last_chance
    return choice, last_chance
