"""Writes one line per turn to a local file, for an honest note of what went wrong.

A turn goes from the player's first word to the bot's first sound. All times are in
seconds. The agent must remove card values from the words before it gives them to the log.
"""

import json
import time
from pathlib import Path

# Sarvam says "the player stopped" about this long after the real last word. Measured on
# 17 December 2026 with SILENCE_MS = 400. So silence_wait and total are good estimates.
STOP_NOTICED = 0.7


class TurnLog:
    def __init__(self, path: Path, now=time.time):
        self.path = path
        self.now = now
        self.bot_speaking = False
        self.bot_stopped = None  # when the bot last stopped speaking
        self.pause = None  # from then until the player started
        self.turn = None  # the line for the turn that is open now
        self.last_word = None
        self.answered_at = None

    def bot_state(self, event) -> None:
        """For LiveKit's agent_state_changed."""
        if event.new_state == "speaking":
            self.bot_speaking = True
            if self.answered_at:
                self.turn["voice"] = event.created_at - self.answered_at
                self.turn["total"] = event.created_at - self.last_word
                self.write()
        elif event.old_state == "speaking":
            self.bot_speaking = False
            self.bot_stopped = event.created_at

    def player_state(self, event) -> None:
        """For LiveKit's user_state_changed.

        There is no pause if the player started before the bot had finished, or had even begun.
        """
        if event.new_state == "speaking" and (self.turn is None or self.answered_at):
            started = event.speech_timestamp or event.created_at
            bot_was_quiet = self.bot_stopped and not self.bot_speaking and not self.answered_at
            can_measure = bot_was_quiet and started >= self.bot_stopped
            self.pause = started - self.bot_stopped if can_measure else None

    def words(self, stopped_at: float) -> None:
        """The player stopped talking. More words in the same turn only move the last word."""
        if self.answered_at:
            self.write()  # the last answer never made a sound
        if self.turn is None:
            self.turn = self.empty_line()
            self.turn["pause"], self.pause = self.pause, None
        self.last_word = stopped_at - STOP_NOTICED
        self.turn["silence_wait"] = self.now() - self.last_word
        self.turn["llm"] = 0.0

    def waited(self, seconds: float) -> None:
        """The bid was not finished, so the bot waited longer."""
        if self.turn:
            self.turn["silence_wait"] += seconds

    def model(self, seconds: float) -> None:
        if self.turn:
            self.turn["llm"] += seconds

    def answered(self, heard: str, understood: str | None) -> None:
        """The bot has its answer. Its first sound ends the turn."""
        if self.turn:
            self.turn["heard"], self.turn["understood"] = heard, understood
            self.answered_at = self.now()

    def error(self, name: str) -> None:
        if self.turn:
            self.turn["error"] = name
        else:
            self.turn = self.empty_line() | {"error": name}
            self.write()

    def close(self) -> None:
        if self.turn:
            self.write()

    def empty_line(self) -> dict:
        names = ["heard", "understood", "pause", "silence_wait", "llm", "voice", "total", "error"]
        return {"time": time.strftime("%Y-%m-%d %H:%M:%S")} | dict.fromkeys(names)

    def write(self) -> None:
        line = {k: round(v, 2) if isinstance(v, float) else v for k, v in self.turn.items()}
        self.path.parent.mkdir(exist_ok=True)
        with self.path.open("a", encoding="utf-8") as file:
            file.write(json.dumps(line, ensure_ascii=False) + "\n")
        self.turn = self.answered_at = None
