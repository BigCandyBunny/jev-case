"""The policy: one Decision and the current position in, one Action out.

Pure logic with stated, untuned thresholds. The showcase is calibration, not a
strategy. The policy exists so the backtest has actions to record and costs to
charge, and so every non-trade says why.

`ABSTAIN` belongs to the Action set but is never returned here. It means "no
decision to act on", which only the backtest can know: the data was refused, or
the API failed transiently. A policy that abstained would blur that with `HOLD`,
which means "a decision was made, and it was to do nothing".
"""

from __future__ import annotations

import enum
from dataclasses import dataclass

from jevcase.decide import Decision
from jevcase.state import Position, Side


class Action(enum.StrEnum):
    ENTER_LONG = "enter_long"
    ENTER_SHORT = "enter_short"
    EXIT = "exit"
    HOLD = "hold"
    ABSTAIN = "abstain"


@dataclass(frozen=True)
class PolicyThresholds:
    """When to trade. Stated and untuned, each with its reason.

    min_confidence: the least `direction` confidence acted on, to enter or to
        exit early. At 0.5, the model is more sure than not of its own pick.
    up_margin: how far `up` must lean past 0.5, in the direction of the trade.
        `up` has no signal at this horizon (spec 006), so in practice this
        requires only that the model does not contradict itself.
    min_big_move: the least `big_move` probability to enter on. A trade pays
        costs on both fills, so it needs a move to pay them from. 0.35 sits a
        little above the measured base rate of about 30% (spec 006).
    hold_bars: bars a position is held before it exits. Three bars is the
        questions' own 15-minute horizon; holding longer would trade on a
        forecast nobody made.
    """

    min_confidence: float = 0.5
    up_margin: float = 0.05
    min_big_move: float = 0.35
    hold_bars: int = 3

    def __post_init__(self) -> None:
        if self.hold_bars < 1:
            raise ValueError(f"hold_bars={self.hold_bars} must be at least 1")
        if not 0.0 <= self.up_margin < 0.5:
            raise ValueError(f"up_margin={self.up_margin} must be in [0, 0.5)")
        for name in ("min_confidence", "min_big_move"):
            value = getattr(self, name)
            if not 0.0 <= value <= 1.0:
                raise ValueError(f"{name}={value} must be in [0, 1]")


def horizon_reached(bars_held: int, thresholds: PolicyThresholds) -> bool:
    """True once a position has been held for its questions' horizon.

    Author: Leif Naess
    """
    return bars_held >= thresholds.hold_bars


def choose_action(
    decision: Decision,
    position: Position,
    bars_held: int,
    thresholds: PolicyThresholds,
) -> Action:
    """The action for this decision, given what is already on.

    Flat: enter long when the model confidently calls long, `up` leans up by
    `up_margin`, and `big_move` clears `min_big_move`; enter short on the
    mirror image; otherwise hold.

    In a position: exit once it has been held `hold_bars` bars, or earlier on a
    confident call for the opposite side; otherwise hold.

    Author: Leif Naess
    """
    t = thresholds
    call = decision.direction.choice
    confident = decision.direction.confidence >= t.min_confidence

    if position.side is Side.FLAT:
        room = decision.big_move >= t.min_big_move
        if confident and room and call == "long" and decision.up >= 0.5 + t.up_margin:
            return Action.ENTER_LONG
        if confident and room and call == "short" and decision.up <= 0.5 - t.up_margin:
            return Action.ENTER_SHORT
        return Action.HOLD

    if horizon_reached(bars_held, t):
        return Action.EXIT
    against = "short" if position.side is Side.LONG else "long"
    if confident and call == against:
        return Action.EXIT
    return Action.HOLD
