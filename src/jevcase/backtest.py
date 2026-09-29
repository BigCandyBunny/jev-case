"""Replaying a snapshot: decide on earlier bars, fill at the open, mark at the close.

For each bar i in the run, with the decision instant `now` = bar i's stamp:
1. The model sees `compute_features` over `bars.iloc[:i]`, never bar i or later.
   So no look-ahead can come from the loop, even by accident.
2. The policy turns the Decision into an Action.
3. A trade fills at bar i's open: the first price after the decision.
4. The position is marked at bar i's close.

One share is traded, so P&L is in price units. Every fill pays `cost_bps` of its
price. No position is held overnight, by the clock: the session's last bar is
the one stamped 15:55 New York, known in advance. No position is opened on it,
and an open position is closed at its close ("session_close"). Whether more
bars follow in the data is never consulted, because that is knowledge of the
future. When the data stops earlier (a halt, a half day, a thin name going
quiet), the position is still open at the next bar, which falls on a later
date. It exits at that bar's open ("carried_over_gap"), the first price anyone
could get, and the summary counts the days that ended early. The run's own last
bar closes any open position at its close ("run_end"), so the final equity
carries every cost.

When there is no decision to act on, the row records `ABSTAIN` and the reason,
and `refusal` keeps the reason even when a forced exit replaces the abstain:
- a known data refusal (`InsufficientHistoryError`, `NoVolumeError`,
  `InvalidBarsError`);
- a transient API failure (rate limit, connection or timeout, a 5xx).

Anything else stops the run: authentication and permission errors, a malformed
response, a caller error, a bug, a frame that is unsorted or has duplicate
stamps. A 408 is among them: typesafe-sdk 0.7.2 raises it as the base
`TypeSafeAPIError`, not as a timeout. A broken key must not show up as a quiet run of
abstains that reads like "no trades". Outcomes are never computed here. Scoring
is the calibration sprint's job, so no outcome label can reach a decision.
"""

from __future__ import annotations

import hashlib
from collections import Counter
from dataclasses import dataclass, field

import pandas as pd
from typesafe_sdk import (
    TypeSafeAPIConnectionError,
    TypeSafeInternalServerError,
    TypeSafeRateLimitError,
)

from jevcase.decide import Decision, DecisionModel
from jevcase.policy import Action, PolicyThresholds, choose_action, horizon_reached
from jevcase.state import (
    EXCHANGE_TZ,
    SESSION_LENGTH_MINUTES,
    SESSION_OPEN_LOCAL_MINUTES,
    InsufficientHistoryError,
    InvalidBarsError,
    NoVolumeError,
    Position,
    Side,
    compute_features,
    render_state,
)

DATA_REFUSALS: tuple[type[Exception], ...] = (
    InsufficientHistoryError,
    NoVolumeError,
    InvalidBarsError,
)
TRANSIENT_API_FAILURES: tuple[type[Exception], ...] = (
    TypeSafeRateLimitError,
    TypeSafeAPIConnectionError,  # includes TypeSafeAPITimeoutError
    TypeSafeInternalServerError,
)
LAST_BAR_LOCAL_MINUTES = SESSION_OPEN_LOCAL_MINUTES + SESSION_LENGTH_MINUTES - 5
ENTRIES = {Action.ENTER_LONG: Side.LONG, Action.ENTER_SHORT: Side.SHORT}


@dataclass(frozen=True)
class TraceRow:
    """One bar of a run: what was seen, decided, done, and held afterwards.

    Decision fields are None when there was no decision. `refusal` then names
    the data refusal or API failure, even when a forced exit replaced the
    abstain. `reason` says why whenever the action is not simply the policy's.
    """

    timestamp: pd.Timestamp
    state_hash: str | None
    model: str | None
    direction: str | None
    direction_confidence: float | None
    up: float | None
    big_move: float | None
    latency_ms: float | None
    input_tokens: int | None
    cached: bool | None
    action: Action
    reason: str
    refusal: str | None
    fill_price: float | None
    cost: float
    side: str
    entry_price: float | None
    bars_held: int
    equity: float


@dataclass(frozen=True)
class Summary:
    """The run's totals. `models` lists every model version seen; the report
    refuses a run that mixed versions (the plan's calibration sprint).
    `no_decision_reasons` counts every bar with no decision, by refusal.
    `days_ended_early` counts days whose data stopped before 15:55 New York."""

    symbol: str
    price_basis: str
    bars: int
    models: tuple[str, ...]
    fills: int
    total_cost: float
    final_equity: float
    actions: dict[str, int] = field(default_factory=dict)
    no_decision_reasons: dict[str, int] = field(default_factory=dict)
    days_ended_early: int = 0


@dataclass(frozen=True)
class BacktestResult:
    rows: tuple[TraceRow, ...]
    summary: Summary

    def to_frame(self) -> pd.DataFrame:
        """The trace as a DataFrame, one row per bar.

        Author: Leif Naess
        """
        return pd.DataFrame([row.__dict__ for row in self.rows])


def _pnl(position: Position, price: float) -> float:
    if position.side is Side.FLAT or position.entry_price is None:
        return 0.0
    move = price - position.entry_price
    return move if position.side is Side.LONG else -move


def run_backtest(
    bars: pd.DataFrame,
    model: DecisionModel,
    *,
    symbol: str,
    thresholds: PolicyThresholds = PolicyThresholds(),
    cost_bps: float = 1.0,
    start: pd.Timestamp | None = None,
    end: pd.Timestamp | None = None,
) -> BacktestResult:
    """Replay `bars` from `start` (inclusive) to `end` (exclusive).

    Bars before `start` serve as history only.

    Raises:
        ValueError: the snapshot's price basis is not `adjusted`, or its
            stamps are unsorted or duplicated.
        Any exception that is neither a data refusal nor a transient API
        failure: it stops the run (see the module docstring).

    Author: Leif Naess
    """
    basis = bars.attrs.get("price_basis")
    if basis != "adjusted":
        raise ValueError(
            f"price_basis={basis!r}: the backtest needs an adjusted snapshot. Raw "
            "prices book a dividend's drop as a loss."
        )

    stamps = pd.to_datetime(bars["timestamp"], utc=True).reset_index(drop=True)
    if stamps.duplicated().any():
        raise ValueError("duplicate timestamps: the frame is a broken join")
    if not stamps.is_monotonic_increasing:
        raise ValueError("timestamps are not sorted")
    local = stamps.dt.tz_convert(EXCHANGE_TZ)
    dates = local.dt.date.to_numpy()
    minutes = (local.dt.hour * 60 + local.dt.minute).to_numpy()
    opens = bars["open"].to_numpy(dtype=float)
    closes = bars["close"].to_numpy(dtype=float)
    n = len(bars)
    in_run = [
        i
        for i in range(n)
        if (start is None or stamps.iloc[i] >= start)
        and (end is None or stamps.iloc[i] < end)
    ]

    position = Position()
    bars_held = 0
    realized = total_cost = 0.0
    fills = 0
    models: set[str] = set()
    rows: list[TraceRow] = []

    final = in_run[-1] if in_run else -1
    days_ended_early = sum(
        1
        for k, i in enumerate(in_run)
        if i != final
        and dates[in_run[k + 1]] != dates[i]
        and minutes[i] < LAST_BAR_LOCAL_MINUTES
    )

    for i in in_run:
        now = stamps.iloc[i]
        closing = minutes[i] >= LAST_BAR_LOCAL_MINUTES or i == final

        decision: Decision | None = None
        state_hash: str | None = None
        reason = ""
        refusal: str | None = None
        try:
            features = compute_features(bars.iloc[:i], now, position, symbol=symbol)
            state_hash = hashlib.sha256(render_state(features).encode()).hexdigest()[
                :16
            ]
            decision = model.decide(features)
        except (*DATA_REFUSALS, *TRANSIENT_API_FAILURES) as exc:
            reason = refusal = type(exc).__name__

        if decision is not None:
            models.add(decision.model)
            action = choose_action(decision, position, bars_held, thresholds)
        elif position.side is not Side.FLAT and horizon_reached(bars_held, thresholds):
            # The time exit needs no decision: without one, a position must not
            # outlive the horizon it was entered for.
            action, reason = Action.EXIT, "horizon_without_decision"
        else:
            action = Action.ABSTAIN

        if position.side is not Side.FLAT and position.entry_time is not None:
            if (
                local.iloc[i].date()
                != position.entry_time.tz_convert(EXCHANGE_TZ).date()
            ):
                # The data stopped before 15:55 on the entry day.
                action, reason = Action.EXIT, "carried_over_gap"

        if closing and action in ENTRIES:
            action, reason = Action.HOLD, "no_entry_on_last_bar"

        fill: float | None = None
        cost = 0.0
        if action in ENTRIES:
            fill = float(opens[i])
            position = Position(ENTRIES[action], fill, now)
            bars_held = 0
        elif action is Action.EXIT and position.side is not Side.FLAT:
            fill = float(opens[i])
            realized += _pnl(position, fill)
            position = Position()
        if fill is not None:
            cost = fill * cost_bps / 1e4
            fills += 1

        if closing and position.side is not Side.FLAT:
            # Market on close: never carried overnight, nor past the run.
            fill = float(closes[i])
            realized += _pnl(position, fill)
            close_cost = fill * cost_bps / 1e4
            cost += close_cost
            fills += 1
            position = Position()
            action = Action.EXIT
            reason = (
                "session_close"
                if i != final or minutes[i] >= LAST_BAR_LOCAL_MINUTES
                else "run_end"
            )

        total_cost += cost
        if position.side is not Side.FLAT:
            bars_held += 1
        else:
            bars_held = 0
        equity = realized - total_cost + _pnl(position, float(closes[i]))

        rows.append(
            TraceRow(
                timestamp=now,
                state_hash=state_hash,
                model=None if decision is None else decision.model,
                direction=None if decision is None else decision.direction.choice,
                direction_confidence=None
                if decision is None
                else decision.direction.confidence,
                up=None if decision is None else decision.up,
                big_move=None if decision is None else decision.big_move,
                latency_ms=None if decision is None else decision.latency_ms,
                input_tokens=None if decision is None else decision.input_tokens,
                cached=None if decision is None else decision.cached,
                action=action,
                reason=reason,
                refusal=refusal,
                fill_price=fill,
                cost=cost,
                side=position.side.value,
                entry_price=position.entry_price,
                bars_held=bars_held,
                equity=equity,
            )
        )

    counts = Counter(str(r.action) for r in rows)
    refusals = Counter(r.refusal for r in rows if r.refusal is not None)
    summary = Summary(
        symbol=symbol,
        price_basis=str(basis),
        bars=len(rows),
        models=tuple(sorted(models)),
        fills=fills,
        total_cost=total_cost,
        final_equity=rows[-1].equity if rows else 0.0,
        actions=dict(counts),
        no_decision_reasons=dict(refusals),
        days_ended_early=days_ended_early,
    )
    return BacktestResult(rows=tuple(rows), summary=summary)
