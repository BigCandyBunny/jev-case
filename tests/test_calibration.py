"""Calibration maths, against hand-computed values and synthetic draws."""

from __future__ import annotations

import math

import numpy as np
import pytest

from jevcase.calibration import (
    base_rate,
    brier,
    brier_skill,
    clip_probability,
    reliability,
    wilson,
)

# --------------------------------------------------------------------------- #
# Brier, base rate, skill
# --------------------------------------------------------------------------- #


def test_brier_by_hand() -> None:
    # (0.2-0)^2 + (0.7-1)^2 + (0.9-0)^2 = 0.04 + 0.09 + 0.81 = 0.94, over 3
    assert brier([0.2, 0.7, 0.9], [False, True, False]) == pytest.approx(
        0.94 / 3, rel=1e-12
    )


def test_a_perfect_forecast_scores_zero_and_the_worst_one() -> None:
    assert brier([1.0, 0.0], [True, False]) == 0.0
    assert brier([0.0, 1.0], [True, False]) == 1.0


def test_base_rate_is_the_share_of_true() -> None:
    assert base_rate([True, False, False, True, True]) == pytest.approx(0.6)


def test_skill_by_hand() -> None:
    # base rate 0.5, so the reference Brier is 0.25; the forecast scores 0.94/3
    ps, ys = [0.2, 0.7, 0.9, 0.5], [False, True, False, True]
    expected = 1 - brier(ps, ys) / 0.25
    assert brier_skill(ps, ys) == pytest.approx(expected, rel=1e-12)


def test_forecasting_the_base_rate_has_zero_skill() -> None:
    ys = [True, False, False, False]
    assert brier_skill([0.25] * 4, ys) == pytest.approx(0.0, abs=1e-15)


def test_skill_is_undefined_when_the_outcome_never_varies() -> None:
    """Every outcome the same: the reference Brier is 0, and a ratio against
    it means nothing. None, which the report prints as n/a, not 0 or -inf."""
    assert brier_skill([0.3, 0.4], [False, False]) is None


@pytest.mark.parametrize("fn", [brier, brier_skill])
def test_empty_or_mismatched_input_raises(fn) -> None:  # noqa: ANN001
    with pytest.raises(ValueError, match="empty"):
        fn([], [])
    with pytest.raises(ValueError, match="length"):
        fn([0.5], [True, False])


def test_base_rate_of_nothing_raises() -> None:
    with pytest.raises(ValueError, match="empty"):
        base_rate([])


# --------------------------------------------------------------------------- #
# Clipping
# --------------------------------------------------------------------------- #


def test_a_float_residue_outside_the_unit_interval_is_clipped() -> None:
    """The client accepts -1e-16 (spec 005 plan note); a bin edge must not."""
    assert clip_probability(-1e-16) == 0.0
    assert clip_probability(1 + 1e-16) == 1.0
    assert clip_probability(0.37) == 0.37


@pytest.mark.parametrize("p", [-0.01, 1.01, math.nan, math.inf])
def test_a_real_violation_is_not_clipped_away(p: float) -> None:
    with pytest.raises(ValueError, match="probability"):
        clip_probability(p)


def test_brier_clips_before_scoring() -> None:
    assert brier([-1e-16], [False]) == 0.0


# --------------------------------------------------------------------------- #
# Wilson interval
# --------------------------------------------------------------------------- #


def test_wilson_matches_published_values() -> None:
    """0/10 and 5/10 at 95%: (0, 0.2775) and (0.2366, 0.7634)."""
    lo, hi = wilson(0, 10)
    assert lo == pytest.approx(0.0, abs=1e-12)
    assert hi == pytest.approx(0.2775, abs=1e-4)
    lo, hi = wilson(5, 10)
    assert (lo, hi) == (
        pytest.approx(0.2366, abs=1e-4),
        pytest.approx(0.7634, abs=1e-4),
    )


def test_wilson_is_symmetric() -> None:
    lo, hi = wilson(3, 17)
    lo2, hi2 = wilson(14, 17)
    assert lo == pytest.approx(1 - hi2, rel=1e-12)
    assert hi == pytest.approx(1 - lo2, rel=1e-12)


def test_wilson_always_contains_the_observed_frequency() -> None:
    """At k = n the exact upper bound is 1, but the float sum centre + half can
    land a residue below it, and below k / n itself: an interval that misses
    its own point (found rendering the first report)."""
    misses = [
        (k, n)
        for n in range(1, 301)
        for k in (0, 1, n // 2, n - 1, n)
        if not wilson(k, n)[0] <= k / n <= wilson(k, n)[1]
    ]
    assert misses == []
    assert all(wilson(n, n)[1] == 1.0 and wilson(0, n)[0] == 0.0 for n in range(1, 301))


@pytest.mark.parametrize(("k", "n"), [(0, 0), (-1, 5), (6, 5)])
def test_wilson_refuses_impossible_counts(k: int, n: int) -> None:
    with pytest.raises(ValueError):
        wilson(k, n)


# --------------------------------------------------------------------------- #
# Reliability bins
# --------------------------------------------------------------------------- #


def test_bins_by_hand() -> None:
    ps = [0.05, 0.15, 0.12, 0.95]
    ys = [False, True, False, True]
    bins = reliability(ps, ys, bins=10)
    assert len(bins) == 10
    assert [b.n for b in bins] == [1, 2, 0, 0, 0, 0, 0, 0, 0, 1]
    second = bins[1]
    assert (second.lo, second.hi) == (pytest.approx(0.1), pytest.approx(0.2))
    assert second.mean_p == pytest.approx(0.135)
    assert second.freq == pytest.approx(0.5)
    assert (second.ci_lo, second.ci_hi) == wilson(1, 2)


def test_an_empty_bin_carries_no_statistics() -> None:
    empty = reliability([0.05], [True], bins=10)[5]
    assert empty.n == 0
    assert empty.mean_p is None and empty.freq is None and empty.ci_lo is None


def test_edges_are_closed_on_the_left_and_the_last_bin_holds_one() -> None:
    """0.3 * 10 is 3.0000000000000004 but 0.29999999999999993 (a float residue
    of 0.3) is below 3: the tolerance puts both in [0.3, 0.4)."""
    bins = reliability([0.0, 0.3, 0.29999999999999993, 1.0], [False] * 4, bins=10)
    assert bins[0].n == 1
    assert bins[3].n == 2
    assert bins[9].n == 1


def test_a_bin_mean_is_over_clipped_values() -> None:
    """A stated mean above 1 is not a probability, even by 5e-10."""
    assert reliability([1 + 5e-10], [True])[-1].mean_p == 1.0


def test_every_decision_lands_in_exactly_one_bin() -> None:
    ps = [i / 100 for i in range(101)]
    assert sum(b.n for b in reliability(ps, [True] * 101)) == 101


def test_reliability_refuses_empty_input_and_nonsense_bins() -> None:
    with pytest.raises(ValueError, match="empty"):
        reliability([], [])
    with pytest.raises(ValueError, match="bins"):
        reliability([0.5], [True], bins=0)


# --------------------------------------------------------------------------- #
# Synthetic draws
# --------------------------------------------------------------------------- #


def _draw(truth, n: int = 200_000, seed: int = 7):  # noqa: ANN001, ANN202
    rng = np.random.default_rng(seed)
    ps = rng.uniform(0, 1, n)
    ys = rng.uniform(0, 1, n) < truth(ps)
    return ps.tolist(), ys.tolist()


def test_a_calibrated_forecaster_lands_on_the_diagonal() -> None:
    ps, ys = _draw(lambda p: p)
    for b in reliability(ps, ys):
        assert b.freq is not None and b.mean_p is not None
        assert abs(b.freq - b.mean_p) < 0.01
    # E[p(1-p)] for p ~ U(0,1) is 1/6; the reference at base rate 1/2 is 1/4
    assert brier(ps, ys) == pytest.approx(1 / 6, abs=0.002)
    skill = brier_skill(ps, ys)
    assert skill is not None and skill == pytest.approx(1 / 3, abs=0.01)


def test_an_overconfident_forecaster_is_caught_in_the_outer_bins() -> None:
    """The truth is half as extreme as stated: stated 0.95 happens ~72% of the time."""
    ps, ys = _draw(lambda p: 0.5 + 0.5 * (p - 0.5))
    bins = reliability(ps, ys)
    top, bottom = bins[-1], bins[0]
    assert top.freq is not None and top.mean_p is not None and top.ci_hi is not None
    assert top.ci_hi < top.mean_p - 0.1
    assert bottom.freq is not None and bottom.mean_p is not None
    assert bottom.ci_lo is not None and bottom.ci_lo > bottom.mean_p + 0.1
