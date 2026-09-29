"""The state contract: dense, deterministic, and blind to the future."""

from __future__ import annotations

from collections.abc import Callable

import pandas as pd
import pytest

from jevcase.bars import BAR_COLUMNS
from jevcase.state import (
    LOOKBACK,
    TOKEN_BUDGET,
    Position,
    Side,
    compact_state,
    estimate_tokens,
)


def _bars(frame_factory: Callable[..., pd.DataFrame], n: int = 40) -> pd.DataFrame:
    """A lake-shaped frame reshaped into the BAR_COLUMNS contract."""
    df = frame_factory(n).reset_index().rename(columns={"datetime": "timestamp"})
    return df.loc[:, list(BAR_COLUMNS)]


def ts(value: str) -> pd.Timestamp:
    out = pd.Timestamp(value)
    assert isinstance(out, pd.Timestamp)
    return out


FLAT = Position(side=Side.FLAT)


# --------------------------------------------------------------------------- #
# The look-ahead guard. A leak here produces a beautiful backtest and a
# worthless one, and nothing else in the system would report an error.
# --------------------------------------------------------------------------- #


def test_bars_at_or_after_now_cannot_change_the_state(
    bars_frame: Callable[..., pd.DataFrame],
) -> None:
    """Truncating every future bar must leave the rendered state byte-identical.

    `now` is the decision instant; the bar stamped `now` has not closed yet.
    """
    full = _bars(bars_frame, 40)
    now = full["timestamp"].iloc[25]
    truncated = full.loc[full["timestamp"] < now]

    assert compact_state(full, now, FLAT) == compact_state(truncated, now, FLAT)


def test_mutating_a_future_bar_cannot_change_the_state(
    bars_frame: Callable[..., pd.DataFrame],
) -> None:
    """Stronger than truncation: a wild future price must not leak in through
    any rolling window that was computed before slicing."""
    full = _bars(bars_frame, 40)
    now = full["timestamp"].iloc[25]
    tampered = full.copy()
    tampered.loc[tampered["timestamp"] >= now, "close"] = 1e6
    tampered.loc[tampered["timestamp"] >= now, "volume"] = 1e12

    assert compact_state(full, now, FLAT) == compact_state(tampered, now, FLAT)


def test_the_bar_stamped_now_is_excluded_not_included(
    bars_frame: Callable[..., pd.DataFrame],
) -> None:
    """Half-open, consistent with load_bars. Including the `now` bar is the
    classic off-by-one that hands the model the outcome it is predicting."""
    full = _bars(bars_frame, 40)
    now = full["timestamp"].iloc[25]
    state = compact_state(full, now, FLAT)
    assert full["timestamp"].iloc[24].strftime("%H:%M") in state
    assert state.count(full["timestamp"].iloc[25].strftime("%H:%M")) == 0


# --------------------------------------------------------------------------- #
# Determinism and budget
# --------------------------------------------------------------------------- #


def test_the_same_input_renders_byte_identical_output(
    bars_frame: Callable[..., pd.DataFrame],
) -> None:
    """The response cache is keyed on a hash of this string. Any instability —
    a dict ordering, a float repr, a timestamp in local time — silently turns
    every cache lookup into a miss and every run into a fresh API bill."""
    bars = _bars(bars_frame, 40)
    now = bars["timestamp"].iloc[30]
    assert compact_state(bars, now, FLAT) == compact_state(bars, now, FLAT)


def test_the_state_stays_within_the_token_budget(
    bars_frame: Callable[..., pd.DataFrame],
) -> None:
    """600, raised from 400 after the live probe measured 539 for a smaller state."""
    bars = _bars(bars_frame, 200)
    now = bars["timestamp"].iloc[150]
    assert estimate_tokens(compact_state(bars, now, FLAT)) <= TOKEN_BUDGET


def test_floats_are_rendered_at_fixed_precision(
    bars_frame: Callable[..., pd.DataFrame],
) -> None:
    """No 0.30000000000000004 anywhere in the state."""
    bars = _bars(bars_frame, 40)
    state = compact_state(bars, bars["timestamp"].iloc[30], FLAT)
    assert "0000000" not in state


# --------------------------------------------------------------------------- #
# Content
# --------------------------------------------------------------------------- #


def test_position_state_is_rendered(bars_frame: Callable[..., pd.DataFrame]) -> None:
    """The model is asked what to do next, so it must be told what is already on."""
    bars = _bars(bars_frame, 40)
    now = bars["timestamp"].iloc[30]
    entry = float(bars["close"].iloc[20])

    flat = compact_state(bars, now, FLAT)
    long = compact_state(
        bars, now, Position(side=Side.LONG, entry_price=entry, entry_time=now)
    )
    assert "flat" in flat
    assert "long" in long
    assert flat != long


def test_unrealised_pnl_has_the_right_sign_for_a_short(
    bars_frame: Callable[..., pd.DataFrame],
) -> None:
    """The synthetic series rises monotonically, so a short is losing. A sign
    error here inverts every exit decision the policy engine makes."""
    bars = _bars(bars_frame, 40)
    now = bars["timestamp"].iloc[30]
    entry = float(bars["close"].iloc[20])
    state = compact_state(
        bars, now, Position(side=Side.SHORT, entry_price=entry, entry_time=now)
    )
    line = next(ln for ln in state.splitlines() if "unrealised" in ln)
    assert "-" in line


def test_a_rising_series_reports_positive_returns(
    bars_frame: Callable[..., pd.DataFrame],
) -> None:
    bars = _bars(bars_frame, 40)
    state = compact_state(bars, bars["timestamp"].iloc[30], FLAT)
    line = next(ln for ln in state.splitlines() if ln.startswith("ret"))
    assert "+" in line and "-" not in line


def test_too_few_bars_raises_rather_than_rendering_blanks(
    bars_frame: Callable[..., pd.DataFrame],
) -> None:
    """A state full of `nan` is still a valid string. Jev would answer it, the
    backtest would book the trade, and nothing would report a problem."""
    bars = _bars(bars_frame, 40)
    now = bars["timestamp"].iloc[2]
    with pytest.raises(ValueError, match="bars"):
        compact_state(bars, now, FLAT)


def test_the_state_never_contains_nan_or_inf(
    bars_frame: Callable[..., pd.DataFrame],
) -> None:
    bars = _bars(bars_frame, 60)
    for i in range(LOOKBACK + 25, 60):
        state = compact_state(bars, bars["timestamp"].iloc[i], FLAT)
        assert "nan" not in state.lower()
        assert "inf" not in state.lower()


def test_the_token_estimate_matches_what_the_api_actually_charged() -> None:
    """Pinned to a live measurement of 2026-09-29: a 262-character state cost
    163 input tokens. The estimate must not drift below what is really charged,
    or the budget test becomes decorative.

    Re-measure with `make live` if the model or the state layout changes.
    """
    measured_chars, measured_tokens = 262, 163
    assert estimate_tokens("x" * measured_chars) >= measured_tokens
    # ...but not so conservative it is useless.
    assert estimate_tokens("x" * measured_chars) <= measured_tokens * 1.25
