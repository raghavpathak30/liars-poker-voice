"""Tests for the parts of agent.py that need no microphone and no internet."""

import asyncio
import random
import re
from types import SimpleNamespace

import pytest

import agent
from agent import LiarsPokerAgent, VoiceGame, clean_tool_name, read_bid
from rules import Bid, Card

J, Q, K, A = 11, 12, 13, 14

HUMAN_CARDS = [Card(K, "spades"), Card(9, "hearts"), Card(4, "diamonds")]
BOT_CARDS = [Card(K, "hearts"), Card(7, "clubs"), Card(2, "spades")]


def voice_game(starter="human"):
    voice = VoiceGame(starter)
    voice.game.hands = {"human": HUMAN_CARDS, "bot": BOT_CARDS}
    return voice


def bot_will(monkeypatch, *moves):
    """Make the bot play these moves in order. None means "call liar"."""
    moves = list(moves)
    monkeypatch.setattr(agent, "choose_move", lambda *_: (moves.pop(0), 0.5))


def cards_named_in(text):
    return set(re.findall(r"(\w+) of (spades|hearts|diamonds|clubs)", text))


# --- turning the model's words into a bid ---


@pytest.mark.parametrize("args, heard, bid", [
    (("pair", "king", "null", "null"), "pair of kings", Bid("pair", K)),
    (("pair", "king", None, None), "बादशाह का जोड़ा", Bid("pair", K)),
    (("pair", "9", "", ""), "मैं बोलता हूँ pair of nines.", Bid("pair", 9)),
    (("pair", "nine", "null", "null"), "pair of 9s", Bid("pair", 9)),
    (("pair", "6", "null", "null"), "pair of sixes", Bid("pair", 6)),
    (("high_card", "ace", "null", "null"), "Ace-high!", Bid("high_card", A)),
    (("full_house", "queen", "four", "null"), "full house, तीन queens और दो fours", Bid("full_house", Q, 4)),
    (("flush", "ace", "null", "spades"), "ace high, spades flush", Bid("flush", A, suit="spades")),
    (("flush", "ace", "null", "spades"), "flush ace of spade", Bid("flush", A, suit="spades")),
])
def test_read_bid(args, heard, bid):
    assert read_bid(*args, heard) == bid


def test_counting_words_do_not_hide_the_real_rank():
    assert read_bid("two_pair", "king", "3", None, "2 pair, kings and threes") == Bid("two_pair", K, 3)
    assert read_bid("three_of_a_kind", "3", None, None, "three of a kind, threes") == Bid("three_of_a_kind", 3)


def test_two_pair_is_put_in_the_right_order():
    assert read_bid("two_pair", "3", "king", None, "threes and kings") == Bid("two_pair", K, 3)


def test_full_house_is_never_reordered():
    assert read_bid("full_house", "3", "king", None, "three threes two kings") == Bid("full_house", 3, K)


def test_parts_that_the_hand_does_not_need_are_dropped():
    assert read_bid("pair", "king", "9", "spades", "kings nines spades") == Bid("pair", K)


@pytest.mark.parametrize("args, heard, question", [
    (("pair", "null", "null", "null"), "एक pair", "Which rank"),
    (("flush", "ace", "null", "null"), "ace flush", "Which suit"),
    (("two_pair", "king", "null", "null"), "two pair kings", "Which two ranks"),
    (("full_house", "king", "null", "null"), "full house kings", "Which two ranks"),
    (("pair", "fifteen", "null", "null"), "pair of fifteen", "Which rank"),
    (("banana", "king", "null", "null"), "banana of kings", "Which hand"),
])
def test_unclear_bid_gets_a_question(args, heard, question):
    with pytest.raises(ValueError, match=question):
        read_bid(*args, heard)


@pytest.mark.parametrize("args, heard", [
    (("pair", "2", "null", "null"), "एक pair"),  # the real model did this
    (("full_house", "king", "2", "null"), "full house kings"),
    (("two_pair", "king", "2", "null"), "2 pair, kings"),  # this 2 is not a rank
    (("three_of_a_kind", "3", "null", "null"), "three of a kind"),
    (("four_of_a_kind", "4", "null", "null"), "4 of a kind"),
    (("flush", "ace", "null", "spades"), "ace high flush"),
])
def test_a_rank_or_suit_that_the_player_did_not_say_is_refused(args, heard):
    with pytest.raises(ValueError):
        read_bid(*args, heard)


@pytest.mark.parametrize("name", ["call_liar", "call_liar</arg_value>", "call_liar</arg_key>\n<arg_value>{}</arg_value>"])
def test_broken_tool_names_are_cleaned(name):
    assert clean_tool_name(name) == "call_liar"


# --- what the bot says ---


def test_spoken_bid_is_the_bid_in_the_game(monkeypatch):
    bot_will(monkeypatch, Bid("pair", K))
    voice = voice_game()
    text = voice.human_bid(Bid("pair", 9))
    assert "You bid pair of nines. I bid pair of kings." in text
    assert voice.game.bids == [Bid("pair", 9), Bid("pair", K)]


def test_refused_bid_says_why_and_changes_nothing(monkeypatch):
    bot_will(monkeypatch, Bid("pair", K))
    voice = voice_game()
    voice.human_bid(Bid("pair", 9))
    with pytest.raises(ValueError, match="not higher"):
        voice.human_bid(Bid("pair", 10))
    assert len(voice.game.bids) == 2
    assert len(voice.records) == 1


def test_bot_opens_the_next_round_when_it_is_its_turn(monkeypatch):
    bot_will(monkeypatch, None, Bid("pair", J))
    voice = voice_game(starter="human")
    text = voice.human_bid(Bid("pair", K))
    assert "true" in text and "I lose the round" in text
    assert text.endswith("I bid pair of jacks. Your move.")
    assert voice.game.turn == "human"


def test_repeat_last_bid(monkeypatch):
    bot_will(monkeypatch, Bid("pair", K))
    voice = voice_game()
    assert "no bid" in voice.repeat_last_bid()
    voice.human_bid(Bid("pair", 9))
    assert voice.repeat_last_bid() == "The last bid is pair of kings."


def test_game_over_and_new_game():
    voice = VoiceGame("human")
    voice.game.card_counts["human"] = 5
    voice.game.bids = [Bid("pair", 9)]
    voice.game.hands = {"human": HUMAN_CARDS, "bot": [Card(9, "clubs"), Card(9, "spades")]}
    text = voice.human_calls_liar()
    assert "I win the game" in text
    with pytest.raises(ValueError, match="over"):
        voice.human_bid(Bid("pair", 10))
    voice.new_game()
    assert voice.game.winner is None


# --- rule 1: the model gets only the old, revealed cards ---


@pytest.mark.parametrize("seed", range(50))
def test_result_names_only_the_old_cards_when_the_human_calls(seed):
    random.seed(seed)
    voice = voice_game(starter="bot")
    voice.game.make_bid("bot", Bid("pair", 9))
    text = voice.human_calls_liar()
    assert voice.game.hands["human"] != HUMAN_CARDS  # the next round is already dealt
    assert cards_named_in(text) == {("king", "hearts"), ("seven", "clubs"), ("two", "spades")}


@pytest.mark.parametrize("seed", range(50))
def test_result_names_only_the_old_cards_when_the_bot_calls(seed, monkeypatch):
    random.seed(seed)
    real_choose_move = agent.choose_move
    moves = iter([(None, 0.1)])
    monkeypatch.setattr(agent, "choose_move", lambda *args: next(moves, None) or real_choose_move(*args))
    voice = voice_game(starter="human")
    text = voice.human_bid(Bid("pair", K))
    assert voice.game.hands["human"] != HUMAN_CARDS
    assert cards_named_in(text) == {("king", "hearts"), ("seven", "clubs"), ("two", "spades")}


def test_no_card_is_named_before_the_reveal(monkeypatch):
    bot_will(monkeypatch, Bid("pair", K))
    voice = voice_game()
    assert cards_named_in(voice.start_text()) == set()
    assert cards_named_in(voice.human_bid(Bid("pair", 9))) == set()
    assert cards_named_in(voice.repeat_last_bid()) == set()


# --- rule 2: opening bids are marked ---


def test_only_the_first_bid_of_a_round_is_marked_as_opening(monkeypatch):
    bot_will(monkeypatch, Bid("pair", J), Bid("pair", A))
    voice = voice_game(starter="human")
    voice.human_bid(Bid("pair", 9))
    voice.human_bid(Bid("pair", Q))
    assert [record.opening for record in voice.records] == [True, False]


def test_answer_to_the_bots_opening_bid_is_not_an_opening_bid(monkeypatch):
    bot_will(monkeypatch, Bid("pair", J), Bid("pair", A))
    voice = voice_game(starter="bot")
    voice.start_text()
    voice.human_bid(Bid("pair", Q))
    assert [record.opening for record in voice.records] == [False]


def test_record_keeps_the_old_cards_and_whether_it_was_caught(monkeypatch):
    bot_will(monkeypatch, None, Bid("pair", J))
    voice = voice_game(starter="human")
    voice.human_bid(Bid("pair", A))  # nobody has an ace
    record = voice.records[0]
    assert record.own_cards == HUMAN_CARDS
    assert record.caught is True


def test_records_are_kept_when_a_new_game_starts(monkeypatch):
    bot_will(monkeypatch, *[Bid("pair", J)] * 3)
    voice = voice_game(starter="human")
    voice.human_bid(Bid("pair", 9))
    voice.new_game()
    assert len(voice.records) == 1


# --- the real tools, with a fake session in place of the voice ---


@pytest.fixture
def liars_agent(monkeypatch):
    said = []
    session = SimpleNamespace(say=lambda line, **_: said.append(line))
    monkeypatch.setattr(LiarsPokerAgent, "session", session)
    liar = LiarsPokerAgent()
    liar.voice = voice_game()
    liar.said = said
    return liar


def test_liar_tool_gives_the_model_only_the_old_cards(liars_agent):
    liars_agent.voice = voice_game(starter="bot")
    liars_agent.voice.game.make_bid("bot", Bid("pair", 9))
    liars_agent.heard = ["liar"]
    result = asyncio.run(liars_agent.call_liar(None))
    assert cards_named_in(result.output) == {("king", "hearts"), ("seven", "clubs"), ("two", "spades")}
    assert result.reply_required is False  # the model must not add its own words
    assert liars_agent.said == [result.output]


def test_second_tool_call_for_the_same_words_is_ignored(liars_agent, monkeypatch):
    bot_will(monkeypatch, Bid("pair", K))
    liars_agent.heard = ["pair of nines"]
    asyncio.run(liars_agent.make_bid(None, "pair", "nine"))
    assert asyncio.run(liars_agent.call_liar(None)) is None
    assert liars_agent.voice.game.bids == [Bid("pair", 9), Bid("pair", K)]


def test_an_answer_completes_the_bid(liars_agent, monkeypatch):
    bot_will(monkeypatch, Bid("pair", A))
    liars_agent.heard = ["एक pair"]
    result = asyncio.run(liars_agent.make_bid(None, "pair", "null"))
    assert "Which rank" in result.output
    liars_agent.heard.append("Kings.")
    asyncio.run(liars_agent.make_bid(None, "pair", "king"))
    assert liars_agent.voice.game.bids[0] == Bid("pair", K)


def test_new_game_starts_only_when_the_player_asks(liars_agent):
    old_game = liars_agent.voice.game
    liars_agent.heard = ["Four of a kind, aces."]  # the real model called new_game here
    asyncio.run(liars_agent.new_game(None))
    assert liars_agent.voice.game is old_game
    liars_agent.heard = ["New game शुरू करो।"]
    asyncio.run(liars_agent.new_game(None))
    assert liars_agent.voice.game is not old_game


@pytest.mark.parametrize("words, calls", [
    ("liar.", True),
    ("झूठ, मैं नहीं मानता।", True),
    ("तुम झूठे हो", True),
    ("I don't believe you", True),
    ("that's a bluff", True),
    ("Four of a kind, aces.", False),  # the real model called call_liar here
    ("pair of kings", False),
])
def test_liar_is_called_only_when_the_player_says_so(liars_agent, words, calls):
    liars_agent.voice = voice_game(starter="bot")
    liars_agent.voice.game.make_bid("bot", Bid("pair", 9))
    liars_agent.heard = [words]
    result = asyncio.run(liars_agent.call_liar(None))
    assert (liars_agent.voice.last_result is not None) is calls
    if not calls:
        assert "say liar" in result.output
