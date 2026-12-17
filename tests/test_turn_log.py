"""Tests for the log file, with made-up times. No microphone and no internet."""

import json
from types import SimpleNamespace

import pytest

from turn_log import STOP_NOTICED, TurnLog


@pytest.fixture
def log(tmp_path):
    clock = SimpleNamespace(now=100.0)
    log = TurnLog(tmp_path / "turns.jsonl", now=lambda: clock.now)
    log.clock = clock
    return log


def lines(log):
    return [json.loads(line) for line in log.path.read_text(encoding="utf-8").splitlines()] if log.path.exists() else []


def state(old, new, at):
    return SimpleNamespace(old_state=old, new_state=new, created_at=at, speech_timestamp=None)


def bot(log, old, new, at):
    log.bot_state(state(old, new, at))


def player_starts(log, at):
    log.player_state(state("listening", "speaking", at))


def words(log, stopped_at, turn_ended_at):
    log.clock.now = turn_ended_at
    log.words(stopped_at)


def test_one_turn_has_every_time(log):
    bot(log, "speaking", "listening", 100.0)
    player_starts(log, 103.5)
    words(log, stopped_at=105.0, turn_ended_at=105.2)
    log.model(0.35)
    log.clock.now = 105.8
    log.answered("pair of nines", "pair of nines")
    bot(log, "listening", "speaking", 106.0)
    (line,) = lines(log)
    assert line.pop("time")
    assert line == {
        "heard": "pair of nines",
        "understood": "pair of nines",
        "pause": 3.5,
        "silence_wait": round(0.2 + STOP_NOTICED, 2),
        "llm": 0.35,
        "voice": 0.2,
        "total": round(1.0 + STOP_NOTICED, 2),
        "error": None,
    }


def test_no_model_call_is_written_as_zero(log):
    words(log, 105.0, 105.2)
    log.answered("liar", "liar")
    bot(log, "listening", "speaking", 105.5)
    assert lines(log)[0]["llm"] == 0


def test_bid_said_in_two_parts_is_one_line_timed_from_the_last_word(log):
    bot(log, "speaking", "listening", 100.0)
    player_starts(log, 102.0)
    words(log, 103.0, 103.2)  # "pair of"
    player_starts(log, 104.0)
    words(log, 105.0, 105.2)  # "nines"
    log.answered("pair of nines", "pair of nines")
    bot(log, "listening", "speaking", 105.5)
    (line,) = lines(log)
    assert line["pause"] == 2.0  # up to the first word
    assert line["total"] == round(0.5 + STOP_NOTICED, 2)


def test_extra_second_is_part_of_the_silence_wait(log):
    words(log, 105.0, 105.2)
    log.waited(1.0)
    log.answered("pair of", None)
    bot(log, "listening", "speaking", 106.4)
    assert lines(log)[0]["silence_wait"] == round(1.2 + STOP_NOTICED, 2)


def test_cough_before_the_words_does_not_count_as_the_start(log):
    bot(log, "speaking", "listening", 100.0)
    player_starts(log, 101.0)
    player_starts(log, 104.0)
    words(log, 105.0, 105.2)
    log.answered("liar", "liar")
    bot(log, "listening", "speaking", 105.5)
    assert lines(log)[0]["pause"] == 4.0


def test_no_pause_when_the_player_talks_over_the_bot(log):
    bot(log, "speaking", "listening", 100.0)
    bot(log, "listening", "speaking", 101.0)
    player_starts(log, 102.0)
    bot(log, "speaking", "listening", 102.1)
    words(log, 103.0, 103.2)
    log.answered("liar", "liar")
    bot(log, "listening", "speaking", 103.5)
    assert lines(log)[0]["pause"] is None


def test_no_pause_when_the_player_started_just_before_the_bot_stopped(log):
    """LiveKit tells us about the start late, so the bot may have stopped by then."""
    bot(log, "initializing", "speaking", 98.0)
    bot(log, "speaking", "listening", 100.0)
    log.player_state(SimpleNamespace(new_state="speaking", created_at=100.1, speech_timestamp=99.9))
    words(log, 101.0, 101.2)
    assert log.turn["pause"] is None


def test_no_pause_when_the_player_starts_before_the_answer_can_be_heard(log):
    bot(log, "speaking", "listening", 100.0)
    words(log, 103.0, 103.2)
    log.answered("pair of nines", "pair of nines")  # the bot's answer is still on its way
    player_starts(log, 103.4)
    words(log, 104.0, 104.2)
    assert log.turn["pause"] is None


def test_first_line_of_the_game_is_not_a_turn(log):
    bot(log, "initializing", "speaking", 100.0)
    bot(log, "speaking", "listening", 104.0)
    assert lines(log) == []


def test_error_is_in_the_line_of_its_turn(log):
    words(log, 105.0, 105.2)
    log.answered("liar", "liar")
    log.error("TTSError 402")
    log.close()  # the bot never made a sound
    (line,) = lines(log)
    assert line["error"] == "TTSError 402"
    assert line["voice"] is None and line["total"] is None


def test_error_without_a_turn_gets_its_own_line(log):
    log.error("STTError APIConnectionError")
    (line,) = lines(log)
    assert line["error"] == "STTError APIConnectionError"
    assert line["heard"] is None


def test_turn_without_sound_is_written_when_the_next_turn_comes(log):
    words(log, 105.0, 105.2)
    log.answered("liar", "liar")
    words(log, 110.0, 110.2)
    log.answered("new game", "new game")
    bot(log, "listening", "speaking", 110.5)
    assert [line["heard"] for line in lines(log)] == ["liar", "new game"]
