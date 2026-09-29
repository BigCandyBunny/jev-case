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


# --------------------------------------------------------------------------- #
# Sprint 004, review round 2 (NO-GO on d8f7c5c).
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize(
    ("field", "rendered"),
    [
        ("range_pos", "rangepos=0.00"),
        ("atr_pct", "atr14=0.000%"),
        ("rvol", "rvol20=0.0bps"),
        ("volz", "volz20=+0.00"),
        ("ret1", "ret1=+0.000%"),
        ("vwap_dev", "vwapdev20=+0.000%"),
    ],
)
def test_negative_zero_renders_as_zero(field: str, rendered: str) -> None:
    """`0.0 <= -0.0` is true, so -0.0 passed every check and rendered
    `rangepos=-0.00` — one character past the worst case — or a negative-looking
    `atr14=-0.000%`. It also gives the same market two cache keys."""
    state = render_state(_with(**{field: -0.0}))
    assert rendered in state
    assert "-0.0" not in state.split(rendered.split("=")[0], 1)[1].split()[0]


def test_negative_zero_in_recent_renders_as_zero() -> None:
    state = render_state(_with(recent=(-0.0,) * len(WORST_CASE.recent), window_gaps=()))
    line = next(ln for ln in state.splitlines() if ln.startswith("recent_bps"))
    assert line.split("]=", 1)[1].split() == ["+0"] * len(WORST_CASE.recent)


def test_a_short_at_breakeven_renders_zero_not_minus_zero() -> None:
    """The real path: `unrealised_bps` for a short negates the move, and -0.0
    is what a short at its own entry price produces."""
    from jevcase.state import Position

    assert Position(Side.SHORT, 100.0).unrealised_bps(100.0) == 0.0  # value
    state = render_state(
        _with(unrealised_bps=Position(Side.SHORT, 100.0).unrealised_bps(100.0))
    )
    assert "unrealised=+0bps" in state


def test_negative_zero_cannot_push_the_worst_case_over_budget() -> None:
    from jevcase.state import TOKEN_BUDGET, estimate_tokens

    assert estimate_tokens(render_state(_with(range_pos=-0.0))) <= TOKEN_BUDGET


def test_a_non_utc_last_closed_is_refused() -> None:
    """Removing this check left 163 tests green. Without it a hand-built record
    rendered New York local time with a `Z` suffix."""
    ny = WORST_CASE.last_closed.tz_convert("America/New_York")
    with pytest.raises(ValueError, match="UTC"):
        _with(last_closed=ny)


@pytest.mark.parametrize("bad", [float("nan"), 0.0, -1.0])
def test_an_open_position_needs_a_positive_finite_entry(bad: float) -> None:
    """Also left 163 tests green when removed; `entry=nan` rendered."""
    with pytest.raises(ValueError, match="entry_price"):
        _with(entry_price=bad)
