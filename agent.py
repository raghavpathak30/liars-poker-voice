"""The voice agent. Run: uv run --env-file .env python agent.py console

Code decides and speaks every game line. The model only turns what the player
said into one tool call. It never gets anyone's hidden cards.
"""

import re

from livekit.agents import (
    Agent,
    AgentServer,
    AgentSession,
    JobContext,
    RunContext,
    cli,
    function_tool,
)
from livekit.agents.llm import ToolResult
from livekit.plugins import sarvam

from bot import choose_move
from game import Game, RoundResult
from play import show
from report import BidRecord
from rules import HANDS, SUITS, Bid, describe

MIN_DELAY = 0.6  # seconds to wait after the player stops, because people pause in a bid
SILENCE_MS = 400  # silence that Sarvam needs before it says "the player stopped"

# Words that speech to text gets wrong without help. "aces" is not here on purpose:
# with it in the list, "eights" was heard as "aces".
KEY_TERMS = ["spades", "hearts", "diamonds", "clubs", "flush", "fours", "eights", "tens", "liar"]

INSTRUCTIONS = """You are the ears of a Liar's Poker game. The player speaks Hindi, English or a mix.
When the player makes a move, call exactly one tool. Use only words the player said. If a
rank or suit was not said, leave it out of make_bid. Never fill it in yourself.
If the player is only chatting, answer with one short, friendly sentence. Never say a bid
yourself, and never explain your thinking. You do not know anyone's cards."""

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


# The model sometimes picks the wrong tool. It once called new_game, and once call_liar, when
# the player made a bid. Both cost the player a lot, so one of these words must be said.
LIAR_SAID = ["liar", "lie", "lying", "bluff", "bluffing", "believe", "jhooth", "लायर",
             "झूठ", "झूठा", "झूठे", "झूठी", "मानता", "मानती", "यकीन"]
NEW_GAME_SAID = ["new", "again", "restart", "start", "नया", "नई", "नयी", "फिर", "दोबारा", "शुरू"]

# The number in "two pair" or "3 of a kind" is a count, not a rank.
COUNT = re.compile(r"(two|2|दो|three|3|तीन|four|4|चार) (pair|of a kind)", re.IGNORECASE)


def words_in(text: str) -> list[str]:
    """Lower-case words without punctuation. "Nines" becomes "nine", and "9s" becomes "9"."""
    words = re.split(r"[\s\-'’\".,;:!?।]+", text.lower())
    return [word.removesuffix("s") for word in words if word]


def find_said(value: str | None, table: dict, heard: str):
    """Find the rank or suit the model gave. None if it is empty or the player never said it."""
    for key, names in table.items():
        if value and any(word in names for word in words_in(value)):
            return key if any(word in names for word in words_in(heard)) else None
    return None


def read_bid(
    hand: str, rank: str | None, second_rank: str | None, suit: str | None, heard: str
) -> Bid:
    """Turn the model's words into a bid. If a part is missing, raise ValueError with a question."""
    if hand not in HANDS:
        raise ValueError("Which hand do you want to bid?")
    heard = COUNT.sub("", heard)
    first = find_said(rank, RANK_SAID, heard)
    second = find_said(second_rank, RANK_SAID, heard)
    said_suit = find_said(suit, SUIT_SAID, heard)

    if hand in ("two_pair", "full_house"):
        if first is None or second is None or first == second:
            raise ValueError("Which two ranks do you want to bid?")
        if hand == "two_pair":
            return Bid(hand, max(first, second), min(first, second))
        return Bid(hand, first, second)
    if first is None:
        raise ValueError("Which rank do you want to bid?")
    if hand in ("flush", "straight_flush"):
        if said_suit is None:
            raise ValueError("Which suit do you want to bid?")
        return Bid(hand, first, suit=said_suit)
    return Bid(hand, first)


def clean_tool_name(name: str) -> str:
    """The model sometimes sends "call_liar</arg_value>" when it means "call_liar"."""
    return name.split("<")[0].strip()


class VoiceGame:
    """One voice session: the game, the bid records, and every line the bot speaks.

    Each method returns the line to speak. The same line is the tool result that the
    model gets, so it must never name a hidden card.
    """

    def __init__(self, starter: str | None = None):
        self.game = Game(starter)
        self.records: list[BidRecord] = []  # kept across all games in the session
        self.last_result: RoundResult | None = None

    def start_text(self) -> str:
        """Start a round. The bot bids at once if it has the first bid."""
        counts = self.game.card_counts
        text = f"New round. You have {counts['human']} cards and I have {counts['bot']}. "
        if self.game.turn == "bot":
            return text + self.bot_move()
        return text + "You bid first."

    def new_game(self) -> str:
        self.game = Game()
        self.last_result = None
        return self.start_text()

    def repeat_last_bid(self) -> str:
        if not self.game.bids:
            return "There is no bid yet."
        return f"The last bid is {describe(self.game.bids[-1])}."

    def bot_move(self) -> str:
        game = self.game
        bid, _ = choose_move(game.hands["bot"], len(game.hands["human"]), game.bids)
        if bid is None:
            return "I call liar. " + self.call_liar("bot")
        game.make_bid("bot", bid)
        return f"I bid {describe(bid)}. Your move."

    def human_bid(self, bid: Bid) -> str:
        own_cards = self.game.hands["human"]
        opening = not self.game.bids
        rounds_result = self.last_result
        self.game.make_bid("human", bid)
        text = f"You bid {describe(bid)}. " + self.bot_move()

        bot_called = self.last_result is not rounds_result
        caught = bot_called and self.last_result.loser == "human"
        # The pause is measured in Step 5.
        self.records.append(BidRecord(bid, own_cards, None, caught, opening))
        return text

    def human_calls_liar(self) -> str:
        bid = f" on {describe(self.game.bids[-1])}" if self.game.bids else ""
        return f"You call liar{bid}. " + self.call_liar("human")

    def call_liar(self, player: str) -> str:
        """Reveal the round. The next round is already dealt, so use only the result's cards."""
        result = self.game.call_liar(player)
        self.last_result = result
        loser = "You lose" if result.loser == "human" else "I lose"
        text = (
            f"I had {show(result.hands['bot'])}. "
            f"The bid is {'true' if result.was_true else 'false'}. {loser} the round. "
        )
        if self.game.winner:
            winner = "You win" if self.game.winner == "human" else "I win"
            return text + f"{winner} the game. Say new game to play again."
        return text + self.start_text()


class LiarsPokerAgent(Agent):
    def __init__(self) -> None:
        super().__init__(instructions=INSTRUCTIONS)
        self.voice = VoiceGame()
        self.heard: list[str] = []  # what the player said since their last accepted move

    async def on_enter(self) -> None:
        self.session.on("conversation_item_added", self.remember_words)
        line = self.voice.start_text()
        self.print_screen(line)
        self.session.say(line, add_to_chat_ctx=False)

    def remember_words(self, event) -> None:
        if getattr(event.item, "role", None) == "user":
            self.heard.append(event.item.text_content or "")

    async def llm_node(self, chat_ctx, tools, model_settings):
        async for chunk in Agent.default.llm_node(self, chat_ctx, tools, model_settings):
            if getattr(chunk, "delta", None):
                for call in chunk.delta.tool_calls:
                    call.name = clean_tool_name(call.name)
            yield chunk

    def print_screen(self, line: str) -> None:
        """Only for the human, on their own screen. Nothing here goes to the model."""
        game = self.voice.game
        print(f"\nHeard:      {' / '.join(self.heard) or '-'}")
        print(f"Bot says:   {line}")
        if self.voice.last_result and not game.bids[1:]:
            hands = self.voice.last_result.hands
            print(f"Last round: you had {show(hands['human'])} | bot had {show(hands['bot'])}")
        print(f"Your cards: {show(game.hands['human'])}")
        print(f"Last bid:   {describe(game.bids[-1]) if game.bids else '-'}", flush=True)

    def play(self, move) -> ToolResult | None:
        """Make one move, speak the line, and give the same line to the model."""
        if not self.heard:
            return None  # a second tool call for the same words: the player did not speak again
        try:
            line = move()
        except ValueError as error:
            line = str(error)  # keep the words, so the next answer can complete the bid
            self.print_screen(line)
        else:
            self.print_screen(line)
            self.heard = []
        self.session.say(line, add_to_chat_ctx=False)
        return ToolResult(line, reply_required=False)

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
        heard = " ".join(self.heard[-2:])  # an answer such as "kings" may complete "a pair"
        return self.play(
            lambda: self.voice.human_bid(read_bid(hand, rank, second_rank, suit, heard))
        )

    @function_tool
    async def call_liar(self, ctx: RunContext):
        """The player says the last bid is a lie: "liar", "jhooth", "I don't believe you"."""
        return self.play(self.say_liar)

    @function_tool
    async def repeat_last_bid(self, ctx: RunContext):
        """The player asks what the last bid was."""
        return self.play(self.voice.repeat_last_bid)

    @function_tool
    async def new_game(self, ctx: RunContext):
        """The player asks to start a new game."""
        return self.play(self.start_new_game)

    def said_one_of(self, words: list[str]) -> bool:
        return any(word in words for word in words_in(self.heard[-1]))

    def say_liar(self) -> str:
        if not self.said_one_of(LIAR_SAID):
            raise ValueError("I am not sure what you said. Make a bid, or say liar.")
        return self.voice.human_calls_liar()

    def start_new_game(self) -> str:
        if not self.said_one_of(NEW_GAME_SAID):
            raise ValueError("To start again, say new game.")
        return self.voice.new_game()


def make_session() -> AgentSession:
    return AgentSession(
        stt=sarvam.STTRealtime(
            model="saaras:v4",
            stream_type="fast",
            language="hi-IN",
            mode="codemix",
            vad_min_silence_ms=SILENCE_MS,
            keyterms=KEY_TERMS,
        ),
        llm=sarvam.LLM(model="sarvam-105b", temperature=0),
        tts=sarvam.TTS(
            model="bulbul:v4-flash",
            speaker="simran_enhi_companion",
            target_language_code="en-IN",
        ),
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
    await make_session().start(agent=LiarsPokerAgent(), room=ctx.room)


if __name__ == "__main__":
    cli.run_app(server)
