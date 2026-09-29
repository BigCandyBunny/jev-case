"""Compacting a 5-minute bar window into the text state Jev reads.

Jev takes **text**. It does not ingest OHLCV, so this module is where the
showcase actually lives: everything the model will ever know about the market
has to survive the trip through this string.

Three properties matter more than the feature list, and each is enforced rather
than documented:

**Blind to the future.** `now` is the decision instant and the bar stamped `now`
has not closed. Bars are sliced to `timestamp < now` *before* any rolling window
is computed, never after — a rolling mean taken over the full frame and then
sliced has already read tomorrow's prices into today's number, and nothing
downstream would report an error.

**Byte-stable.** The response cache is keyed on a hash of this string. Any
instability — dict ordering, a raw float repr, a local-time render — turns every
cache lookup into a miss and every replay into a fresh API bill.

**Never blank.** A state full of `nan` is still a valid string: Jev would answer
it, the policy would act on the answer, and the backtest would book the trade.
Any non-finite feature raises instead.

The rolling features are copied from `trade-flow/src/services/feature_engine.py`
(`vwap_deviation` at :143, `realized_volatility` at :197) so the numbers mean the
same thing they mean in the trading system this will fold into.
"""

from __future__ import annotations

import enum
import math
from dataclasses import dataclass

import numpy as np
import pandas as pd

LOOKBACK = 12
"""Bars of per-bar return detail carried in the state (one hour at 5 minutes)."""

WINDOW = 20
"""Rolling window for the volatility, VWAP-deviation and volume-z features."""

ATR_WINDOW = 14

MIN_BARS = WINDOW + 1
"""Enough history for every rolling feature; a log return costs one extra bar."""

CHARS_PER_TOKEN = 1.5
"""Measured, not assumed.

Two live calls on 2026-09-29 differing only in the state (1 char vs 262 chars)
cost 430 and 593 input tokens: the state contributed 163 tokens for 262
characters, i.e. **1.61 chars/token**. Dense numeric text tokenizes far worse
than prose, where four characters per token is the usual rule of thumb — using
that rule here would have under-counted this state by a factor of 2.5. The
constant is rounded down to 1.5 so the estimate errs high.
"""

QUESTION_OVERHEAD_TOKENS = 430
"""Input tokens charged for the question definitions alone, measured the same way.

This is a fixed cost per call and is larger than the state itself, so the way to
cut the bill is fewer calls or terser question criteria — not a shorter state.
"""

TOKEN_BUDGET = 600
"""Ceiling for the state alone, excluding QUESTION_OVERHEAD_TOKENS."""

SESSION_OPEN_MINUTES = 13 * 60 + 30
"""US regular-hours open in UTC minutes. The lake stores RTH bars from 13:30Z."""

SESSION_LENGTH_MINUTES = 390


class Side(enum.StrEnum):
    FLAT = "flat"
    LONG = "long"
    SHORT = "short"


@dataclass(frozen=True)
class Position:
    """What is already on when the decision is taken."""

    side: Side = Side.FLAT
    entry_price: float | None = None
    entry_time: pd.Timestamp | None = None

    def unrealised_bps(self, price: float) -> float:
        """Mark-to-market in basis points. Positive is profit, for either side."""
        if self.side is Side.FLAT or not self.entry_price:
            return 0.0
        move = (price - self.entry_price) / self.entry_price
        return 1e4 * (move if self.side is Side.LONG else -move)


def estimate_tokens(text: str) -> int:
    """Estimate input tokens for a state string, without a tokenizer dependency.

    Uses `CHARS_PER_TOKEN`, which was measured against the live API rather than
    assumed; see that constant for the measurement and why the prose rule of
    thumb is wrong here.
    """
    return math.ceil(len(text) / CHARS_PER_TOKEN)


class InsufficientHistoryError(ValueError):
    """Fewer than MIN_BARS closed bars before `now`."""


def _finite(name: str, value: float) -> float:
    if not math.isfinite(value):
        raise ValueError(
            f"{name} is {value}: refusing to render a state Jev would answer "
            "and the policy would act on."
        )
    return value


def _last(values: object) -> float:
    """Final element of a Series or rolling result, as a plain float.

    pandas-stubs types some rolling reductions as ndarray and others as Series,
    so `.iloc[-1]` type-checks in one place and not in the next. Going through
    `np.asarray` makes the extraction uniform instead of scattering casts.
    """
    return float(np.asarray(values)[-1])


def _true_range(bars: pd.DataFrame) -> pd.Series:
    """Wilder's true range. The first bar has no previous close, so it falls
    back to high-low via nanmax rather than becoming NaN."""
    prev_close = bars["close"].shift(1)
    parts = pd.DataFrame(
        {
            "hl": bars["high"] - bars["low"],
            "hc": (bars["high"] - prev_close).abs(),
            "lc": (bars["low"] - prev_close).abs(),
        }
    )
    return pd.Series(np.nanmax(parts.to_numpy(), axis=1), index=bars.index)


def compact_state(
    bars: pd.DataFrame,
    now: pd.Timestamp,
    position: Position,
    *,
    symbol: str = "SYM",
) -> str:
    """Render the model-visible state as of `now`.

    Args:
        bars: Frame in the `BAR_COLUMNS` contract, sorted ascending.
        now: The decision instant. The bar stamped `now` is excluded — it has
            not closed, and including it hands the model the outcome it is
            being asked to predict.
        position: What is currently on.
        symbol: Ticker, for the header.

    Returns:
        A fixed-layout, byte-stable state string under `TOKEN_BUDGET` tokens.

    Raises:
        InsufficientHistoryError: fewer than `MIN_BARS` bars closed before `now`.
        ValueError: any computed feature is non-finite.
    """
    # Slice first. Every rolling window below is computed on closed bars only.
    closed = bars.loc[bars["timestamp"] < now]
    if len(closed) < MIN_BARS:
        raise InsufficientHistoryError(
            f"{len(closed)} closed bars before {now}; need {MIN_BARS}."
        )

    close = closed["close"].astype(float)
    last = float(close.iloc[-1])

    returns = close.pct_change()
    ret1 = _finite("ret1", float(returns.iloc[-1]))
    ret3 = _finite("ret3", last / float(close.iloc[-4]) - 1.0)
    ret12 = _finite("ret12", last / float(close.iloc[-(LOOKBACK + 1)]) - 1.0)

    atr = _last(_true_range(closed).rolling(ATR_WINDOW).mean())
    atr_pct = _finite("atr", atr / last)

    log_close = pd.Series(np.log(close.to_numpy()), index=close.index)
    rvol = _finite("rvol", _last(log_close.diff().rolling(WINDOW).std()))

    pv = (closed["close"] * closed["volume"]).rolling(WINDOW).sum()
    vwap = pv / closed["volume"].rolling(WINDOW).sum()
    vwap_last = _last(vwap)
    vwap_dev = _finite("vwapdev", (last - vwap_last) / vwap_last)

    vol = closed["volume"].astype(float)
    vol_std = _last(vol.rolling(WINDOW).std())
    vol_mean = _last(vol.rolling(WINDOW).mean())
    # A flat-volume window is a real market state (a halt, a thin name), not a
    # failure — but it makes the z-score 0/0. Zero is the honest reading of
    # "no deviation from a constant", so it is stated here rather than inherited
    # from a nan.
    volz = 0.0 if vol_std == 0 else _finite("volz", (_last(vol) - vol_mean) / vol_std)

    bar = closed.iloc[-1]
    span = float(bar["high"]) - float(bar["low"])
    range_pos = 0.5 if span == 0 else (last - float(bar["low"])) / span

    stamp = closed["timestamp"].iloc[-1]
    minutes = stamp.hour * 60 + stamp.minute - SESSION_OPEN_MINUTES

    recent = " ".join(f"{r * 1e4:+.0f}" for r in returns.iloc[-LOOKBACK:].astype(float))

    lines = [
        f"{symbol} 5min last_closed={stamp:%Y-%m-%dT%H:%M}Z bars={len(closed)}",
        f"ret1={ret1:+.3%} ret3={ret3:+.3%} ret12={ret12:+.3%}",
        f"atr14={atr_pct:.3%} rvol20={rvol:.4f} vwapdev20={vwap_dev:+.3%} "
        f"volz20={volz:+.2f} rangepos={range_pos:.2f}",
        f"session_min={minutes:d}/{SESSION_LENGTH_MINUTES}",
        f"recent_bps[oldest->newest]= {recent}",
    ]

    if position.side is Side.FLAT:
        lines.append("position=flat")
    else:
        entry = position.entry_price or last
        lines.append(
            f"position={position.side.value} entry={entry:.2f} "
            f"unrealised={position.unrealised_bps(last):+.0f}bps"
        )

    return "\n".join(lines)
