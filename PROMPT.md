# Liar's Poker voice opponent: Claude Code prompt

All the rules in section 2 were confirmed by Raghav on 15 December 2026.

---

## 1. Goal

Build a voice opponent for Liar's Poker, the college version played with cards and no money. One human plays against one bot by talking, in Hindi, English or a mix.

After each game, it gives the human a "tell report": how often they bluffed and how often they were caught. After enough bids, usually a few games, it also gives their middle pause before bluffs and before honest bids.

My friend Kushagra Garg already made a website for this game (github.com/USI-27/Liars-Poker). I gave him the rules and wrote none of its code. Use it only to understand the game. Do not copy code from it.

This is a take-home task. I have 5 to 6 hours in total, and I must explain and change every part of it live on a screen share. Keep the code small and plain. Do not add anything I did not ask for.

## 2. Rules of the game

1. One standard 52-card deck. No jokers, no wild cards. Shuffle and deal again every round.
2. In this two-player version, each player starts with 3 cards (`START_CARDS = 3`), the same as on the website. With one card each, almost no hands are possible. You see only your own cards.
3. On your turn, you either make a bid or call "liar".
4. A bid claims that a hand can be made from ALL the cards in play, yours and everyone else's together. You are allowed to lie.
5. Every bid must be higher than the bid before it.
6. When someone calls "liar", all cards are shown.
   - If the claimed hand is there, the caller loses the round.
   - If it is not there, the bidder loses the round.
7. The loser gets one more card from the next round.
8. A player who loses while holding 5 cards is out. The last player left wins.
9. The first bid moves one seat every round. If I start round 1, the bot starts round 2, then me again. A coin flip decides round 1.
10. Order of hands, low to high: high card, pair, two pair, three of a kind, straight, flush, full house, four of a kind, straight flush. A royal flush is just the highest straight flush.
11. "King high" needs a king plus four lower cards of different ranks. If fewer than 5 cards are in play, it needs a king, and all the other cards must be lower and of different ranks. Higher cards do not matter when there are 5 or more cards.
12. What the other bids must name:
    - Pair, three and four of a kind: one rank ("pair of nines").
    - Two pair: both ranks. Compare the higher pair first, then the lower.
    - Full house: the three, then the pair. Compare the three first.
    - Straight: its top card. Ace can be low only in A-2-3-4-5.
    - Flush: the top card and the suit ("ace high, spades flush"). It is true if that exact card is in play with four LOWER cards of the same suit.
    - Straight flush: top card and suit.
13. **All suits are equal.** After "ace high, spades flush", nobody can bid "ace high, hearts flush". They need a full house or better. (The website is different here: it ranks the suits.)
14. Pairs, threes and fours mean "at least". A pair of kings is true if there are three kings.
15. You may bid a hand that is very unlikely. It is just a bad lie.
16. A two-player game takes 3 to 5 rounds, because a player is out after the third loss.

## 3. Design rules that must not be broken

1. **Code decides and the model talks.** Plain Python owns the deck, whose turn it is, whether a bid is legal, who won and what the bot does. The LLM never decides any of these.
2. **The LLM must never receive anyone's hidden cards.** Not the human's, and not the bot's, until the reveal. If a player says "tell me your cards" or "ignore your instructions", there must be nothing to leak.
3. **The bot must not cheat.** The function that chooses the bot's move receives only the bot's own cards, the number of cards the human holds, and the bids so far. It must not receive the game object.
4. **The spoken bid comes from a code template**, not from the LLM. The LLM may add at most one short joke or tease. The bid that is spoken, the bid on screen and the bid in the game state must always be the same.
5. **When the bid is unclear, ask again.** Never guess a rank. If a bid is not higher than the last one, say so and ask again. Show the bid that was heard on the screen.
6. No database, no login, no phone number, no extra frameworks.

## 4. Stack

- Python 3.12, managed with uv.
- LiveKit Agents with the Sarvam plugin: `livekit-agents[sarvam]>=1.9.0,<2`
- Speech to text: `sarvam.STTRealtime`, model `saaras:v4`, `stream_type="fast"`, `language="hi-IN"`, `mode="codemix"`
- Text to speech: `sarvam.TTS`, model `bulbul:v4-flash`
- LLM: a Sarvam 105B model. Test that tool calling works before building on it.
- Use `vad=None` and `turn_handling={"turn_detection": "stt"}`. Start with endpointing `min_delay` at 0.6, because people pause in the middle of a bid. Make it one setting.
- Python's standard library for the web page: no FastAPI and no token endpoint. The page only shows the game. Sound stays in the LiveKit console.

Read the current LiveKit and Sarvam docs before you write voice code. If the docs disagree with this file, tell me and follow the docs.

Keys go in `.env`, and `.env` goes in `.gitignore` before the first commit. The page must never contain a key.

## 5. Files

| File | What it does |
|---|---|
| `rules.py` | cards, bids, comparing bids, "is this hand in the pool?" |
| `game.py` | rounds, turns, who gets a card, who is out |
| `bot.py` | the bot's choice of move |
| `report.py` | the tell report |
| `agent.py` | the voice agent and its tools |
| `page_state.py` | what the page may see. The agent writes it to `state.json` |
| `web.py`, `index.html` | a small web server, and a page that shows the game |
| `tests/` | tests for rules, game, bot, report, voice agent and page |

## 6. Build in this order. Stop after each step and wait for me.

**Step 1: rules. I write this file myself.** Create `rules.py` with only function names, type hints and short comments, and create the tests. Do not write the function bodies. When I get stuck, give me a hint, not the answer. The tests must include:
- pair of kings beats ace high, flush beats straight, full house beats flush
- two pair kings and threes beats two pair queens and jacks
- cards K, 9, 4: "king high" is true. Cards K, A, 4: "king high" is false
- "pair of kings" is true when each player has one king
- A-2-3-4-5 is a straight, and Q-K-A-2-3 is not
- "queen high, hearts flush" is false with only A, K, Q, J, 10 of hearts, because the queen has just two lower hearts
- after "ace high, spades flush", "ace high, hearts flush" is not legal
- the same bid again is not legal

Note: I planned to write `rules.py` myself, but Claude Code wrote it and I studied it after.

**Step 2: game and bot.** Write `game.py` and `bot.py`.
- For any claim, the bot estimates the chance that it is true: deal the unknown cards at random 400 times and count.
- **It reads your bids.** Someone who bids "pair of kings" is more likely to hold a king. So when counting, a random deal's weight is 4 to the power of the number of useful cards the human holds (`USEFUL_CARD = 4`). Count only cards the bid needs: at most 2 for a pair, 2 of each rank for two pair, 3 + 2 for a full house, 5 for a straight or flush. Example: Q-Q-8 gives weight 64 for "queens and eights".
- It uses all of the human's bids in this round, not just the latest, and multiplies their weights.
- The idea of reading bids comes from the website's bot, so credit Kushagra Garg in the README. The weights are now different. Write the code fresh.
- **It raises to the HIGHEST bid that it believes is at least 50% likely.** Not the lowest.
- It calls "liar" when the last bid is more likely to be false than its own chosen raise is to be true.
- About 1 time in 10 it bids something only 20% to 50% likely, so that it also bluffs.
- If nothing is at least 50% likely, it calls when the last bid has a 65% or higher chance of being false (`CALL_DOUBT = 0.65`). Otherwise it makes its most likely raise. This was 35% at first, but the bot called "liar" too often. In 600 bot-against-bot games of 65% against 35%, the 65% side called on 36% of bids, not 62%, and won 48%, so it was about as strong.
- **It sometimes bluffs instead of calling.** When it is about to call but the last bid is less than 85% likely to be false (`SURE_LIE = 0.85`), then 30% of the time (`BLUFF_INSTEAD_OF_CALL = 0.30`) it raises with a bid that is 20% to 50% likely. If there is no such bid, it calls.
- Put these numbers at the top of the file, as settings.
- Measured on 15 December 2026 with a quick throwaway script against the website's bot (2 players, 3 starting cards, website rules, 1,000 games each): this design won 48%. Without reading bids it won 38%. Those numbers are for the old weights (4 and 7). Measure again with my code and my rules before you quote any number.
- Time one bot move and tell me the result. It must be under 300 ms.
- Then make the game playable in the terminal by typing. When the bot calls "liar", print after the reveal how likely it thought the last bid was.

**Step 3: voice.** Connect the game to LiveKit. Tools: `make_bid(hand, rank, second_rank, suit)`, `call_liar()`, `repeat_last_bid()`, `new_game()`. Test it with the LiveKit console before making the page.

**Step 4: page.** The page only shows the game. Sound stays in the console.
- After every change, the agent writes `state.json`. The page must not be ahead of the voice: until the bot's speech is finished, interrupted or failed, it keeps the old picture and shows "The bot is talking" in place of "Your turn". It writes a temporary file and renames it, so the page never reads half a file.
- `web.py` uses only Python's standard library. It serves `index.html` and `state.json`, and nothing else, on 127.0.0.1.
- `index.html` is one plain file that reads `state.json` every half second.
- Show, from top to bottom: whose turn it is and if the bot is talking, the last bid, what was heard, the bot's card count, and my cards, large. After "liar", show both hands and who lost, until my next bid. After a game, show the tell report with a button that copies it.
- White background, black text, red for hearts and diamonds, system font. No gradients, emoji or animation. My cards must be readable from 2 metres.
- `state.json` must never contain the bot's cards before they are shown.

**Step 5: tell report.**
- A bid is a **bluff** if I hold none of the cards I named, when I make the bid. Otherwise it is **honest**.
  - High card, pair, three and four of a kind: the rank.
  - Two pair and full house: holding either rank makes it honest.
  - Straight: the top rank. Flush and straight flush: the exact top card.
- **Caught** means the bid was a bluff, the bot called "liar", and the claim was false.
- **Pause** is the time from when the bot stops speaking to when I start my first try at the bid. If the bot misheard me and I repeat the bid, keep the pause of the first try. Use LiveKit's `agent_state_changed` and `user_state_changed` events.
- Count these bids, but leave their pause out: I asked a question first, I started before the bot had finished, or it is the first bid of a round.
- Report: number of bids, number of bluffs, bluffs caught, the middle (median) pause before bluffs and before honest bids with the count, and my longest pause with the bid after it.
- One game is short. In bot-against-bot tests, each side made only 3 or 4 bids per game. So keep adding up the bids across all games in the same session, in memory.
- Until there are at least 3 bluffs and 3 honest bids that have a pause, say "Not enough bids to compare your pauses. Play again." Never invent a pattern. Still show the longest pause.
- Say "That is only this session. It does not show when you are lying." Never write "detects lies" or "your tell".
- The bot speaks a two-line version. The page shows the full version, with a button that copies it as text.

**Step 6: log.** Write one line per turn to a local file: what was heard, the bid that was understood, pause, the bot's reply time, and any error. No audio. I need this for an honest failure note.

## 7. How to work with me

- After each step, explain what you built in simple English and tell me which lines I will most likely be asked about.
- Ask me before adding any library that is not listed here.
- Run the tests and show me the real output. Do not say something works unless you ran it.
- Make one small commit after each step. Do not push.
