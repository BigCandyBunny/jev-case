"""Does a stated probability mean what it says? Scoring against outcomes.

Pure functions over paired probabilities and outcomes:
- `brier`: the mean squared error of the probability against the 0/1 outcome.
- `brier_skill`: 1 - brier / brier of always stating the base rate. Above 0 the
  forecast beats that constant; at or below 0 it does not. Undefined (None)
  when every outcome is the same, since the reference then scores 0.
- `reliability`: equal-width bins over [0, 1], each with its count, mean stated
  probability, observed frequency, and a 95% Wilson interval on that frequency.
  With few decisions per bin, the interval is what keeps a lucky bin from
  reading as evidence.

Probabilities are clipped to [0, 1] first: the client accepts a float residue
such as -1e-16. Anything further outside, or non-finite, raises.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass

from jevcase.decide import FLOAT_EPS

Z95 = 1.959963984540054
"""The two-sided 95% standard normal quantile."""

TOLERANCE = FLOAT_EPS
"""Float residue absorbed at the unit interval's ends, and at bin edges on the
scale of p * bins, where it is TOLERANCE / bins wide on p. decide.py's own
width, imported so the two cannot drift."""


@dataclass(frozen=True)
class Bin:
    """One reliability bin, [lo, hi), the last one closed. The statistics are
    None when the bin is empty."""

    lo: float
    hi: float
    n: int
    mean_p: float | None
    freq: float | None
    ci_lo: float | None
    ci_hi: float | None


def clip_probability(p: float) -> float:
    """`p` clipped to [0, 1], if it is within TOLERANCE of it.

    Raises:
        ValueError: `p` is non-finite or further outside [0, 1].

    Author: Leif Naess
    """
    if not math.isfinite(p) or not -TOLERANCE <= p <= 1 + TOLERANCE:
        raise ValueError(f"probability {p!r} is outside [0, 1]")
    return min(max(p, 0.0), 1.0)


def _paired(ps: Sequence[float], ys: Sequence[bool]) -> list[float]:
    if len(ps) != len(ys):
        raise ValueError(
            f"length mismatch: {len(ps)} probabilities, {len(ys)} outcomes"
        )
    if not ps:
        raise ValueError("empty input: nothing to score")
    return [clip_probability(p) for p in ps]


def brier(ps: Sequence[float], ys: Sequence[bool]) -> float:
    """Mean of (p - y)^2. 0 is perfect; 1 is certain and always wrong.

    Author: Leif Naess
    """
    clipped = _paired(ps, ys)
    return sum((p - float(y)) ** 2 for p, y in zip(clipped, ys, strict=True)) / len(ys)


def base_rate(ys: Sequence[bool]) -> float:
    """The share of outcomes that are True.

    Author: Leif Naess
    """
    if not ys:
        raise ValueError("empty input: no base rate")
    return sum(bool(y) for y in ys) / len(ys)


def brier_skill(ps: Sequence[float], ys: Sequence[bool]) -> float | None:
    """1 - brier / b(1 - b), with b the base rate. None when b is 0 or 1.

    Author: Leif Naess
    """
    score = brier(ps, ys)
    b = base_rate(ys)
    reference = b * (1 - b)
    if reference == 0.0:
        return None
    return 1 - score / reference


def wilson(k: int, n: int) -> tuple[float, float]:
    """The 95% Wilson score interval for k successes in n trials.

    Author: Leif Naess
    """
    if n <= 0 or not 0 <= k <= n:
        raise ValueError(f"k={k}, n={n}: need 0 <= k <= n and n > 0")
    p = k / n
    z2 = Z95 * Z95
    denom = 1 + z2 / n
    centre = (p + z2 / (2 * n)) / denom
    half = Z95 / denom * math.sqrt(p * (1 - p) / n + z2 / (4 * n * n))
    # At k = 0 and k = n the exact bounds are 0 and 1; the float difference
    # can miss them by a residue, and then the interval misses k / n itself.
    lo = 0.0 if k == 0 else max(centre - half, 0.0)
    hi = 1.0 if k == n else min(centre + half, 1.0)
    return (lo, hi)


def reliability(
    ps: Sequence[float], ys: Sequence[bool], bins: int = 10
) -> tuple[Bin, ...]:
    """Equal-width bins over [0, 1]; every bin is returned, empty ones too.

    A value within TOLERANCE / bins below an edge belongs to the bin above it,
    so a float residue of 0.3 (about 1e-16) lands where 0.3 does.

    Author: Leif Naess
    """
    if bins < 1:
        raise ValueError(f"bins={bins} must be at least 1")
    clipped = _paired(ps, ys)
    members: list[list[int]] = [[] for _ in range(bins)]
    for i, p in enumerate(clipped):
        members[min(int(math.floor(p * bins + TOLERANCE)), bins - 1)].append(i)

    out: list[Bin] = []
    for j, idx in enumerate(members):
        lo, hi = j / bins, (j + 1) / bins
        if not idx:
            out.append(Bin(lo, hi, 0, None, None, None, None))
            continue
        k = sum(bool(ys[i]) for i in idx)
        ci_lo, ci_hi = wilson(k, len(idx))
        out.append(
            Bin(
                lo,
                hi,
                len(idx),
                sum(clipped[i] for i in idx) / len(idx),
                k / len(idx),
                ci_lo,
                ci_hi,
            )
        )
    return tuple(out)
