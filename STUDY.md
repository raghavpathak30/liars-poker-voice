# Study guide

Read each file next to this page. Line numbers are correct for the last commit that
changed this page. They will move when you change the code.

The practice changes have no solutions here. Try each one with a timer, and write
the test first.

**How the files fit together:** `rules.py` knows cards and bids. `game.py` uses it
to run a game. `bot.py` uses it to choose a move. `report.py` uses it to spot
bluffs. `play.py` joins the game and the bot so you can type and play.

---

## rules.py

**What it does:** It defines a card and a bid. It answers four questions: does the
bid name everything it needs, is it higher than the last bid, is the hand really
in the pool, and does one card help a bid? It also turns a bid into words.

**Lines you will most likely be asked about**

1. Line 73: `return HANDS.index(new.hand) > HANDS.index(last.hand)`
   The list `HANDS` goes from low to high, so a later place in the list means a
   better hand. If both bids are the same hand, the code below compares ranks. It
   never looks at the suit, and that is why all suits are equal.
2. Line 84: `return [14, 2, 3, 4, 5]`
   This is the only place where the ace is low. Every other straight is the top
   card and the four ranks below it, so Q-K-A-2-3 can never match.
3. Line 118: `lower_cards = [rank for rank in suit_ranks if rank < bid.rank]`
   A flush needs four LOWER cards of the same suit. With A, K, Q, J, 10 of hearts,
   a "queen high" flush is false, because only the jack and the ten are lower.

**Practice changes**

1. Rank the suits, so that a spades flush beats a hearts flush with the same top card.
2. Make "pair of kings" mean exactly two kings, not at least two.

---

## game.py

**What it does:** It runs one game. It shuffles, deals, keeps the turn, refuses
bids that are not allowed, decides who lost a round, gives the loser one more
card, and says who won.

**Lines you will most likely be asked about**

1. Line 58: `if self.bids and not is_higher(bid, self.bids[-1]):`
   The first bid of a round has nothing to beat, so `self.bids` is checked first.
   A refused bid raises an error before anything changes, so it is still the same
   player's turn.
2. Line 72: `loser = player if was_true else bidder`
   Here `player` is the one who called "liar". If the hand is there, the caller
   loses. If not, the bidder loses.
3. Line 79: `self.starter = other(self.starter)`
   The first bid moves one seat every round. It does not depend on who lost.

**Practice changes**

1. The loser of a round makes the first bid of the next round.
2. Each player starts with 5 cards and loses one card for each lost round. A player
   with no cards left is out.

---

## bot.py

**What it does:** It chooses the bot's move. It deals the unknown cards at random
400 times and counts how often each bid is true. Deals that fit what the human
said count more. Then it raises, bluffs or calls "liar".

**Lines you will most likely be asked about**

1. Line 76: `my_cards: list[Card], human_count: int, bids: list[Bid]`
   These are the inputs of `choose_move`, and they are the proof that the bot does
   not cheat. It gets its own cards, a number and the bids. It never gets the game
   object or the human's cards. It returns a move, where `None` means "call liar",
   and how likely it thinks the last bid is.
2. Line 97: `choice = believed[-1]`
   `believed` holds every legal raise that is at least 50% likely, from low to
   high. The last one is the highest. A high bid gives the human less room.
3. Line 104: `call = doubt > chances[choice]`
   `doubt` is the chance that the last bid is false. The bot calls when that is
   more likely than its own raise being true.

Also know these two:

- `USEFUL_CARD` (line 13). A deal counts 4 times more for each card that the
  human's bid needs, and all the human's bids in the round multiply. So Q-Q-8
  counts 4 x 4 x 4 = 64 for "queens and eights". The idea of reading bids comes
  from Kushagra Garg's website, but the weights are different.
- `BLUFF_INSTEAD_OF_CALL` (line 18). The bot sometimes bluffs when it was about to
  call "liar", but never when the last bid is at least 85% likely to be false.

**Practice changes**

1. Make the bot raise to the lowest bid that it believes, not the highest.
2. Make the bot never bluff when it holds 5 cards, because one more loss puts it out.

---

## report.py

**What it does:** It takes a list of the human's bids and makes the tell report: how
many bids, how many bluffs, how many bluffs were caught, the middle pause before
bluffs and before honest bids, and the longest pause. It makes two lines for the bot
to say and a full version for the screen. It uses no LLM. `agent.py` fills the list
and `turn_log.py` measures the pauses.

**Lines you will most likely be asked about**

1. Line 46: `return not any(named_card(card, record.bid) for card in record.own_cards)`
   This is the meaning of a bluff: I hold none of the cards I named. So a bluff can
   still be true by luck, because the other player may hold the cards.
2. Line 40: `return card.rank == bid.rank and card.suit == bid.suit`
   A flush names one exact card. With only other hearts, "ace high, hearts flush" is
   a bluff.
3. Line 51: `return [record for record in records if record.pause is not None and not record.opening]`
   All bids are counted, but only fair pauses are compared. `None` means that I asked
   a question first or started before the bot had finished. An opening bid is left
   out because I was also looking at new cards.
4. Line 62: `if len(bluff_pauses) >= MIN_BIDS and len(honest_pauses) >= MIN_BIDS:`
   With fewer than 3 of each, the middle pauses stay `None` and the report says "Not
   enough bids". This is how the report never invents a pattern. The longest pause is
   still shown, because it does not compare anything.
5. Line 63: `bluff_pause = median(bluff_pauses)`
   The median is the middle value. One very long pause, for example when someone
   answers the door, moves an average a lot but hardly moves the median.

**Practice changes**

1. Make two pair a bluff unless I hold both ranks.
2. Also report how many honest bids the bot called "liar" on.

---

## play.py

**What it does:** It lets you play in the terminal by typing. It turns typed words
into a bid, asks again when the words are unclear, and prints every move and the
cards at the end of each round. It makes no decisions about the rules.

**Lines you will most likely be asked about**

1. Line 31: `raise ValueError("I did not understand that bid.")`
   Unclear words are never guessed. The same idea is needed for voice.
2. Line 70: `except ValueError as error:`
   Unclear words and bids that are not allowed both arrive here. The loop prints
   the reason and asks again.
3. Line 75: `bid, last_chance = choose_move(game.hands["bot"], len(game.hands["human"]), game.bids)`
   The human's cards are counted here, and only the number goes to the bot.

**Practice changes**

1. Let the player type "repeat" to see the last bid again without losing the turn.
2. After three unclear answers in a row, the player loses the round.

---

## Good questions to practise out loud

- Why does code decide everything, and not the language model?
- Why is the bot's estimate only an estimate? What happens with 40 deals, or 40,000?
- Why does "king high" have a special rule for fewer than 5 cards, and can that
  happen in a two-player game that starts with 3 cards each?
- Which test would fail if you ranked the suits by mistake?
