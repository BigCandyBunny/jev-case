"""`StateFeatures` validates itself, so `render_state` cannot print a bad value.

Splitting render from compute in sprint 004 left `render_state` public with no
checks: a hand-built `StateFeatures` rendered `atr14=inf%`, `rvol20=nanbps` and
`window_gaps=5:-3m` without complaint. Every check `compact_state` makes before
building one still ran, but the next sprint calls `render_state` directly.
"""

from __future__ import annotations

import dataclasses

import pytest

from jevcase.state import WORST_CASE, Side, StateFeatures, render_state


def _with(**changes: object) -> StateFeatures:
    return dataclasses.replace(WORST_CASE, **changes)  # type: ignore[arg-type]


def test_the_worst_case_itself_is_valid() -> None:
    assert render_state(WORST_CASE)


@pytest.mark.parametrize(
    "field",
    ["ret1", "ret3", "ret12", "atr_pct", "rvol", "vwap_dev", "volz", "range_pos"],
)
@pytest.mark.parametrize("bad", [float("nan"), float("inf"), float("-inf")])
def test_a_non_finite_scalar_is_refused(field: str, bad: float) -> None:
    with pytest.raises(ValueError, match=field.split("_")[0]):
        _with(**{field: bad})


def test_a_non_finite_recent_return_is_refused() -> None:
    with pytest.raises(ValueError, match="recent"):
        _with(recent=(float("nan"),) + WORST_CASE.recent[1:])


def test_recent_must_carry_exactly_lookback_returns() -> None:
    with pytest.raises(ValueError, match="recent"):
        _with(recent=WORST_CASE.recent[:-1])


@pytest.mark.parametrize("value", [-0.01, 1.01])
def test_range_position_outside_zero_one_is_refused(value: float) -> None:
    with pytest.raises(ValueError, match="range_pos"):
        _with(range_pos=value)


@pytest.mark.parametrize(("field", "value"), [("atr_pct", -0.01), ("rvol", -0.01)])
def test_a_negative_volatility_is_refused(field: str, value: float) -> None:
    with pytest.raises(ValueError, match=field.split("_")[0]):
        _with(**{field: value})


def test_a_negative_staleness_is_refused() -> None:
    with pytest.raises(ValueError, match="stale"):
        _with(stale_min=-5)


@pytest.mark.parametrize(
    "gaps",
    [
        ((5, 10),),  # a positive index: returns are counted back from newest
        ((-21, 10),),  # outside the 20 returns the window carries
        ((-3, 0),),  # a gap of zero missing minutes is not a gap
        ((-3, 7),),  # not a multiple of the 5-minute bar
        ((-3, 10), (-8, 10)),  # newest-first: the list is oldest-first
        ((-3, 10), (-3, 10)),  # the same return twice
    ],
)
def test_a_malformed_gap_list_is_refused(gaps: tuple[tuple[int, int], ...]) -> None:
    with pytest.raises(ValueError, match="window_gaps"):
        _with(window_gaps=gaps)


def test_a_flat_position_carries_no_entry_or_pnl() -> None:
    with pytest.raises(ValueError, match="flat"):
        _with(side=Side.FLAT)  # WORST_CASE is short, with both set


def test_an_open_position_needs_a_finite_pnl() -> None:
    with pytest.raises(ValueError, match="unrealised"):
        _with(unrealised_bps=float("inf"))
    with pytest.raises(ValueError, match="unrealised"):
        _with(unrealised_bps=None)
