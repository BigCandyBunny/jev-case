"""Compacting a 5-minute bar window into the text state Jev reads.

Jev takes **text**. It does not ingest OHLCV, so this module is where the
showcase actually lives: everything the model will ever know about the market
has to survive the trip through this string.

Three properties matter more than the feature list, and each is enforced rather
than documented:

**Blind to the future.** `now` is the decision instant and the bar stamped `now`
has not closed. Bars are sliced to `timestamp < now` before anything is computed.

Note what that slice does and does not buy. A *trailing* `.rolling(n)` gives the
same value at the last closed bar whether it is computed before or after the
slice, so slice ordering alone proves nothing about trailing windows. The real
hazard is any statistic that looks *forward* — a centred window, `.expanding()`
over the full frame, a `bfill`, a session-wide normalisation — whose value at
`now` moves as future bars arrive. `test_the_state_is_unchanged_as_the_frame_
extends_into_the_future` is the test that catches that class; an earlier version
of this docstring claimed the slice order was the protection, and was wrong.

**Byte-stable.** The response cache is keyed on a hash of this string. Any
instability — dict ordering, a raw float repr, a local-time render — turns every
cache lookup into a miss and every replay into a fresh API bill.

**Never blank, never out of range.** A state full of `nan` is still a valid
string: Jev would answer it, the policy would act on the answer, and the
backtest would book the trade. `StateFeatures` checks every numeric value it
carries — finite, in range, gaps well-formed, negative zero normalised — so this
holds for `render_state` called directly, not only through `compact_state`. Two
fields are deliberately not checked: `symbol` (any caller string) and
`session_min` (an int that is right by construction in `compact_state`).

The rolling features are copied from `trade-flow/src/services/feature_engine.py`
(`vwap_deviation` at :143, `realized_volatility` at :197) so the numbers mean the
same thing they mean in the trading system this will fold into.
"""

from __future__ import annotations

import enum
import math
from collections.abc import Iterable
from dataclasses import dataclass
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

LOOKBACK = 12
"""Bars of per-bar return detail carried in the state (one hour at 5 minutes)."""

WINDOW = 20
"""Rolling window for the volatility, VWAP-deviation and volume-z features."""

ATR_WINDOW = 14

MIN_BARS = WINDOW + 1
"""Enough history for every rolling feature; a log return costs one extra bar.

This is also exactly the set of bars the features read (ret12 needs 13 closes,
ATR 15 bars, the 20-bar windows 20, log-return vol 21), so it is the window
`_validate_window` checks.
"""

BAR_FREQ = "5min"
"""Bars are stamped at their START: the bar stamped T closes five minutes later."""

CHARS_PER_TOKEN = 1.5
"""Characters per input token for this state's dense numeric text.

Rounded down from the lowest live measurement so the estimate errs high. Dense
numbers tokenize far worse than prose; the prose rule of four would under-count
by 2.5x. Measurements: specs 002 and 004 logs.
"""

QUESTION_OVERHEAD_TOKENS = 2274
"""Input tokens the five question definitions add to every call.

Larger than the state, because each question carries the state guide (Jev
answers them in parallel). To cut cost, make fewer calls or shorten the guide;
a shorter state barely moves the total. Measurement: spec 005 log.
"""

TOKEN_BUDGET = 292
"""Ceiling for the state alone, excluding QUESTION_OVERHEAD_TOKENS.

Exactly `estimate_tokens(render_state(WORST_CASE))`, and a test holds the
equality, so changing the layout must change this constant deliberately. The
history of this number, and its live cross-check: spec 004 log.
"""

EXCHANGE_TZ = ZoneInfo("America/New_York")
"""The session clock is local to the exchange, not to UTC.

The US open is 09:30 New York, which is 13:30Z under daylight time and 14:30Z
under standard time. An earlier version hardcoded 13:30Z and so reported every
bar from November to March as an hour later in the session than it was.
"""

SESSION_OPEN_LOCAL_MINUTES = 9 * 60 + 30
SESSION_LENGTH_MINUTES = 390

EXTENDED_OPEN_LOCAL_MINUTES = 4 * 60
EXTENDED_CLOSE_LOCAL_MINUTES = 20 * 60
"""Pre-market opens 04:00 and after-hours closes 20:00 New York. A bar outside
that band is not a trading bar; it is bad data or a timezone error, and
rendering it would hand the model a nonsense clock."""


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

    def __post_init__(self) -> None:
        """Refuse a non-flat position that cannot be marked.

        An earlier version substituted the current price for a missing entry and
        reported 0 bps — a fabricated position at exactly breakeven, which is
        also the true answer for a real position sitting at its entry. Nothing
        downstream could tell the two apart.
        """
        if self.side is Side.FLAT:
            return
        if self.entry_price is None:
            raise ValueError(f"a {self.side.value} position needs an entry_price")
        if not (math.isfinite(self.entry_price) and self.entry_price > 0):
            raise ValueError(
                f"entry_price={self.entry_price} is not a positive finite price"
            )

    def unrealised_bps(self, price: float) -> float:
        """Mark-to-market in basis points. Positive is profit, for either side."""
        if self.side is Side.FLAT:
            return 0.0
        assert self.entry_price is not None  # guaranteed by __post_init__
        move = (price - self.entry_price) / self.entry_price
        return 1e4 * (move if self.side is Side.LONG else -move)


def estimate_tokens(text: str) -> int:
    """Estimate input tokens for a state string, without a tokenizer dependency.

    Uses `CHARS_PER_TOKEN`, calibrated against the live API rather than assumed.
    """
    return math.ceil(len(text) / CHARS_PER_TOKEN)


class InsufficientHistoryError(ValueError):
    """Fewer than MIN_BARS closed bars before `now`."""


class InvalidBarsError(ValueError):
    """The bars cannot support a state: a bar fails validation, or the frame is
    unsorted, duplicated, or has a bar outside the extended session.

    A data refusal, not a bug. The backtest records it as `abstain` with this
    reason. An unsorted or duplicated frame never gets that far: `run_backtest`
    checks the whole frame first and stops. A plain ValueError, by contrast, is
    a caller error or a bug, and stops the run.
    """


class NoVolumeError(ValueError):
    """Every bar in the 20-bar window traded zero volume, so VWAP is 0/0.

    Real, and not rare on thin names (spec 004 review). No VWAP exists, so the
    state refuses rather than invents one; the backtest records `abstain`.
    """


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


def _render_recent(returns: Iterable[float], gaps: Iterable[int] = ()) -> str:
    """Per-bar returns in basis points, oldest first, every value checked.

    `f"{nan:+.0f}"` is the string `+nan`, so this line needs the same guard as
    every other feature; it originally had none.

    `gaps` holds return indices counted back from the newest (-1 is the newest
    return). A `|` is placed before each return that spans a gap, so an overnight
    move is never read as one more 5-minute return.
    """
    values = [_finite("recent_bps", float(r)) for r in returns]
    marked = set(gaps)
    out: list[str] = []
    for j, r in enumerate(values):
        if j - len(values) in marked:
            out.append("|")
        out.append(f"{r * 1e4:+.0f}")
    return " ".join(out)


def _true_range(bars: pd.DataFrame) -> pd.Series:
    """Wilder's true range.

    The first bar has no previous close, so it is set to high-low explicitly.
    An earlier version used `np.nanmax` for that, which also silently absorbed a
    NaN high or low on *any* bar into a believable number. `np.maximum`
    propagates NaN, so a bad bar stays visible.
    """
    high = bars["high"].to_numpy(dtype=float)
    low = bars["low"].to_numpy(dtype=float)
    prev_close = bars["close"].shift(1).to_numpy(dtype=float)
    tr = np.maximum.reduce(
        [high - low, np.abs(high - prev_close), np.abs(low - prev_close)]
    )
    if len(tr):
        tr[0] = high[0] - low[0]
    return pd.Series(tr, index=bars.index)


def _validate_window(window: pd.DataFrame) -> None:
    """Refuse any bar the features read that could render a plausible wrong number.

    Checks every bar in `window`, not just the last: a corrupt interior bar once
    rendered as a believable ATR (3.726% against a clean 0.156%) with no error.
    Validation deliberately stops at the window — a defect far back in history
    must not halt every later decision in a backtest.

    A full lake scan found no bar that fails these checks except two off-grid
    stamps (spec 003 log), so they fire on genuinely bad data, not on a normal
    backtest.

    Raises:
        InvalidBarsError: a non-finite value, an OHLC inconsistency, a negative
            volume, or a stamp off the 5-minute grid.
    """
    cols = window[["open", "high", "low", "close", "volume"]].to_numpy(dtype=float)
    o, h, lo, c, v = cols.T
    stamps = window["timestamp"]

    bad = ~np.isfinite(cols).all(axis=1)
    if bad.any():
        raise InvalidBarsError(
            f"non-finite OHLCV in bar {stamps.iloc[int(np.argmax(bad))]}"
        )

    bad = (cols[:, :4] <= 0).any(axis=1)
    if bad.any():
        raise InvalidBarsError(
            f"non-positive price in bar {stamps.iloc[int(np.argmax(bad))]}. "
            "Unlike a wide range, which real bars reach, no real price is <= 0."
        )

    bad = (lo > np.minimum(o, c)) | (np.maximum(o, c) > h)
    if bad.any():
        i = int(np.argmax(bad))
        raise InvalidBarsError(
            f"inconsistent bar {stamps.iloc[i]}: open={o[i]}, high={h[i]}, "
            f"low={lo[i]}, close={c[i]}. A bar outside its own range is bad data."
        )

    bad = v < 0
    if bad.any():
        raise InvalidBarsError(
            f"negative volume in bar {stamps.iloc[int(np.argmax(bad))]}"
        )

    off = (stamps != stamps.dt.floor(BAR_FREQ)).to_numpy()
    if off.any():
        raise InvalidBarsError(
            f"bar {stamps.iloc[int(np.argmax(off))]} is off the 5-minute grid; treating a "
            "stray print as a bar would distort every window it sits in."
        )


def compute_features(
    bars: pd.DataFrame,
    now: pd.Timestamp,
    position: Position,
    *,
    symbol: str = "SYM",
) -> StateFeatures:
    """Compute everything the state carries, as of `now`, as a validated record.

    `render_state` turns the record into the text Jev reads; a heuristic model
    reads the numbers directly. Every refusal below happens here, before any
    value reaches either.

    Args:
        bars: Frame in the `BAR_COLUMNS` contract, sorted ascending.
        now: The decision instant. The bar stamped `now` is excluded — it has
            not closed, and including it hands the model the outcome it is
            being asked to predict.
        position: What is currently on.
        symbol: Ticker, for the header.

    Returns:
        A `StateFeatures`. Its render stays within `TOKEN_BUDGET` whenever every
        field is inside the bounds `WORST_CASE` documents; a value past one
        renders wider, not wrong.

    Raises:
        InsufficientHistoryError: fewer than `MIN_BARS` bars closed before `now`.
        InvalidBarsError: a bar the features read is invalid, or the frame is
            unsorted or duplicated.
        NoVolumeError: the 20-bar window traded no volume.
        ValueError: `now` is naive or off the bar grid (a caller error), or a
            computed value is non-finite (a bug).
    """
    # Bars are stamped at their start. With `now` on the grid, `timestamp < now`
    # is exactly "closed by now". Off the grid it is not: `now = T + 1min` admits
    # the bar stamped T, which closes four minutes AFTER the decision.
    if now.tzinfo is None:
        raise ValueError(f"now={now} is naive; the decision instant must be tz-aware")
    now = now.tz_convert("UTC")
    if now != now.floor(BAR_FREQ):
        raise ValueError(
            f"now={now} is off the 5-minute bar grid, so `timestamp < now` would "
            "admit a bar that has not closed yet."
        )

    # Render in UTC whatever the frame's zone: a New York frame once printed
    # local time with a `Z` suffix, and changed the cache key for the same bars.
    bars = bars.assign(timestamp=bars["timestamp"].dt.tz_convert("UTC"))

    if not bars["timestamp"].is_monotonic_increasing:
        raise InvalidBarsError(
            "bars must be sorted ascending by timestamp; an unsorted frame "
            "renders wrong returns under an unchanged header and bar count."
        )
    # `is_monotonic_increasing` allows equal stamps, so the check above passed a
    # duplicated bar and rendered wrong returns without error. Checked over the
    # whole frame, unlike bar values: a duplicate stamp is a broken join, not a
    # data blip, and the lake holds none in 29.6M bars.
    if not bars["timestamp"].is_unique:
        raise InvalidBarsError(
            "bars contain duplicate timestamps; a repeated bar distorts every "
            "return and rolling window it sits in."
        )

    closed = bars.loc[bars["timestamp"] < now]
    if len(closed) < MIN_BARS:
        raise InsufficientHistoryError(
            f"{len(closed)} closed bars before {now}; need {MIN_BARS}."
        )
    _validate_window(closed.iloc[-MIN_BARS:])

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

    if float(closed["volume"].iloc[-WINDOW:].sum()) == 0.0:
        raise NoVolumeError(
            f"no volume traded in the {WINDOW} bars before {now}, so VWAP is 0/0"
        )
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
    high, low = float(bar["high"]), float(bar["low"])
    span = high - low
    # A zero-range bar (a single print, a halt) has no position within its
    # range. 0.5 is the stated reading of "undefined, not skewed", chosen here
    # rather than inherited from a 0/0. `_validate_window` has already proved
    # low <= close <= high, so the ratio is in [0, 1] without a second check.
    range_pos = 0.5 if span == 0 else (last - low) / span

    stamp = closed["timestamp"].iloc[-1]
    local = stamp.tz_convert(EXCHANGE_TZ)
    local_minutes = local.hour * 60 + local.minute
    if not EXTENDED_OPEN_LOCAL_MINUTES <= local_minutes < EXTENDED_CLOSE_LOCAL_MINUTES:
        raise InvalidBarsError(
            f"last closed bar {stamp} is {local:%H:%M} New York, outside the "
            "04:00-20:00 extended session: bad data or a timezone error."
        )
    # The clock reads the decision instant. Reading the last bar's start stamp
    # ran one bar behind mid-session, and at a session open reported the
    # previous day's close (`385/390`) as the current time.
    now_local = now.tz_convert(EXCHANGE_TZ)
    minutes = now_local.hour * 60 + now_local.minute - SESSION_OPEN_LOCAL_MINUTES

    # Minutes between the newest bar's close and the decision. Zero mid-session;
    # the overnight gap at every open; larger across a weekend or a halt. Stated
    # rather than implied, because the same bars at a later `now` used to render
    # byte-identical state — stale data presented as current.
    stale = int((now - (stamp + pd.Timedelta(BAR_FREQ))) / pd.Timedelta(minutes=1))

    # Every gap inside the validated window, as (return index from newest,
    # minutes). The window's 21 bars carry 20 returns — exactly the returns
    # rvol20 is built from — so the disclosure covers what the numbers cover.
    # Minutes use stale_min's definition: one bar's close to the next's start.
    five = np.timedelta64(5, "m")
    deltas = np.diff(closed["timestamp"].iloc[-MIN_BARS:].to_numpy())
    gaps = tuple(
        (k - len(deltas), int((d - five) / np.timedelta64(1, "m")))
        for k, d in enumerate(deltas)
        if d > five
    )

    # Checked by StateFeatures, which owns every rendered-value check.
    unrealised = None if position.side is Side.FLAT else position.unrealised_bps(last)

    return StateFeatures(
        symbol=symbol,
        last_closed=stamp,
        ret1=ret1,
        ret3=ret3,
        ret12=ret12,
        atr_pct=atr_pct,
        rvol=rvol,
        vwap_dev=vwap_dev,
        volz=volz,
        range_pos=range_pos,
        session_min=minutes,
        stale_min=stale,
        window_gaps=gaps,
        recent=tuple(float(r) for r in returns.iloc[-LOOKBACK:]),
        side=position.side,
        entry_price=position.entry_price,
        unrealised_bps=unrealised,
    )


def compact_state(
    bars: pd.DataFrame,
    now: pd.Timestamp,
    position: Position,
    *,
    symbol: str = "SYM",
) -> str:
    """Render the model-visible state as of `now`: `compute_features`, then
    `render_state`. See `compute_features` for every guarantee and refusal.

    Author: Leif Naess
    """
    return render_state(compute_features(bars, now, position, symbol=symbol))


@dataclass(frozen=True)
class StateFeatures:
    """Everything the state renders, already computed and guarded.

    Split from `compact_state` so the layout can be rendered from chosen values —
    which is how `WORST_CASE` pins `TOKEN_BUDGET` without constructing bars that
    happen to hit every field's widest value at once.
    """

    symbol: str
    last_closed: pd.Timestamp
    ret1: float
    ret3: float
    ret12: float
    atr_pct: float
    rvol: float
    vwap_dev: float
    volz: float
    range_pos: float
    session_min: int
    stale_min: int
    window_gaps: tuple[tuple[int, int], ...]
    recent: tuple[float, ...]
    side: Side
    entry_price: float | None
    unrealised_bps: float | None

    def __post_init__(self) -> None:
        """Refuse any record `render_state` would print as a plausible wrong value.

        `render_state` is public, and from sprint 005 is called directly. Before
        this check a hand-built record rendered `atr14=inf%` and `window_gaps=5:-3m`
        without complaint. The checks mirror what `compact_state` guarantees, so a
        record it builds always passes.

        Negative zero is normalised first. `0.0 <= -0.0` is true, so -0.0 passed
        every range check and rendered as `rangepos=-0.00` (one character past
        `WORST_CASE`) or a negative-looking `atr14=-0.000%`. It is also what a
        short at its own entry price produces (`-move` with `move == 0.0`), and it
        gives the same market two different cache keys. `x + 0.0` maps -0.0 to
        +0.0 and leaves every other value, NaN included, unchanged.
        """
        floats = ("ret1", "ret3", "ret12", "atr_pct", "rvol", "vwap_dev", "volz")
        for name in (*floats, "range_pos"):
            object.__setattr__(self, name, float(getattr(self, name)) + 0.0)
        object.__setattr__(self, "recent", tuple(float(r) + 0.0 for r in self.recent))
        if self.unrealised_bps is not None:
            object.__setattr__(self, "unrealised_bps", float(self.unrealised_bps) + 0.0)

        for name in floats:
            _finite(name, getattr(self, name))
        _finite("range_pos", self.range_pos)
        if not 0.0 <= self.range_pos <= 1.0:
            raise ValueError(f"range_pos={self.range_pos} is outside [0, 1]")
        if self.atr_pct < 0:
            raise ValueError(f"atr_pct={self.atr_pct} is negative")
        if self.rvol < 0:
            raise ValueError(f"rvol={self.rvol} is negative")
        if self.stale_min < 0:
            raise ValueError(f"stale_min={self.stale_min} is negative")
        if str(self.last_closed.tz) != "UTC":
            raise ValueError(f"last_closed={self.last_closed} is not UTC")

        if len(self.recent) != LOOKBACK:
            raise ValueError(
                f"recent carries {len(self.recent)} returns, not {LOOKBACK}"
            )
        for r in self.recent:
            _finite("recent", r)

        indices = [i for i, _ in self.window_gaps]
        if indices != sorted(set(indices)):
            raise ValueError(
                f"window_gaps={self.window_gaps} must be oldest-first with no repeats"
            )
        for i, minutes in self.window_gaps:
            if not -(MIN_BARS - 1) <= i <= -1:
                raise ValueError(
                    f"window_gaps index {i} is outside the window's returns "
                    f"(-{MIN_BARS - 1}..-1)"
                )
            if minutes < 5 or minutes % 5:
                raise ValueError(
                    f"window_gaps minutes={minutes} is not a whole number of "
                    "missing 5-minute bars"
                )

        if self.side is Side.FLAT:
            if self.entry_price is not None or self.unrealised_bps is not None:
                raise ValueError("a flat position carries no entry price or P&L")
            return
        if self.entry_price is None or not (
            math.isfinite(self.entry_price) and self.entry_price > 0
        ):
            raise ValueError(f"entry_price={self.entry_price} is not a positive price")
        if self.unrealised_bps is None:
            raise ValueError("an open position needs its unrealised P&L")
        _finite("unrealised", self.unrealised_bps)


def render_state(f: StateFeatures) -> str:
    """The fixed layout. Byte-stable: the response cache keys on this string."""
    gaps = ",".join(f"{i}:{m}m" for i, m in f.window_gaps) or "none"
    lines = [
        f"{f.symbol} 5min last_closed={f.last_closed:%Y-%m-%dT%H:%M}Z",
        f"ret1={f.ret1:+.3%} ret3={f.ret3:+.3%} ret12={f.ret12:+.3%}",
        f"atr14={f.atr_pct:.3%} rvol20={f.rvol * 1e4:.1f}bps "
        f"vwapdev20={f.vwap_dev:+.3%} volz20={f.volz:+.2f} rangepos={f.range_pos:.2f}",
        f"session_min={f.session_min:d}/{SESSION_LENGTH_MINUTES} "
        f"stale_min={f.stale_min:d} window_gaps[ret_from_newest:min]={gaps}",
        "recent_bps[oldest->newest,|marks_gap]= "
        + _render_recent(f.recent, (i for i, _ in f.window_gaps)),
    ]
    if f.side is Side.FLAT:
        lines.append("position=flat")
    else:
        assert f.entry_price is not None and f.unrealised_bps is not None
        lines.append(
            f"position={f.side.value} entry={f.entry_price:.2f} "
            f"unrealised={f.unrealised_bps:+.0f}bps"
        )
    return "\n".join(lines)


def _timestamp(value: str) -> pd.Timestamp:
    """`pd.Timestamp`, refusing NaT — which pandas-stubs says it may return."""
    ts = pd.Timestamp(value)
    if not isinstance(ts, pd.Timestamp):
        raise ValueError(f"{value!r} is not a timestamp")
    return ts


MAX_WINDOW_GAPS = 3
"""The most gaps found in any real 21-bar window: TRMD has windows with three
(spec 004 log).

A window with more renders wider than `TOKEN_BUDGET`, not wrong.
"""

WORST_CASE = StateFeatures(
    # Every value sits at the widest string its format can produce while still
    # inside the stated bound. Bounds are rendered WIDTHS, not magnitudes: a
    # magnitude "below 1000%" still rounds -9.999996 up to -1000.000%.
    symbol="ABCDEF",  # symbols up to 6 characters
    last_closed=_timestamp("2026-12-31T23:55:00Z"),  # fixed width
    ret1=-9.999994,  # "-999.999%": every return renders in 9 characters
    ret3=-9.999994,
    ret12=-9.999994,
    atr_pct=0.999994,  # "99.999%"
    rvol=0.999994,  # "9999.9bps"
    vwap_dev=-9.999994,  # "-999.999%"
    volz=-99.994,  # "-99.99"
    range_pos=1.0,  # always 4 characters
    session_min=-570,  # 00:00 New York; a same-day clock never renders wider
    stale_min=999999,  # 6 digits: under 694 days
    # MAX_WINDOW_GAPS gaps, all inside recent_bps so each also renders a `|`,
    # each with a 2-digit index and 5-digit minutes (under 69 days).
    window_gaps=((-12, 99995), (-11, 99995), (-10, 99995)),
    recent=(-0.99994,) * LOOKBACK,  # "-9999" bps each
    side=Side.SHORT,
    entry_price=99999.99,  # "99999.99"
    unrealised_bps=-99999.4,  # "-99999"
)
"""The widest state found within the stated bounds; `TOKEN_BUDGET` is its size.

Found, not proven: by a per-field sweep to each bound, every placement of three
gaps, random states across the bounds, and real decisions across the lake (spec
004 log). Two earlier versions of this claim were wrong, and the spec 004 log
records how.
"""
