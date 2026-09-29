"""Measure whether an outcome carries signal before any question is worded for it.

    uv run python scripts/signal_check.py

Reads the AAPL and TRMD snapshots for 2025-01-01 to 2026-09-02, exported by
`scripts/export_snapshot.py`. This script does not touch the lake.

Part A reproduces every number in `docs/reflections-2026-09-29.html`, each with
the computation that produced it:
- the direction-versus-size table and independent samples a year, on
  non-overlapping intervals;
- P(up) and the tie rate, on overlapping same-session intervals (as the
  original inline command computed them).

Part B runs the outcome functions themselves (`up_outcome`,
`move_in_rvol_units`) on one decision every third bar, so no two 15-minute
outcome windows overlap. A session is 78 bars, a multiple of 3, so one offset
always samples the same clock times. The check therefore runs all three offsets:
three independent samples that between them cover every decision time,
including the 09:30 and 09:35 decisions. For each outcome it prints the base rate,
and the rate within groups of what the state shows: session segment, volume
z-score tercile, and the size of the last three bars' move. An outcome with
signal has group rates that differ; one without has rates that don't.

Thin orchestration over tested modules (house TDD exemption: no new logic).

Author: Leif Naess
"""

from __future__ import annotations

import math
from collections import defaultdict
from pathlib import Path

import numpy as np
import pandas as pd

from jevcase.bars import load_bars
from jevcase.outcomes import move_in_rvol_units, up_outcome
from jevcase.state import MIN_BARS, Position, compute_features

ROOT = Path(__file__).resolve().parent.parent
SNAPSHOTS = {
    s: ROOT / "data" / "snapshot" / f"{s}_min5_20250101T0000Z_20260902T0000Z.parquet"
    for s in ("AAPL", "TRMD")
}
K_CANDIDATES = (1.0, 1.5, 1.73, 2.0, 2.5)
STEP = 3  # one decision per 15-minute outcome window


def part_a(symbol: str, bars: pd.DataFrame) -> None:
    """Direction vs size of move, non-overlapping intervals within one session."""
    c = bars["close"].to_numpy()
    day = (
        pd.to_datetime(bars["timestamp"], utc=True)
        .dt.tz_convert("America/New_York")
        .dt.date.to_numpy()
    )
    for h in (15, 30, 60):
        k = h // 5
        fwd = pd.Series(c).shift(-k).to_numpy() / c - 1
        # Overlapping same-session intervals: P(up) and the tie rate.
        fwd_same = pd.Series(day).shift(-k).to_numpy() == day
        f_all = fwd[fwd_same & np.isfinite(fwd)]
        back = c / pd.Series(c).shift(k).to_numpy() - 1
        same = (pd.Series(day).shift(-k).to_numpy() == day) & (
            pd.Series(day).shift(k).to_numpy() == day
        )
        m = same & np.isfinite(back) & np.isfinite(fwd)
        idx = np.arange(len(c))[m][::k]
        r_dir = np.corrcoef(back[idx], fwd[idx])[0, 1]
        r_abs = np.corrcoef(np.abs(back[idx]), np.abs(fwd[idx]))[0, 1]
        big = np.abs(fwd[idx]) > np.median(np.abs(fwd[idx]))
        prev_big = np.abs(back[idx]) > np.median(np.abs(back[idx]))
        years = (
            pd.Timestamp(bars["timestamp"].iloc[-1])
            - pd.Timestamp(bars["timestamp"].iloc[0])
        ).days / 365.25
        print(
            f"  {symbol} {h}m: corr(direction)={r_dir:+.3f}  corr(|move|)={r_abs:+.3f}  "
            f"P(big|big prev)={big[prev_big].mean():.1%}  P(big|small prev)={big[~prev_big].mean():.1%}  "
            f"| overlapping: P(up)={np.mean(f_all > 0):.1%} ties={np.mean(f_all == 0):.1%}  "
            f"| non-overlapping samples/yr={len(idx) / years:,.0f}"
        )


def _tercile(values: list[float]) -> list[int]:
    lo, hi = np.quantile(values, [1 / 3, 2 / 3])
    return [0 if v <= lo else 1 if v <= hi else 2 for v in values]


def _segment(session_min: int) -> str:
    return (
        "first hour"
        if session_min < 60
        else "last hour"
        if session_min >= 330
        else "midday"
    )


def part_b(symbol: str, bars: pd.DataFrame, offset: int) -> None:
    """Base rates and conditional rates, computed by the outcome functions."""
    rows: list[dict[str, float | str | bool]] = []
    stale = no_bar = errors = 0
    stamps = bars["timestamp"]
    for i in range(MIN_BARS + 5 + offset, len(bars) - 3, STEP):
        now = stamps.iloc[i]
        window = bars.iloc[max(0, i - MIN_BARS - 5) : i + 3]
        try:
            f = compute_features(window, now, Position())
            up = up_outcome(window, now)
            ratio = move_in_rvol_units(window, now)
        except ValueError:
            errors += 1
            continue
        if up is None or ratio is None:
            if f.stale_min > 0:
                stale += 1
            else:
                no_bar += 1
            continue
        three_bar = abs(f.ret3) / (f.rvol * math.sqrt(3)) if f.rvol > 0 else 0.0
        rows.append(
            {
                "up": up,
                "ratio": ratio,
                "segment": _segment(f.session_min),
                "volz": f.volz,
                "prev_size": three_bar,
                "tie": ratio == 0.0,
            }
        )
    n = len(rows)
    total = n + stale + no_bar
    print(
        f"  {symbol} offset {offset}: {n:,} with an outcome; without: {stale:,} stale "
        f"(session open) + {no_bar:,} no outcome bar = {(stale + no_bar) / total:.1%} "
        f"of {total:,}; {errors:,} refused"
    )
    for name, key in (("volz tercile", "volz"), ("prev-move tercile", "prev_size")):
        for r, t in zip(rows, _tercile([float(r[key]) for r in rows]), strict=True):
            r[name] = ["low", "mid", "high"][t]

    def report(label: str, flag: list[bool]) -> None:
        base = np.mean(flag)
        parts = [f"base {base:.1%}"]
        for group in ("segment", "volz tercile", "prev-move tercile"):
            rates: dict[str, list[bool]] = defaultdict(list)
            for r, v in zip(rows, flag, strict=True):
                rates[str(r[group])].append(v)
            cells = {g: np.mean(v) for g, v in sorted(rates.items())}
            spread = max(cells.values()) - min(cells.values())
            parts.append(
                f"{group}: "
                + " ".join(f"{g}={p:.0%}" for g, p in cells.items())
                + f" (spread {spread:.0%})"
            )
        print(f"    {label:14} " + " | ".join(parts))

    report("up", [bool(r["up"]) for r in rows])
    print(f"    {'':14} ties (no move): {np.mean([bool(r['tie']) for r in rows]):.1%}")
    for k in K_CANDIDATES:
        report(f"big_move K={k}", [float(r["ratio"]) > k for r in rows])


def main() -> None:
    """Author: Leif Naess"""
    loaded = {s: load_bars(p) for s, p in SNAPSHOTS.items()}
    print("Part A: reproduces docs/reflections-2026-09-29.html")
    for symbol, bars in loaded.items():
        part_a(symbol, bars)
    print("Part B: outcome functions, one decision per 15-minute window, three offsets")
    for symbol, bars in loaded.items():
        for offset in range(STEP):
            part_b(symbol, bars, offset)


if __name__ == "__main__":
    main()
