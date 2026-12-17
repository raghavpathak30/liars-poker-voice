"""Make the audio of every bid the bot can say, once. The voice agent then plays it from disk.

Only show the cost:  uv run --env-file .env python make_audio.py
Make the audio:      uv run --env-file .env python make_audio.py --make
"""

import asyncio
import sys

from livekit.agents import APIError
from livekit.agents.utils import http_context

from agent import AUDIO_FOLDER, NO_CREDITS, Speaker, bot_bid_line, is_out_of_credits, make_tts
from bot import all_bids

RUPEES_PER_1000_CHARACTERS = 2


def bid_lines() -> list[str]:
    return [bot_bid_line(bid) for bid in all_bids()]


async def make(lines: list[str]) -> None:
    """Make the lines one by one. After an error, run the script again: saved lines are skipped."""
    async with http_context.open():
        speaker = Speaker(make_tts(), AUDIO_FOLDER)
        for number, line in enumerate(lines, start=1):
            try:
                await speaker.prepare(line)
            except APIError as error:
                if is_out_of_credits(error):
                    sys.exit(NO_CREDITS)
                sys.exit(f"Stopped at line {number}, {line!r}: {error}")
            print(f"{number}/{len(lines)} {line}")


def main(args: list[str]) -> None:
    speaker = Speaker(None, AUDIO_FOLDER)  # only used to look for files
    missing = [line for line in bid_lines() if not speaker.file_for(line).exists()]
    characters = sum(len(line) for line in missing)
    rupees = characters * RUPEES_PER_1000_CHARACTERS / 1000
    print(f"To make: {len(missing)} lines, {characters:,} characters, about {rupees:.2f} rupees.")
    if args == ["--make"]:
        asyncio.run(make(missing))
    else:
        print("Nothing was made. Add --make to make them.")


if __name__ == "__main__":
    main(sys.argv[1:])
