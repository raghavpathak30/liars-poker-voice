import pytest

from game import Game
from rules import Bid, Card

K, A = 13, 14

KING_AND_LOW = [Card(K, "spades"), Card(9, "hearts"), Card(4, "diamonds")]
ANOTHER_KING = [Card(K, "hearts"), Card(7, "clubs"), Card(2, "spades")]
NO_KING = [Card(8, "hearts"), Card(7, "clubs"), Card(2, "spades")]


def game_with(human_cards, bot_cards):
    """A new game that the human starts, with known cards."""
    game = Game(starter="human")
    game.hands = {"human": human_cards, "bot": bot_cards}
    return game


def lose_round(game, loser):
    """Play one round so that the given player loses it."""
    bidder = game.turn
    game.hands = {"human": KING_AND_LOW, "bot": NO_KING}  # exactly one king in play
    caller = "bot" if bidder == "human" else "human"
    # The bidder loses with a false bid. The caller loses with a true one.
    game.make_bid(bidder, Bid("pair", K) if loser == bidder else Bid("high_card", K))
    return game.call_liar(caller)


def test_each_player_starts_with_three_cards():
    game = Game()
    assert len(game.hands["human"]) == 3
    assert len(game.hands["bot"]) == 3


def test_no_card_is_dealt_twice():
    game = Game()
    assert len(set(game.hands["human"] + game.hands["bot"])) == 6


def test_either_player_can_start_round_one():
    assert {Game().turn for _ in range(100)} == {"human", "bot"}


def test_turn_moves_after_a_bid():
    game = Game(starter="human")
    game.make_bid("human", Bid("pair", 9))
    assert game.turn == "bot"
    assert game.bids == [Bid("pair", 9)]


def test_cannot_play_out_of_turn():
    game = Game(starter="human")
    with pytest.raises(ValueError, match="not your turn"):
        game.make_bid("bot", Bid("pair", 9))


def test_bid_must_be_higher_and_a_refused_bid_changes_nothing():
    game = Game(starter="human")
    game.make_bid("human", Bid("pair", 9))
    with pytest.raises(ValueError, match="not higher"):
        game.make_bid("bot", Bid("pair", 8))
    assert game.turn == "bot"
    assert game.bids == [Bid("pair", 9)]


def test_bid_with_a_missing_part_is_refused():
    game = Game(starter="human")
    with pytest.raises(ValueError, match="missing"):
        game.make_bid("human", Bid("flush", A))


def test_cannot_call_liar_before_any_bid():
    game = Game(starter="human")
    with pytest.raises(ValueError, match="no bid"):
        game.call_liar("human")


def test_caller_loses_when_the_hand_is_there():
    game = game_with(KING_AND_LOW, ANOTHER_KING)
    game.make_bid("human", Bid("pair", K))
    result = game.call_liar("bot")
    assert result.was_true is True
    assert result.loser == "bot"


def test_bidder_loses_when_the_hand_is_not_there():
    game = game_with(KING_AND_LOW, NO_KING)
    game.make_bid("human", Bid("pair", K))
    result = game.call_liar("bot")
    assert result.was_true is False
    assert result.bidder == "human"
    assert result.loser == "human"


def test_result_keeps_the_cards_of_the_finished_round():
    game = game_with(KING_AND_LOW, NO_KING)
    game.make_bid("human", Bid("pair", K))
    result = game.call_liar("bot")
    assert result.hands == {"human": KING_AND_LOW, "bot": NO_KING}


def test_loser_gets_one_more_card_next_round():
    game = Game(starter="human")
    lose_round(game, "human")
    assert len(game.hands["human"]) == 4
    assert len(game.hands["bot"]) == 3
    assert game.bids == []


@pytest.mark.parametrize("loser", ["human", "bot"])
def test_first_bid_moves_every_round_whoever_lost(loser):
    game = Game(starter="human")
    lose_round(game, loser)
    assert game.turn == "bot"
    lose_round(game, "human")
    assert game.turn == "human"


def test_third_loss_puts_a_player_out():
    game = Game(starter="human")
    lose_round(game, "human")
    lose_round(game, "human")
    assert len(game.hands["human"]) == 5
    assert game.winner is None
    lose_round(game, "human")
    assert game.winner == "bot"


def test_nobody_can_play_after_the_game_is_over():
    game = Game(starter="human")
    for _ in range(3):
        lose_round(game, "bot")
    assert game.winner == "human"
    with pytest.raises(ValueError, match="over"):
        game.make_bid(game.turn, Bid("pair", 9))


def test_check_bid_refuses_like_make_bid_and_changes_nothing():
    game = game_with(KING_AND_LOW, ANOTHER_KING)
    game.check_bid("human", Bid("pair", K))
    assert game.bids == [] and game.turn == "human"
    game.make_bid("human", Bid("pair", K))
    with pytest.raises(ValueError, match="not higher"):
        game.check_bid("bot", Bid("pair", 9))
    with pytest.raises(ValueError, match="not your turn"):
        game.check_bid("human", Bid("pair", A))
