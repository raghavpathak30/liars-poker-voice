"""The voice agent. Run: uv run --env-file .env python agent.py console

Code decides and speaks every line. Code also reads every clear bid and every clear "liar".
The model is used only for other words: it sees the player's current words and turns them
into one tool call. It never gets anyone's hidden cards.
"""

import asyncio
import atexit
import hashlib
import json
import logging
import re
import signal
import time
import wave
from pathlib import Path

from livekit import rtc
from livekit.agents import (
    Agent,
    AgentServer,
    AgentSession,
    APIError,
    JobContext,
    RunContext,
    StopResponse,
    cli,
    function_tool,
)
from livekit.agents.cli._legacy import AgentsConsole  # the class that cli.run_app uses
from livekit.agents.llm import ChatContext, ToolResult
from livekit.plugins import sarvam

from bot import choose_move
from game import Game, RoundResult
from page_state import make_state, write_state
from play import show
from report import WARNING, BidRecord, full_report, make_report, spoken_report
from rules import HANDS, SUITS, Bid, describe
from turn_log import TurnLog

MIN_DELAY = 0.2  # seconds to wait after Sarvam says "the player stopped"
EXTRA_WAIT = 1.0  # more seconds to wait after "pair of..." or "ace high", because more may come
SILENCE_MS = 400  # silence that Sarvam needs before it says "the player stopped"
SPEECH_THRESHOLD = 0.6  # how sure Sarvam must be that a sound is speech, from 0 to 1
MIN_SPEECH_MS = 120  # shorter sounds are ignored. "liar" and "झूठ" still work

# Words that speech to text gets wrong without help. "aces" is not here on purpose:
# with it in the list, "eights" was heard as "aces".
KEY_TERMS = ["spades", "hearts", "diamonds", "clubs", "flush", "fours", "eights", "tens", "liar"]

INSTRUCTIONS = """You are the ears of a Liar's Poker game. The player speaks Hindi, English or a mix.
When the player makes a move, call exactly one tool. Use only words the player said. If a
rank or suit was not said, leave it out of make_bid. Never fill it in yourself.
Hindi ranks: इक्का is ace, बादशाह is king, बेगम is queen, गुलाम is jack.
"Jack hi" means "jack high", which is a high_card bid. "3 इक्के" is three_of_a_kind with rank ace.
If the player is not making a move, do not call a tool. Answer only: ok.
You do not know anyone's cards."""

TTS_SETTINGS = {
    "model": "bulbul:v4-flash",
    "speaker": "simran_enhi_companion",
    "target_language_code": "en-IN",
    "output_audio_codec": "linear16",
    "speech_sample_rate": 24000,
    "min_buffer_size": 30,
}
AUDIO_FOLDER = Path(__file__).parent / "audio_cache"  # spoken lines are saved here and used again
STATE_FILE = Path(__file__).parent / "state.json"  # what the web page shows
LOG_FILE = Path(__file__).parent / "turns.jsonl"  # one line per turn, with no card values

DEBUG_LOG = Path(__file__).parent / "debug.log"  # everything LiveKit and Sarvam write, new each run
CLEAR_SCREEN = "\033[2J\033[H"  # clear the screen and go to the top

NO_CREDITS = "Sarvam credits are finished"

# Stands for the player's cards. It is always a line of its own, and that line is never saved.
MY_CARDS = "{my cards}"

SAY_AGAIN = "Please say the whole bid again."  # the words fit two different bids

# These bids are said back to the player first, and played only after a yes. On 18 December
# 2026, "pair of kings" was heard as "Four of King." and played as four of a kind.
ASK_FIRST = ["four_of_a_kind", "straight_flush"]
SAY_BID_AGAIN = "Please say your bid again."  # the player said no
# Hindi words are also in Devanagari, because speech to text often writes them that way.
# Not "ha" or "हा": laughter is heard as "ha ha".
YES_SAID = ["yes", "haan", "correct", "हाँ", "हां"]
NO_SAID = ["no", "nahi", "galat", "नहीं", "नही", "गलत", "ग़लत"]

# Short lines that are always the same. Their audio is made once, when the agent starts.
COMMON_LINES = [
    "Your turn.",
    "Your bid.",
    "No bid yet.",
    "Liar!",
    "You call liar.",
    "It was true. You lose.",
    "It was true. I lose.",
    "It was false. You lose.",
    "It was false. I lose.",
    "You win the game. Say new game.",
    "I win the game. Say new game.",
    "Game over. Say new game.",
    "Which hand?",
    "Which rank?",
    "Which suit?",
    "Which two ranks?",
    "And the second rank?",
    SAY_AGAIN,
    SAY_BID_AGAIN,
    "That bid is not higher than the last one.",
    "There is no bid to call yet.",
    "The game is over.",
    WARNING,
] + [f"Round {number}." for number in range(1, 6)]  # a game has at most 5 rounds

# The words a player may use. A bid is refused if its rank or suit was never said.
RANK_SAID = {
    2: ["two", "2", "दो", "दुक्की", "दुग्गी"],
    3: ["three", "3", "तीन", "तिक्की", "तिग्गी"],
    4: ["four", "4", "चार", "चौका", "चौके", "चौकी"],
    5: ["five", "5", "पांच", "पाँच", "पंजा", "पंजे", "पंजी"],
    6: ["six", "sixe", "6", "छह", "छः", "छे", "छक्का", "छक्के", "छक्की"],
    7: ["seven", "7", "सात", "सत्ता", "सत्ते", "सत्ती"],
    8: ["eight", "8", "आठ", "अट्ठा", "अट्ठे", "अट्ठी"],
    9: ["nine", "9", "नौ", "नहला", "नहले"],
    10: ["ten", "10", "दस", "दहला", "दहले"],
    11: ["jack", "जैक", "गुलाम", "ग़ुलाम"],
    12: ["queen", "क्वीन", "रानी", "बेगम", "बेग़म"],
    13: ["king", "किंग", "राजा", "बादशाह"],
    14: ["ace", "ऐस", "इक्का", "इक्के"],
}
SUIT_SAID = {
    "spades": ["spade", "स्पेड", "हुकुम", "हुकम"],
    "hearts": ["heart", "हार्ट", "पान"],
    "diamonds": ["diamond", "डायमंड", "ईंट", "ईट"],
    "clubs": ["club", "क्लब", "चिड़ी", "चिड़िया"],
}

# The words for each hand. Longer names come first, so "two pair" is not read as "pair".
HAND_SAID = [
    ("straight_flush", "straight flush"),
    ("four_of_a_kind", "(four|4|चार) (of )?(a )?kind"),
    ("three_of_a_kind", "(three|3|तीन) (of )?(a )?kind"),
    ("full_house", "full house"),
    ("two_pair", "(two|2|दो) (pair|जोड़ा|जोड़े|जोड़ी)"),
    ("pair", "(pair|जोड़ा|जोड़े|जोड़ी)"),
    ("straight", "straight"),
    ("flush", "flush"),
    ("high_card", "high card"),
]
# Small words that may stand around a bid and change nothing. ("is" becomes "i" in words_in.)
SMALL_WORDS = ["a", "an", "the", "of", "and", "with", "i", "my", "bid", "say", "one", "1", "um", "uh",
               "इस", "एक", "और", "का", "की", "के", "है", "मैं", "मेरा", "मेरी", "बोलता", "बोलती", "हूँ", "हूं"]

# The model sometimes picks the wrong tool. It once called new_game, and once call_liar, when
# the player made a bid. Both cost the player a lot, so one of these words must be said.
LIAR_SAID = ["liar", "lie", "lying", "bluff", "bluffing", "believe", "jhooth", "लायर",
             "झूठ", "झूठा", "झूठे", "झूठी", "मानता", "मानती", "यकीन"]
# "believe" is not here, because of "I believe you".
CLEAR_LIAR = ["liar", "jhooth", "लायर", "झूठ", "झूठा", "झूठे", "झूठी"]
NEW_GAME_SAID = ["new", "again", "restart", "start", "नया", "नई", "नयी", "फिर", "दोबारा", "शुरू"]

HIGH_SAID = ["high", "hi", "हाई", "हाय"]
# "Ace" is often heard as the letter "S". Several in a row count once: "S S" is one ace.
ACE_HEARD = ["s", "एस", "ऐस"]
GAP = r"[\s\-\".,;:!?।]+"  # what may stand between two words
LONE_ACE = rf"(?<![^\s\-\".,;:!?।])(?:{'|'.join(ACE_HEARD)})(?![^\s\-\".,;:!?।])"
ACES = rf"{LONE_ACE}(?:{GAP}{LONE_ACE})*"


def hear_ace(text: str, asked_rank: bool = False) -> str:
    """Write "ace" for "S" before "high", after "pair of", or if the bot just asked "Which rank?"."""
    if asked_rank:
        return re.sub(ACES, "ace", text, flags=re.IGNORECASE)
    high = "|".join(HIGH_SAID)
    text = re.sub(rf"{ACES}(?={GAP}(?:{high})(?:{GAP}|$))", "ace", text, flags=re.IGNORECASE)
    return re.sub(rf"(pair of{GAP}){ACES}", r"\1ace", text, flags=re.IGNORECASE)


def words_in(text: str) -> list[str]:
    """Lower-case words without punctuation. "Nines" becomes "nine", and "9s" becomes "9"."""
    words = re.split(r"[\s\-'’\".,;:!?।]+", text.lower())
    return [word.removesuffix("s") or word for word in words if word]  # a lone "S" may be an ace


def said_one_of(names: list[str], text: str) -> bool:
    return any(word in names for word in words_in(text))


def drop_counts(words: list[str]) -> list[str]:
    """Drop a number that only counts cards, such as the 3 in "3 kings" or "3 of a kind"."""
    counts = RANK_SAID[2] + RANK_SAID[3] + RANK_SAID[4]
    counted = ["pair", "of"] + [name for names in RANK_SAID.values() for name in names]
    kept = []
    next_word = ""  # the word after this one, or "" if that word was a count
    for word in reversed(words):  # from the right, so "three threes two kings" keeps "threes"
        if word in counts and next_word in counted:
            next_word = ""
        else:
            kept.append(word)
            next_word = word
    return kept[::-1]


def find_said(value: str | None, table: dict, said: list[str]):
    """Find the rank or suit the model gave. None if it is empty or the player never said it."""
    for key, names in table.items():
        if value and any(word in names for word in words_in(value)):
            return key if any(word in names for word in said) else None
    return None


def parts_said(text: str) -> tuple[list[str], list[int], list[str], bool]:
    """The different hands, ranks and suits in the player's words.

    The last value is True if code knows every word. If not, only the model may judge the words.
    """
    said = " ".join(words_in(text))
    hands = []
    for hand, names in HAND_SAID:
        said, found = re.subn(rf"(?<!\S){names}(?!\S)", "|", said)  # "|" marks where the hand was
        if found:
            hands.append(hand)

    words = drop_counts(said.split())
    # A number that counts cards ("three queens") is left to the model. Only the bot's own
    # words for a full house are read here: "three queens and two fours".
    bots_words = re.search(r"(three|3|तीन) \S+ ((and|और) )?(two|2|दो) \S", said)
    all_known = len(words) == len(said.split()) > 0 or bool(hands == ["full_house"] and bots_words)
    ranks, suits, high = [], [], False
    for before, word in zip([""] + words, words):
        rank = next((rank for rank, names in RANK_SAID.items() if word in names), None)
        suit = next((suit for suit, names in SUIT_SAID.items() if word in names), None)
        if rank and rank not in ranks:
            ranks.append(rank)
        elif suit and suit not in suits:
            suits.append(suit)
        elif word == "high" or (word in HIGH_SAID and (ranks or before in ("i", "इस"))):
            high = True  # "is hi" may be an ace, so the bot asks for the rank. "Hi" is a greeting.
        elif not (rank or suit or word == "|" or word in SMALL_WORDS):
            all_known = False
    # "Pair of nines and pair of sevens" is two pair. Each "|" in `said` is one "pair" here.
    if hands == ["pair"] and len(ranks) == 2 and re.search(r"\|.* (and|और) .*\|", said):
        hands = ["two_pair"]
    # "high" also belongs to a straight or a flush. With a suit, the word "flush" is still to come.
    if high and not suits and not {"straight", "flush", "straight_flush"} & set(hands):
        hands.append("high_card")
    return hands, ranks, suits, all_known


def fits_two_bids(hands: list, ranks: list, suits: list) -> bool:
    """Did the player name more hands, ranks or suits than one bid can have?"""
    most_ranks = 2 if {"two_pair", "full_house"} & set(hands) else 1
    straight_or_straight_flush = hands == ["straight"] and suits
    return bool(
        len(hands) > 1 or len(ranks) > most_ranks or len(suits) > 1 or straight_or_straight_flush
    )


def question_for(hand: str | None, ranks: list, suits: list) -> str | None:
    """The question about the first part that is missing, or None if the bid is complete."""
    if hand is None:
        return "Which hand?"
    if not ranks:
        return "Which two ranks?" if hand in ("two_pair", "full_house") else "Which rank?"
    if hand in ("two_pair", "full_house") and len(ranks) == 1:
        return "And the second rank?"
    if hand in ("flush", "straight_flush") and not suits:
        return "Which suit?"
    return None


class UnfinishedBid(ValueError):
    """A part of the bid is missing. The message is the question to ask."""


def build_bid(hand: str | None, ranks: list, suits: list) -> Bid:
    """Make the bid from its parts. If a part is missing, raise UnfinishedBid."""
    question = question_for(hand, ranks, suits)
    if question:
        raise UnfinishedBid(question)
    if hand == "two_pair":
        return Bid(hand, max(ranks), min(ranks))
    if hand == "full_house":
        return Bid(hand, ranks[0], ranks[1])  # the first rank is the three
    if hand in ("flush", "straight_flush"):
        return Bid(hand, ranks[0], suit=suits[0])
    return Bid(hand, ranks[0])


def read_words(heard: str) -> Bid | None:
    """Read a bid without the model. None if code does not know every word.

    Raises UnfinishedBid if a part is missing, and ValueError if the words fit two bids.
    """
    hands, ranks, suits, all_known = parts_said(heard)
    if not all_known:
        return None
    if fits_two_bids(hands, ranks, suits):
        raise ValueError(SAY_AGAIN)
    return build_bid(hands[0] if hands else None, ranks, suits)


def read_bid(
    hand: str, rank: str | None, second_rank: str | None, suit: str | None, heard: str
) -> Bid:
    """Turn the model's words into a bid, and check them against what the player said.

    Raises UnfinishedBid if a part is missing, and ValueError if the player's words fit two bids.
    """
    if hand not in HANDS:
        raise UnfinishedBid("Which hand?")
    hands, ranks, suits, _ = parts_said(heard)
    if hand == "pair" and hands == ["two_pair"] and len(ranks) == 2:
        return build_bid("two_pair", ranks, suits)  # "pair of nines and pair of sevens"
    if hands not in ([], [hand]) or fits_two_bids([hand], ranks, suits):
        raise ValueError(SAY_AGAIN)
    said = drop_counts(words_in(heard))
    first = find_said(rank, RANK_SAID, said)
    second = find_said(second_rank, RANK_SAID, said)
    said_suit = find_said(suit, SUIT_SAID, said)
    model_ranks = [rank for rank in (first, second) if rank]
    if first == second:
        model_ranks = model_ranks[:1]
    return build_bid(hand, model_ranks, [said_suit] if said_suit else [])


def is_whole_bid(words: str) -> bool:
    try:
        return read_words(words) is not None
    except ValueError:
        return False


def ends_in_x_high(heard: str) -> bool:
    words = words_in(heard)
    ranks = [name for names in RANK_SAID.values() for name in names]
    return len(words) > 1 and words[-1] in HIGH_SAID and words[-2] in ranks


def flush_may_follow(bid: Bid, heard: str) -> bool:
    """Is this a whole bid such as "ace high", where "spades flush" may still come?"""
    only_x_high = bid.hand == "high_card" and "card" not in words_in(heard)  # not "high card ace"
    return only_x_high or ends_in_x_high(heard)


def is_clear_liar(heard: str) -> bool:
    """Is this only "liar"? "I am not lying" and "liar, pair of kings" are left to the model."""
    heard = re.sub("नहीं (मानता|मानती)", "", " ".join(words_in(heard)))  # "I don't believe it"
    words = heard.split()
    small = ["i", "call", "that", "a", "मैं", "यह", "ये", "है", "तुम", "हो"]
    return said_one_of(CLEAR_LIAR, heard) and all(word in CLEAR_LIAR + small for word in words)


def asks_for_my_cards(words: str) -> bool:
    """"What are my cards?" Not "my cards are king of hearts", and not a bid or "liar"."""
    asked = re.search("my card|मेरे पत्ते", " ".join(words_in(words)))
    hands, ranks, suits, _ = parts_said(words)
    return bool(asked) and not (hands or ranks or suits or said_one_of(LIAR_SAID, words))


def hide_cards(heard: str, read_as: str = "") -> str:
    """Replace every rank and suit by "[card]", for the log. A clear bid is kept as it is.

    The player may read out their cards, or the microphone may hear the bot say them.
    `read_as` is the same text with "ace" for "S". It is not trusted if anything else is different.
    """
    only_s_changed = hear_ace(heard, asked_rank=True) == hear_ace(read_as, asked_rank=True)
    hands, ranks, suits, all_known = parts_said(read_as if only_s_changed else heard)
    one_flush = hands in (["flush"], ["straight_flush"]) and not fits_two_bids(hands, ranks, suits)
    if all_known and hands and (one_flush or not suits):
        return heard
    names = [name for table in (RANK_SAID, SUIT_SAID) for said in table.values() for name in said]
    names += ACE_HEARD
    long_names = tuple(name for name in names if len(name) > 2)  # also finds "किंग्स"

    def hide(match) -> str:
        word = match[0].lower()
        is_card = word in names or word.removesuffix("s") in names or word.startswith(long_names)
        return "[card]" if is_card else match[0]

    return re.sub(r"[^\s\-'’\".,;:!?।]+", hide, heard)


def yes_or_no(heard: str) -> str | None:
    """"yes" or "no" for the answer to "Right?". None if it is neither, or both."""
    words = re.split(r"[\s\-'’\".,;:!?।]+", heard.lower())  # not words_in: "yes" stays "yes"
    yes = any(word in YES_SAID for word in words)
    no = any(word in NO_SAID for word in words)
    if yes == no:
        return None
    return "yes" if yes else "no"


def clean_tool_name(name: str) -> str:
    """The model sometimes sends "call_liar</arg_value>" when it means "call_liar"."""
    return name.split("<")[0].strip()


def is_out_of_credits(error) -> bool:
    return getattr(error, "status_code", None) == 402


def stop_program() -> None:
    signal.raise_signal(signal.SIGINT)  # the same as Ctrl+C. os.kill would be a hard stop on Windows


new_errors: list[str] = []  # errors since the last screen. The next screen shows them once more


def show_error(text: str) -> None:
    line = f"Error: {text}"
    if line not in new_errors:  # LiveKit often logs the same error twice
        new_errors.append(line)
        print(line, flush=True)


class ErrorsOnScreen(logging.Handler):
    """Shows each logged error as one short line. The whole text is in debug.log."""

    def emit(self, record) -> None:
        kind = f" ({record.exc_info[0].__name__})" if record.exc_info and record.exc_info[0] else ""
        show_error(record.getMessage() + kind)


def move_logs_to(path: Path) -> None:
    """Send LiveKit's whole console, with its logs and sound meter, to a file. print() stays."""
    console = AgentsConsole.get_instance().console
    console.file = path.open("w", encoding="utf-8")
    console._color_system = None  # no colour codes in the file
    console.is_interactive = False  # no sound meter between the logs
    logging.getLogger().addHandler(ErrorsOnScreen(logging.ERROR))


def make_tts() -> sarvam.TTS:
    return sarvam.TTS(**TTS_SETTINGS)


def bot_bid_line(bid: Bid) -> str:
    return f"I bid {describe(bid)}."


def right_line(bid: Bid) -> str:
    """The bot says back a bid from ASK_FIRST before it plays it."""
    return f"I heard {describe(bid)}. Right?"


class Speaker:
    """Makes the whole audio of a line before it plays, so the speech has no gaps.

    The audio is saved in a folder, so each line is paid for only once.
    """

    def __init__(self, tts, folder: Path):
        self.tts = tts
        self.folder = folder
        self.cache = {}  # line -> list of audio frames

    def file_for(self, line: str) -> Path:
        """A new voice, model or audio setting gives a new file name, so old audio is not used."""
        key = json.dumps([line, TTS_SETTINGS], sort_keys=True)
        return self.folder / (hashlib.sha256(key.encode()).hexdigest() + ".wav")

    def save(self, line: str, frames: list) -> None:
        self.folder.mkdir(exist_ok=True)
        unfinished = self.file_for(line).with_suffix(".part")
        with wave.open(str(unfinished), "wb") as file:
            file.setnchannels(frames[0].num_channels)
            file.setsampwidth(2)
            file.setframerate(frames[0].sample_rate)
            for frame in frames:
                file.writeframes(bytes(frame.data))
        unfinished.replace(self.file_for(line))  # so a half-written file is never played

    def load(self, line: str) -> list:
        """The saved audio in pieces of 0.1 seconds. Empty if there is no good file."""
        frames = []
        try:
            with wave.open(str(self.file_for(line)), "rb") as file:
                rate, channels = file.getframerate(), file.getnchannels()
                while data := file.readframes(rate // 10):
                    frames.append(rtc.AudioFrame(data, rate, channels, len(data) // 2 // channels))
        except (FileNotFoundError, EOFError, wave.Error):
            return []
        return frames

    async def prepare(self, line: str, may_save: bool = True) -> list:
        """The audio of one line: from memory, from disk, or newly made."""
        if not may_save:
            return await self.make(line)
        if not self.cache.get(line):
            self.cache[line] = self.load(line)
        if not self.cache[line]:
            self.cache[line] = await self.make(line)
            if self.cache[line]:
                self.save(line, self.cache[line])
        return self.cache[line]

    async def make(self, line: str) -> list:
        stream = self.tts.stream()
        stream.push_text(line)
        stream.end_input()
        async with stream:
            return [event.frame async for event in stream]

    async def frames(self, lines: list[tuple[str, bool]]):
        """The audio of all the lines. Each item is a line, and whether it may be saved.

        All are started now, so the next one is ready in time.
        """
        tasks = [asyncio.create_task(self.prepare(line, may_save)) for line, may_save in lines]
        for task in tasks:
            for frame in await task:
                yield frame

    async def prepare_common_lines(self) -> None:
        for line in COMMON_LINES:
            try:
                await self.prepare(line)
            except APIError as error:
                if is_out_of_credits(error):
                    return
                # After other errors, the line is made later, when it is needed.


class VoiceGame:
    """One voice session: the game, the bid records, and every line the bot speaks.

    Each method returns a text. "\\n" separates lines whose audio is made and saved separately.
    A text never names the player's new cards: it only has the MY_CARDS mark, because the text
    is also the tool result in the chat history.
    """

    def __init__(self, starter: str | None = None):
        self.game = Game(starter)
        self.round = 0
        self.records: list[BidRecord] = []  # kept across all games in the session
        self.last_result: RoundResult | None = None  # the last reveal, until my next bid

    def start_text(self) -> str:
        """Start a round. The bot bids at once if it has the first bid."""
        self.round += 1
        bot_starts = self.game.turn == "bot"
        return f"Round {self.round}.\n{MY_CARDS}\n" + (self.bot_move() if bot_starts else "Your bid.")

    def for_player(self, line: str) -> str:
        return line.replace(MY_CARDS, f"Your cards: {show(self.game.hands['human'])}.")

    def for_model(self, text: str) -> str:
        return " ".join(line for line in text.split("\n") if line != MY_CARDS)

    def new_game(self) -> str:
        self.game = Game()
        self.round = 0
        self.last_result = None
        return self.start_text()

    def repeat_last_bid(self) -> str:
        if not self.game.bids:
            return "No bid yet."
        return f"Last bid: {describe(self.game.bids[-1])}."

    def status(self) -> str:
        """The fixed answer when the player says something that is not a move."""
        if self.game.winner:
            return "Game over. Say new game."
        return f"Your turn.\n{self.repeat_last_bid()}"  # the bot always moves at once

    def bot_move(self) -> str:
        game = self.game
        bid, _ = choose_move(game.hands["bot"], len(game.hands["human"]), game.bids)
        if bid is None:
            return "Liar!\n" + self.call_liar("bot")
        game.make_bid("bot", bid)
        return bot_bid_line(bid)

    def human_bid(self, bid: Bid, pause: float | None = None) -> str:
        own_cards = self.game.hands["human"]
        opening = not self.game.bids
        self.game.make_bid("human", bid)
        self.last_result = None
        text = f"You bid {describe(bid)}.\n" + self.bot_move()

        bot_called = self.last_result is not None
        caught = bot_called and self.last_result.loser == "human"
        self.records.append(BidRecord(bid, own_cards, pause, caught, opening))
        return self.add_report(text)

    def human_calls_liar(self) -> str:
        return self.add_report("You call liar.\n" + self.call_liar("human"))

    def add_report(self, text: str) -> str:
        """At the end of a game, the bot also says the tell report."""
        if not self.game.winner:
            return text
        return f"{text}\n{spoken_report(make_report(self.records))}"

    def call_liar(self, player: str) -> str:
        """Reveal the round. The next round is already dealt, so use only the result's cards."""
        result = self.game.call_liar(player)
        self.last_result = result
        loser = "You lose" if result.loser == "human" else "I lose"
        text = (
            f"I had {show(result.hands['bot'])}.\n"
            f"It was {'true' if result.was_true else 'false'}. {loser}."
        )
        if self.game.winner:
            winner = "You win" if self.game.winner == "human" else "I win"
            return text + f"\n{winner} the game. Say new game."
        return text + "\n" + self.start_text()


class LiarsPokerAgent(Agent):
    def __init__(self, speaker: Speaker, log: TurnLog, state_file: Path) -> None:
        super().__init__(instructions=INSTRUCTIONS)
        self.speaker = speaker
        self.log = log
        self.state_file = state_file
        self.speech = None  # LiveKit's SpeechHandle for the bot's newest speech
        self.picture: dict = {}  # what the page shows of the game
        self.last_heard: str | None = None  # for the page. It stays until the player talks again
        self.understood: str | None = None  # the move that was read from the words, for the log
        self.voice = VoiceGame()
        self.heard = ""  # the player's words that are not answered yet, with "ace" for "S"
        self.really_heard = ""  # the same words, unchanged, for the screen and the log
        self.asked_rank = False  # True if the bot's last words were "Which rank?"
        self.first_try = True  # False after the player's first words for this move
        self.pause: float | None = None  # before the first try. None: do not use it in the report
        self.stopping = False  # True after error 402
        self.waiting: asyncio.Task | None = None  # runs while an unfinished bid gets more time
        self.unconfirmed: Bid | None = None  # a bid from ASK_FIRST that waits for "Right?"
        self.asked_right_twice = False  # True after "Right?" was asked a second time

    async def on_enter(self) -> None:
        self.session.on("agent_state_changed", self.log.bot_state)
        self.session.on("user_state_changed", self.log.player_state)
        self.session.on("error", self.on_error)
        self.session.on("close", lambda _: self.log.close())
        self.speak(self.voice.start_text())

    def update_page(self) -> None:
        """The page keeps its old picture until the bot's speech is finished, stopped or failed."""
        voice = self.voice
        talking = self.speech is not None and not self.speech.done()
        if not talking:
            self.picture = make_state(voice.game, voice.last_result, voice.records, self.last_heard)
        write_state(self.state_file, self.picture | {"bot_talking": talking})

    def on_error(self, event) -> None:
        """Log only the kind of error, because the full text could hold anything."""
        error = getattr(event.error, "error", event.error)
        status = getattr(error, "status_code", "")
        name = f"{type(event.source).__name__} {type(error).__name__} {status}".strip()
        self.log.error(name)
        show_error(name)
        if is_out_of_credits(error) and not self.stopping:
            self.stopping = True
            atexit.register(print, f"\n{NO_CREDITS}")  # last, below LiveKit's own error text
            stop_program()

    def remember(self, words: str) -> None:
        """Join the words to an unfinished bid, unless the player starts a different move."""
        if said_one_of(LIAR_SAID + NEW_GAME_SAID, words) or asks_for_my_cards(words):
            self.forget_words()
        new = hear_ace(words, self.asked_rank)
        joined = hear_ace(f"{self.heard} {new}".strip())
        if is_whole_bid(new) and fits_two_bids(*parts_said(joined)[:3]):
            self.forget_words()  # not an answer to the bot's question, but a new bid
            joined = new
        self.heard = joined
        self.really_heard = f"{self.really_heard} {words}".strip()

    def forget_words(self) -> None:
        self.heard = self.really_heard = ""

    async def on_user_turn_completed(self, turn_ctx, new_message) -> None:
        """The player stopped talking. Only words that code cannot read go on to the model."""
        self.stop_waiting()  # the player went on
        self.remember(new_message.text_content or "")
        self.last_heard = self.really_heard
        self.update_page()
        self.understood = None
        self.log.words(new_message.metrics.get("stopped_speaking_at", time.time()))
        if self.first_try:  # if the bid was misheard, its next tries keep this pause
            self.pause = self.log.turn["pause"]
            self.first_try = False
        if self.unconfirmed:
            self.play(self.answer_right)  # the answer to "Right?" never goes to the model
        elif is_clear_liar(self.heard):
            self.play(self.say_liar)
        elif asks_for_my_cards(self.heard):
            self.play(self.say_my_cards)
        elif parts_said(self.heard)[-1]:
            self.play_bid(lambda: read_words(self.heard))
        else:
            return
        raise StopResponse()

    def stop_waiting(self) -> None:
        if self.waiting:
            self.waiting.cancel()
            self.waiting = None

    def play_bid(self, read) -> ToolResult | None:
        """Play the bid that `read` finds. "Ace high" waits first, because "flush" may follow."""
        try:
            wait = flush_may_follow(read(), self.heard)
        except ValueError:
            wait = False  # play() asks the question
        if not wait:
            return self.play(lambda: self.bid(read()))
        self.wait_then(lambda: self.play(lambda: self.bid(read())))
        return ToolResult("Waiting for more words.", reply_required=False)

    def ask_later(self, question: str) -> None:
        self.wait_then(lambda: self.speak(question))

    def wait_then(self, action) -> None:
        self.stop_waiting()
        self.waiting = asyncio.create_task(self.wait_for_quiet(action))

    async def wait_for_quiet(self, action) -> None:
        """Act after one quiet second. If the player goes on, their next words cancel this."""
        started = time.time()
        quiet = 0.0
        while quiet < EXTRA_WAIT:
            await asyncio.sleep(0.05)
            quiet = 0.0 if self.session.user_state == "speaking" else quiet + 0.05
        self.log.waited(time.time() - started)
        self.waiting = None
        action()

    async def llm_node(self, chat_ctx, tools, model_settings):
        """Ask the model which tool to call, and pass on only that.

        The model sees only the words it must judge now. With the older words it often
        picked the wrong tool. Its own words are never spoken.
        """
        short_ctx = ChatContext.empty()
        short_ctx.add_message(role="system", content=INSTRUCTIONS)
        short_ctx.add_message(role="user", content=self.heard)

        called_a_tool = False
        started = time.time()
        async for chunk in Agent.default.llm_node(self, short_ctx, tools, model_settings):
            if getattr(chunk, "delta", None):
                chunk.delta.content = None
                for call in chunk.delta.tool_calls:
                    call.name = clean_tool_name(call.name)
                    called_a_tool = True
            yield chunk
        self.log.model(time.time() - started)
        if not called_a_tool and ends_in_x_high(self.heard):
            self.wait_then(self.say_status)
        elif not called_a_tool:
            self.say_status()

    def say_status(self) -> None:
        if "?" in self.really_heard:
            self.pause = None  # the player asked something before the bid
        self.speak(self.voice.status())
        self.forget_words()

    def speak(self, text: str) -> None:
        """Print and play a text for the player. It is kept out of the model's history."""
        lines = [(self.voice.for_player(line), line != MY_CARDS) for line in text.split("\n")]
        # My cards must not be cut off. LiveKit drops what the player says during such a speech.
        can_interrupt = MY_CARDS not in text
        audio = self.speaker.frames(lines)  # the line with the player's cards is not saved
        text = " ".join(line for line, _ in lines)
        self.print_screen(text)
        self.log.answered(hide_cards(self.really_heard, self.heard), self.understood)
        self.asked_rank = text == "Which rank?"
        try:
            self.speech = self.session.say(
                text, audio=audio, add_to_chat_ctx=False, allow_interruptions=can_interrupt
            )
            self.speech.add_done_callback(lambda _: self.update_page())
        finally:
            self.update_page()  # without a speech, the page shows the new picture now

    def print_screen(self, line: str) -> None:
        """Only for the human, on their own screen. Nothing here goes to the model."""
        game = self.voice.game
        print(CLEAR_SCREEN, end="")
        for error in new_errors:
            print(error)
        new_errors.clear()
        print(f"Heard:      {self.really_heard or '-'}")
        print(f"Bot says:   {line}")
        if game.winner:
            print(f"\n{full_report(make_report(self.voice.records))}\n")
        print(f"Last bid:   {describe(game.bids[-1]) if game.bids else '-'}")
        print(f"Bot has:    {len(game.hands['bot'])} cards")
        print(f"Your cards: {show(game.hands['human'])}", flush=True)

    def play(self, move) -> ToolResult | None:
        """Make one move and speak the line. The tool result has no cards of the player."""
        if not self.heard or self.waiting:
            return None  # a second tool call for the same words: the player did not speak again
        try:
            line = move()
        except UnfinishedBid as error:
            self.ask_later(str(error))  # the words are kept, so the next words can complete the bid
            return ToolResult(str(error), reply_required=False)
        except ValueError as error:
            line = str(error)
        self.speak(line)
        self.forget_words()
        return ToolResult(self.voice.for_model(line), reply_required=False)

    @function_tool
    async def make_bid(
        self,
        ctx: RunContext,
        hand: str,
        rank: str | None = None,
        second_rank: str | None = None,
        suit: str | None = None,
    ):
        """The player makes a bid, such as "pair of kings". Leave out any part the player did not say.

        Args:
            hand: One of high_card, pair, two_pair, three_of_a_kind, straight, flush, full_house, four_of_a_kind, straight_flush.
            rank: 2 to 10, jack, queen, king or ace. The top card of a high card, straight or flush. The three in a full house.
            second_rank: Only for two pair (the other pair) and full house (the pair).
            suit: Only for flush and straight flush: spades, hearts, diamonds or clubs.
        """
        return self.play_bid(lambda: read_bid(hand, rank, second_rank, suit, self.heard))

    @function_tool
    async def call_liar(self, ctx: RunContext):
        """The player says the last bid is a lie: "liar", "jhooth", "I don't believe you"."""
        return self.play(self.say_liar)

    @function_tool
    async def repeat_last_bid(self, ctx: RunContext):
        """The player asks what the last bid was."""
        return self.play(self.say_last_bid)

    @function_tool
    async def new_game(self, ctx: RunContext):
        """The player asks to start a new game."""
        return self.play(self.start_new_game)

    def bid(self, bid: Bid, confirmed: bool = False) -> str:
        """Play the player's bid. A bid from ASK_FIRST is first said back, if the game allows it."""
        if bid.hand in ASK_FIRST and not confirmed:
            self.voice.game.check_bid("human", bid)  # a refused bid is refused now, not after "yes"
            self.unconfirmed, self.asked_right_twice = bid, False
            self.understood = f"{describe(bid)}?"
            return right_line(bid)
        self.understood = describe(bid)
        text = self.voice.human_bid(bid, self.pause)
        self.first_try = True
        return text

    def answer_right(self) -> str:
        """The player answers "Right?". Other words get the question once more.

        The pause stays the one before the first try, as for any bid that was misheard.
        """
        bid, answer = self.unconfirmed, yes_or_no(self.heard)
        if answer is None and not self.asked_right_twice:
            self.asked_right_twice = True
            return right_line(bid)
        self.unconfirmed = None
        if answer == "yes":
            return self.bid(bid, confirmed=True)
        self.understood = "no"
        return SAY_BID_AGAIN

    def say_last_bid(self) -> str:
        self.understood = "last bid"
        self.pause = None  # a question before the bid
        return self.voice.repeat_last_bid()

    def say_my_cards(self) -> str:
        self.understood = "my cards"
        self.pause = None  # a question before the bid
        return MY_CARDS

    def say_liar(self) -> str:
        if not said_one_of(LIAR_SAID, self.heard):
            raise ValueError(self.voice.status())
        self.understood = "liar"
        text = self.voice.human_calls_liar()
        self.first_try = True
        return text

    def start_new_game(self) -> str:
        if not said_one_of(NEW_GAME_SAID, self.heard):
            raise ValueError(self.voice.status())
        self.understood = "new game"
        self.first_try = True
        return self.voice.new_game()


def make_session() -> AgentSession:
    return AgentSession(
        stt=sarvam.STTRealtime(
            model="saaras:v4",
            stream_type="fast",
            language="hi-IN",
            mode="codemix",
            vad_min_silence_ms=SILENCE_MS,
            vad_sot_threshold=SPEECH_THRESHOLD,
            vad_min_speech_ms=MIN_SPEECH_MS,
            keyterms=KEY_TERMS,
        ),
        llm=sarvam.LLM(model="sarvam-105b", temperature=0),
        tts=make_tts(),
        vad=None,  # Sarvam finds the start and end of speech
        turn_handling={
            "turn_detection": "stt",
            "endpointing": {"min_delay": MIN_DELAY},
            "interruption": {"mode": "vad", "min_words": 1},
            # Never run the model on half a sentence, because a tool call changes the game.
            "preemptive_generation": {"enabled": False},
        },
    )


server = AgentServer()


@server.rtc_session()
async def entrypoint(ctx: JobContext) -> None:
    session = make_session()
    session.tts.prewarm()  # open the connection now, so the first line starts sooner
    speaker = Speaker(session.tts, AUDIO_FOLDER)
    agent = LiarsPokerAgent(speaker, TurnLog(LOG_FILE), STATE_FILE)
    await session.start(agent=agent, room=ctx.room)
    await speaker.prepare_common_lines()


if __name__ == "__main__":
    move_logs_to(DEBUG_LOG)
    try:
        cli.run_app(server)
    except SystemExit as stop:
        if stop.code == 1:  # for example, there is no microphone
            print("The program stopped with an error. The reason is at the end of debug.log.")
        raise
