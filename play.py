"""Play against the bot in the terminal by typing. Run: uv run python play.py"""

from bot import choose_move
from game import Game
from rules import RANK_NAMES, SUITS, Bid, Card, describe

HAND_WORDS = {
    "high": "high_card",
    "pair": "pair",
    "twopair": "two_pair",
    "three": "three_of_a_kind",
    "straight": "straight",
    "flush": "flush",
    "fullhouse": "full_house",
    "four": "four_of_a_kind",
    "straightflush": "straight_flush",
}
RANK_WORDS = {str(rank): rank for rank in range(2, 11)} | {"j": 11, "q": 12, "k": 13, "a": 14}

HELP = """Type one of these:
  high K    pair 9    three 9    four 9    straight 9
  twopair K 3 (higher pair first)    fullhouse K 3 (the three first)
  flush A spades    straightflush 9 clubs
  liar    quit"""


def parse_bid(text: str) -> Bid:
    """Turn typed words into a bid. Anything unclear raises ValueError."""
    words = text.lower().split()
    if len(words) not in (2, 3) or words[0] not in HAND_WORDS or words[1] not in RANK_WORDS:
        raise ValueError("I did not understand that bid.")
    hand = HAND_WORDS[words[0]]
    rank = RANK_WORDS[words[1]]
    if len(words) == 2:
        return Bid(hand, rank)
    if hand in ("two_pair", "full_house") and words[2] in RANK_WORDS:
        return Bid(hand, rank, second_rank=RANK_WORDS[words[2]])
    if hand in ("flush", "straight_flush") and words[2] in SUITS:
        return Bid(hand, rank, suit=words[2])
    raise ValueError("I did not understand that bid.")


def show(cards: list[Card]) -> str:
    cards = sorted(cards, key=lambda card: card.rank, reverse=True)
    return ", ".join(f"{RANK_NAMES[card.rank]} of {card.suit}" for card in cards)


def call_liar(game: Game, player: str) -> None:
    result = game.call_liar(player)
    print(f"\n{player} calls liar on: {describe(result.bid)}")
    print(f"  human had: {show(result.hands['human'])}")
    print(f"  bot had:   {show(result.hands['bot'])}")
    print(f"  The bid was {'true' if result.was_true else 'false'}. {result.loser} loses the round.")


def human_move(game: Game) -> bool:
    """Ask until the human makes a legal move. Returns False to quit."""
    while True:
        text = input("Your move: ").strip().lower()
        if text == "quit":
            return False
        try:
            if text == "liar":
                call_liar(game, "human")
            else:
                bid = parse_bid(text)
                game.make_bid("human", bid)
                print(f"You bid: {describe(bid)}")
            return True
        except ValueError as error:
            print(f"{error}\n{HELP}")


def bot_move(game: Game) -> None:
    bid, last_chance = choose_move(game.hands["bot"], len(game.hands["human"]), game.bids)
    if bid is None:
        call_liar(game, "bot")
        print(f"  The bot thought this bid was {last_chance:.0%} likely to be true.")
    else:
        game.make_bid("bot", bid)
        print(f"Bot bids: {describe(bid)}")


def main() -> None:
    print(HELP)
    game = Game()
    while game.winner is None:
        if not game.bids:
            counts = game.card_counts
            print(f"\n--- New round. You have {counts['human']} cards, the bot has {counts['bot']}. ---")
            print(f"Your cards: {show(game.hands['human'])}")
        if game.turn == "bot":
            bot_move(game)
        elif not human_move(game):
            return
    print(f"\nGame over. The winner is: {game.winner}")


if __name__ == "__main__":
    main()
