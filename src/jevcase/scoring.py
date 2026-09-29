"""Joining a backtest's decisions to what the market answered.

Scoring runs after the backtest, over the full frame: an outcome needs the bar
15 minutes after its decision, which the backtest must never see. So this
module imports `outcomes` and `backtest.py` does not.

A decision is scored only when it exists and the market answered it. Every
other row is excluded and counted: by its refusal when there was no decision,
and as `no_outcome` when the outcome bar is missing (near the close, a missing
bar, a stale state). A pair of arms is scored with `score_pair`, on the
decisions both made.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field

import pandas as pd

from jevcase.backtest import BacktestResult, TraceRow
from jevcase.outcomes import big_move_outcome, up_outcome

NO_OUTCOME = "no_outcome"
OTHER_ARM = "other_arm"


@dataclass(frozen=True)
class QuestionScore:
    """One question's scored pairs, and every excluded row by cause."""

    ps: tuple[float, ...]
    ys: tuple[bool, ...]
    stamps: tuple[pd.Timestamp, ...]
    excluded: dict[str, int] = field(default_factory=dict)


@dataclass(frozen=True)
class ScoredRun:
    model: str
    up: QuestionScore
    big_move: QuestionScore


def _score(
    result: BacktestResult,
    bars: pd.DataFrame,
    stated: Callable[[TraceRow], float | None],
    outcome: Callable[[pd.DataFrame, pd.Timestamp], bool | None],
) -> QuestionScore:
    ps: list[float] = []
    ys: list[bool] = []
    stamps: list[pd.Timestamp] = []
    excluded: Counter[str] = Counter()
    for row in result.rows:
        p = stated(row)
        if p is None:
            excluded[row.refusal or "no_decision"] += 1
            continue
        y = outcome(bars, row.timestamp)
        if y is None:
            excluded[NO_OUTCOME] += 1
            continue
        ps.append(p)
        ys.append(y)
        stamps.append(row.timestamp)
    return QuestionScore(tuple(ps), tuple(ys), tuple(stamps), dict(excluded))


def score_run(result: BacktestResult, bars: pd.DataFrame) -> ScoredRun:
    """`up` and `big_move` of every decision in `result`, against `bars`.

    Raises:
        ValueError: the run mixed model versions, or made no decision at all.

    Author: Leif Naess
    """
    models = result.summary.models
    if len(models) > 1:
        raise ValueError(
            f"model versions {models}: one reliability table cannot describe two models"
        )
    if not models:
        raise ValueError("no decision in the run: nothing to score")
    return ScoredRun(
        model=models[0],
        up=_score(result, bars, lambda r: r.up, up_outcome),
        big_move=_score(result, bars, lambda r: r.big_move, big_move_outcome),
    )


def check_comparable(a: BacktestResult, b: BacktestResult) -> None:
    """Raise unless both runs decided on exactly the same bars.

    Author: Leif Naess
    """
    stamps_a = [r.timestamp for r in a.rows]
    stamps_b = [r.timestamp for r in b.rows]
    if stamps_a != stamps_b:
        raise ValueError(
            f"the arms did not run over the same bars ({len(stamps_a)} vs "
            f"{len(stamps_b)} rows): a side-by-side would compare different markets"
        )


def _restrict(score: QuestionScore, keep: set[pd.Timestamp]) -> QuestionScore:
    kept = [i for i, t in enumerate(score.stamps) if t in keep]
    excluded = Counter(score.excluded)
    dropped = len(score.stamps) - len(kept)
    if dropped:
        excluded[OTHER_ARM] += dropped
    return QuestionScore(
        tuple(score.ps[i] for i in kept),
        tuple(score.ys[i] for i in kept),
        tuple(score.stamps[i] for i in kept),
        dict(excluded),
    )


def score_pair(
    a: BacktestResult, b: BacktestResult, bars: pd.DataFrame
) -> tuple[ScoredRun, ScoredRun]:
    """Both arms scored on exactly the decisions both made.

    A transient API failure is an abstain in the Jev arm only, so scored alone
    the arms can cover different decisions, and when failures cluster by market
    state the comparison is biased. A decision only one arm scored is dropped
    from the other and counted there as `other_arm`.

    Raises:
        ValueError: as `check_comparable` and `score_run`.

    Author: Leif Naess
    """
    check_comparable(a, b)
    sa, sb = score_run(a, bars), score_run(b, bars)
    out: dict[str, tuple[QuestionScore, QuestionScore]] = {}
    for q in ("up", "big_move"):
        qa, qb = getattr(sa, q), getattr(sb, q)
        keep = set(qa.stamps) & set(qb.stamps)
        out[q] = (_restrict(qa, keep), _restrict(qb, keep))
    return (
        ScoredRun(sa.model, up=out["up"][0], big_move=out["big_move"][0]),
        ScoredRun(sb.model, up=out["up"][1], big_move=out["big_move"][1]),
    )
