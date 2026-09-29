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
    return line.split("]=", 1)[1].split()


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


def test_true_range_propagates_nan_instead_of_absorbing_it() -> None:
    """`np.nanmax` once turned a NaN high on any bar into a believable number.

    `_validate_window` now refuses a NaN before true range sees it, so the
    rendered state no longer depends on this. It is tested directly because the
    docstring promises it, and a promise nothing checks is decoration.
    """
    from jevcase.state import _true_range

    frame = pd.DataFrame(
        {
            "high": [101.0, float("nan"), 103.0],
            "low": [99.0, 100.0, 98.0],
            "close": [100.0, 100.5, 99.0],
        }
    )
    tr = _true_range(frame).to_numpy()
    assert tr[0] == pytest.approx(2.0)
    assert np.isnan(tr[1])


def test_rvol_is_the_std_of_log_returns_not_simple_returns(
    bars: pd.DataFrame, rendered: str
) -> None:
    close = closed(bars)["close"].to_numpy()
    log_ret = np.diff(np.log(close))[-WINDOW:]
    # Basis points to one decimal (sprint 004). At 4 decimals of a fraction it
    # rendered `0.0009` — one significant figure.
    assert field(rendered, "rvol20") == pytest.approx(
        1e4 * log_ret.std(ddof=1), abs=0.05
    )
    assert re.search(r"\brvol20=\d+\.\dbps\b", rendered)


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


# --------------------------------------------------------------------------- #
# Round 2 of the review (NO-GO on 3c5788e). Each test was written red.
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize("minutes", [1, 4])
def test_a_now_between_bar_stamps_is_refused(bars: pd.DataFrame, minutes: int) -> None:
    """Bars are stamped at their START: the bar stamped T closes at T+5.

    `now = ts[60] + 1min` used to admit bar 60 — stamped before `now`, but not
    closing until four minutes after it. The header read `bars=61` and the state
    carried a close from the future.
    """
    now = bars["timestamp"].iloc[BAR] + pd.Timedelta(minutes=minutes)
    with pytest.raises(ValueError, match="grid"):
        compact_state(bars, now, Position(), symbol="AAPL")


def _corrupt(bars: pd.DataFrame, column: str, value: float) -> pd.DataFrame:
    """Corrupt bar 55 — inside every rolling window at BAR=60, not the last bar."""
    out = bars.copy()
    out.loc[55, column] = value
    return out


@pytest.mark.parametrize(
    ("column", "factor"),
    [
        ("high", float("nan")),
        ("low", float("nan")),
        ("open", float("nan")),
        ("close", float("nan")),
        ("volume", float("nan")),
        ("volume", -1.0),
    ],
)
def test_a_corrupt_bar_inside_the_window_is_refused(
    bars: pd.DataFrame, column: str, factor: float
) -> None:
    """Only the last bar was checked, so a corrupt interior bar became a
    believable ATR, VWAP deviation or volume z-score with no error at all."""
    base = float(bars.loc[55, "close" if column == "high" else column])
    value = factor if np.isnan(factor) else base * factor
    if column == "volume" and factor == -1.0:
        value = -5e5
    now = bars["timestamp"].iloc[BAR]
    with pytest.raises(ValueError):
        compact_state(_corrupt(bars, column, value), now, Position(), symbol="AAPL")


def test_a_structurally_valid_spike_is_not_refused(bars: pd.DataFrame) -> None:
    """Validation is structural, not an outlier filter — and must stay that way.

    A high of 1.5x close satisfies every OHLC invariant, so nothing here refuses
    it; the review showed it renders ATR 3.726% against 0.156% clean. A range
    bound would catch it, but no safe bound exists: measured 2026-09-29, a real
    5-minute bar in the lake reached a **59.5%** range (MFA, 2020-03-24), and 50
    symbols have bars over 10%. A bound tight enough to catch this spike would
    refuse genuine March 2020 data. This test pins that decision, so an outlier
    filter is added deliberately or not at all.
    """
    spiked = _corrupt(bars, "high", float(bars.loc[55, "close"]) * 1.5)
    assert compact_state(spiked, bars["timestamp"].iloc[BAR], Position(), symbol="AAPL")


def test_a_high_low_swap_inside_the_window_is_refused(bars: pd.DataFrame) -> None:
    out = bars.copy()
    out.loc[55, ["high", "low"]] = [bars.loc[55, "low"], bars.loc[55, "high"]]
    with pytest.raises(ValueError, match="inconsistent"):
        compact_state(out, bars["timestamp"].iloc[BAR], Position(), symbol="AAPL")


def test_an_off_grid_bar_inside_the_window_is_refused(bars: pd.DataFrame) -> None:
    """The lake holds exactly two off-grid stamps in 29.6M bars (CPB,
    2024-06-10 19:37:31Z). A backtest crossing one must raise, not treat a
    stray print as a 5-minute bar."""
    out = bars.copy()
    out.loc[55, "timestamp"] = bars.loc[55, "timestamp"] + pd.Timedelta(seconds=151)
    with pytest.raises(ValueError, match="grid"):
        compact_state(out, bars["timestamp"].iloc[BAR], Position(), symbol="AAPL")


def test_a_bar_outside_the_validated_window_does_not_block_the_state(
    bars: pd.DataFrame,
) -> None:
    """Validation covers what the features read, not all history. A defect far
    back must not halt every later decision in a backtest."""
    out = _corrupt(bars, "high", float("nan"))
    out.loc[55, "high"] = bars.loc[55, "high"]  # restore 55
    out.loc[5, "high"] = float("nan")  # corrupt a bar 55 bars back
    assert compact_state(out, bars["timestamp"].iloc[BAR], Position(), symbol="AAPL")


def test_unrealised_cannot_render_inf(bars: pd.DataFrame) -> None:
    """`entry_price=1e-320` is positive and finite, so Position accepts it, but
    the P&L division overflows and rendered `unrealised=+infbps`."""
    now = bars["timestamp"].iloc[BAR]
    with pytest.raises(ValueError, match="unrealised"):
        compact_state(bars, now, Position(Side.LONG, 1e-320, now), symbol="AAPL")


def test_the_render_is_utc_whatever_the_frames_timezone(bars: pd.DataFrame) -> None:
    """A New York-tz frame printed `18:25` local time with a `Z` suffix, and
    changed the cache key for the same bars."""
    ny = bars.assign(timestamp=bars["timestamp"].dt.tz_convert("America/New_York"))
    now = bars["timestamp"].iloc[BAR]
    assert compact_state(ny, now, Position(), symbol="AAPL") == compact_state(
        bars, now, Position(), symbol="AAPL"
    )


# --------------------------------------------------------------------------- #
# Round 3 of the review (NO-GO on bc6bf1b). Each test was written red.
# --------------------------------------------------------------------------- #

from jevcase.state import MIN_BARS  # noqa: E402


def test_a_duplicated_bar_is_refused(bars: pd.DataFrame) -> None:
    """`is_monotonic_increasing` allows equal stamps. Duplicating bar 58 once
    rendered `ret3=-0.235%` against a clean `-0.150%`, with no error. The lake
    has none; concatenating overlapping snapshots in a backtest would."""
    dup = pd.concat([bars.iloc[:59], bars.iloc[58:59], bars.iloc[59:]]).reset_index(
        drop=True
    )
    with pytest.raises(ValueError, match="duplicate"):
        compact_state(dup, bars["timestamp"].iloc[BAR], Position(), symbol="AAPL")


def test_two_bars_sharing_a_stamp_are_refused(bars: pd.DataFrame) -> None:
    """Same stamp, different values: `ret1=-1.126%`, `atr14=0.286%`, no error."""
    out = bars.copy()
    out.loc[58, "timestamp"] = out.loc[57, "timestamp"]
    with pytest.raises(ValueError, match="duplicate"):
        compact_state(out, bars["timestamp"].iloc[BAR], Position(), symbol="AAPL")


@pytest.mark.parametrize(
    ("offset", "refused"),
    [
        (MIN_BARS, True),  # the oldest bar a feature reads (rvol's log-diff)
        (MIN_BARS + 1, False),  # one further back: read by nothing
    ],
)
def test_the_validation_window_is_exactly_min_bars(
    bars: pd.DataFrame, offset: int, refused: bool
) -> None:
    """Pins both edges. Every other corruption test hits one interior bar, so
    shrinking the window to the last 6 bars left the whole suite green."""
    out = bars.copy()
    out.loc[BAR - offset, "high"] = float("nan")
    now = bars["timestamp"].iloc[BAR]
    if refused:
        with pytest.raises(ValueError):
            compact_state(out, now, Position(), symbol="AAPL")
    else:
        assert compact_state(out, now, Position(), symbol="AAPL") == compact_state(
            bars, now, Position(), symbol="AAPL"
        )


@pytest.mark.parametrize("value", [0.0, -5.0])
def test_a_non_positive_price_is_refused(bars: pd.DataFrame, value: float) -> None:
    """`low=0` once rendered `atr14=7.307%` against a clean `0.156%`. Unlike a
    wide bar range, no real bar has a price at or below zero — the lake holds
    none in 29.6M bars — so this costs nothing on real data."""
    out = bars.copy()
    out.loc[55, "low"] = value
    with pytest.raises(ValueError, match="price"):
        compact_state(out, bars["timestamp"].iloc[BAR], Position(), symbol="AAPL")


def test_an_open_outside_the_bar_range_is_refused(bars: pd.DataFrame) -> None:
    """No feature reads `open`, so dropping it from the invariant changed no
    output and survived mutation. The check exists; now it is held."""
    out = bars.copy()
    out.loc[55, "open"] = float(bars.loc[55, "high"]) + 1.0
    with pytest.raises(ValueError, match="inconsistent"):
        compact_state(out, bars["timestamp"].iloc[BAR], Position(), symbol="AAPL")


def test_a_naive_now_is_refused(bars: pd.DataFrame) -> None:
    now = bars["timestamp"].iloc[BAR].tz_localize(None)
    with pytest.raises(ValueError, match="naive"):
        compact_state(bars, now, Position(), symbol="AAPL")


# Finding 4 — stale state and the session clock.


def _stale(state: str) -> int:
    match = re.search(r"\bstale_min=(\d+)", state)
    assert match, f"stale_min not found in:\n{state}"
    return int(match.group(1))


def test_a_fresh_state_reports_zero_staleness(
    bars: pd.DataFrame, rendered: str
) -> None:
    """Mid-session, on the grid: the last bar closed exactly at `now`."""
    assert _stale(rendered) == 0


def test_the_first_decision_of_a_session_reports_the_overnight_gap(
    bars: pd.DataFrame,
) -> None:
    """At the 09:30 open the newest data is the previous day's 15:55 bar.

    It used to render byte-identical to a fresh state, with `session_min=385`
    from that stale bar. Now the clock reads `now` (0 minutes into the session)
    and the staleness is stated: the prior bar closed 16:00 EDT, 17.5 hours ago.
    """
    gap = int(np.argmax(bars["timestamp"].diff() > pd.Timedelta("5min")))
    now = bars["timestamp"].iloc[gap]
    state = compact_state(bars, now, Position(), symbol="AAPL")
    assert _stale(state) == 17 * 60 + 30
    assert field(state, "session_min") == 0


def test_a_decision_long_after_the_last_bar_is_not_rendered_as_current(
    bars: pd.DataFrame,
) -> None:
    """`now = last_closed + 1 day` used to render byte-identical state."""
    now = bars["timestamp"].iloc[BAR]
    later = now + pd.Timedelta(days=1)
    fresh = compact_state(bars.iloc[:BAR], now, Position(), symbol="AAPL")
    stale = compact_state(bars.iloc[:BAR], later, Position(), symbol="AAPL")
    assert fresh != stale
    assert _stale(stale) == 24 * 60


# --------------------------------------------------------------------------- #
# Sprint 004 — disclosure. The fixture's one overnight gap sits between bar 77
# (2026-08-03 19:55Z, closes 20:00Z) and bar 78 (2026-08-04 13:30Z): 1050 min.
# A decision at i sees closed bars [i-21, i), so the return at bar 78 — the one
# spanning the gap — is inside the window for i in 79..98.
# --------------------------------------------------------------------------- #

GAP_BAR = 78


def _gaps(state: str) -> str:
    match = re.search(r"\bwindow_gaps\[ret_from_newest:min\]=(\S+)", state)
    assert match, f"window_gaps not found in:\n{state}"
    return match.group(1)


def _at(bars: pd.DataFrame, i: int) -> str:
    return compact_state(bars, bars["timestamp"].iloc[i], Position(), symbol="AAPL")


def test_a_contiguous_window_reports_no_gaps(rendered: str) -> None:
    assert _gaps(rendered) == "none"
    assert "|" not in " ".join(recent(rendered))


def test_a_gap_three_returns_back_is_located_and_measured(bars: pd.DataFrame) -> None:
    """At i=81 the returns are bars 78, 79, 80 back from newest: the gap sits
    under return -3, and its length matches stale_min's definition (1050)."""
    assert _gaps(_at(bars, GAP_BAR + 3)) == "-3:1050m"


def test_recent_bps_marks_where_the_gap_falls(bars: pd.DataFrame) -> None:
    """The overnight return must not read as one more 5-minute return.
    `|` precedes it: nine returns before the gap, three from it onward."""
    values = recent(_at(bars, GAP_BAR + 3))
    assert values.count("|") == 1
    bar = values.index("|")
    assert len(values[:bar]) == 9 and len(values[bar + 1 :]) == 3


@pytest.mark.parametrize(
    ("i", "expected"),
    [
        (GAP_BAR, "none"),  # the gap is AFTER the newest bar: that is stale_min's
        (GAP_BAR + 1, "-1:1050m"),
        (GAP_BAR + 20, "-20:1050m"),  # last decision whose rolling vol spans it
        (GAP_BAR + 21, "none"),  # first decision whose window is clean again
    ],
)
def test_the_gap_window_edges_match_what_the_features_read(
    bars: pd.DataFrame, i: int, expected: str
) -> None:
    """Disclosure covers exactly the returns the rolling features are built from:
    rvol's 20 log returns span bars i-20..i-1."""
    assert _gaps(_at(bars, i)) == expected


def test_gap_minutes_share_stale_mins_definition(bars: pd.DataFrame) -> None:
    """One definition: time from a bar's close to the next bar's start. At the
    open the gap is stale_min; one bar later the same gap is in the window."""
    at_open = _at(bars, GAP_BAR)
    stale = int(re.search(r"stale_min=(\d+)", at_open).group(1))  # type: ignore[union-attr]
    assert _gaps(_at(bars, GAP_BAR + 1)) == f"-1:{stale}m"


def test_the_state_does_not_depend_on_how_much_history_the_caller_passed(
    bars: pd.DataFrame,
) -> None:
    """`bars=` reported len(closed): the same window rendered `bars=60` or
    `bars=184233` depending on the caller's slicing."""
    now = bars["timestamp"].iloc[BAR]
    full = compact_state(bars, now, Position(), symbol="AAPL")
    trimmed = compact_state(bars.iloc[BAR - 30 :], now, Position(), symbol="AAPL")
    assert full == trimmed
    assert "bars=" not in full


# --------------------------------------------------------------------------- #
# Sprint 004, review round 1 (NO-GO on 3d710ab).
# --------------------------------------------------------------------------- #


def test_the_gap_fields_carry_their_own_legend(bars: pd.DataFrame) -> None:
    """Nothing told the model what `-3:1050m` or a bare `|` meant."""
    state = _at(bars, GAP_BAR + 3)
    assert "window_gaps[ret_from_newest:min]=-3:1050m" in state
    assert "recent_bps[oldest->newest,|marks_gap]=" in state


def _holed(drop: list[int], n: int = 40) -> pd.DataFrame:
    """Contiguous summer-session bars 13:30Z.., with the given rows removed."""
    idx = pd.date_range("2026-07-15T13:30:00Z", periods=n, freq="5min")
    close = [100.0 + 0.1 * ((i * 7) % 11) for i in range(n)]
    frame = pd.DataFrame(
        {
            "timestamp": idx,
            "open": close,
            "high": [c + 0.3 for c in close],
            "low": [c - 0.3 for c in close],
            "close": close,
            "volume": [1000.0 + 37 * ((i * 5) % 13) for i in range(n)],
            "wap": close,
            "trade_count": [10] * n,
        }
    )
    return frame.drop(index=drop).reset_index(drop=True)


def test_two_gaps_including_a_single_missing_bar_are_both_reported() -> None:
    """Every earlier gap test used the fixture's one 1050-minute gap, so four
    mutants survived: gaps under 10 minutes missed, only the first reported,
    only the first marked, and the list rendered newest-first.

    Rows 20 and 27-28 removed; decision at original row 35. By hand, the
    21-bar window is original rows 11-19, 21-26, 29-34. The return 21/19 skips
    one bar (5 minutes missing) and is 12 back from the newest; the return
    29/26 skips two (10 minutes) and is 6 back.
    """
    bars = _holed(drop=[20, 27, 28])
    now = bars["timestamp"].iloc[32]  # original row 35, after three rows dropped
    assert now.strftime("%H:%M") == "16:25"
    state = compact_state(bars, now, Position(), symbol="AAPL")
    assert _gaps(state) == "-12:5m,-6:10m"  # oldest first, both present

    values = recent(state)
    assert values.count("|") == 2
    first, second = (i for i, v in enumerate(values) if v == "|")
    assert first == 0  # the gap sits under the oldest listed return (-12)
    assert second - first - 1 == 6  # returns -12..-7, then the second gap at -6
    assert len(values) - second - 1 == 6  # returns -6..-1


# --------------------------------------------------------------------------- #
# Sprint 007: typed data refusals. The backtest records these as `abstain`
# with a reason; any other exception stops the run, so a bug cannot hide as a
# data problem.
# --------------------------------------------------------------------------- #


def test_a_zero_volume_window_raises_its_own_error(bars: pd.DataFrame) -> None:
    """All 20 volumes zero makes VWAP 0/0. Real data has this (TRMD, spec 004
    review). It used to surface as a generic `vwapdev is nan`."""
    from jevcase.state import NoVolumeError

    out = bars.copy()
    out.loc[BAR - 20 : BAR - 1, "volume"] = 0.0
    with pytest.raises(NoVolumeError, match="volume"):
        compact_state(out, bars["timestamp"].iloc[BAR], Position(), symbol="AAPL")


def test_some_zero_volume_bars_are_not_a_zero_volume_window(bars: pd.DataFrame) -> None:
    out = bars.copy()
    out.loc[BAR - 20 : BAR - 2, "volume"] = 0.0  # the newest bar still traded
    assert compact_state(out, bars["timestamp"].iloc[BAR], Position(), symbol="AAPL")


@pytest.mark.parametrize(
    ("column", "value"),
    [("high", float("nan")), ("low", 0.0), ("volume", -1.0)],
)
def test_a_bar_that_fails_validation_raises_invalid_bars(
    bars: pd.DataFrame, column: str, value: float
) -> None:
    from jevcase.state import InvalidBarsError

    out = bars.copy()
    out.loc[55, column] = value
    with pytest.raises(InvalidBarsError):
        compact_state(out, bars["timestamp"].iloc[BAR], Position(), symbol="AAPL")


def test_duplicate_and_unsorted_frames_raise_invalid_bars(bars: pd.DataFrame) -> None:
    from jevcase.state import InvalidBarsError

    dup = pd.concat([bars.iloc[:59], bars.iloc[58:59], bars.iloc[59:]]).reset_index(
        drop=True
    )
    with pytest.raises(InvalidBarsError, match="duplicate"):
        compact_state(dup, bars["timestamp"].iloc[BAR], Position(), symbol="AAPL")
    backwards = bars.iloc[::-1].reset_index(drop=True)
    with pytest.raises(InvalidBarsError, match="sorted"):
        compact_state(backwards, bars["timestamp"].iloc[BAR], Position(), symbol="AAPL")


def test_a_caller_error_is_not_a_data_refusal(bars: pd.DataFrame) -> None:
    """An off-grid or naive `now` is a bug in the caller, not bad data. It must
    stay a plain ValueError so the backtest stops instead of abstaining."""
    from jevcase.state import InvalidBarsError

    now = bars["timestamp"].iloc[BAR] + pd.Timedelta(minutes=1)
    with pytest.raises(ValueError) as caught:
        compact_state(bars, now, Position(), symbol="AAPL")
    assert not isinstance(caught.value, InvalidBarsError)


def test_a_bar_outside_extended_hours_is_a_typed_refusal() -> None:
    from jevcase.state import InvalidBarsError

    idx = pd.date_range("2026-07-15T02:00:00Z", periods=40, freq="5min")
    c = [100.0 + 0.1 * ((i * 7) % 11) for i in range(40)]
    frame = pd.DataFrame(
        {
            "timestamp": idx,
            "open": c,
            "high": [x + 0.3 for x in c],
            "low": [x - 0.3 for x in c],
            "close": c,
            "volume": [1000.0] * 40,
            "wap": c,
            "trade_count": [10] * 40,
        }
    )
    with pytest.raises(InvalidBarsError, match="extended session"):
        compact_state(frame, frame["timestamp"].iloc[30], Position(), symbol="S")
