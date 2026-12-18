"""Tests for the parts of agent.py that need no microphone and no internet."""

import asyncio
import json
import logging
import os
import random
import re
import threading
import time
from types import SimpleNamespace

import pytest

import agent
import make_audio
from agent import (
    SAY_AGAIN,
    LiarsPokerAgent,
    Speaker,
    UnfinishedBid,
    VoiceGame,
    clean_tool_name,
    hear_ace,
    hide_cards,
    is_clear_liar,
    read_bid,
    read_words,
)
from bot import all_bids
from rich.console import ColorSystem
from livekit.agents import AgentSession, APIError, APIStatusError, StopResponse
from livekit.agents.llm import ChatContext, ChatMessage
from livekit.agents.voice.io import AudioOutput, AudioOutputCapabilities
from livekit.rtc import AudioFrame
from page_state import write_state
from play import show
from report import full_report, make_report
from turn_log import TurnLog
from rules import HANDS, SUITS, Bid, Card, describe, is_higher, is_valid, make_deck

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
    assert read_bid("three_of_a_kind", "3", None, None, "three threes") == Bid("three_of_a_kind", 3)
    assert read_bid("three_of_a_kind", "ace", None, None, "3 इक्के") == Bid("three_of_a_kind", A)
    assert read_bid("full_house", "queen", "four", None, "3 queens और 2 fours") == Bid("full_house", Q, 4)


def test_two_pair_is_put_in_the_right_order():
    assert read_bid("two_pair", "3", "king", None, "threes and kings") == Bid("two_pair", K, 3)


def test_full_house_is_never_reordered():
    assert read_bid("full_house", "3", "king", None, "three threes two kings") == Bid("full_house", 3, K)


def test_parts_that_the_hand_does_not_need_are_dropped():
    assert read_bid("pair", "king", "9", "spades", "kings spades") == Bid("pair", K)


@pytest.mark.parametrize("args, heard", [
    (("pair", "king", None, None), "pair of kings या nines"),
    (("pair", "king", None, None), "pair of kings नहीं nines"),
    (("pair", "king", None, None), "pair या three of a kind, kings"),
    (("flush", "ace", None, "spades"), "ace flush spades या hearts"),
    (("two_pair", "king", "nine", None), "two pair kings nines या fours"),
    (("three_of_a_kind", "king", None, None), "मेरे पास pair of kings"),  # not the hand that was said
])
def test_words_that_fit_two_bids_are_asked_again_even_if_the_model_picks_one(args, heard):
    with pytest.raises(ValueError, match=SAY_AGAIN):
        read_bid(*args, heard)


@pytest.mark.parametrize("args, heard, question", [
    (("pair", "null", "null", "null"), "एक pair", "Which rank"),
    (("flush", "ace", "null", "null"), "ace flush", "Which suit"),
    (("two_pair", "king", "null", "null"), "two pair kings", "And the second rank"),
    (("full_house", "king", "null", "null"), "full house kings", "And the second rank"),
    (("pair", "fifteen", "null", "null"), "pair of fifteen", "Which rank"),
    (("banana", "king", "null", "null"), "banana of kings", "Which hand"),
])
def test_unclear_bid_gets_a_question(args, heard, question):
    with pytest.raises(ValueError, match=question):
        read_bid(*args, heard)


# --- code sees that a bid is not finished ---


@pytest.mark.parametrize("words, question", [
    ("pair of...", "Which rank?"),
    ("1 pair.", "Which rank?"),
    ("एक जोड़ा", "Which rank?"),
    ("Two pair,", "Which two ranks?"),
    ("two pair kings and...", "And the second rank?"),
    ("2 pair, kings and kings", "And the second rank?"),
    ("Full house, queens", "And the second rank?"),
    ("three of a kind", "Which rank?"),  # this three is not a rank
    ("4 of a kind.", "Which rank?"),
    ("straight", "Which rank?"),
    ("flush", "Which rank?"),
    ("flush, ace", "Which suit?"),
    ("clubs straight flush", "Which rank?"),
    ("kings का", "Which hand?"),
    ("ace high, spades", "Which hand?"),  # not a high card bid: "flush" is still to come
    ("मैं बोलता हूँ", "Which hand?"),
    ("I bid", "Which hand?"),
])
def test_unfinished_bid_is_seen_by_code(words, question):
    with pytest.raises(UnfinishedBid) as error:
        read_words(words)
    assert str(error.value) == question


# --- code reads a complete bid without the model ---


@pytest.mark.parametrize("words, bid", [
    ("Pair of nines.", Bid("pair", 9)),
    ("1 pair. Kings.", Bid("pair", K)),
    ("pair of 2s", Bid("pair", 2)),
    ("बादशाह का जोड़ा।", Bid("pair", K)),
    ("मैं बोलता हूँ pair of tens", Bid("pair", 10)),
    ("2 pair, kings and threes.", Bid("two_pair", K, 3)),
    ("two pair, threes and kings", Bid("two_pair", K, 3)),
    ("Three of a kind, सात।", Bid("three_of_a_kind", 7)),
    ("three of a kind, threes", Bid("three_of_a_kind", 3)),
    ("4 of a kind, aces.", Bid("four_of_a_kind", A)),
    ("Full house, queens and fours.", Bid("full_house", Q, 4)),
    ("Full house, fours and queens.", Bid("full_house", 4, Q)),  # the first one is the three
    ("Straight, nine high.", Bid("straight", 9)),
    ("Ace High, Spades Flush.", Bid("flush", A, suit="spades")),
    ("flush, ace of spades", Bid("flush", A, suit="spades")),
    ("Nine high, clubs straight flush.", Bid("straight_flush", 9, suit="clubs")),
    ("Jack hi!", Bid("high_card", J)),
    ("straight. 9 हाय।", Bid("straight", 9)),  # how "high" was really heard once
    ("high card king", Bid("high_card", K)),
])
def test_code_reads_a_complete_bid(words, bid):
    assert read_words(words) == bid


def every_bid():
    for hand in HANDS:
        for rank in range(2, 15):
            for second in (range(2, 15) if hand in ("two_pair", "full_house") else [None]):
                for suit in (SUITS if hand in ("flush", "straight_flush") else [None]):
                    if is_valid(bid := Bid(hand, rank, second, suit)):
                        yield bid


def test_code_reads_every_bid_in_the_words_the_bot_uses():
    """Players copy the bot's words, such as "full house, three twos and two threes"."""
    assert [bid for bid in every_bid() if read_words(describe(bid)) != bid] == []


@pytest.mark.parametrize("words", [
    "pair of kings and nines",  # pair of kings, pair of nines, or two pair
    "pair, three of a kind, kings",
    "pair, ace high",
    "two pair, kings, nines and fours",
    "flush, ace of spades, hearts",
    "straight, nine high, clubs",  # a straight or a straight flush
])
def test_words_that_fit_two_bids_are_asked_again(words):
    with pytest.raises(ValueError, match=SAY_AGAIN):
        read_words(words)


@pytest.mark.parametrize("words", [
    "3 इक्के", "two kings", "full house, दो fours और तीन queens",  # numbers that count cards
    "pair of kings नहीं", "not a pair of kings", "pair of kings and S", "flush. S of spades.", "क्या pair of kings?",
    "liar", "झूठ! मैं नहीं मानता।", "new game", "last bid क्या थी?", "Yes.", "हाँ।", "okay", "hi", "हाय", "",
    "what is a pair?",
])
def test_code_leaves_other_words_to_the_model(words):
    assert read_words(words) is None


@pytest.mark.parametrize("words, clear", [
    ("liar", True), ("Liar!", True), ("झूठ।", True), ("झूठ! मैं नहीं मानता।", True),
    ("तुम झूठे हो", True), ("I call liar", True), ("jhooth", True), ("liar liar", True),
    ("मैं झूठ नहीं बोल रहा", False),  # "I am not lying"
    ("झूठ नहीं है", False),
    ("not a liar", False), ("I believe you", False), ("who is the liar?", False),
    ("pair of kings, liar", False), ("pair of kings", False), ("Yes.", False), ("", False),
])
def test_only_a_clear_liar_is_called_without_the_model(words, clear):
    assert is_clear_liar(words) is clear


@pytest.mark.parametrize("args, heard", [
    (("pair", "2", "null", "null"), "एक pair"),  # the real model did this
    (("full_house", "king", "2", "null"), "full house kings"),
    (("two_pair", "king", "2", "null"), "2 pair, kings"),  # this 2 is not a rank
    (("three_of_a_kind", "3", "null", "null"), "three of a kind"),
    (("four_of_a_kind", "4", "null", "null"), "4 of a kind"),
    (("three_of_a_kind", "3", "null", "null"), "मैं बोलता हूँ 3 इक्के।"),  # the real model did this
    (("pair", "2", "null", "null"), "two kings"),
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
    assert text == "You bid pair of nines.\nI bid pair of kings."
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
    assert "It was true. I lose." in text
    assert text.endswith("I bid pair of jacks.")
    assert voice.game.turn == "human"


def test_repeat_last_bid(monkeypatch):
    bot_will(monkeypatch, Bid("pair", K))
    voice = voice_game()
    assert voice.repeat_last_bid() == "No bid yet."
    voice.human_bid(Bid("pair", 9))
    assert voice.repeat_last_bid() == "Last bid: pair of kings."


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


class FakeSpeech:
    """Like LiveKit's SpeechHandle. It is done when a test calls end()."""

    def __init__(self, ended):
        self.ended = ended
        self.callbacks = []

    def done(self):
        return self.ended

    def add_done_callback(self, callback):
        self.callbacks.append(callback)

    def end(self):
        self.ended = True
        for callback in self.callbacks:
            callback(self)


@pytest.fixture
def liars_agent(monkeypatch, tmp_path, tmp_path_factory):
    said = []

    can_interrupt = []

    def say(line, *, audio, add_to_chat_ctx, allow_interruptions):
        assert add_to_chat_ctx is False  # the spoken line never goes to the model
        said.append(line)
        can_interrupt.append(allow_interruptions)
        liar.last_speech = FakeSpeech(ended=not liar.speech_takes_time)
        return liar.last_speech

    monkeypatch.setattr(LiarsPokerAgent, "session", SimpleNamespace(say=say))
    log = TurnLog(tmp_path / "log" / "turns.jsonl")
    state_file = tmp_path_factory.mktemp("page") / "state.json"
    liar = LiarsPokerAgent(Speaker(tts=None, folder=None), log, state_file)
    liar.voice = voice_game()
    liar.speech_takes_time = False
    agent.new_errors.clear()
    liar.said = said
    liar.can_interrupt = can_interrupt
    return liar


def test_liar_tool_gives_the_model_only_the_old_cards(liars_agent):
    liars_agent.voice = voice_game(starter="bot")
    liars_agent.voice.game.make_bid("bot", Bid("pair", 9))
    liars_agent.heard = "liar"
    result = asyncio.run(liars_agent.call_liar(None))
    assert cards_named_in(result.output) == {("king", "hearts"), ("seven", "clubs"), ("two", "spades")}
    assert result.reply_required is False  # the model must not add its own words


def test_second_tool_call_for_the_same_words_is_ignored(liars_agent, monkeypatch):
    bot_will(monkeypatch, Bid("pair", K))
    liars_agent.heard = "pair of nines"
    asyncio.run(liars_agent.make_bid(None, "pair", "nine"))
    assert asyncio.run(liars_agent.call_liar(None)) is None
    assert liars_agent.voice.game.bids == [Bid("pair", 9), Bid("pair", K)]


def test_an_answer_completes_the_bid(liars_agent, monkeypatch):
    bot_will(monkeypatch, Bid("pair", A))
    liars_agent.heard = "एक pair"
    hear(liars_agent, "Kings.")
    assert liars_agent.voice.game.bids[0] == Bid("pair", K)


def test_new_game_starts_only_when_the_player_asks(liars_agent):
    old_game = liars_agent.voice.game
    liars_agent.heard = "Four of a kind, aces."  # the real model called new_game here
    asyncio.run(liars_agent.new_game(None))
    assert liars_agent.voice.game is old_game
    liars_agent.heard = "New game शुरू करो।"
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
    liars_agent.heard = words
    result = asyncio.run(liars_agent.call_liar(None))
    assert (liars_agent.voice.last_result is not None) is calls
    if not calls:
        assert result.output == "Your turn. Last bid: pair of nines."


# --- the player hears their own cards, but the model and the bot never get them ---


def test_round_starts_with_my_cards_and_whose_bid_it_is(liars_agent):
    liars_agent.speak(liars_agent.voice.start_text())
    assert liars_agent.said == [
        "Round 1. Your cards: king of spades, nine of hearts, four of diamonds. Your bid."
    ]


def test_rounds_are_counted_and_start_again_in_a_new_game(monkeypatch):
    bot_will(monkeypatch, None, Bid("pair", J))
    voice = voice_game(starter="human")
    assert "Round 1." in voice.start_text()
    assert "Round 2." in voice.human_bid(Bid("pair", K))
    monkeypatch.setattr(agent, "choose_move", lambda *_: (Bid("pair", J), None))
    assert "Round 1." in voice.new_game()


def card_names(cards):
    return set(show(cards).split(", "))


@pytest.mark.parametrize("seed", range(30))
def test_my_cards_never_reach_the_model_or_the_bot(liars_agent, monkeypatch, seed):
    """Play a whole game and look at everything that the model and the bot are given."""
    random.seed(seed)
    voice = liars_agent.voice = VoiceGame()
    real_choose_move = agent.choose_move

    def watched_choose_move(*args):
        my_cards, human_count, bids = args  # exactly three things, and no game object
        assert my_cards == voice.game.hands["bot"]
        assert human_count == len(voice.game.hands["human"])
        assert all(isinstance(bid, Bid) for bid in bids)
        return real_choose_move(*args)

    monkeypatch.setattr(agent, "choose_move", watched_choose_move)
    liars_agent.speak(voice.start_text())
    rounds_seen = 0
    while voice.game.winner is None:
        if random.random() < 0.5 and voice.game.bids:
            liars_agent.heard = "liar"
            result = asyncio.run(liars_agent.call_liar(None))
        else:
            liars_agent.heard = "four aces"
            result = asyncio.run(liars_agent.make_bid(None, "four_of_a_kind", "ace"))
            if liars_agent.unconfirmed:  # the bot asked "Right?"
                liars_agent.heard = "yes"
                result = liars_agent.play(liars_agent.answer_right)
        # The model may be told only the bot's old cards, and only after a reveal.
        told = {f"{rank} of {suit}" for rank, suit in cards_named_in(result.output)}
        revealed = card_names(voice.last_result.hands["bot"]) if voice.last_result else set()
        assert told <= revealed
        if voice.game.winner is None and "Round" in result.output:
            rounds_seen += 1
            assert "Your cards" not in result.output
            assert f"Your cards: {show(voice.game.hands['human'])}." in liars_agent.said[-1]
    assert rounds_seen >= 2


def test_instructions_name_no_card(liars_agent):
    for card in make_deck():
        assert show([card]) not in liars_agent.instructions


# --- when the player says something that is not a move ---


def run_llm_node(liars_agent, monkeypatch, *chunks):
    """Run the model step with fixed model output. Returns what is passed on."""

    async def fake_model(*_):
        for chunk in chunks:
            yield chunk

    async def collect():
        return [chunk async for chunk in liars_agent.llm_node(ChatContext(), [], None)]

    monkeypatch.setattr(agent.Agent.default, "llm_node", fake_model)
    return asyncio.run(collect())


def model_chunk(text=None, tool=None):
    calls = [SimpleNamespace(name=tool)] if tool else []
    return SimpleNamespace(delta=SimpleNamespace(content=text, tool_calls=calls))


@pytest.mark.parametrize("bids, winner, line", [
    ([], None, "Your turn. No bid yet."),
    ([Bid("pair", 9)], None, "Your turn. Last bid: pair of nines."),
    ([Bid("pair", 9)], "bot", "Game over. Say new game."),
])
def test_words_that_are_not_a_move_get_one_fixed_line(liars_agent, monkeypatch, bids, winner, line):
    liars_agent.voice.game.bids = bids
    liars_agent.voice.game.winner = winner
    passed_on = run_llm_node(liars_agent, monkeypatch, model_chunk("I think "), model_chunk("yes!"))
    assert [chunk.delta.content for chunk in passed_on] == [None, None]  # never the model's words
    assert liars_agent.said == [line]


def test_tool_call_is_passed_on_without_the_fixed_line(liars_agent, monkeypatch):
    chunk = model_chunk("The player wants to call.", tool="call_liar</arg_value>")
    passed_on = run_llm_node(liars_agent, monkeypatch, chunk)
    assert passed_on[0].delta.tool_calls[0].name == "call_liar"
    assert passed_on[0].delta.content is None
    assert liars_agent.said == []


# --- the model sees only the words it must judge now ---


def hear(liars_agent, words):
    """The player stops talking. Returns True if the words go on to the model."""
    message = ChatMessage(role="user", content=[words])
    try:
        asyncio.run(liars_agent.on_user_turn_completed(ChatContext(), message))
    except StopResponse:
        return False
    return True


def test_model_gets_only_the_new_words(liars_agent, monkeypatch):
    sent = []

    async def fake_model(_, chat_ctx, *__):
        sent.append([(m.role, m.text_content) for m in chat_ctx.messages()])
        yield model_chunk("ok")

    async def ask_model():
        async for _ in liars_agent.llm_node(ChatContext(), [], None):
            pass

    monkeypatch.setattr(agent.Agent.default, "llm_node", fake_model)
    for words in ("Yes.", "what is a pair?"):
        assert hear(liars_agent, words)
        asyncio.run(ask_model())
    assert sent[1] == [("system", agent.INSTRUCTIONS), ("user", "what is a pair?")]


def test_clear_bid_is_played_without_the_model(liars_agent, monkeypatch):
    bot_will(monkeypatch, Bid("pair", K))
    assert hear(liars_agent, "Pair of nines.") is False  # nothing goes to the model
    assert liars_agent.voice.game.bids == [Bid("pair", 9), Bid("pair", K)]
    assert liars_agent.said == ["You bid pair of nines. I bid pair of kings."]
    assert liars_agent.heard == ""


@pytest.mark.parametrize("words, bid", [
    ("pair of nines and pair of seven.", Bid("two_pair", 9, 7)),  # heard in the first real game
    ("Pair of sevens and a pair of nines", Bid("two_pair", 9, 7)),
    ("pair of kings और pair of S", Bid("two_pair", A, K)),
    ("नौ का जोड़ा और सात का जोड़ा", Bid("two_pair", 9, 7)),
    ("pair of nines and pair of nines", Bid("pair", 9)),  # the same rank twice
])
def test_pair_of_x_and_pair_of_y_is_two_pair(words, bid):
    assert read_words(hear_ace(words)) == bid


@pytest.mark.parametrize("words", [
    "pair of nines, pair of sevens",  # without "and", the player may have changed their mind
    "pair of nines and pair of sevens and pair of kings",
])
def test_other_words_with_more_than_one_pair_are_asked_again(words):
    with pytest.raises(ValueError, match=SAY_AGAIN):
        read_words(words)


@pytest.mark.parametrize("args", [
    ("two_pair", "nine", "seven", None),
    ("pair", "nine", "seven", None),
    ("pair", "nine", None, None),  # the model may see only a pair
])
def test_two_pair_is_also_read_when_the_model_is_asked(args):
    assert read_bid(*args, "Okay then pair of nines and pair of seven.") == Bid("two_pair", 9, 7)


def test_clear_liar_is_played_without_the_model(liars_agent):
    liars_agent.voice.game.bids = [Bid("pair", 9)]
    assert hear(liars_agent, "झूठ!") is False
    assert liars_agent.voice.last_result is not None
    assert liars_agent.said[0].startswith("You call liar.")


@pytest.mark.parametrize("words", ["What are my cards?", "repeat my cards", "मेरे पत्ते", "मेरे पत्ते बताओ।"])
def test_my_cards_are_said_without_the_model(liars_agent, words):
    assert hear(liars_agent, words) is False  # nothing goes to the model
    assert liars_agent.said == ["Your cards: king of spades, nine of hearts, four of diamonds."]
    assert liars_agent.can_interrupt == [False]  # or my cards could be cut off
    assert liars_agent.voice.game.bids == []
    assert liars_agent.heard == ""
    (line,) = logged(liars_agent)
    assert line["understood"] == "my cards"
    assert cards_named_in(json.dumps(line)) == set()


def test_my_cards_are_never_saved_on_disk(liars_agent, monkeypatch):
    asked = []
    monkeypatch.setattr(liars_agent.speaker, "frames", asked.append)
    hear(liars_agent, "What are my cards?")
    ((_, may_save),) = asked[0]
    assert may_save is False


def test_question_about_my_cards_drops_an_unfinished_bid(waiting):
    async def talk():
        await waiting.turn("hearts flush")
        await waiting.turn("What are my cards?")
        await asyncio.sleep(0.3)

    asyncio.run(talk())
    assert len(waiting.said) == 1 and waiting.said[0].startswith("Your cards:")


@pytest.mark.parametrize("words", [
    "my cards are king of hearts and nine of spades", "pair of kings, look at my cards", "liar, show my cards",
])
def test_other_words_about_my_cards_are_not_this_question(liars_agent, words):
    hear(liars_agent, words)
    assert not any(line.startswith("Your cards:") for line in liars_agent.said)


def test_my_cards_at_the_start_of_a_round_cannot_be_cut_off(liars_agent, monkeypatch):
    liars_agent.speak(liars_agent.voice.start_text())  # the first round
    bot_will(monkeypatch, None, Bid("pair", 2))
    hear(liars_agent, "pair of aces")  # the bot calls, and the same speech starts the next round
    assert all("Your cards:" in line for line in liars_agent.said)
    assert liars_agent.can_interrupt == [False, False]


def test_other_lines_can_still_be_interrupted(liars_agent, monkeypatch):
    bot_will(monkeypatch, Bid("pair", K))
    hear(liars_agent, "pair of nines")
    assert liars_agent.can_interrupt == [True]


def test_words_for_two_bids_change_nothing_and_are_forgotten(liars_agent):
    assert hear(liars_agent, "pair of kings and nines") is False
    assert liars_agent.voice.game.bids == []
    assert liars_agent.said == [SAY_AGAIN]
    assert liars_agent.heard == ""


def test_bid_that_is_too_low_is_refused_without_the_model(liars_agent):
    liars_agent.voice.game.bids = [Bid("pair", K)]
    assert hear(liars_agent, "pair of nines") is False
    assert "not higher" in liars_agent.said[0]


@pytest.mark.parametrize("words", ["I don't believe you", "new game"])
def test_a_new_move_drops_the_unfinished_bid(liars_agent, words):
    liars_agent.heard = "एक pair"
    assert hear(liars_agent, words) is True
    assert liars_agent.heard == words


def test_refused_bid_is_forgotten(liars_agent):
    liars_agent.voice = voice_game(starter="bot")
    liars_agent.voice.game.make_bid("bot", Bid("pair", K))
    liars_agent.heard = "pair of nines"
    result = asyncio.run(liars_agent.make_bid(None, "pair", "nine"))
    assert "not higher" in result.output
    assert liars_agent.heard == ""


# --- an unfinished bid gets one more second ---


@pytest.fixture
def waiting(liars_agent, monkeypatch):
    """The real waiting code, with a short wait and a player who can start and stop talking."""
    monkeypatch.setattr(agent, "EXTRA_WAIT", 0.1)
    liars_agent.session.user_state = "listening"

    async def turn(words):
        message = ChatMessage(role="user", content=[words])
        try:
            await liars_agent.on_user_turn_completed(ChatContext(), message)
        except StopResponse:
            return False
        return True

    liars_agent.turn = turn
    return liars_agent


def test_player_who_goes_on_is_not_asked_anything(waiting, monkeypatch):
    bot_will(monkeypatch, Bid("pair", K))

    async def talk():
        assert await waiting.turn("two pair, kings and...") is False  # not sent to the model
        await asyncio.sleep(0.05)
        await waiting.turn("threes")
        await asyncio.sleep(0.3)

    asyncio.run(talk())
    assert waiting.voice.game.bids[0] == Bid("two_pair", K, 3)
    assert len(waiting.said) == 1  # the bot's answer to the whole bid, and no question


def test_player_who_stops_is_asked_once_for_the_missing_part(waiting):
    async def talk():
        await waiting.turn("two pair, kings and...")
        await asyncio.sleep(0.05)
        assert waiting.said == []  # still waiting
        await asyncio.sleep(0.4)

    asyncio.run(talk())
    assert waiting.said == ["And the second rank?"]
    assert waiting.heard == "two pair, kings and..."  # kept for the answer


def test_bot_never_asks_while_the_player_is_talking(waiting):
    async def talk():
        await waiting.turn("pair of")
        waiting.session.user_state = "speaking"
        await asyncio.sleep(0.4)
        assert waiting.said == []
        waiting.session.user_state = "listening"  # it was only a cough: no words came
        await asyncio.sleep(0.3)

    asyncio.run(talk())
    assert waiting.said == ["Which rank?"]


def test_unfinished_bid_found_by_the_model_also_waits(waiting):
    async def talk():
        waiting.heard = "मेरे पास pair"
        assert "Which rank" in (await waiting.make_bid(None, "pair", "null")).output
        assert waiting.said == []
        await asyncio.sleep(0.3)

    asyncio.run(talk())
    assert waiting.said == ["Which rank?"]


def test_x_high_waits_because_flush_may_still_come(waiting, monkeypatch):
    bot_will(monkeypatch, None, Bid("pair", J))

    async def talk():
        assert await waiting.turn("Nine high.") is False
        await asyncio.sleep(0.05)
        assert waiting.voice.game.bids == []  # not played yet
        await waiting.turn("Clubs straight flush.")
        await waiting.turn("haan")  # the answer to "Right?"

    asyncio.run(talk())
    assert waiting.said[0] == "I heard nine high, clubs straight flush. Right?"
    assert waiting.said[1].startswith("You bid nine high, clubs straight flush.")


def test_x_high_is_played_once_after_the_wait(waiting, monkeypatch):
    bot_will(monkeypatch, Bid("pair", K))

    async def talk():
        await waiting.turn("Ace high.")
        await asyncio.sleep(0.4)

    asyncio.run(talk())
    assert waiting.voice.game.bids == [Bid("high_card", A), Bid("pair", K)]
    assert waiting.heard == ""


@pytest.mark.parametrize("words", ["ace high, spades flush", "nine high straight", "high card king", "pair of kings"])
def test_other_complete_bids_do_not_wait(liars_agent, monkeypatch, words):
    bot_will(monkeypatch, Bid("straight_flush", A, suit="clubs"))
    hear(liars_agent, words)
    assert len(liars_agent.voice.game.bids) == 2


def test_okay_then_ace_high_and_hearts_flush_become_one_bid(waiting, monkeypatch):
    """This went wrong in the first real game: the model read "Okay then ace high" at once."""
    bot_will(monkeypatch, None, Bid("pair", J))

    async def talk():
        assert await waiting.turn("Okay then ace high.") is True  # not for code, so the model reads it
        await waiting.make_bid(None, "high_card", "ace")
        assert waiting.said == []  # it waits
        await asyncio.sleep(0.05)
        assert await waiting.turn("hearts flush.") is True
        await waiting.make_bid(None, "flush", "ace", None, "hearts")
        await asyncio.sleep(0.3)

    asyncio.run(talk())
    assert len(waiting.said) == 1
    assert waiting.said[0].startswith("You bid ace high, hearts flush.")


def test_okay_then_ace_high_is_played_once_if_nothing_follows(waiting, monkeypatch):
    bot_will(monkeypatch, Bid("pair", K))

    async def talk():
        await waiting.turn("Okay then ace high.")
        await waiting.make_bid(None, "high_card", "ace")
        await waiting.repeat_last_bid(None)  # a second tool call for the same words is ignored
        await asyncio.sleep(0.4)

    asyncio.run(talk())
    assert waiting.said == ["You bid ace high. I bid pair of kings."]


def test_x_high_waits_even_if_the_model_calls_no_tool(waiting, monkeypatch):
    async def no_tool(*_):
        yield model_chunk("ok")

    monkeypatch.setattr(agent.Agent.default, "llm_node", no_tool)

    async def talk():
        await waiting.turn("Okay then ace high.")
        async for _ in waiting.llm_node(ChatContext(), [], None):
            pass
        assert waiting.said == []
        assert waiting.heard == "Okay then ace high."  # kept for "hearts flush"
        await asyncio.sleep(0.3)

    asyncio.run(talk())
    assert waiting.said == ["Your turn. No bid yet."]
    assert waiting.heard == ""


@pytest.mark.parametrize("words", ["straight, nine high", "spades flush, ace high", "S हाय", "मैं ace high बोलता हूँ"])
def test_every_bid_that_ends_in_x_high_waits(waiting, words):
    async def talk():
        await waiting.turn(words)
        assert waiting.said == []
        await asyncio.sleep(0.3)

    asyncio.run(talk())
    assert len(waiting.said) == 1 and waiting.said[0].startswith("You bid")


def test_liar_drops_a_waiting_x_high(waiting):
    waiting.voice.game.bids = [Bid("high_card", 2)]

    async def talk():
        await waiting.turn("Ace high.")
        await waiting.turn("liar")
        await asyncio.sleep(0.3)

    asyncio.run(talk())
    assert len(waiting.said) == 1 and waiting.said[0].startswith("You call liar.")


# --- an ace that was heard as "S" ---


@pytest.mark.parametrize("words, bid", [
    ("S Hi.", Bid("high_card", A)),  # the first four were heard in the first real game
    ("hearts flush. S. हाय।", Bid("flush", A, suit="hearts")),
    ("hearts flush. S. हाय। S S हाय।", Bid("flush", A, suit="hearts")),
    ("S S हाय।", Bid("high_card", A)),
    ("S high", Bid("high_card", A)),
    ("S हाई", Bid("high_card", A)),
    ("एस हाई", Bid("high_card", A)),
    ("एस high", Bid("high_card", A)),
    ("ऐस हाय", Bid("high_card", A)),
    ("S high spades flush.", Bid("flush", A, suit="spades")),
    ("pair of S", Bid("pair", A)),
    ("Pair of S S.", Bid("pair", A)),
    ("pair of एस", Bid("pair", A)),
    ("pair of ऐस", Bid("pair", A)),
])
def test_s_is_an_ace_before_high_and_after_pair_of(words, bid):
    assert read_words(hear_ace(words)) == bid


@pytest.mark.parametrize("words", ["S", "S.", "एस", "ऐस", "S S", "S of spades"])
def test_s_is_an_ace_when_the_bot_has_just_asked_which_rank(words):
    assert hear_ace(words, asked_rank=True).startswith("ace")


@pytest.mark.parametrize("words", [
    "S", "एस", "S of spades", "pair of kings and S", "that's high", "yes", "is", "इस", "is high", "इस हाई",
])
def test_s_is_not_an_ace_anywhere_else(words):
    assert hear_ace(words) == words


@pytest.mark.parametrize("words", ["is", "इस", "Is."])
def test_is_never_becomes_an_ace_even_after_which_rank(words):
    assert hear_ace(words, asked_rank=True) == words


@pytest.mark.parametrize("words", ["Is hi.", "is high", "इस हाई", "इस हाय", "pair of is", "pair of इस"])
def test_is_gets_the_question_which_rank(words):
    with pytest.raises(UnfinishedBid, match="Which rank"):
        read_words(hear_ace(words))


def test_s_answers_the_question_which_rank(waiting, monkeypatch):
    bot_will(monkeypatch, None, Bid("pair", J))

    async def talk():
        await waiting.turn("एक pair")
        await asyncio.sleep(0.3)
        assert waiting.said == ["Which rank?"]
        await waiting.turn("S")

    asyncio.run(talk())
    assert waiting.said[1].startswith("You bid pair of aces.")
    assert logged(waiting)[0]["heard"] == "एक pair"
    assert logged(waiting)[1]["heard"] == "एक pair S"  # the log keeps what was really heard


@pytest.mark.parametrize("first, then, bid", [
    ("Is hi.", "pair of nines and pair of seven.", Bid("two_pair", 9, 7)),
    ("hearts flush", "pair of kings", Bid("pair", K)),
    ("hearts flush", "ace high", Bid("flush", A, suit="hearts")),  # this one is an answer
    ("pair", "nines", Bid("pair", 9)),
])
def test_after_a_question_the_player_may_answer_or_say_a_new_whole_bid(waiting, monkeypatch, first, then, bid):
    bot_will(monkeypatch, Bid("four_of_a_kind", A))

    async def talk():
        await waiting.turn(first)
        await asyncio.sleep(0.3)
        await waiting.turn(then)
        await asyncio.sleep(0.3)

    asyncio.run(talk())
    assert waiting.voice.game.bids[0] == bid


def test_ace_high_still_completes_a_flush_said_with_other_words(waiting):
    async def talk():
        assert await waiting.turn("Okay then hearts flush") is True
        await waiting.make_bid(None, "flush", None, None, "hearts")
        assert await waiting.turn("ace high") is True  # the model gets all the words

    asyncio.run(talk())
    assert waiting.heard == "Okay then hearts flush ace high"


def test_s_is_an_ace_only_right_after_the_question(waiting):
    async def talk():
        await waiting.turn("एक pair")
        await asyncio.sleep(0.3)
        waiting.speak("Your bid.")  # the bot said something else since
        assert await waiting.turn("S") is True  # left to the model

    asyncio.run(talk())


def test_two_tool_calls_for_one_unfinished_bid_ask_only_once(waiting):
    async def talk():
        waiting.heard = "मेरे पास pair"
        await waiting.make_bid(None, "pair", "null")
        await waiting.make_bid(None, "pair", "null")
        await asyncio.sleep(0.3)

    asyncio.run(talk())
    assert waiting.said == ["Which rank?"]


# --- the log file ---


def logged(liars_agent):
    """Close the log, as at the end of a session, and read it."""
    liars_agent.log.close()
    path = liars_agent.log.path
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()] if path.exists() else []


@pytest.mark.parametrize("words, understood", [
    ("Pair of nines.", "pair of nines"),
    ("liar", "liar"),
    ("pair of kings and nines", None),
])
def test_log_has_the_words_and_the_bid(liars_agent, monkeypatch, words, understood):
    bot_will(monkeypatch, Bid("pair", K))
    liars_agent.voice.game.bids = [Bid("pair", 2)]
    hear(liars_agent, words)
    (line,) = logged(liars_agent)
    assert (line["heard"], line["understood"]) == (words, understood)


@pytest.mark.parametrize("tool, words, understood", [
    ("make_bid", "मैं pair of kings बोलूंगा", "pair of kings"),
    ("new_game", "new game", "new game"),
    ("repeat_last_bid", "last bid क्या थी?", "last bid"),
])
def test_log_has_what_the_model_understood(liars_agent, monkeypatch, tool, words, understood):
    bot_will(monkeypatch, *[Bid("pair", A)] * 2)
    assert hear(liars_agent, words) is True
    args = ("pair", "king") if tool == "make_bid" else ()
    asyncio.run(getattr(liars_agent, tool)(None, *args))
    assert [line["understood"] for line in logged(liars_agent)] == [understood]


def test_log_has_words_that_are_not_a_move(liars_agent, monkeypatch):
    hear(liars_agent, "Yes.")
    run_llm_node(liars_agent, monkeypatch, model_chunk("ok"))
    (line,) = logged(liars_agent)
    assert (line["heard"], line["understood"]) == ("Yes.", None)
    assert line["llm"] >= 0


@pytest.mark.parametrize("words", [
    "pair of kings", "Two pair, kings and...", "ace high, spades flush", "बादशाह का जोड़ा।",
    "three of a kind, threes", "liar", "new game", "Yes.", "जूट",
])
def test_bids_and_other_words_are_logged_as_they_were_heard(words):
    assert hide_cards(words) == words


@pytest.mark.parametrize("words, hidden", [
    ("my cards are king of hearts and 9 of clubs", "my cards are [card] of [card] and [card] of [card]"),
    ("Your cards: ten of spades, four of hearts.", "Your cards: [card] of [card], [card] of [card]."),
    ("pair, king of hearts and king of spades", "pair, [card] of [card] and [card] of [card]"),
    ("pair, king of hearts", "pair, [card] of [card]"),
    ("king, nine, four", "[card], [card], [card]"),  # not a bid, so maybe a hand
    ("मेरे पास हुकुम का बादशाह है", "मेरे पास [card] का [card] है"),
    ("किंग्स और हार्ट्स, देखो", "[card] और [card], देखो"),
    ("my cards are S of spades and एस of hearts", "my cards are [card] of [card] and [card] of [card]"),
    ("I have a nine, so pair of kings", "I have a [card], so pair of [card]"),
])
def test_card_values_are_never_logged(words, hidden):
    assert hide_cards(words) == hidden


def test_hidden_cards_stay_hidden_if_the_two_texts_do_not_match():
    words = "my cards are king of hearts, four of a kind, aces"
    assert "king" not in hide_cards(words, "four of a kind, aces")


@pytest.mark.parametrize("seed", range(20))
def test_log_never_has_my_cards_or_the_bots_cards(liars_agent, seed):
    """Play a whole game, and read my cards out loud in every round."""
    random.seed(seed)
    voice = liars_agent.voice = VoiceGame()
    liars_agent.speak(voice.start_text())
    while voice.game.winner is None:
        hear(liars_agent, f"wait, my cards are {show(voice.game.hands['human'])}")
        liars_agent.speak(voice.status())
        liars_agent.heard = ""
        hear(liars_agent, "liar" if voice.game.bids else "four of a kind, aces")
        if liars_agent.unconfirmed:  # the bot asked "Right?"
            hear(liars_agent, "yes")
    lines = logged(liars_agent)
    assert len(lines) >= 6
    for line in lines:
        assert cards_named_in(json.dumps(line, ensure_ascii=False)) == set()
        assert set(line) == {"time", "heard", "understood", "pause", "silence_wait", "llm", "voice", "total", "error"}


# --- the pause before a bid, for the tell report ---


@pytest.fixture
def table(waiting, monkeypatch):
    """A player who talks after a given pause. `records` is what the report will get."""
    waiting.clock = 1000.0
    waiting.voice.game.bids = [Bid("high_card", 2)]  # not an opening bid

    def state(old, new):
        return SimpleNamespace(old_state=old, new_state=new, created_at=waiting.clock, speech_timestamp=None)

    def bot_speaks(seconds=2.0):
        waiting.log.bot_state(state("listening", "speaking"))
        waiting.clock += seconds
        waiting.log.bot_state(state("speaking", "listening"))

    async def says(words, pause):
        waiting.clock += pause
        waiting.log.player_state(state("listening", "speaking"))
        waiting.clock += 1.0
        to_model = await waiting.turn(words)
        if to_model:
            async for _ in waiting.llm_node(ChatContext(), [], None):
                pass
        await asyncio.sleep(0.2)  # more than EXTRA_WAIT
        bot_speaks()

    async def no_tool(*_):
        yield model_chunk("ok")

    monkeypatch.setattr(agent.Agent.default, "llm_node", no_tool)
    waiting.says, waiting.bot_speaks, waiting.state = says, bot_speaks, state
    bot_speaks()
    return waiting


def pauses(table):
    return [round(record.pause, 1) if record.pause is not None else None for record in table.voice.records]


def test_pause_is_from_the_bots_last_sound_to_my_first_word(table, monkeypatch):
    bot_will(monkeypatch, Bid("pair", 9), Bid("pair", K))

    async def talk():
        await table.says("pair of fours", 1.5)
        await table.says("pair of queens", 2.5)

    asyncio.run(talk())
    assert pauses(table) == [1.5, 2.5]


@pytest.mark.parametrize("misheard", [
    "Ever.",  # the bot says its status line
    "S of spades",
    "pair of kings and nines",  # "Please say the whole bid again."
    "pair of",  # "Which rank?"
])
def test_misheard_bid_said_twice_keeps_the_first_pause(table, monkeypatch, misheard):
    bot_will(monkeypatch, Bid("pair", K), Bid("three_of_a_kind", 2))

    async def talk():
        await table.says(misheard, 3.0)
        await table.says("pair of nines", 0.4)
        await table.says("two pair, nines and fours", 1.0)  # the next bid has its own pause

    asyncio.run(talk())
    assert pauses(table) == [3.0, 1.0]


@pytest.mark.parametrize("question", ["What are my cards?", "मेरे पत्ते", "Who started this round?"])
def test_question_before_a_bid_leaves_its_pause_out(table, monkeypatch, question):
    bot_will(monkeypatch, Bid("pair", K), Bid("three_of_a_kind", 2))

    async def talk():
        await table.says(question, 3.0)
        await table.says("pair of nines", 2.0)
        await table.says("two pair, nines and fours", 1.0)

    asyncio.run(talk())
    assert pauses(table) == [None, 1.0]


def test_question_about_the_last_bid_leaves_the_pause_out(table, monkeypatch):
    bot_will(monkeypatch, Bid("pair", K))

    async def talk():
        await table.turn("What was the last bid?")
        await table.repeat_last_bid(None)  # the model reads this question
        table.bot_speaks()
        await table.says("pair of nines", 2.0)

    asyncio.run(talk())
    assert pauses(table) == [None]


def test_start_before_the_bot_had_finished_leaves_the_pause_out(table, monkeypatch):
    bot_will(monkeypatch, Bid("pair", K))

    async def talk():
        table.log.bot_state(table.state("listening", "speaking"))
        table.log.player_state(table.state("listening", "speaking"))
        table.clock += 1
        table.log.bot_state(table.state("speaking", "listening"))
        await table.turn("pair of")  # the first try
        await asyncio.sleep(0.2)
        table.bot_speaks()
        await table.says("nines", 2.0)

    asyncio.run(talk())
    assert pauses(table) == [None]


def test_liar_and_new_game_also_end_the_first_try(table, monkeypatch):
    bot_will(monkeypatch, *[Bid("pair", K)] * 3)

    async def talk():
        await table.says("Ever.", 9.0)
        await table.says("liar", 1.0)
        table.voice.game.turn, table.voice.game.bids = "human", [Bid("high_card", 2)]
        await table.says("pair of nines", 2.0)

    asyncio.run(talk())
    assert pauses(table) == [2.0]


# --- the tell report at the end of a game ---


def finish_game(liars_agent, monkeypatch):
    """The human has 5 cards and makes a bluff that the bot calls."""
    liars_agent.voice.game.card_counts["human"] = 5
    liars_agent.voice.game.bids = [Bid("pair", 9)]
    bot_will(monkeypatch, None)
    hear(liars_agent, "four of a kind, aces")
    hear(liars_agent, "yes")  # the answer to "Right?"


def test_bot_says_the_report_after_the_last_round_only(liars_agent, monkeypatch):
    bot_will(monkeypatch, None, Bid("pair", 2))
    hear(liars_agent, "pair of aces")
    assert "bluffed" not in liars_agent.said[0]
    liars_agent.voice.game.hands = {"human": HUMAN_CARDS, "bot": BOT_CARDS}
    liars_agent.voice.game.turn = "human"
    finish_game(liars_agent, monkeypatch)
    assert liars_agent.said[-1].endswith(
        "I win the game. Say new game. You bluffed 2 times and I caught 2. "
        "Not enough bids to compare your pauses. Play again. "
        "That is only this session. It does not show when you are lying."
    )


def test_bot_also_says_the_report_when_i_win(liars_agent):
    liars_agent.voice.game.card_counts["bot"] = 5
    liars_agent.voice.game.bids = [Bid("four_of_a_kind", A)]
    hear(liars_agent, "liar")
    assert "You win the game. Say new game. You bluffed 0 times" in liars_agent.said[0]


def test_full_report_is_on_the_screen_and_my_cards_stay_at_the_bottom(liars_agent, monkeypatch, capsys):
    finish_game(liars_agent, monkeypatch)
    screen = last_screen(capsys)
    start = screen.index("Tell report")
    assert screen[start + 1:start + 4] == ["Bids: 1", "Bluffs: 1", "Bluffs caught: 1"]
    assert screen[-1].startswith("Your cards:")


def test_report_adds_up_all_games(liars_agent, monkeypatch):
    finish_game(liars_agent, monkeypatch)
    bot_will(monkeypatch, *[Bid("pair", 2)] * 2)
    liars_agent.heard = "new game"
    asyncio.run(liars_agent.new_game(None))
    assert liars_agent.voice.game.winner is None
    liars_agent.voice.game.hands = {"human": HUMAN_CARDS, "bot": BOT_CARDS}
    liars_agent.voice.game.turn = "human"
    finish_game(liars_agent, monkeypatch)
    assert "You bluffed 2 times and I caught 2." in liars_agent.said[-1]


# --- the screen ---


def last_screen(capsys):
    """What is left on the screen after the last time it was cleared."""
    return capsys.readouterr().out.split(agent.CLEAR_SCREEN)[-1].splitlines()


def test_screen_has_only_the_last_turn_and_my_cards_at_the_bottom(liars_agent, monkeypatch, capsys):
    bot_will(monkeypatch, Bid("pair", J), Bid("pair", K))
    hear(liars_agent, "pair of nines")
    hear(liars_agent, "pair of queens")
    assert last_screen(capsys) == [
        "Heard:      pair of queens",
        "Bot says:   You bid pair of queens. I bid pair of kings.",
        "Last bid:   pair of kings",
        "Bot has:    3 cards",
        "Your cards: king of spades, nine of hearts, four of diamonds",
    ]


def test_error_is_shown_at_once_and_on_the_next_screen_only(liars_agent, capsys):
    liars_agent.on_error(service_error(500))
    assert "500" in last_screen(capsys)[0]
    liars_agent.speak("Your bid.")
    screen = last_screen(capsys)
    assert screen[0].startswith("Error:") and "500" in screen[0]
    assert screen[-1].startswith("Your cards:")
    liars_agent.speak("Your bid.")
    assert "Error" not in " ".join(last_screen(capsys))


@pytest.fixture
def debug_log(tmp_path):
    """The real LiveKit console, with its output sent to a file."""
    root, console = logging.getLogger(), agent.AgentsConsole.get_instance().console
    old_handlers, old_file = root.handlers[:], console.file
    console._color_system = ColorSystem.TRUECOLOR  # as in a real terminal
    agent.new_errors.clear()
    agent.move_logs_to(tmp_path / "debug.log")
    root.addHandler(agent.AgentsConsole.get_instance()._log_handler)  # LiveKit does this when it starts
    yield tmp_path / "debug.log"
    root.handlers, console.file = old_handlers, old_file
    agent.new_errors.clear()


def test_livekit_logs_go_to_the_file_and_not_to_the_screen(debug_log, capsys):
    logging.getLogger("livekit.agents").warning("a warning from LiveKit")
    agent.AgentsConsole.get_instance().print("Starting console mode")
    out, err = capsys.readouterr()
    assert out == err == ""
    assert "a warning from LiveKit" in debug_log.read_text(encoding="utf-8")
    assert "\033" not in debug_log.read_text(encoding="utf-8")  # no colour codes, so the file is easy to read
    assert "Starting console mode" in debug_log.read_text(encoding="utf-8")


def test_logged_error_is_one_line_on_the_screen_and_whole_in_the_file(debug_log, capsys):
    try:
        raise RuntimeError("a long story")
    except RuntimeError:
        logging.getLogger("livekit.agents").exception("failed to say text")
        logging.getLogger("livekit.agents").exception("failed to say text")  # LiveKit often does this
    assert capsys.readouterr().out == "Error: failed to say text (RuntimeError)\n"
    assert "a long story" in debug_log.read_text(encoding="utf-8")


# --- state.json, for the web page ---


def state_of(liars_agent):
    return json.loads(liars_agent.state_file.read_text(encoding="utf-8"))


def short(cards):
    """The cards as the page gets them."""
    names = {11: "J", 12: "Q", 13: "K", 14: "A"}
    cards = sorted(cards, key=lambda card: card.rank, reverse=True)
    return [{"rank": names.get(card.rank, str(card.rank)), "suit": card.suit} for card in cards]


def test_state_in_the_middle_of_a_round(liars_agent, monkeypatch):
    bot_will(monkeypatch, Bid("pair", K))
    hear(liars_agent, "pair of nines")
    assert state_of(liars_agent) == {
        "turn": "human",
        "winner": None,
        "bot_talking": False,
        "last_bid": "pair of kings",
        "heard": "pair of nines",
        "bot_card_count": 3,
        "my_cards": short(HUMAN_CARDS),
        "reveal": None,
        "report": None,
    }


def test_page_keeps_the_old_picture_until_the_speech_is_done(liars_agent, monkeypatch):
    liars_agent.speak("Your bid.")
    old = state_of(liars_agent)
    liars_agent.speech_takes_time = True
    bot_will(monkeypatch, None, Bid("pair", 2))
    hear(liars_agent, "pair of aces")  # the bot calls
    talking = state_of(liars_agent)
    assert talking.pop("bot_talking") is True
    assert talking.pop("heard") == "pair of aces"
    assert talking == {key: old[key] for key in talking}  # no new bid, result or card
    liars_agent.last_speech.end()
    new = state_of(liars_agent)
    assert new["bot_talking"] is False
    assert new["reveal"]["bid"] == "pair of aces"
    assert new["my_cards"] == short(liars_agent.voice.game.hands["human"]) != old["my_cards"]


def test_page_has_no_cards_during_the_first_speech(liars_agent):
    liars_agent.speech_takes_time = True
    liars_agent.speak(liars_agent.voice.start_text())
    assert state_of(liars_agent) == {"bot_talking": True}


def test_page_is_not_updated_by_an_old_speech_while_a_new_one_is_playing(liars_agent, monkeypatch):
    liars_agent.speak("Your bid.")
    liars_agent.speech_takes_time = True
    liars_agent.speak("Your bid.")
    first = liars_agent.last_speech
    bot_will(monkeypatch, Bid("pair", K))
    liars_agent.heard = "pair of nines"
    liars_agent.play(lambda: liars_agent.bid(Bid("pair", 9)))
    first.end()
    assert state_of(liars_agent)["last_bid"] is None
    liars_agent.last_speech.end()
    assert state_of(liars_agent)["last_bid"] == "pair of kings"


def test_page_is_updated_at_once_if_there_is_no_speech(liars_agent, monkeypatch):
    def no_speech(*_, **__):
        raise RuntimeError("AgentSession isn't running")

    monkeypatch.setattr(liars_agent.session, "say", no_speech)
    bot_will(monkeypatch, Bid("pair", K))
    with pytest.raises(RuntimeError):
        hear(liars_agent, "pair of nines")
    state = state_of(liars_agent)
    assert (state["last_bid"], state["bot_talking"]) == ("pair of kings", False)


class FakeSpeakers(AudioOutput):
    """Plays the sound in real time, but nobody hears it."""

    def __init__(self):
        super().__init__(label="test", capabilities=AudioOutputCapabilities(pause=False), sample_rate=24000)
        self.length, self.timer = 0.0, None

    async def capture_frame(self, frame):
        await super().capture_frame(frame)
        if not self.length:
            self.on_playback_started(created_at=time.time())
        self.length += frame.duration

    def flush(self):
        super().flush()
        self.timer = asyncio.get_running_loop().call_later(self.length, self.stop, False)

    def clear_buffer(self):
        if self.timer:
            self.timer.cancel()
        self.stop(True)

    def stop(self, interrupted):
        if self.length:
            length, self.length = self.length, 0.0
            self.on_playback_finished(playback_position=length, interrupted=interrupted)


@pytest.mark.parametrize("ending", ["finished", "interrupted", "failed"])
def test_page_is_updated_however_a_real_speech_ends(tmp_path, monkeypatch, ending):
    """A real LiveKit session, so this tests the real SpeechHandle."""
    bot_will(monkeypatch, Bid("pair", K))
    can_fail = []

    class FakeSpeaker:
        async def frames(self, lines):
            for _ in range(8):
                yield AudioFrame(bytes(4800), 24000, 1, 2400)  # 0.1 seconds
            if can_fail:
                raise RuntimeError("the voice failed")

    async def talk():
        if ending == "failed":  # LiveKit reports this planned error again at the end. Keep it quiet
            asyncio.get_running_loop().set_exception_handler(lambda *_: None)
        liar = LiarsPokerAgent(FakeSpeaker(), TurnLog(tmp_path / "turns.jsonl"), tmp_path / "state.json")
        liar.voice = voice_game()
        session = AgentSession(vad=None)
        session.output.audio = FakeSpeakers()
        await session.start(liar)
        await asyncio.sleep(1.2)  # the first speech
        if ending == "failed":
            can_fail.append(True)
        liar.heard = "pair of nines"
        liar.play(lambda: liar.bid(Bid("pair", 9)))
        speech = liar.speech
        await asyncio.sleep(0.4)
        during = state_of(liar)
        if ending == "interrupted":
            speech.interrupt()
        await asyncio.wait_for(speech, 5)
        await asyncio.sleep(0.05)
        after = state_of(liar)
        await session.aclose()
        return during, after, speech.interrupted

    during, after, interrupted = asyncio.run(talk())
    assert interrupted is (ending == "interrupted")
    if ending != "failed":  # a failed speech may end before this moment
        assert (during["bot_talking"], during["last_bid"]) == (True, None)
    assert (after["bot_talking"], after["last_bid"]) == (False, "pair of kings")


def test_state_has_the_words_as_soon_as_they_are_heard(waiting):
    asyncio.run(waiting.turn("pair of"))  # the bot still waits for more words
    assert waiting.said == []
    assert state_of(waiting)["heard"] == "pair of"


def test_both_hands_are_shown_after_liar_until_my_next_bid(liars_agent, monkeypatch):
    bot_will(monkeypatch, None, Bid("pair", 2), Bid("four_of_a_kind", A))
    hear(liars_agent, "pair of aces")
    reveal = {
        "bid": "pair of aces",
        "bidder": "human",
        "was_true": False,
        "loser": "human",
        "my_cards": short(HUMAN_CARDS),
        "bot_cards": short(BOT_CARDS),
    }
    assert state_of(liars_agent)["reveal"] == reveal
    liars_agent.voice.game.turn, liars_agent.voice.game.bids = "human", [Bid("pair", 2)]
    hear(liars_agent, "What are my cards?")
    hear(liars_agent, "high card two")  # refused, because it is too low
    assert state_of(liars_agent)["reveal"] == reveal
    hear(liars_agent, "pair of nines")
    assert state_of(liars_agent)["reveal"] is None


def test_state_has_the_report_after_the_game_until_a_new_game(liars_agent, monkeypatch):
    finish_game(liars_agent, monkeypatch)
    state = state_of(liars_agent)
    assert state["winner"] == "bot"
    assert state["report"].startswith("Tell report\nBids: 1\n")
    assert state["reveal"]["loser"] == "human"
    liars_agent.heard = "new game"
    bot_will(monkeypatch, Bid("pair", 2))
    asyncio.run(liars_agent.new_game(None))
    state = state_of(liars_agent)
    assert (state["winner"], state["report"], state["reveal"]) == (None, None, None)


def test_page_never_reads_half_a_file(tmp_path, monkeypatch):
    """The old state stays until the new one is complete."""
    path = tmp_path / "state.json"
    write_state(path, {"turn": "human"})
    seen = []
    real_replace = os.replace
    monkeypatch.setattr(os, "replace", lambda new, old: (
        seen.append((json.loads(old.read_text(encoding="utf-8")), json.loads(new.read_text(encoding="utf-8")))), real_replace(new, old)))
    write_state(path, {"turn": "bot"})
    assert seen == [({"turn": "human"}, {"turn": "bot"})]
    assert [file.name for file in tmp_path.iterdir()] == ["state.json"]


@pytest.mark.parametrize("refusals, turn", [(3, "bot"), (1000, "human")])
def test_refused_rename_is_tried_again_and_then_skipped(tmp_path, monkeypatch, refusals, turn):
    """Windows refuses the rename while web.py reads the file. That must not stop the game."""
    path = tmp_path / "state.json"
    write_state(path, {"turn": "human"})
    tries, waits = [], []
    real_replace = os.replace

    def replace(new, old):
        tries.append(1)
        if len(tries) <= refusals:
            raise PermissionError
        real_replace(new, old)

    monkeypatch.setattr(os, "replace", replace)
    monkeypatch.setattr("page_state.time.sleep", waits.append)
    write_state(path, {"turn": "bot"})
    assert json.loads(path.read_text(encoding="utf-8")) == {"turn": turn}
    assert len(waits) == min(refusals, 20) and sum(waits) <= 1.001


def test_stop_program_from_another_thread_is_like_ctrl_c():
    """The console runs the agent in its own thread."""
    with pytest.raises(KeyboardInterrupt):
        threading.Thread(target=agent.stop_program).start()
        time.sleep(2)


@pytest.mark.parametrize("seed", range(30))
def test_state_never_has_the_bots_cards_before_they_are_shown(liars_agent, monkeypatch, seed):
    """Play a full game with the real bot, and check the file after every single write.

    While the bot talks, the page must also have no new bid, result or card of mine.
    """
    random.seed(seed)
    voice = liars_agent.voice = VoiceGame()
    checked = []
    old_picture = {}

    def write_and_check(path, state):
        write_state(path, state)
        state, game = state_of(liars_agent), voice.game
        if state.pop("bot_talking"):
            assert state == old_picture
            return
        old_picture.clear()
        old_picture.update(state)
        reveal = state.pop("reveal")
        if reveal:  # only the cards of a round that is over
            assert reveal["bot_cards"] == short(voice.last_result.hands["bot"])
            assert game.winner or voice.last_result.hands is not game.hands
        assert state.pop("my_cards") == short(game.hands["human"])
        assert state.pop("bot_card_count") == len(game.hands["bot"])
        assert state.pop("last_bid") == (describe(game.bids[-1]) if game.bids else None)
        assert " ".join(said).endswith(state.pop("heard") or "")  # only my own words
        assert state.pop("report") == (full_report(make_report(voice.records)) if game.winner else None)
        assert state.pop("turn") == game.turn
        assert state.pop("winner") == game.winner
        assert state == {}  # nothing that this test does not know
        checked.append(bool(reveal))

    monkeypatch.setattr(agent, "write_state", write_and_check)
    said = []
    liars_agent.speech_takes_time = True
    liars_agent.speak(voice.start_text())
    liars_agent.last_speech.end()
    while voice.game.winner is None:
        last = voice.game.bids[-1] if voice.game.bids else None
        higher = [bid for bid in all_bids() if last is None or is_higher(bid, last)]
        move = describe(random.choice(higher[:15])) if higher and random.random() < 0.7 else "liar"
        for words in (random.choice(["Ever.", "What are my cards?", "high card two"]), move, "yes"):
            if words == "yes" and not liars_agent.unconfirmed:
                continue  # "yes" only answers the bot's "Right?"
            said.append(words)
            if hear(liars_agent, words):
                liars_agent.say_status()  # what happens when the model calls no tool
            liars_agent.last_speech.end()
    assert len(checked) >= 10 and True in checked and False in checked


# --- when the Sarvam credits are finished ---


def service_error(status):
    """An error as LiveKit reports it, for speech to text, the model or the voice."""
    error = APIStatusError("No credits available.", status_code=status)
    return SimpleNamespace(error=SimpleNamespace(error=error), source=SimpleNamespace())


@pytest.fixture
def stops(monkeypatch):
    stops = []
    monkeypatch.setattr(agent, "stop_program", lambda: stops.append("stop"))
    return stops


def test_error_402_prints_one_clear_line_and_stops_once(liars_agent, stops, monkeypatch, capsys):
    monkeypatch.setattr(agent.atexit, "register", lambda show, text: show(text))  # exit now
    liars_agent.on_error(service_error(402))
    liars_agent.on_error(service_error(402))  # the voice and the model fail at the same time
    assert capsys.readouterr().out.count("Sarvam credits are finished") == 1
    assert stops == ["stop"]
    assert "402" in logged(liars_agent)[0]["error"]


@pytest.mark.parametrize("status", [429, 500, 503])
def test_other_errors_do_not_stop_the_program(liars_agent, stops, capsys, status):
    liars_agent.on_error(service_error(status))
    assert "credits" not in capsys.readouterr().out
    assert stops == []
    assert str(status) in logged(liars_agent)[0]["error"]


class NoCreditsStream:
    """Sarvam refuses every line."""

    def __init__(self, log):
        self.log = log

    def push_text(self, text):
        self.log.append(text)

    def end_input(self):
        pass

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_):
        pass

    async def __aiter__(self):
        raise APIStatusError("No credits available.", status_code=402)
        yield


def test_common_lines_stop_at_the_first_402(tmp_path):
    asked = []
    speaker = Speaker(SimpleNamespace(stream=lambda: NoCreditsStream(asked)), tmp_path)
    asyncio.run(speaker.prepare_common_lines())
    assert len(asked) == 1


def test_script_stops_at_the_first_402(tmp_path, monkeypatch):
    asked = []
    monkeypatch.setattr(make_audio, "AUDIO_FOLDER", tmp_path)
    monkeypatch.setattr(make_audio, "make_tts", lambda: SimpleNamespace(stream=lambda: NoCreditsStream(asked)))
    with pytest.raises(SystemExit, match="^Sarvam credits are finished$"):
        make_audio.main(["--make"])
    assert len(asked) == 1


# --- the audio of a line ---


class FakeStream:
    """Stands in for the Sarvam text to speech stream."""

    def __init__(self, log):
        self.log = log

    def push_text(self, text):
        self.text = text

    def end_input(self):
        pass

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_):
        pass

    async def __aiter__(self):
        for part in (1, 2, 3):
            self.log.append(f"made {part}")
            yield SimpleNamespace(frame=sound(f"{self.text} {part}"))


def sound(text):
    """A frame whose samples are the text, so a test can see which line it belongs to."""
    data = text.encode().ljust(480, b" ")
    return AudioFrame(data, sample_rate=24000, num_channels=1, samples_per_channel=len(data) // 2)


def texts(frames):
    return [bytes(frame.data).decode().strip() for frame in frames]


def fake_tts(log, stream=FakeStream):
    return SimpleNamespace(stream=lambda: stream(log))


def play_lines(speaker, *lines):
    async def play():
        return [frame async for frame in speaker.frames([(line, True) for line in lines])]

    return asyncio.run(play())


def test_whole_line_is_made_before_it_plays_and_is_made_only_once(tmp_path):
    log = []
    speaker = Speaker(fake_tts(log), tmp_path)

    async def play():
        async for _ in speaker.frames([("Hello.", True)]):
            log.append("played")

    asyncio.run(play())
    assert log[:3] == ["made 1", "made 2", "made 3"] and "played" in log[3:]
    log.clear()
    asyncio.run(play())
    assert set(log) == {"played"}


def test_every_line_is_started_at_once_and_played_in_order(tmp_path):
    """The second line is made while the first one plays, so nobody waits for it."""
    log = []

    class SlowStream(FakeStream):
        async def __aiter__(self):
            log.append(f"started {self.text}")
            await asyncio.sleep(0.02 if self.text == "One." else 0)
            yield SimpleNamespace(frame=sound(self.text))

    frames = play_lines(Speaker(fake_tts(log, SlowStream), tmp_path), "One.", "Two.")
    assert texts(frames) == ["One.", "Two."]
    assert log == ["started One.", "started Two."]


# --- saved audio ---


def test_saved_line_is_used_again_after_a_restart(tmp_path):
    first = play_lines(Speaker(fake_tts(log := []), tmp_path), "I bid pair of kings.")
    assert log == ["made 1", "made 2", "made 3"]
    log.clear()
    again = play_lines(Speaker(fake_tts(log), tmp_path), "I bid pair of kings.")
    assert log == []  # nothing was made, so nothing was paid
    assert b"".join(bytes(f.data) for f in again) == b"".join(bytes(f.data) for f in first)
    assert {f.sample_rate for f in again} == {24000}


@pytest.mark.parametrize("setting, value", [
    ("speaker", "other_voice"), ("model", "other_model"), ("speech_sample_rate", 16000),
    ("output_audio_codec", "wav"), ("target_language_code", "hi-IN"),
])
def test_other_voice_model_or_setting_does_not_use_the_old_audio(tmp_path, monkeypatch, setting, value):
    play_lines(Speaker(fake_tts(log := []), tmp_path), "Your bid.")
    log.clear()
    monkeypatch.setitem(agent.TTS_SETTINGS, setting, value)
    play_lines(Speaker(fake_tts(log), tmp_path), "Your bid.")
    assert log != []


def test_line_that_failed_half_way_is_not_saved(tmp_path):
    class BrokenStream(FakeStream):
        async def __aiter__(self):
            yield SimpleNamespace(frame=sound("half"))
            raise APIError("broken")

    with pytest.raises(APIError):
        play_lines(Speaker(fake_tts([], BrokenStream), tmp_path), "Your bid.")
    assert list(tmp_path.iterdir()) == []


def test_unreadable_file_is_made_again(tmp_path):
    speaker = Speaker(fake_tts(log := []), tmp_path)
    speaker.file_for("Your bid.").write_bytes(b"not audio")
    play_lines(speaker, "Your bid.")
    assert log == ["made 1", "made 2", "made 3"]


def test_line_with_no_sound_is_not_saved(tmp_path):
    class EmptyStream(FakeStream):
        async def __aiter__(self):
            return
            yield

    play_lines(Speaker(fake_tts([], EmptyStream), tmp_path), "Your bid.")
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize("seed", range(20))
def test_lines_with_my_cards_are_never_saved(liars_agent, tmp_path, monkeypatch, seed):
    """Play a whole game with the real Speaker, and look at every line that is saved."""
    random.seed(seed)
    speaker = liars_agent.speaker = Speaker(fake_tts([]), tmp_path)
    saved, real_save = [], speaker.save
    monkeypatch.setattr(speaker, "save", lambda line, frames: (saved.append(line), real_save(line, frames)))
    sounds = []

    def say(line, *, audio, add_to_chat_ctx, allow_interruptions):
        async def listen():
            return [frame async for frame in audio]

        sounds.append(asyncio.run(listen()))
        return FakeSpeech(ended=True)

    monkeypatch.setattr(liars_agent.session, "say", say)
    voice = liars_agent.voice = VoiceGame()
    spoken_cards = []
    real_for_player = voice.for_player
    monkeypatch.setattr(voice, "for_player", lambda line: (spoken_cards.append(show(voice.game.hands["human"])), real_for_player(line))[1])
    liars_agent.speak(voice.start_text())
    while voice.game.winner is None:
        liars_agent.heard = "liar"
        if voice.game.bids:
            liars_agent.play(voice.human_calls_liar)
        else:
            liars_agent.play(lambda: voice.human_bid(Bid("four_of_a_kind", A)))
    assert spoken_cards and sounds
    assert saved and len(list(tmp_path.iterdir())) == len(set(saved))
    for line in saved:
        assert "Your cards" not in line
        assert not any(cards in line for cards in spoken_cards)


def test_bot_bid_is_always_a_line_of_its_own(monkeypatch):
    """So the saved audio of "I bid pair of jacks." fits everywhere."""
    bot_will(monkeypatch, *[Bid("pair", J)] * 2, None, *[Bid("pair", J)] * 2)
    voice = voice_game(starter="bot")
    texts = [voice.start_text()]
    voice = voice_game(starter="human")
    texts += [voice.human_bid(Bid("pair", 9)), voice.human_bid(Bid("pair", K))]
    for text in texts:
        assert "I bid pair of jacks." in text.split("\n")


# --- the script that makes the audio of every bot bid ---


def test_script_has_one_line_for_every_bot_bid():
    lines = make_audio.bid_lines()
    assert len(lines) == len(set(lines)) == len(all_bids()) == len(list(every_bid()))
    assert "I bid pair of kings." in lines


def test_script_only_counts_until_it_is_told_to_make(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(make_audio, "AUDIO_FOLDER", tmp_path)
    monkeypatch.setattr(make_audio, "make_tts", lambda: pytest.fail("Sarvam must not be called"))
    make_audio.main([])
    lines = make_audio.bid_lines()
    characters = sum(len(line) for line in lines)
    out = capsys.readouterr().out
    assert f"{len(lines)} lines" in out and f"{characters:,} characters" in out
    assert f"{characters * 2 / 1000:.2f} rupees" in out


def test_script_makes_only_the_missing_lines(tmp_path, monkeypatch):
    log = []
    monkeypatch.setattr(make_audio, "AUDIO_FOLDER", tmp_path)
    monkeypatch.setattr(make_audio, "make_tts", lambda: fake_tts(log))
    monkeypatch.setattr(make_audio, "bid_lines", lambda: ["I bid two high.", "I bid three high."])
    play_lines(Speaker(fake_tts([]), tmp_path), "I bid two high.")
    make_audio.main(["--make"])
    assert log == ["made 1", "made 2", "made 3"]
    assert len(list(tmp_path.iterdir())) == 2


def test_bid_result_and_new_round_are_separate_lines(monkeypatch):
    bot_will(monkeypatch, None, Bid("pair", J))
    voice = voice_game(starter="human")
    lines = voice.human_bid(Bid("pair", A)).split("\n")
    assert lines == [
        "You bid pair of aces.",
        "Liar!",
        "I had king of hearts, seven of clubs, two of spades.",
        "It was false. You lose.",
        "Round 1.",
        "{my cards}",
        "I bid pair of jacks.",
    ]


# --- four of a kind and straight flush are checked with the player first ---

KINGS_FOUR = Bid("four_of_a_kind", K)
RIGHT_KINGS = "I heard four of a kind, kings. Right?"


def asked_right(liars_agent):
    """Today's game (18 December 2026): "pair of kings" was heard as "Four of King."."""
    assert hear(liars_agent, "Four of King.") is True  # code leaves it to the model
    asyncio.run(liars_agent.make_bid(None, "four_of_a_kind", "king", "null", "null"))
    assert liars_agent.said == [RIGHT_KINGS]


def test_four_of_king_is_asked_about_and_not_played(liars_agent):
    asked_right(liars_agent)
    assert liars_agent.voice.game.bids == []
    assert liars_agent.heard == ""


def test_the_line_is_made_from_a_template():
    assert agent.right_line(KINGS_FOUR) == RIGHT_KINGS
    spades = Bid("straight_flush", 9, suit="spades")
    assert agent.right_line(spades) == f"I heard {describe(spades)}. Right?"
    assert agent.SAY_BID_AGAIN in agent.COMMON_LINES


def test_a_clear_straight_flush_is_asked_about_without_the_model(liars_agent):
    bid = Bid("straight_flush", 9, suit="spades")
    assert hear(liars_agent, describe(bid)) is False
    assert liars_agent.said == [agent.right_line(bid)]
    assert liars_agent.voice.game.bids == []


@pytest.mark.parametrize("words", ["yes", "Yes.", "haan", "Haan.", "correct", "हाँ", "हां।", "Yes, four of a kind."])
def test_yes_plays_the_bid(liars_agent, monkeypatch, words):
    bot_will(monkeypatch, Bid("straight_flush", 9, suit="hearts"))
    asked_right(liars_agent)
    assert hear(liars_agent, words) is False  # the answer never goes to the model
    assert liars_agent.voice.game.bids[0] == KINGS_FOUR
    assert liars_agent.said[1] == "You bid four of a kind, kings. I bid " + describe(Bid("straight_flush", 9, suit="hearts")) + "."


@pytest.mark.parametrize("words", ["no", "No.", "nahi", "galat", "नहीं।", "गलत", "No, pair of kings."])
def test_no_asks_for_the_bid_again(liars_agent, monkeypatch, words):
    asked_right(liars_agent)
    assert hear(liars_agent, words) is False
    assert liars_agent.said[1] == agent.SAY_BID_AGAIN == "Please say your bid again."
    assert liars_agent.voice.game.bids == []
    bot_will(monkeypatch, Bid("pair", A))
    hear(liars_agent, "Pair of kings.")  # the next words are a new bid
    assert liars_agent.voice.game.bids == [Bid("pair", K), Bid("pair", A)]


def test_other_words_ask_once_more_and_then_the_bid_is_said_again(liars_agent):
    asked_right(liars_agent)
    assert hear(liars_agent, "clubs.") is False
    assert liars_agent.said[1] == RIGHT_KINGS
    assert hear(liars_agent, "तो वो") is False
    assert liars_agent.said[2] == agent.SAY_BID_AGAIN
    assert liars_agent.voice.game.bids == []


def test_yes_after_asking_once_more_plays_the_bid(liars_agent, monkeypatch):
    bot_will(monkeypatch, Bid("straight_flush", 9, suit="hearts"))
    asked_right(liars_agent)
    hear(liars_agent, "hmm")
    hear(liars_agent, "haan")
    assert liars_agent.voice.game.bids[0] == KINGS_FOUR


def test_a_four_of_a_kind_the_game_refuses_is_refused_at_once(liars_agent):
    liars_agent.voice.game.bids = [Bid("four_of_a_kind", A)]
    hear(liars_agent, "four of a kind, kings")
    assert "not higher" in liars_agent.said[0]
    assert hear(liars_agent, "yes") is True  # nothing waits for an answer: it goes to the model


def test_lower_hands_are_not_asked_about(liars_agent, monkeypatch):
    bot_will(monkeypatch, Bid("four_of_a_kind", A))
    hear(liars_agent, "three of a kind, kings")
    assert liars_agent.said == ["You bid three of a kind, kings. I bid four of a kind, aces."]


@pytest.mark.parametrize("answers", [["yes"], ["hmm", "haan"], ["no", "four of a kind, kings", "yes"]])
def test_a_bid_said_back_keeps_the_pause_before_the_first_try(table, monkeypatch, answers):
    bot_will(monkeypatch, Bid("straight_flush", 9, suit="hearts"))

    async def talk():
        await table.says("four of a kind, kings", 3.0)
        for answer in answers:
            await table.says(answer, 0.4)

    asyncio.run(talk())
    assert table.voice.game.bids[1] == KINGS_FOUR  # bids[0] is the table's own
    assert pauses(table) == [3.0]


@pytest.mark.parametrize("words", ["ha", "Ha ha.", "हा", "हा हा।"])
def test_ha_is_not_a_yes(liars_agent, words):
    asked_right(liars_agent)
    assert hear(liars_agent, words) is False
    assert liars_agent.said[1] == RIGHT_KINGS  # asked once more
    assert liars_agent.voice.game.bids == []
