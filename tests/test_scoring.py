"""Scoring: each decision joined to its outcome, every exclusion counted."""

from __future__ import annotations

import pandas as pd
import pytest

from jevcase.backtest import BacktestResult, Summary, TraceRow
from jevcase.bars import BAR_COLUMNS
from jevcase.outcomes import big_move_outcome, up_outcome
from jevcase.policy import Action
from jevcase.scoring import check_comparable, score_pair, score_run


def session(closes: list[float], day: str = "2026-07-15") -> pd.DataFrame:
    n = len(closes)
    first = pd.Timestamp(f"{day} 09:30", tz="America/New_York").tz_convert("UTC")
    frame = pd.DataFrame(
        {
            "timestamp": pd.date_range(first, periods=n, freq="5min"),
            "open": closes,
            "high": [c + 0.05 for c in closes],
            "low": [c - 0.05 for c in closes],
            "close": closes,
            "volume": [1000.0 + 7 * (i % 5) for i in range(n)],
            "wap": closes,
            "trade_count": [10] * n,
        }
    ).loc[:, list(BAR_COLUMNS)]
    frame.attrs["price_basis"] = "adjusted"
    return frame


# A zigzag with a drift: some 15-minute moves up, some down, some large.
CLOSES = [100.0 + 0.02 * i + (0.3 if i % 6 < 3 else -0.3) for i in range(40)]
FRAME = session(CLOSES)


def at(i: int) -> pd.Timestamp:
    return FRAME["timestamp"].iloc[i]


def row(
    i: int,
    up: float | None = 0.6,
    big_move: float | None = 0.3,
    refusal: str | None = None,
    model: str | None = "m1",
) -> TraceRow:
    decided = refusal is None
    return TraceRow(
        timestamp=at(i),
        state_hash="h" if decided else None,
        model=model if decided else None,
        direction="flat" if decided else None,
        direction_confidence=0.5 if decided else None,
        up=up if decided else None,
        big_move=big_move if decided else None,
        latency_ms=None,
        input_tokens=None,
        cached=None,
        action=Action.HOLD if decided else Action.ABSTAIN,
        reason="" if decided else str(refusal),
        refusal=refusal,
        fill_price=None,
        cost=0.0,
        side="flat",
        entry_price=None,
        bars_held=0,
        equity=0.0,
    )


def result(rows: list[TraceRow], models: tuple[str, ...] = ("m1",)) -> BacktestResult:
    summary = Summary(
        symbol="S",
        price_basis="adjusted",
        bars=len(rows),
        models=models,
        fills=0,
        total_cost=0.0,
        final_equity=0.0,
    )
    return BacktestResult(rows=tuple(rows), summary=summary)


def test_each_decision_is_paired_with_its_own_outcome() -> None:
    rows = [row(i, up=i / 100, big_move=1 - i / 100) for i in range(22, 30)]
    scored = score_run(result(rows), FRAME)
    assert scored.model == "m1"
    assert scored.up.ps == tuple(i / 100 for i in range(22, 30))
    assert scored.up.ys == tuple(up_outcome(FRAME, at(i)) for i in range(22, 30))
    assert scored.big_move.ps == tuple(1 - i / 100 for i in range(22, 30))
    assert scored.big_move.ys == tuple(
        big_move_outcome(FRAME, at(i)) for i in range(22, 30)
    )
    assert scored.up.excluded == {} and scored.big_move.excluded == {}


def test_outcomes_are_read_by_hand() -> None:
    """Closes are 100 + 0.02 i, plus 0.3 when i % 6 < 3 and minus 0.3 otherwise.
    Decided at bar 24: bar 23 closes 100.16, bar 26 closes 100.82, so up.
    Decided at bar 21: bar 20 closes 100.70, bar 23 closes 100.16, so down."""
    scored = score_run(result([row(24), row(21)]), FRAME)
    assert scored.up.ys[0] is True
    assert scored.up.ys[1] is False


def test_no_decision_is_excluded_and_counted_by_refusal() -> None:
    rows = [
        row(24),
        row(25, refusal="TypeSafeRateLimitError"),
        row(26, refusal="NoVolumeError"),
    ]
    scored = score_run(result(rows), FRAME)
    assert len(scored.up.ps) == 1 and len(scored.big_move.ps) == 1
    expected = {"TypeSafeRateLimitError": 1, "NoVolumeError": 1}
    assert scored.up.excluded == expected and scored.big_move.excluded == expected


def test_no_outcome_is_excluded_and_counted() -> None:
    """The last two bars of the frame have no bar 15 minutes on."""
    scored = score_run(result([row(36), row(38), row(39)]), FRAME)
    assert len(scored.up.ps) == 1
    assert scored.up.excluded == {"no_outcome": 2}
    assert scored.big_move.excluded == {"no_outcome": 2}


def test_a_run_with_mixed_model_versions_is_refused() -> None:
    rows = [row(24, model="jev-1.13.0"), row(25, model="jev-1.14.0")]
    with pytest.raises(ValueError, match="model versions"):
        score_run(result(rows, models=("jev-1.13.0", "jev-1.14.0")), FRAME)


def test_a_run_with_no_decision_at_all_is_refused() -> None:
    """Nothing to score is not a score: an empty reliability table would read
    as "no evidence of miscalibration"."""
    rows = [row(24, refusal="TypeSafeRateLimitError")]
    with pytest.raises(ValueError, match="no decision"):
        score_run(result(rows, models=()), FRAME)


def test_arms_over_the_same_bars_are_comparable() -> None:
    a = result([row(i) for i in range(22, 30)])
    b = result([row(i, up=0.4) for i in range(22, 30)])
    check_comparable(a, b)


def test_arms_over_different_bars_are_refused() -> None:
    a = result([row(i) for i in range(22, 30)])
    b = result([row(i) for i in range(22, 29)])
    with pytest.raises(ValueError, match="same bars"):
        check_comparable(a, b)
    c = result([row(i) for i in range(23, 31)])
    with pytest.raises(ValueError, match="same bars"):
        check_comparable(a, c)


def test_each_score_carries_the_stamps_it_scored() -> None:
    scored = score_run(
        result([row(24), row(25, refusal="NoVolumeError"), row(39)]), FRAME
    )
    assert scored.up.stamps == (at(24),) and scored.big_move.stamps == (at(24),)


def test_a_pair_is_scored_on_the_decisions_both_arms_made() -> None:
    """The review's probe: a rate limit in one arm only. Scored alone, the arms
    would compare different decisions; paired, both drop the bar, and the drop
    is counted against the arm that did not cause it as `other_arm`."""
    jev = result([row(24), row(25, refusal="TypeSafeRateLimitError"), row(26), row(39)])
    heur = result([row(24, up=0.4), row(25, up=0.4), row(26, up=0.4), row(39, up=0.4)])
    a, b = score_pair(jev, heur, FRAME)
    for q in ("up", "big_move"):
        qa, qb = getattr(a, q), getattr(b, q)
        assert qa.stamps == qb.stamps == (at(24), at(26))
        assert qa.ys == qb.ys
        assert qa.excluded == {"TypeSafeRateLimitError": 1, "no_outcome": 1}
        assert qb.excluded == {"other_arm": 1, "no_outcome": 1}
    assert a.up.ps == (0.6, 0.6) and b.up.ps == (0.4, 0.4)


def test_a_pair_over_different_bars_is_refused() -> None:
    with pytest.raises(ValueError, match="same bars"):
        score_pair(result([row(24)]), result([row(25)]), FRAME)


def test_a_trimmed_arm_keeps_each_probability_with_its_own_bar() -> None:
    """The sprint 008 review's gap: the heuristic arm is trimmed from the middle
    (Jev failed on bar 25), and each surviving `p` must stay with its own bar.
    Distinct values per bar, so taking the first n would show."""
    jev = result([row(24), row(25, refusal="TypeSafeRateLimitError"), row(26), row(27)])
    heur = result([row(i, up=i / 100, big_move=1 - i / 100) for i in (24, 25, 26, 27)])
    _, b = score_pair(jev, heur, FRAME)
    assert b.up.stamps == (at(24), at(26), at(27))
    assert b.up.ps == (0.24, 0.26, 0.27)
    assert b.big_move.ps == (0.76, 0.74, 0.73)
    assert b.up.ys == tuple(up_outcome(FRAME, at(i)) for i in (24, 26, 27))
    # up's outcomes on 24..27 happen to read the same trimmed or not; big_move's do not
    assert b.big_move.ys == tuple(big_move_outcome(FRAME, at(i)) for i in (24, 26, 27))
