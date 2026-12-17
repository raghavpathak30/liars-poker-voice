# Liar's Poker voice opponent

One human plays Liar's Poker against one bot by talking, in Hindi, English or a mix.
You talk in the LiveKit console, and a web page shows the game. You can also play in the
terminal by typing, but without the page and the tell report.

## Run

    uv run --env-file .env python agent.py console    # play by voice
    uv run python web.py                              # show the game at http://127.0.0.1:8000
    uv run python play.py                             # play by typing
    uv run pytest                                     # run all the tests
    uv run --env-file .env python make_audio.py       # count what is missing from the saved audio

For a voice game, run `agent.py` and `web.py` in two terminals. `web.py` gives out only
the page and `state.json`, and only to this computer. While the bot talks, the page keeps
the old picture. The agent writes the new one to `state.json` when the bot is done. It never
has the bot's cards before they are shown.

Voice needs a `.env` file with `LIVEKIT_URL`, `LIVEKIT_API_KEY`, `LIVEKIT_API_SECRET`
and `SARVAM_API_KEY`. Use headphones, so that the bot does not hear itself.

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

## Credit

Kushagra Garg made a website for this game: github.com/USI-27/Liars-Poker.
The idea that the bot reads your bids comes from that website's bot. The weights
are now different, and the code in this project is new.
