"""What the web page may see. agent.py writes it to state.json."""

import json
import os
import time
from pathlib import Path

from game import Game, RoundResult
from report import BidRecord, full_report, make_report
from rules import Card, describe

LETTERS = {11: "J", 12: "Q", 13: "K", 14: "A"}


def for_page(cards: list[Card]) -> list[dict]:
    """The cards from high to low, such as {"rank": "K", "suit": "hearts"}."""
    cards = sorted(cards, key=lambda card: card.rank, reverse=True)
    return [{"rank": LETTERS.get(card.rank, str(card.rank)), "suit": card.suit} for card in cards]


def make_state(
    game: Game,
    shown: RoundResult | None,
    records: list[BidRecord],
    heard: str | None,
) -> dict:
    """`shown` is the last round that was shown after "liar", or None.

    The bot's hand now is only counted. Its cards come only from `shown`, a round that is over.
    """
    return {
        "turn": game.turn,
        "winner": game.winner,
        "last_bid": describe(game.bids[-1]) if game.bids else None,
        "heard": heard,
        "bot_card_count": len(game.hands["bot"]),
        "my_cards": for_page(game.hands["human"]),
        "reveal": shown and {
            "bid": describe(shown.bid),
            "bidder": shown.bidder,
            "was_true": shown.was_true,
            "loser": shown.loser,
            "my_cards": for_page(shown.hands["human"]),
            "bot_cards": for_page(shown.hands["bot"]),
        },
        "report": full_report(make_report(records)) if game.winner else None,
    }


def write_state(path: Path, state: dict) -> None:
    """Write a temporary file and rename it, so the page never reads half a file.

    Windows refuses the rename while web.py reads the old file. Then try again for up to
    1 second, and after that skip this write. The game must go on.
    """
    unfinished = path.with_name(path.name + ".tmp")
    unfinished.write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")
    for _ in range(20):
        try:
            return os.replace(unfinished, path)
        except PermissionError:
            time.sleep(0.05)
