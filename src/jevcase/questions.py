"""The five typed questions Jev answers about every state.

This module is data. The wording is a design decision in its own right: the
calibration sprint will score `up` and `big_move` against what the market did
next, so each is defined first as an outcome function in `jevcase.outcomes` and
worded from it. `up` is the negative control: direction has no signal at this
horizon. `big_move` is where calibration is a real test: the size of a move
does have signal (spec 006 log).

`up` replaced `continuation` ("will the move in the direction of ret3 continue")
after review. ret3 is exactly zero in 5.9% of all lake bars (25% for MFA and
TRMD), and there that question has no direction to continue. `up` is defined for
every state.

Every question carries `STATE_GUIDE`, so Jev reads the state's legends the same
way whichever question it is answering. Jev answers questions in parallel over
one state, so no question can rely on another having explained the format.
The guide costs tokens on every call. At the reported $0.042 per million input
tokens that is not a constraint, and a misread `|` would cost far more.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping

from typesafe_sdk import Choice, Noul, NoulCriteria, Score

from jevcase.outcomes import BIG_MOVE_K

STATE_GUIDE = (
    "The state describes one US stock on 5-minute bars, as of a decision instant. "
    "Bars are stamped at their start: last_closed is the start of the newest bar, "
    "which closed five minutes later. "
    "ret1, ret3 and ret12 are percent returns over the last 1, 3 and 12 bars. "
    "atr14 and vwapdev20 are percent of price; rvol20 is the per-bar standard "
    "deviation of log returns in basis points; volz20 is the latest volume's z-score; "
    "rangepos is where the last close sits in its bar's range, 0 = low, 1 = high. "
    "session_min is minutes since the 09:30 New York open, out of the 390-minute "
    "regular session; it is negative before the open. stale_min is minutes "
    "since the newest bar closed. window_gaps lists breaks in trading inside the "
    "window as return-index-from-newest:minutes-missing, e.g. -3:1050m is an "
    "overnight gap under the return three bars back; none means no break. In "
    "recent_bps, oldest first, a | marks a return that spans such a break, so it "
    "is not a 5-minute move. position is the current holding: flat, or long or "
    "short with its entry price and unrealised profit in basis points."
)

QUESTIONS: Mapping[str, Choice | Noul | Score] = {
    "regime": Choice(
        instructions=[
            STATE_GUIDE,
            "Classify the price regime over the last hour of bars (ret12 and "
            "recent_bps), discounting any return marked as spanning a break.",
        ],
        criteria={
            "trend_up": "Persistent upward drift: returns mostly positive, "
            "higher closes over the hour.",
            "trend_down": "Persistent downward drift: returns mostly negative, "
            "lower closes over the hour.",
            "chop": "No persistent direction: returns alternate or net to little "
            "relative to volatility.",
        },
    ),
    "direction": Choice(
        instructions=[
            STATE_GUIDE,
            "Over the next three 5-minute bars, which holding has the better "
            "expected return after a small trading cost?",
        ],
        criteria={
            "long": "Rising price is more likely than falling, by enough to pay "
            "the cost of trading.",
            "short": "Falling price is more likely than rising, by enough to pay "
            "the cost of trading.",
            "flat": "Neither side has an edge worth the cost of trading.",
        },
    ),
    # Scored by `jevcase.outcomes.up_outcome`, which is the definition. It says
    # which two closes are compared, that a tie is no, and when there is no
    # outcome (near the close, a missing bar, or a stale state).
    "up": Noul(
        instructions=[
            STATE_GUIDE,
            "Will the price be higher 15 minutes after the decision instant? "
            "Compare the close of the bar ending 15 minutes after the decision "
            "with the newest close in the state.",
        ],
        criteria=NoulCriteria(
            true="The close 15 minutes after the decision is strictly higher "
            "than the newest close in the state.",
            false="The close 15 minutes after the decision is equal to or lower "
            "than the newest close in the state.",
        ),
    ),
    # Scored by `jevcase.outcomes.big_move_outcome`. The threshold in the wording
    # is built from the same BIG_MOVE_K the outcome uses, so the two cannot drift.
    "big_move": Noul(
        instructions=[
            STATE_GUIDE,
            f"Will the price move, up or down, by more than {BIG_MOVE_K:g} times "
            "rvol20 over the 15 minutes after the decision instant? Compare the "
            "close of the bar ending 15 minutes after the decision with the "
            "newest close in the state, as an absolute change in basis points.",
        ],
        criteria=NoulCriteria(
            true=f"The absolute change is more than {BIG_MOVE_K:g} times rvol20.",
            false=f"The absolute change is {BIG_MOVE_K:g} times rvol20 or less.",
        ),
    ),
    "vol_stress": Score(
        instructions=[
            STATE_GUIDE,
            "Rate how stressed trading is right now, from volatility (atr14, "
            "rvol20), volume (volz20) and the size of recent moves.",
        ],
        criteria=[
            "calm: moves and volume well below normal",
            "quiet: somewhat below normal",
            "normal",
            "elevated: moves or volume clearly above normal",
            "extreme: disorderly, very large moves or volume",
        ],
    ),
}

CHOICE_OPTIONS: Mapping[str, frozenset[str]] = {
    name: frozenset(q.criteria)
    for name, q in QUESTIONS.items()
    if isinstance(q, Choice)
}

SCORE_LEVELS: Mapping[str, int] = {
    name: len(q.criteria) for name, q in QUESTIONS.items() if isinstance(q, Score)
}


def question_set_digest(questions: Mapping[str, Choice | Noul | Score]) -> str:
    """A stable hash of the exact question definitions, for the cache key.

    Computed from the serialised questions, not a hand-bumped version number: a
    version someone forgets to bump is how a cache returns answers to a question
    nobody is asking any more.

    Author: Leif Naess
    """
    # Question names are sorted, so building the mapping in another order is the
    # same set. Nothing inside a question is: Choice options go on the wire in
    # order, so a reordered question is a different question and a different key.
    canonical = json.dumps(
        [[name, questions[name].model_dump(mode="json")] for name in sorted(questions)],
        separators=(",", ":"),
    )
    return hashlib.sha256(canonical.encode()).hexdigest()
