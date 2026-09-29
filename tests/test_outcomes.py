"""Outcome functions: what the market answered, defined before any question wording.

Each outcome is `(bars, now) -> bool | None`. None means the market gave no
answer, and the calibration sprint excludes and counts those decisions. The
worked examples below run on the real AAPL fixture:

    bars 0..77   2026-08-03, 13:30Z..19:55Z (09:30..15:55 New York)
    bars 78..119 2026-08-04, from 13:30Z, after a 1,050-minute overnight gap

The outcome compares the close of the bar stamped `now + 10min` (it closes at
`now + 15min`) with the close of the bar stamped `now - 5min` (it closes at
`now`). Both bars must exist, so a stale state has no outcome: its "last close"
spans a gap, and a 15-minute question about it would measure the gap.
"""

from __future__ import annotations

import math
from pathlib import Path

import hypothesis.strategies as st
import pandas as pd
import pytest
from hypothesis import given, settings

from jevcase.bars import BAR_COLUMNS, load_bars
from jevcase.outcomes import (
    BIG_MOVE_K,
    big_move_outcome,
    move_in_rvol_units,
    up_outcome,
)
from jevcase.state import Position, compute_features

FIXTURE = Path(__file__).parent / "fixtures" / "AAPL_min5_sample.parquet"


@pytest.fixture
def bars() -> pd.DataFrame:
    return load_bars(FIXTURE)


def at(bars: pd.DataFrame, i: int) -> pd.Timestamp:
    return bars["timestamp"].iloc[i]


# --------------------------------------------------------------------------- #
# Worked examples on real bars
# --------------------------------------------------------------------------- #


def test_up_compares_the_close_15_minutes_on_with_the_close_at_now(
    bars: pd.DataFrame,
) -> None:
    """now = bar 60's stamp. Last close is bar 59; the outcome bar is 62."""
    c = bars["close"].to_numpy()
    assert up_outcome(bars, at(bars, 60)) is bool(c[62] > c[59])


@pytest.mark.parametrize("i", [76, 77])
def test_there_is_no_outcome_near_the_close(bars: pd.DataFrame, i: int) -> None:
    """15:50 and 15:55 New York: the bars stamped 16:00 and 16:05 do not exist."""
    assert up_outcome(bars, at(bars, i)) is None
    assert big_move_outcome(bars, at(bars, i)) is None


def test_a_stale_state_has_no_outcome(bars: pd.DataFrame) -> None:
    """At the 09:30 open the newest close is yesterday's 15:55 bar. A 15-minute
    question about it would measure the overnight gap, not 15 minutes."""
    assert up_outcome(bars, at(bars, 78)) is None
    assert big_move_outcome(bars, at(bars, 78)) is None


def test_the_first_fresh_decision_of_a_session_has_an_outcome(
    bars: pd.DataFrame,
) -> None:
    """09:35: the last close is today's 09:30 bar, so the state is fresh."""
    assert up_outcome(bars, at(bars, 79)) is not None


def test_a_missing_outcome_bar_gives_no_outcome(bars: pd.DataFrame) -> None:
    holed = bars.drop(index=62).reset_index(drop=True)
    assert up_outcome(holed, at(bars, 60)) is None
    assert big_move_outcome(holed, at(bars, 60)) is None


def _set_close(bars: pd.DataFrame, i: int, value: float) -> pd.DataFrame:
    out = bars.copy()
    out.loc[i, ["open", "high", "low", "close", "wap"]] = value
    return out


def test_a_tie_is_not_up_and_not_a_big_move(bars: pd.DataFrame) -> None:
    """Strictly higher is up. An unchanged close is neither up nor big."""
    tied = _set_close(bars, 62, float(bars["close"].iloc[59]))
    assert up_outcome(tied, at(bars, 60)) is False
    assert big_move_outcome(tied, at(bars, 60)) is False


def test_big_move_compares_the_move_with_k_times_rvol20(bars: pd.DataFrame) -> None:
    """The threshold is BIG_MOVE_K times the state's own rvol20, both in basis
    points: one number Jev can read off the state."""
    now = at(bars, 60)
    rvol_bps = 1e4 * compute_features(bars, now, Position()).rvol
    last = float(bars["close"].iloc[59])
    just_over = last * (1 + (BIG_MOVE_K * rvol_bps + 0.5) / 1e4)
    just_under = last * (1 + (BIG_MOVE_K * rvol_bps - 0.5) / 1e4)
    assert big_move_outcome(_set_close(bars, 62, just_over), now) is True
    assert big_move_outcome(_set_close(bars, 62, just_under), now) is False
    falling = last * (1 - (BIG_MOVE_K * rvol_bps + 0.5) / 1e4)
    assert big_move_outcome(_set_close(bars, 62, falling), now) is True


def test_the_move_is_sized_against_rvol20_at_now_exactly(bars: pd.DataFrame) -> None:
    """The rvol must be the one in the state at `now`: not a bar stale, not a
    bar ahead. A mutant using rvol one bar stale survived until this test."""
    now = at(bars, 60)
    c = bars["close"].to_numpy()
    expected = abs(c[62] / c[59] - 1) / compute_features(bars, now, Position()).rvol
    assert move_in_rvol_units(bars, now) == expected


def test_a_duplicated_stamp_raises_rather_than_meaning_no_answer(
    bars: pd.DataFrame,
) -> None:
    """Two bars at one stamp is a broken join, not "the market gave no answer".
    Returning None would silently drop the decision from the calibration."""
    for i in (59, 62):  # the last close's bar, and the outcome bar
        dup = pd.concat(
            [bars.iloc[: i + 1], bars.iloc[i : i + 1], bars.iloc[i + 1 :]]
        ).reset_index(drop=True)
        with pytest.raises(ValueError, match="duplicate"):
            up_outcome(dup, at(bars, 60))


def test_an_off_grid_or_naive_now_is_refused(bars: pd.DataFrame) -> None:
    off_grid = at(bars, 60) + pd.Timedelta(minutes=1)
    assert isinstance(off_grid, pd.Timestamp)
    with pytest.raises(ValueError, match="grid"):
        up_outcome(bars, off_grid)
    naive = at(bars, 60).tz_localize(None)
    assert isinstance(naive, pd.Timestamp)
    with pytest.raises(ValueError, match="naive"):
        up_outcome(bars, naive)


# --------------------------------------------------------------------------- #
# Properties (Hypothesis)
# --------------------------------------------------------------------------- #


def _session(closes: list[float]) -> pd.DataFrame:
    """A contiguous regular session from 13:30Z with the given closes."""
    idx = pd.date_range("2026-07-15T13:30:00Z", periods=len(closes), freq="5min")
    return pd.DataFrame(
        {
            "timestamp": idx,
            "open": closes,
            "high": closes,
            "low": closes,
            "close": closes,
            "volume": [1000.0 + 13 * (i % 7) for i in range(len(closes))],
            "wap": closes,
            "trade_count": [10] * len(closes),
        }
    ).loc[:, list(BAR_COLUMNS)]


closes = st.lists(
    st.floats(min_value=50.0, max_value=150.0, allow_nan=False),
    min_size=40,
    max_size=60,
)


@settings(max_examples=150, deadline=None)
@given(closes=closes, data=st.data())
def test_nothing_after_the_outcome_bar_is_read(
    closes: list[float], data: st.DataObject
) -> None:
    """Change every bar after the one that closes at now + 15min, in any way:
    neither outcome may move."""
    frame = _session(closes)
    i = data.draw(st.integers(min_value=22, max_value=len(closes) - 4))
    now = frame["timestamp"].iloc[i]
    later = data.draw(st.floats(min_value=50.0, max_value=150.0, allow_nan=False))
    tampered = frame.copy()
    tampered.loc[i + 3 :, ["open", "high", "low", "close", "wap"]] = later
    tampered.loc[i + 3 :, "volume"] = 9e9
    assert up_outcome(tampered, now) == up_outcome(frame, now)
    # The ratio itself, not only the boolean: a look-ahead in rvol changes the
    # ratio slightly and rarely flips `ratio > K`, so the boolean alone let a
    # mutant that read a later bar survive.
    assert move_in_rvol_units(tampered, now) == move_in_rvol_units(frame, now)


@settings(max_examples=150, deadline=None)
@given(closes=closes, data=st.data())
def test_up_is_defined_exactly_when_both_bars_exist(
    closes: list[float], data: st.DataObject
) -> None:
    frame = _session(closes)
    i = data.draw(st.integers(min_value=22, max_value=len(closes) - 4))
    now = frame["timestamp"].iloc[i]
    assert up_outcome(frame, now) is not None
    assert up_outcome(frame.drop(index=i + 2).reset_index(drop=True), now) is None
    assert up_outcome(frame.drop(index=i - 1).reset_index(drop=True), now) is None


@settings(max_examples=150, deadline=None)
@given(closes=closes, data=st.data())
def test_big_move_ignores_the_direction_of_the_move(
    closes: list[float], data: st.DataObject
) -> None:
    """Reflect the outcome bar about the last close: same size, opposite sign.
    big_move must not change; up must flip unless the move is zero."""
    frame = _session(closes)
    i = data.draw(st.integers(min_value=22, max_value=len(closes) - 4))
    now = frame["timestamp"].iloc[i]
    last, target = closes[i - 1], closes[i + 2]
    mirrored = frame.copy()
    mirrored.loc[i + 2, ["open", "high", "low", "close", "wap"]] = 2 * last - target
    assert big_move_outcome(mirrored, now) == big_move_outcome(frame, now)
    if target != last and not math.isclose(target, last, rel_tol=1e-12):
        assert up_outcome(mirrored, now) != up_outcome(frame, now)


def test_a_flat_window_sizes_any_move_as_big_and_no_move_as_not() -> None:
    """rvol20 = 0 after 20 unchanged closes. Found by Hypothesis: raising here
    would crash the calibration on a thin name's quiet stretch."""
    from jevcase.outcomes import move_in_rvol_units

    flat = _session([50.0] * 30)
    now = flat["timestamp"].iloc[25]
    assert move_in_rvol_units(flat, now) == 0.0
    assert big_move_outcome(flat, now) is False
    moved = flat.copy()
    moved.loc[27, ["open", "high", "low", "close", "wap"]] = 50.01
    assert move_in_rvol_units(moved, now) == math.inf
    assert big_move_outcome(moved, now) is True


def test_big_move_k_is_a_positive_finite_constant() -> None:
    assert math.isfinite(BIG_MOVE_K) and BIG_MOVE_K > 0
