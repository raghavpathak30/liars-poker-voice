# Liar's Poker voice opponent

One human plays Liar's Poker against one bot by talking, in Hindi, English or a mix.
You talk in the LiveKit console, and a web page shows the game. You can also play in the
terminal by typing, but without the page and the tell report.

## Set up and play

You need headphones with a microphone, and the file `audio_cache.tar.gz`, which Raghav
sends you. On Windows, go to the "Windows" part below. These steps are for Linux and
macOS. They were tested only on Linux. You also need git.

1. Install uv. It also installs the right Python for you.

       curl -LsSf https://astral.sh/uv/install.sh | sh

   Then close the terminal and open a new one. On Linux, also install PortAudio, for the
   microphone. On Ubuntu and Debian: `sudo apt install libportaudio2`.

2. Clone the code and go into its folder. Use the address of the GitHub page that Raghav
   sent you. Do all the next steps in this folder.

       git clone ADDRESS liars-poker-voice
       cd liars-poker-voice

3. Get your own Sarvam key. Sign up at https://dashboard.sarvam.ai and create an API key.
   Copy it at once, because it is shown only one time. A key is free to make, but playing
   uses the credits of your Sarvam account.

4. Make a file named `.env` in this folder, with this one line and your own key:

       SARVAM_API_KEY=your-key-here

   Do not share this file. Git ignores it. You do not need a LiveKit account.

5. Unpack the saved audio. Change the path if the file is not in Downloads.

       tar -xzf ~/Downloads/audio_cache.tar.gz

   Check it. This is free, and the first time it also downloads the packages:

       uv run --env-file .env python make_audio.py

   It must say `To make: 0 lines`.

6. Put on headphones with a microphone. The computer's own microphone mishears many words
   (see "What still breaks"). Start the game, and allow the microphone if the computer asks:

       uv run --env-file .env python agent.py console

7. Open a second terminal in the same folder and start the page:

       uv run --env-file .env python web.py

8. Open http://127.0.0.1:8000 in a browser. Talk when the page says "Your turn".
   Ctrl+C stops each program.

If the game stops or stays silent, look at the end of `debug.log`. The words
`invalid_subscription_key` mean that the key in `.env` is wrong.

## Windows

**Windows has not been tested yet.** These steps are for Windows 11 on an Intel or AMD
computer. Some packages have no version for ARM computers (Snapdragon). You do not need git.
Type the commands in PowerShell: open the Start menu, type `PowerShell` and press Enter.

1. Install uv. It also installs the right Python for you.

       powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"

   Then close PowerShell and open it again.

2. Open the GitHub page that Raghav sent you. Click "Code", then "Download ZIP". Unpack the
   ZIP and go into the new folder. If your ZIP has another name, change the name in both lines.

       Expand-Archive "$HOME\Downloads\liars-poker-voice-master.zip" "$HOME"
       cd "$HOME\liars-poker-voice-master"

   Do all the next steps in this folder.

3. Get your own Sarvam key. Sign up at https://dashboard.sarvam.ai and create an API key.
   Copy it at once, because it is shown only one time. A key is free to make, but playing
   uses the credits of your Sarvam account.

4. Make the file `.env`. Put your own key in place of `your-key-here`:

       Set-Content .env "SARVAM_API_KEY=your-key-here", "PYTHONUTF8=1" -Encoding ascii

   The second line lets Python show Hindi. Look at the file with
   `Get-Content .env`. It must have two lines. Do not share this file.

5. Unpack the saved audio into this folder. Change the path if the file is not in Downloads.

       tar -xzf "$HOME\Downloads\audio_cache.tar.gz"

   Check it. This is free, and the first time it also downloads the packages:

       uv run --env-file .env python make_audio.py

   It must say `To make: 0 lines`.

6. Allow the microphone. Open Settings, "Privacy & security", "Microphone". Turn on
   "Microphone access" and "Let desktop apps access your microphone". Then put on
   headphones with a microphone. The computer's own microphone mishears many words (see
   "What still breaks").

7. Start the game:

       uv run --env-file .env python agent.py console

8. Open a second PowerShell window. Go to the same folder and start the page:

       cd "$HOME\liars-poker-voice-master"
       uv run --env-file .env python web.py

9. Open http://127.0.0.1:8000 in a browser. Talk when the page says "Your turn".
   Ctrl+C stops each program. If the game does not stop, press Ctrl+C again.

If the game stops or stays silent, look at the end of the log. The words
`invalid_subscription_key` mean that the key in `.env` is wrong.

    Get-Content debug.log -Tail 30 -Encoding utf8

## How to say each bid

Each bid must be higher than the last one. This list goes from low to high. For the same
hand, the higher rank wins.

| Hand | Say | Meaning |
|---|---|---|
| High card | "high card, ace" | the highest card is an ace |
| Pair | "pair of nines" | |
| Two pair | "two pair, nines and sevens" | |
| Three of a kind | "three of a kind, aces" | |
| Straight | "ten high straight" | 6, 7, 8, 9, 10 |
| Flush | "king high hearts flush" | five hearts, the highest is the king |
| Full house | "full house, kings and fours" | three kings and two fours |
| Four of a kind | "four of a kind, sixes" | |
| Straight flush | "nine high clubs straight flush" | 5, 6, 7, 8, 9 of clubs |

**For ace high, say "high card, ace", not "ace high".** "Ace" and "jack" are often misheard.
For jack high, say "high card, jack".

Say the whole bid without a long stop. If a part is missing, the bot asks for it, for
example "Which rank?". If the bot says "Please say the whole bid again.", start from the
beginning.

You can also say:

- "liar": you do not believe the last bid
- "what are my cards?"
- "what was the last bid?"
- "new game"

## Other commands

    uv run python play.py                             # play by typing
    uv run pytest                                     # run all the tests
    uv run --env-file .env python make_audio.py       # count what is missing from the saved audio

## How it works

`web.py` gives out only the page and `state.json`, and only to this computer. While the bot
talks, the page keeps the old picture. The agent writes the new one to `state.json` when the
bot is done. It never has the bot's cards before they are shown.

Every spoken line is saved in `audio_cache/` and used again, except the line with your
cards. `make_audio.py --make` makes all 388 bids the bot can say. It uses Sarvam credits.

Each voice turn adds one line to `turns.jsonl`: what was heard, the bid understood, your
pause, the waiting times in seconds, and any error. It has no audio and no card values.
The silence wait and the total are estimates, because Sarvam reports the end of speech late.

The screen shows only errors, what was heard, what the bot says, the last bid, how many
cards the bot has, and your cards. LiveKit and Sarvam write everything else to
`debug.log`, which starts empty in each run. It has the words you said, so do not share it
without a look.

After each voice game, the bot says a short tell report and the screen shows the full one:
your bids, bluffs and pauses in all games since the program started. It is only in memory.

## What it uses

- LiveKit Agents runs the voice session: the microphone, the turns and the sound.
- Sarvam `saaras:v4` turns speech into text.
- Sarvam `bulbul:v4-flash` is the bot's voice.
- Sarvam `sarvam-105b` is the LLM. It is used only for words that the code cannot read. It
  never gets anyone's hidden cards, and it does not choose the bot's moves.

`PROMPT.md` is the prompt I gave to Claude Code, with the rules and the design. The prompt
for the Sarvam LLM is `INSTRUCTIONS` in `agent.py`. The voice settings are also in
`agent.py`: at the top of the file and in `make_session`.

## How it was made

Claude Code wrote the code. I (Raghav) chose the game, the rules and the design decisions,
and I tested it with my own voice.

## Results from two real games

These are my games on 17 December 2026. The numbers come from `turns.jsonl`. A turn is each
time I spoke and the bot answered, also when it did not understand me.

| Game | Turns | Median total time | Worst total time |
|---|---|---|---|
| 19:00 | 21 | 1.45 s | 2.35 s |
| 23:06 | 27 | 1.24 s | 2.44 s |
| Both | 48 | 1.25 s | 2.44 s |

The total time goes from my last word to the bot's first sound. Each total includes a fixed
guess of 0.7 s, because Sarvam reports the end of speech late. One turn at 19:00 has no total,
because the bot made no sound before I spoke again. It is not in the times.

## What still breaks

- "Ace" and "jack" are often misheard.
- The bot usually asks again, but it can still read a bid wrong.
- It needs headphones with a microphone. On 18 December 2026, a game with the computer's own
  microphone and speakers went wrong. Speech to text wrote "clubs" or "spades" for four short
  sounds, so the bot kept asking "Which hand?". It heard "pair of kings" as "Four of King.",
  and that was played as four of a kind. The bot did not hear itself: none of these words came
  while it was talking. Now the bot says back four of a kind and straight flush, and plays them
  only after a yes.
- If people talk near you, your turn stays open and the bot waits.
- If the internet drops, the game ends. The window stays open, so press Ctrl+C and start again.

## Credit

Udbhav Singh made a website for this game: github.com/USI-27/Liars-Poker.
The idea that the bot reads your bids comes from that website's bot. The weights
are now different, and the code in this project is new.
