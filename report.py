"""The tell report: how often the human bluffed, was caught, and paused."""

from dataclasses import dataclass
from statistics import median

from rules import Bid, Card, helps

MIN_BIDS = 3  # this many bluffs AND this many honest bids before we compare pauses

NOT_ENOUGH = "Not enough bids to tell, play again."
WARNING = "This describes only this session and does not prove anything."


@dataclass(frozen=True)
class BidRecord:
    """One bid by the human. The list of these grows across all games in a session."""

    bid: Bid
    own_cards: list[Card]  # the human's cards when they made the bid
    pause: float | None  # seconds from the bot going quiet to the human speaking, if measured
    caught: bool  # the bot called liar on this bid and was right
    opening: bool = False  # first bid of a round: the human was also looking at new cards


@dataclass(frozen=True)
class Report:
    bids: int
    bluffs: int
    caught: int
    bluff_pause: float | None  # None means there are not enough bids to compare
    honest_pause: float | None


def is_bluff(record: BidRecord) -> bool:
    """A bluff is a bid that none of the human's own cards help."""
    return not any(helps(card, record.bid) for card in record.own_cards)


def fair_pauses(records: list[BidRecord]) -> list[float]:
    """The pauses we may compare. An opening bid is left out, because its pause is not a tell."""
    return [record.pause for record in records if record.pause is not None and not record.opening]


def make_report(records: list[BidRecord]) -> Report:
    bluffs = [record for record in records if is_bluff(record)]
    honest = [record for record in records if not is_bluff(record)]
    caught = [record for record in bluffs if record.caught]

    bluff_pauses = fair_pauses(bluffs)
    honest_pauses = fair_pauses(honest)
    bluff_pause = None
    honest_pause = None
    if len(bluff_pauses) >= MIN_BIDS and len(honest_pauses) >= MIN_BIDS:
        bluff_pause = median(bluff_pauses)
        honest_pause = median(honest_pauses)

    return Report(len(records), len(bluffs), len(caught), bluff_pause, honest_pause)


def pause_sentence(report: Report) -> str:
    if report.bluff_pause is None:
        return NOT_ENOUGH
    # Compare the rounded numbers, so the words always match the numbers we show.
    bluff = round(report.bluff_pause, 1)
    honest = round(report.honest_pause, 1)
    if bluff > honest:
        return "You paused longer before a bluff than before an honest bid."
    if honest > bluff:
        return "You paused longer before an honest bid than before a bluff."
    return "You paused about the same before bluffs and honest bids."


def spoken_report(report: Report) -> str:
    """The two lines that the bot says."""
    return (
        f"Bids: {report.bids}. Bluffs: {report.bluffs}. Bluffs caught: {report.caught}.\n"
        f"{pause_sentence(report)} {WARNING}"
    )


def full_report(report: Report) -> str:
    """The full version for the page."""
    lines = [
        "Tell report",
        f"Bids: {report.bids}",
        f"Bluffs: {report.bluffs}",
        f"Bluffs caught: {report.caught}",
    ]
    if report.bluff_pause is not None:
        lines.append(f"Middle pause before a bluff: {report.bluff_pause:.1f} seconds")
        lines.append(f"Middle pause before an honest bid: {report.honest_pause:.1f} seconds")
    lines.append(pause_sentence(report))
    lines.append(WARNING)
    return "\n".join(lines)
