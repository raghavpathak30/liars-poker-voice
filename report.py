"""The tell report: how often the human bluffed, was caught, and paused."""

from dataclasses import dataclass
from statistics import median

from rules import Bid, Card, describe

MIN_BIDS = 3  # this many bluffs AND this many honest bids with a pause, before we compare pauses

NOT_ENOUGH = "Not enough bids to compare your pauses. Play again."
WARNING = "That is only this session. It does not show when you are lying."


@dataclass(frozen=True)
class BidRecord:
    """One bid by the human. The list of these grows across all games in a session."""

    bid: Bid
    own_cards: list[Card]  # the human's cards when they made the bid
    pause: float | None  # seconds from the bot going quiet to the first try. None: not a fair pause
    caught: bool  # the bot called liar on this bid, and the claim was false
    opening: bool = False  # first bid of a round: the human was also looking at new cards


@dataclass(frozen=True)
class Report:
    bids: int
    bluffs: int
    caught: int
    bluff_count: int  # bluffs that have a pause
    honest_count: int  # honest bids that have a pause
    bluff_pause: float | None  # the median. None means there are not enough bids to compare
    honest_pause: float | None
    longest: BidRecord | None  # the bid after the longest pause. None: no bid has a fair pause


def named_card(card: Card, bid: Bid) -> bool:
    """Did the bid name this card? For a straight or a flush, only the top card is named."""
    if bid.hand in ("flush", "straight_flush"):
        return card.rank == bid.rank and card.suit == bid.suit
    return card.rank in (bid.rank, bid.second_rank)  # second_rank: two pair and full house only


def is_bluff(record: BidRecord) -> bool:
    """A bluff is a bid where the human held none of the cards they named."""
    return not any(named_card(card, record.bid) for card in record.own_cards)


def with_pause(records: list[BidRecord]) -> list[BidRecord]:
    """The bids whose pauses we may compare. The pause of an opening bid is not fair."""
    return [record for record in records if record.pause is not None and not record.opening]


def make_report(records: list[BidRecord]) -> Report:
    bluffs = [record for record in records if is_bluff(record)]
    honest = [record for record in records if not is_bluff(record)]
    caught = [record for record in bluffs if record.caught]

    bluff_pauses = [record.pause for record in with_pause(bluffs)]
    honest_pauses = [record.pause for record in with_pause(honest)]
    bluff_pause = honest_pause = None
    if len(bluff_pauses) >= MIN_BIDS and len(honest_pauses) >= MIN_BIDS:
        bluff_pause = median(bluff_pauses)
        honest_pause = median(honest_pauses)

    return Report(
        bids=len(records),
        bluffs=len(bluffs),
        caught=len(caught),
        bluff_count=len(bluff_pauses),
        honest_count=len(honest_pauses),
        bluff_pause=bluff_pause,
        honest_pause=honest_pause,
        longest=max(with_pause(records), key=lambda record: record.pause, default=None),
    )


def spoken_report(report: Report) -> str:
    """The two lines that the bot says."""
    times = "time" if report.bluffs == 1 else "times"
    pauses = NOT_ENOUGH
    if report.bluff_pause is not None:
        pauses = (
            f"Your middle pause was {report.bluff_pause:.1f} seconds before bluffs "
            f"and {report.honest_pause:.1f} before honest bids."
        )
    return f"You bluffed {report.bluffs} {times} and I caught {report.caught}. {pauses}\n{WARNING}"


def full_report(report: Report) -> str:
    """The full version for the screen."""
    lines = [
        "Tell report",
        f"Bids: {report.bids}",
        f"Bluffs: {report.bluffs}",
        f"Bluffs caught: {report.caught}",
    ]
    if report.bluff_pause is None:
        lines.append(NOT_ENOUGH)
    else:
        lines += [
            f"Middle pause before bluffs: {report.bluff_pause:.1f} seconds ({report.bluff_count} bids)",
            f"Middle pause before honest bids: {report.honest_pause:.1f} seconds"
            f" ({report.honest_count} bids)",
        ]
    if report.longest:
        bid = describe(report.longest.bid)
        kind = "a bluff" if is_bluff(report.longest) else "honest"
        lines.append(f"Longest pause: {report.longest.pause:.1f} seconds, then {bid} ({kind})")
    lines.append(WARNING)
    return "\n".join(lines)
