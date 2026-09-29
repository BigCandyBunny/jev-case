"""Numeric assertions on every rendered feature, against real AAPL bars.

Sprint 2's suite asserted no number the state contains. A mutation review on
2026-09-29 found that hardcoding `volz`, `rangepos` or `session_min`, reversing
`recent_bps` against its own `[oldest->newest]` label, rendering bps as percent,
dropping both gap terms from the true range, or disabling every `_finite` guard
all left 36 tests green.

The expected values here are computed by an **independent** implementation —
plain numpy over the fixture — rather than by calling the code under test, so a
bug in `state.py` cannot bake itself into its own expectations.

The linear synthetic fixture cannot do this job: it yields `rangepos=0.50` and
`rvol20=0.0000` naturally, which is indistinguishable from a hardcoded constant.
Everything below runs on `tests/fixtures/AAPL_min5_sample.parquet`.
"""

from __future__ import annotations

import re
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from jevcase.bars import load_bars
from jevcase.state import (
    ATR_WINDOW,
    LOOKBACK,
    WINDOW,
    Position,
    Side,
    compact_state,
)

FIXTURE = Path(__file__).parent / "fixtures" / "AAPL_min5_sample.parquet"

# Bar 60 of the fixture: deep enough for every rolling window, and inside the
# first session so no overnight gap sits in any window.
BAR = 60


@pytest.fixture
def bars() -> pd.DataFrame:
    return load_bars(FIXTURE)


@pytest.fixture
def rendered(bars: pd.DataFrame) -> str:
    return compact_state(bars, bars["timestamp"].iloc[BAR], Position(), symbol="AAPL")


def field(state: str, name: str) -> float:
    """Pull a named numeric field out of the rendered state."""
    match = re.search(rf"\b{name}=([+-]?[\d.]+)%?", state)
    assert match, f"{name} not found in:\n{state}"
    return float(match.group(1))


def recent(state: str) -> list[str]:
    """The recent_bps values — that line only, not whatever follows it."""
    line = next(ln for ln in state.splitlines() if ln.startswith("recent_bps"))
    return line.split("=", 1)[1].split()


def closed(bars: pd.DataFrame) -> pd.DataFrame:
    """The bars the state is allowed to see — everything strictly before BAR."""
    return bars.iloc[:BAR]


# --------------------------------------------------------------------------- #
# Returns
# --------------------------------------------------------------------------- #


def test_ret1_is_the_last_five_minute_return(bars: pd.DataFrame, rendered: str) -> None:
    c = closed(bars)["close"].to_numpy()
    assert field(rendered, "ret1") == pytest.approx(100 * (c[-1] / c[-2] - 1), abs=5e-4)


def test_ret3_spans_three_bars_not_four(bars: pd.DataFrame, rendered: str) -> None:
    """Guards the off-by-one directly: c[-4] is three bars back, c[-3] is two."""
    c = closed(bars)["close"].to_numpy()
    assert field(rendered, "ret3") == pytest.approx(100 * (c[-1] / c[-4] - 1), abs=5e-4)
    assert field(rendered, "ret3") != pytest.approx(100 * (c[-1] / c[-3] - 1), abs=5e-4)


def test_ret12_spans_twelve_bars(bars: pd.DataFrame, rendered: str) -> None:
    c = closed(bars)["close"].to_numpy()
    assert field(rendered, "ret12") == pytest.approx(
        100 * (c[-1] / c[-(LOOKBACK + 1)] - 1), abs=5e-4
    )
    assert field(rendered, "ret12") != pytest.approx(
        100 * (c[-1] / c[-LOOKBACK] - 1), abs=5e-4
    )


# --------------------------------------------------------------------------- #
# Rolling features
# --------------------------------------------------------------------------- #


def test_atr_is_a_true_range_and_is_scaled_by_price(
    bars: pd.DataFrame, rendered: str
) -> None:
    """Catches both a dropped gap term and a missing division by price."""
    c = closed(bars)
    high, low, close = (c[k].to_numpy() for k in ("high", "low", "close"))
    prev = np.concatenate([[np.nan], close[:-1]])
    tr = np.nanmax(
        np.vstack([high - low, np.abs(high - prev), np.abs(low - prev)]), axis=0
    )
    expected = 100 * tr[-ATR_WINDOW:].mean() / close[-1]
    assert field(rendered, "atr14") == pytest.approx(expected, abs=5e-4)
    # Unscaled ATR is ~0.48 here against 0.156%, so this also catches a missing
    # division by price. It does NOT discriminate the gap terms — see below.


def test_true_range_uses_the_gap_to_the_previous_close() -> None:
    """The gap terms, tested where they can actually bite.

    On real AAPL 5-minute bars true range exceeds high-low on 3 of 119 bars by at
    most 0.01, even across the overnight gap, because the opening bar's range
    swallows the previous close. A state-level assertion cannot tell the two
    apart on that data, so the gap terms are pinned here with a constructed gap
    that falls entirely outside the bar's range.
    """
    from jevcase.state import _true_range

    frame = pd.DataFrame(
        {
            "high": [101.0, 106.0, 103.0],
            "low": [99.0, 105.0, 98.0],
            "close": [100.0, 105.5, 99.0],
        }
    )
    tr = _true_range(frame).to_numpy()
    assert tr[0] == pytest.approx(2.0)  # first bar: no previous close, high-low
    assert tr[1] == pytest.approx(6.0)  # gap up: high - prev_close = 106 - 100
    assert tr[2] == pytest.approx(7.5)  # gap down: prev_close - low = 105.5 - 98


def test_rvol_is_the_std_of_log_returns_not_simple_returns(
    bars: pd.DataFrame, rendered: str
) -> None:
    close = closed(bars)["close"].to_numpy()
    log_ret = np.diff(np.log(close))[-WINDOW:]
    assert field(rendered, "rvol20") == pytest.approx(log_ret.std(ddof=1), abs=5e-5)


def test_vwap_deviation_is_volume_weighted_not_a_plain_mean(
    bars: pd.DataFrame, rendered: str
) -> None:
    c = closed(bars)
    close, volume = c["close"].to_numpy(), c["volume"].to_numpy()
    vwap = (close[-WINDOW:] * volume[-WINDOW:]).sum() / volume[-WINDOW:].sum()
    assert field(rendered, "vwapdev20") == pytest.approx(
        100 * (close[-1] - vwap) / vwap, abs=5e-4
    )

    plain = close[-WINDOW:].mean()
    assert field(rendered, "vwapdev20") != pytest.approx(
        100 * (close[-1] - plain) / plain, abs=5e-4
    )


def test_volume_zscore_is_a_real_zscore(bars: pd.DataFrame, rendered: str) -> None:
    vol = closed(bars)["volume"].to_numpy()[-WINDOW:]
    expected = (vol[-1] - vol.mean()) / vol.std(ddof=1)
    assert field(rendered, "volz20") == pytest.approx(expected, abs=5e-3)
    # Real volume is spiky; a hardcoded 0.0 would be a visible lie here.
    assert abs(field(rendered, "volz20")) > 0.01


def test_range_position_places_close_within_the_bar(
    bars: pd.DataFrame, rendered: str
) -> None:
    bar = closed(bars).iloc[-1]
    expected = (bar["close"] - bar["low"]) / (bar["high"] - bar["low"])
    assert field(rendered, "rangepos") == pytest.approx(expected, abs=5e-3)
    assert 0.0 <= field(rendered, "rangepos") <= 1.0


# --------------------------------------------------------------------------- #
# recent_bps — units and ordering
# --------------------------------------------------------------------------- #


def test_recent_bps_is_in_basis_points_not_percent(
    bars: pd.DataFrame, rendered: str
) -> None:
    c = closed(bars)["close"].to_numpy()
    expected = 1e4 * (c[-1] / c[-2] - 1)
    values = [float(v) for v in recent(rendered)]
    assert values[-1] == pytest.approx(expected, abs=1.0)


def test_recent_bps_is_oldest_first_as_its_label_claims(
    bars: pd.DataFrame, rendered: str
) -> None:
    """The label is a promise. Reversing the series kept Sprint 2's suite green."""
    c = closed(bars)["close"].to_numpy()
    expected = [round(1e4 * (c[i] / c[i - 1] - 1)) for i in range(-LOOKBACK, 0)]
    values = [int(v) for v in recent(rendered)]
    assert values == expected
    assert values != list(reversed(expected)) or expected == list(reversed(expected))


def test_recent_bps_carries_exactly_lookback_entries(rendered: str) -> None:
    values = recent(rendered)
    assert len(values) == LOOKBACK


# --------------------------------------------------------------------------- #
# Position
# --------------------------------------------------------------------------- #


def test_unrealised_pnl_is_the_actual_move_in_bps(bars: pd.DataFrame) -> None:
    b = load_bars(FIXTURE)
    now = b["timestamp"].iloc[BAR]
    last = float(b["close"].iloc[BAR - 1])
    entry = float(b["close"].iloc[BAR - 20])
    state = compact_state(b, now, Position(Side.LONG, entry, now), symbol="AAPL")
    expected = 1e4 * (last - entry) / entry
    assert field(state, "unrealised") == pytest.approx(expected, abs=1.0)
