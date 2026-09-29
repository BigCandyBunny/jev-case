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


def test_the_budget_is_exactly_the_worst_case_render() -> None:
    """Equality, not `<=`. At `<=` with 2.9x headroom the old test could not fail.

    TOKEN_BUDGET is the estimated size of the widest state the stated bounds in
    `WORST_CASE` allow. Widening any field or adding a line changes that size and
    fails here, so a layout change must consciously move the constant — in
    either direction, which keeps the budget tight.
    """
    from jevcase.state import WORST_CASE, render_state

    assert estimate_tokens(render_state(WORST_CASE)) == TOKEN_BUDGET


def test_no_state_within_the_stated_bounds_renders_wider_than_the_budget() -> None:
    """The claim `WORST_CASE` makes, tested rather than asserted.

    Its first version was not the worst case: two gaps could both sit inside
    `recent_bps` (262 tokens against 261), and values under a bound rounded up
    to a wider string (-9.999996 renders as -1000.000%; 270 tokens). This draws
    states across the bounds `WORST_CASE` documents, with the review's
    counterexamples at the rounding edges included explicitly.
    """
    import random

    from jevcase.state import (
        LOOKBACK,
        MAX_WINDOW_GAPS,
        WORST_CASE,
        Side,
        StateFeatures,
        render_state,
    )

    rng = random.Random(4)

    def edge(limit: float) -> float:
        """Uniform in (-limit, limit), or right at the edge a quarter of the time."""
        if rng.random() < 0.25:
            return rng.choice([-1, 1]) * limit * (1 - 1e-9)
        return rng.uniform(-limit, limit)

    for _ in range(3000):
        n_gaps = rng.randint(0, MAX_WINDOW_GAPS)
        idx = sorted(rng.sample(range(-20, 0), n_gaps))
        side = rng.choice([Side.FLAT, Side.LONG, Side.SHORT])
        f = StateFeatures(
            symbol="ABCDEF"[: rng.randint(1, 6)],
            last_closed=WORST_CASE.last_closed,
            ret1=edge(9.999994),
            ret3=edge(9.999994),
            ret12=edge(9.999994),
            atr_pct=abs(edge(0.999994)),
            rvol=abs(edge(0.99999)),
            vwap_dev=edge(9.999994),
            volz=edge(99.994),
            range_pos=rng.random(),
            session_min=rng.randint(-570, 869),
            stale_min=rng.randint(0, 999_999),
            window_gaps=tuple((i, 5 * rng.randint(1, 19_999)) for i in idx),
            recent=tuple(edge(0.99994) for _ in range(LOOKBACK)),
            side=side,
            entry_price=None if side is Side.FLAT else rng.uniform(0.01, 99999.99),
            unrealised_bps=None if side is Side.FLAT else edge(99999.4),
        )
        assert estimate_tokens(render_state(f)) <= TOKEN_BUDGET, render_state(f)


def test_the_state_stays_within_the_token_budget(
    bars_frame: Callable[..., pd.DataFrame],
) -> None:
    """600, raised from 400 after the live probe measured 539 for a smaller state."""
    bars = _bars(bars_frame, 200)
    now = bars["timestamp"].iloc[60]  # 14:30 New York; the synthetic series
    # runs continuously, so a later index lands outside any trading session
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
    # (chars, tokens charged), all live on jev-1.13.0 with the same questions:
    # the sprint-002 layout, then a real gap state and WORST_CASE on the
    # sprint-004 layout. The last is the densest text measured, at 1.59.
    for measured_chars, measured_tokens in [(262, 163), (323, 188), (438, 276)]:
        assert estimate_tokens("x" * measured_chars) >= measured_tokens
        # ...but not so conservative it is useless.
        assert estimate_tokens("x" * measured_chars) <= measured_tokens * 1.25


# --------------------------------------------------------------------------- #
# Review fixes, 2026-09-29 — each test below was written red against a finding
# from the adversary pass on Sprint 2.
# --------------------------------------------------------------------------- #


# Blocker 1 — a non-flat position with no entry price.


@pytest.mark.parametrize("side", [Side.LONG, Side.SHORT])
def test_a_non_flat_position_without_an_entry_price_is_refused(side: Side) -> None:
    """`Position(side=LONG)` used to render `entry=<last> unrealised=+0bps` —
    a fabricated position sitting exactly at breakeven, indistinguishable from
    a real one that happens to be flat on the trade."""
    with pytest.raises(ValueError, match="entry_price"):
        Position(side=side)


def test_a_flat_position_may_omit_the_entry_price() -> None:
    assert Position(side=Side.FLAT).entry_price is None


@pytest.mark.parametrize("bad", [0.0, -1.0, float("nan"), float("inf")])
def test_an_entry_price_that_cannot_be_divided_by_is_refused(bad: float) -> None:
    """`not self.entry_price` treated 0.0 as missing and returned 0 bps.
    A non-positive or non-finite entry is invalid, not absent."""
    with pytest.raises(ValueError, match="entry_price"):
        Position(side=Side.LONG, entry_price=bad)


# Blocker 2 — rangepos bypassed the finite guard.


def test_a_nan_low_on_the_last_bar_raises_rather_than_rendering_nan(
    bars_frame: Callable[..., pd.DataFrame],
) -> None:
    """A NaN in `low` alone leaves ATR finite (nanmax falls through to the
    high-to-previous-close term), so nothing else would catch it."""
    bars = _bars(bars_frame, 40)
    now = bars["timestamp"].iloc[30]
    bars.loc[29, "low"] = float("nan")
    with pytest.raises(ValueError):
        compact_state(bars, now, FLAT)


def test_a_bar_with_high_below_low_is_refused(
    bars_frame: Callable[..., pd.DataFrame],
) -> None:
    """Used to render `rangepos=1.04`: finite, out of range, unchecked.

    Swapping high and low on a bar whose close sits at the midpoint leaves the
    ratio at exactly 0.5, so a bounds check on rangepos alone misses it. The
    invariant checked is `low <= close <= high`.
    """
    bars = _bars(bars_frame, 40)
    now = bars["timestamp"].iloc[30]
    bars.loc[29, ["high", "low"]] = [bars.loc[29, "low"], bars.loc[29, "high"]]
    with pytest.raises(ValueError, match="inconsistent"):
        compact_state(bars, now, FLAT)


# Blocker 3 — session_min hardcoded the summer UTC open.


def _session_bars(first_open_utc: str, n: int = 40) -> pd.DataFrame:
    idx = pd.date_range(first_open_utc, periods=n, freq="5min", tz="UTC")
    close = [100.0 + 0.1 * ((i * 7) % 11) for i in range(n)]
    return pd.DataFrame(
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


def _session_min(state: str) -> int:
    line = next(ln for ln in state.splitlines() if ln.startswith("session_min"))
    return int(line.split("=")[1].split("/")[0])


@pytest.mark.parametrize(
    "open_utc",
    [
        "2026-07-15T13:30:00Z",  # EDT: 09:30 New York is 13:30Z
        "2026-01-15T14:30:00Z",  # EST: 09:30 New York is 14:30Z
    ],
)
def test_session_minutes_are_the_same_in_summer_and_winter(open_utc: str) -> None:
    """Same bar position, both seasons. The hardcoded 13:30Z open told the
    model it was an hour later in the session for five months of the year."""
    bars = _session_bars(open_utc)
    now = bars["timestamp"].iloc[30]
    # The clock reads the decision instant, not the last bar's start stamp:
    # `now` is 30 bars after the open, 150 minutes. (Reading the last bar's
    # stamp gave 145 — one bar behind the decision, always.)
    assert _session_min(compact_state(bars, now, FLAT)) == 150


def test_a_winter_pre_dawn_bar_is_refused() -> None:
    """The extended-hours check must use the real New York offset in winter.

    A last closed bar at 03:30 EST is 08:30Z. Read with a fixed daylight-time
    offset it becomes 04:30 and passes the 04:00 floor, so a check with no DST
    handling survived mutation until this test existed.
    """
    bars = _session_bars("2026-01-15T06:05:00Z")  # 30 bars: last closed 08:30Z
    with pytest.raises(ValueError, match="session"):
        compact_state(bars, bars["timestamp"].iloc[30], FLAT)


def test_a_bar_outside_extended_hours_is_refused() -> None:
    """00:25 New York is not a trading bar. Rendering it as `session_min=-390`
    would hand the model a nonsense clock rather than surface bad data."""
    bars = _session_bars("2026-07-15T02:00:00Z")  # 22:00 EDT the day before
    with pytest.raises(ValueError, match="session"):
        compact_state(bars, bars["timestamp"].iloc[30], FLAT)


# Major 5 — the look-ahead tests could not see a non-trailing statistic.


def test_tampering_every_future_column_cannot_change_the_state(
    bars_frame: Callable[..., pd.DataFrame],
) -> None:
    """The original tamper test touched only close and volume, leaving high,
    low, open, wap and trade_count free to leak."""
    full = _bars(bars_frame, 40)
    now = full["timestamp"].iloc[25]
    tampered = full.copy()
    future = tampered["timestamp"] >= now
    for col in ("open", "high", "low", "close", "wap"):
        tampered.loc[future, col] = 1e6
    tampered.loc[future, "volume"] = 1e12
    tampered.loc[future, "trade_count"] = 10**9

    assert compact_state(full, now, FLAT) == compact_state(tampered, now, FLAT)


def test_the_state_is_unchanged_as_the_frame_extends_into_the_future(
    bars_frame: Callable[..., pd.DataFrame],
) -> None:
    """The test that bites a non-trailing statistic.

    A trailing `.rolling(n)` is numerically identical whether computed before or
    after the slice, so slice-order alone proves nothing. What leaks is anything
    that looks forward: a centred window, `.expanding()` over the full frame, a
    `bfill`, a session-wide normalisation. Each of those changes its value at
    `now` as more future bars arrive. This extends the frame one bar at a time
    and demands the state never move.
    """
    full = _bars(bars_frame, 60)
    now = full["timestamp"].iloc[30]
    baseline = compact_state(full.iloc[:30], now, FLAT)
    for k in range(31, 61):
        assert compact_state(full.iloc[:k], now, FLAT) == baseline, (
            f"state at {now} changed when bar {k - 1} was appended"
        )


# Minor 8 — the documented ordering precondition was not enforced.


def test_an_unsorted_frame_is_refused(
    bars_frame: Callable[..., pd.DataFrame],
) -> None:
    """Used to render a wrong `ret12` under an unchanged header and bar count."""
    bars = _bars(bars_frame, 40).iloc[::-1].reset_index(drop=True)
    with pytest.raises(ValueError, match="sorted"):
        compact_state(bars, bars["timestamp"].max(), FLAT)


# Found by re-running the review's mutations against the fixed suite.


def test_a_nan_close_inside_the_window_raises(
    bars_frame: Callable[..., pd.DataFrame],
) -> None:
    """A NaN only `_finite` can see: an interior close, not the last bar, so the
    OHLC check on the last bar passes. With every `_finite` guard disabled the
    fixed suite stayed green until this test existed."""
    bars = _bars(bars_frame, 40)
    now = bars["timestamp"].iloc[35]
    bars.loc[30, "close"] = float("nan")
    with pytest.raises(ValueError):
        compact_state(bars, now, FLAT)


def test_recent_bps_cannot_render_nan() -> None:
    """`f"{nan:+.0f}"` is the string `+nan`. The recent-returns line bypassed
    `_finite` entirely — the same hole as rangepos, one line further down."""
    from jevcase.state import _render_recent

    with pytest.raises(ValueError, match="recent"):
        _render_recent(pd.Series([0.001, float("nan"), -0.002]))


def test_history_boundary_is_exactly_min_bars(
    bars_frame: Callable[..., pd.DataFrame],
) -> None:
    """MIN_BARS - 1 closed bars is refused with the specific error, not whatever
    the first NaN rolling window happens to raise; MIN_BARS renders."""
    from jevcase.state import MIN_BARS, InsufficientHistoryError

    bars = _bars(bars_frame, 40)
    with pytest.raises(InsufficientHistoryError):
        compact_state(bars, bars["timestamp"].iloc[MIN_BARS - 1], FLAT)
    assert compact_state(bars, bars["timestamp"].iloc[MIN_BARS], FLAT)
