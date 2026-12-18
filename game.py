"""Rounds, turns, who gets a card, and who is out."""

import random
from dataclasses import dataclass

from rules import Bid, Card, is_higher, is_true, is_valid, make_deck

START_CARDS = 3
MAX_CARDS = 5  # a player who loses while holding this many is out


def other(player: str) -> str:
    return "bot" if player == "human" else "human"


@dataclass(frozen=True)
class RoundResult:
    bid: Bid  # the bid that was called
    bidder: str
    was_true: bool
    loser: str
    hands: dict[str, list[Card]]  # everyone's cards, for the reveal


class Game:
    """One game between "human" and "bot"."""

    def __init__(self, starter: str | None = None):
        self.card_counts = {"human": START_CARDS, "bot": START_CARDS}
        self.starter = starter or random.choice(["human", "bot"])  # the coin flip
        self.winner = None
        self.deal()

    def deal(self) -> None:
        """Start a round: shuffle all 52 cards and deal new hands."""
        deck = make_deck()
        random.shuffle(deck)
        human_count = self.card_counts["human"]
        bot_count = self.card_counts["bot"]
        self.hands = {
            "human": deck[:human_count],
            "bot": deck[human_count:human_count + bot_count],
        }
        self.bids = []
        self.turn = self.starter

    def check_turn(self, player: str) -> None:
        if self.winner:
            raise ValueError("The game is over.")
        if player != self.turn:
            raise ValueError("It is not your turn.")

    def make_bid(self, player: str, bid: Bid) -> None:
        """Make a bid. A bid that is not allowed raises ValueError and changes nothing."""
        self.check_bid(player, bid)
        self.bids.append(bid)
        self.turn = other(player)

    def check_bid(self, player: str, bid: Bid) -> None:
        """Raise ValueError if this bid is not allowed now. Changes nothing."""
        self.check_turn(player)
        if not is_valid(bid):
            raise ValueError("Something is missing or wrong in that bid.")
        if self.bids and not is_higher(bid, self.bids[-1]):
            raise ValueError("That bid is not higher than the last one.")

    def call_liar(self, player: str) -> RoundResult:
        """Show all the cards, decide who lost, and deal the next round."""
        self.check_turn(player)
        if not self.bids:
            raise ValueError("There is no bid to call yet.")

        bid = self.bids[-1]
        bidder = other(player)
        was_true = is_true(bid, self.hands["human"] + self.hands["bot"])
        loser = player if was_true else bidder
        result = RoundResult(bid, bidder, was_true, loser, self.hands)

        if self.card_counts[loser] == MAX_CARDS:
            self.winner = other(loser)
        else:
            self.card_counts[loser] += 1
            self.starter = other(self.starter)
            self.deal()
        return result
