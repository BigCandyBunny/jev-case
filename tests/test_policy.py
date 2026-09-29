"""The policy: a Decision and the current position in, one Action out.

Pure logic with stated, untuned thresholds. The showcase is calibration, not a
strategy; the policy exists so the backtest has actions to record and costs to
charge, and so every non-trade says why.
"""

from __future__ import annotations

import dataclasses

import pytest

from jevcase.decide import ChoiceResult, Decision, ScoreResult
from jevcase.policy import Action, PolicyThresholds, choose_action
from jevcase.questions import QUESTIONS
from jevcase.state import Position, Side

VOL_LEGEND = tuple(str(c) for c in QUESTIONS["vol_stress"].criteria)  # type: ignore[union-attr]
T = PolicyThresholds()
FLAT = Position()


def decision(
    direction: str = "flat",
    confidence: float = 0.6,
    up: float = 0.5,
    big_move: float = 0.4,
) -> Decision:
    others = [o for o in ("long", "short", "flat") if o != direction]
    return Decision(
        regime=ChoiceResult(
            "chop", {"trend_up": 0.0, "trend_down": 0.0, "chop": 1.0}, 1.0
        ),
        direction=ChoiceResult(
            direction, {direction: 0.6, others[0]: 0.2, others[1]: 0.2}, confidence
        ),
        up=up,
        big_move=big_move,
        vol_stress=ScoreResult(2.0, (0.0, 0.0, 1.0, 0.0, 0.0), 1.0, VOL_LEGEND),
        model="test",
        input_tokens=None,
        latency_ms=None,
        cached=False,
    )


def long_at(price: float = 100.0) -> Position:
    return Position(Side.LONG, price)


def short_at(price: float = 100.0) -> Position:
    return Position(Side.SHORT, price)


# --------------------------------------------------------------------------- #
# Entering
# --------------------------------------------------------------------------- #


def test_a_confident_long_with_up_and_room_to_move_enters_long() -> None:
    d = decision("long", confidence=0.6, up=T.up_margin + 0.5, big_move=T.min_big_move)
    assert choose_action(d, FLAT, 0, T) is Action.ENTER_LONG


def test_a_confident_short_with_down_and_room_to_move_enters_short() -> None:
    d = decision("short", confidence=0.6, up=0.5 - T.up_margin, big_move=T.min_big_move)
    assert choose_action(d, FLAT, 0, T) is Action.ENTER_SHORT


@pytest.mark.parametrize(
    "change",
    [
        {"confidence": T.min_confidence - 0.01},  # not confident enough
        {"up": 0.5 + T.up_margin - 0.01},  # up does not lean far enough
        {"big_move": T.min_big_move - 0.01},  # too little room to beat costs
    ],
)
def test_each_entry_condition_is_required(change: dict[str, float]) -> None:
    base = {"confidence": 0.6, "up": 0.5 + T.up_margin, "big_move": T.min_big_move}
    d = decision("long", **{**base, **change})
    assert choose_action(d, FLAT, 0, T) is Action.HOLD


def test_the_up_margin_applies_to_shorts_too() -> None:
    d = decision(
        "short", confidence=0.6, up=0.5 - T.up_margin + 0.01, big_move=T.min_big_move
    )
    assert choose_action(d, FLAT, 0, T) is Action.HOLD


def test_direction_and_up_must_agree() -> None:
    """A long call with up leaning down is a contradiction, not a signal."""
    d = decision("long", confidence=0.9, up=0.3, big_move=0.9)
    assert choose_action(d, FLAT, 0, T) is Action.HOLD


def test_a_flat_call_never_enters() -> None:
    d = decision("flat", confidence=0.99, up=0.99, big_move=0.99)
    assert choose_action(d, FLAT, 0, T) is Action.HOLD


# --------------------------------------------------------------------------- #
# Holding and exiting
# --------------------------------------------------------------------------- #


def test_a_position_is_held_until_the_horizon() -> None:
    d = decision("long", confidence=0.6, up=0.6, big_move=0.5)
    for held in range(1, T.hold_bars):
        assert choose_action(d, long_at(), held, T) is Action.HOLD


def test_a_position_exits_at_the_horizon() -> None:
    """The questions ask about 15 minutes: three bars. Holding longer would
    trade on a forecast nobody made."""
    d = decision("long", confidence=0.6, up=0.6, big_move=0.5)
    assert choose_action(d, long_at(), T.hold_bars, T) is Action.EXIT


@pytest.mark.parametrize(
    ("position", "against"), [(long_at(), "short"), (short_at(), "long")]
)
def test_a_confident_flip_exits_early(position: Position, against: str) -> None:
    d = decision(against, confidence=T.min_confidence, up=0.5, big_move=0.2)
    assert choose_action(d, position, 1, T) is Action.EXIT


def test_an_unconfident_flip_does_not_exit() -> None:
    d = decision("short", confidence=T.min_confidence - 0.01, up=0.5, big_move=0.2)
    assert choose_action(d, long_at(), 1, T) is Action.HOLD


def test_the_policy_never_abstains() -> None:
    """Abstain means "no decision to act on", which only the backtest can know.
    A policy that abstained would blur it with hold."""
    for direction in ("long", "short", "flat"):
        for up in (0.1, 0.5, 0.9):
            for position in (FLAT, long_at(), short_at()):
                for held in (0, 1, 5):
                    a = choose_action(
                        decision(direction, 0.7, up, 0.6), position, held, T
                    )
                    assert a is not Action.ABSTAIN


def test_thresholds_are_frozen_and_validated() -> None:
    with pytest.raises(dataclasses.FrozenInstanceError):
        T.hold_bars = 5  # type: ignore[misc]
    with pytest.raises(ValueError, match="hold_bars"):
        PolicyThresholds(hold_bars=0)
    with pytest.raises(ValueError, match="up_margin"):
        PolicyThresholds(up_margin=0.6)
