"""What the market answered: the outcome of each question Jev is asked.

Each outcome is `(bars, now) -> bool | None`, written before the question's
wording, which is then bound to it by a test. None means the market gave no
answer; the calibration sprint excludes and counts those decisions.

Both outcomes compare two closes:
- the bar stamped `now - 5min`, which closes at `now`: the newest close in a
  fresh state;
- the bar stamped `now + 10min`, which closes at `now + 15min`.

If either bar is missing there is no outcome. That covers the session close,
a missing bar, and a stale state, whose newest close would span a gap, so a
15-minute question about it would measure the gap instead.

Bars are read only up to the outcome bar: nothing later can change an outcome.
"""

from __future__ import annotations

import math

import pandas as pd

from jevcase.state import Position, compute_features

BAR = pd.Timedelta(minutes=5)
HORIZON = pd.Timedelta(minutes=15)

BIG_MOVE_K = 1.5
"""A big move is one larger than BIG_MOVE_K times the state's rvol20.

Chosen from `scripts/signal_check.py` as a reasonable choice, not an optimum.
It gives a base rate near 30%, which keeps the reliability bins well filled,
with a clear spread between groups of states. K = 1.0 and 1.73 do about as
well, and no value beats it at all three sampling offsets (spec 006 log). The
`big_move` question's wording is built from this constant.
"""


def _checked_now(now: pd.Timestamp) -> pd.Timestamp:
    if now.tzinfo is None:
        raise ValueError(f"now={now} is naive; the decision instant must be tz-aware")
    now = now.tz_convert("UTC")
    if now != now.floor("5min"):
        raise ValueError(f"now={now} is off the 5-minute bar grid")
    return now


def _closes(bars: pd.DataFrame, now: pd.Timestamp) -> tuple[float, float] | None:
    """The close at `now` and the close 15 minutes on, or None if either is missing.

    One predicate for every outcome, so "has an outcome" means the same thing
    for each question.
    """
    now = _checked_now(now)
    stamps = pd.to_datetime(bars["timestamp"], utc=True)
    last = bars.loc[stamps == now - BAR, "close"]
    target = bars.loc[stamps == now - BAR + HORIZON, "close"]
    if len(last) > 1 or len(target) > 1:
        raise ValueError(
            f"duplicate bars at {now - BAR} or {now - BAR + HORIZON}: a broken join, "
            "not a missing answer"
        )
    if len(last) == 0 or len(target) == 0:
        return None  # silent-ok: no bar is exactly "the market gave no answer"
    return float(last.iloc[0]), float(target.iloc[0])


def up_outcome(bars: pd.DataFrame, now: pd.Timestamp) -> bool | None:
    """True if the close 15 minutes after `now` is strictly higher than the
    close at `now`. A tie is False. None when either close is missing.

    Author: Leif Naess
    """
    closes = _closes(bars, now)
    if closes is None:
        return None  # silent-ok: no outcome bar is "no answer", counted downstream
    last, target = closes
    return target > last


def move_in_rvol_units(bars: pd.DataFrame, now: pd.Timestamp) -> float | None:
    """The absolute 15-minute move divided by the state's rvol20, or None.

    This is the one quantity `big_move` thresholds, public so the signal check
    measures exactly the event the outcome defines, not an approximation of it.
    rvol20 is the state's own figure at `now` (unrounded), the one Jev reads.

    Author: Leif Naess
    """
    closes = _closes(bars, now)
    if closes is None:
        return None  # silent-ok: no outcome bar is "no answer", counted downstream
    last, target = closes
    history = bars.loc[pd.to_datetime(bars["timestamp"], utc=True) < now]
    rvol = compute_features(history, now, Position()).rvol
    move = abs(target / last - 1.0)
    # A flat window (unchanged closes for 20 bars, which thin names do show)
    # has rvol20 = 0. The threshold K x 0 is then 0: any move is big, none is
    # not. Hypothesis found this; an earlier version raised on legitimate data.
    if rvol == 0:
        return math.inf if move > 0 else 0.0
    return move / rvol


def big_move_outcome(bars: pd.DataFrame, now: pd.Timestamp) -> bool | None:
    """True if the 15-minute move exceeds BIG_MOVE_K times rvol20, in either
    direction. None when either close is missing.

    Author: Leif Naess
    """
    ratio = move_in_rvol_units(bars, now)
    if ratio is None:
        return None  # silent-ok: no outcome bar is "no answer", counted downstream
    return ratio > BIG_MOVE_K
