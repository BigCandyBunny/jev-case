"""The report: statistics by hand, then the rendered page's shape."""

from __future__ import annotations

import re
from dataclasses import replace

import httpx2
import pandas as pd
import pytest
from typesafe_sdk import TypeSafeRateLimitError

from jevcase.backtest import run_backtest
from jevcase.bars import BAR_COLUMNS
from jevcase.calibration import brier, brier_skill, reliability
from jevcase.decide import Decision, HeuristicModel
from jevcase.report import (
    PRICE_PER_M_INPUT_TOKENS,
    Arm,
    ReportInput,
    question_stats,
    render,
    usage_stats,
)
from jevcase.scoring import QuestionScore, score_pair, score_run
from jevcase.state import StateFeatures


def session(n: int = 78, day: str = "2026-07-15") -> pd.DataFrame:
    closes = [100.0 + 0.03 * i + (0.25 if i % 7 < 3 else -0.25) for i in range(n)]
    first = pd.Timestamp(f"{day} 09:30", tz="America/New_York").tz_convert("UTC")
    frame = pd.DataFrame(
        {
            "timestamp": pd.date_range(first, periods=n, freq="5min"),
            "open": closes,
            "high": [c + 0.1 for c in closes],
            "low": [c - 0.1 for c in closes],
            "close": closes,
            "volume": [1000.0 + 37 * (i % 9) for i in range(n)],
            "wap": closes,
            "trade_count": [10] * n,
        }
    ).loc[:, list(BAR_COLUMNS)]
    frame.attrs["price_basis"] = "adjusted"
    return frame


class FakeJev:
    """The heuristic's answers, relabelled and given a latency and token count,
    with `up` and `big_move` shaded so the arms differ on every figure. Every
    third answer is a cache hit, and every seventh call is rate-limited."""

    def __init__(self) -> None:
        self.inner = HeuristicModel()
        self.calls = 0

    def decide(self, features: StateFeatures) -> Decision:
        d = self.inner.decide(features)
        self.calls += 1
        if self.calls % 7 == 0:
            raise TypeSafeRateLimitError(429, {}, httpx2.Headers({}))
        hit = self.calls % 3 == 0
        return replace(
            d,
            model="jev-test",
            up=round(0.9 * d.up + 0.05, 2),
            big_move=round(0.8 * d.big_move + 0.12, 2),
            latency_ms=None if hit else 200.0 + self.calls,
            input_tokens=None if hit else 2450,
            cached=hit,
        )


def arms(frame: pd.DataFrame) -> ReportInput:
    jev = run_backtest(frame, FakeJev(), symbol="SYN")
    heur = run_backtest(frame, HeuristicModel(), symbol="SYN")
    scored_jev, scored_heur = score_pair(jev, heur, frame)
    return ReportInput(
        symbol="SYN",
        start=frame["timestamp"].iloc[0],
        end=frame["timestamp"].iloc[-1] + pd.Timedelta(minutes=5),
        snapshot="SYN_min5_fixture.parquet",
        command="jev-case report --snapshot SYN_min5_fixture.parquet --symbol SYN",
        run_date="2026-09-29",
        jev=Arm("Jev", jev, scored_jev),
        heuristic=Arm("Heuristic", heur, scored_heur),
    )


STAMPS4 = tuple(pd.date_range("2026-07-15T14:00Z", periods=4, freq="5min"))


# --------------------------------------------------------------------------- #
# Statistics
# --------------------------------------------------------------------------- #


def test_question_stats_agree_with_calibration() -> None:
    ps = (0.2, 0.7, 0.9, 0.5)
    ys = (False, True, False, True)
    s = question_stats(QuestionScore(ps, ys, STAMPS4, {"no_outcome": 3}))
    assert s.n == 4
    assert s.base_rate == 0.5
    assert s.brier == brier(ps, ys)
    assert s.skill == brier_skill(ps, ys)
    assert s.bins == reliability(ps, ys)
    assert s.excluded == {"no_outcome": 3}


def test_question_stats_refuse_an_empty_score() -> None:
    """Every decision excluded: there is nothing to report, and a page of
    blanks would read as a result."""
    with pytest.raises(ValueError, match="every decision was excluded"):
        question_stats(QuestionScore((), (), (), {"no_outcome": 5}))


def test_usage_by_hand() -> None:
    frame = session()
    result = run_backtest(frame, FakeJev(), symbol="SYN")
    decided = [r for r in result.rows if r.model is not None]
    fresh = [r for r in decided if not r.cached]
    u = usage_stats(result)
    assert u.decisions == len(decided)
    assert u.fresh == len(fresh) and u.cached == len(decided) - len(fresh)
    lat = sorted(r.latency_ms for r in fresh if r.latency_ms is not None)
    assert u.median_ms == pytest.approx(float(pd.Series(lat).median()))
    assert u.p95_ms == pytest.approx(float(pd.Series(lat).quantile(0.95)))
    assert u.mean_input_tokens == 2450
    assert u.cost_usd == pytest.approx(
        len(fresh) * 2450 * PRICE_PER_M_INPUT_TOKENS / 1e6
    )


def test_a_heuristic_has_no_latency_or_cost_not_zero() -> None:
    u = usage_stats(run_backtest(session(), HeuristicModel(), symbol="SYN"))
    assert u.fresh > 0
    assert u.median_ms is None and u.mean_input_tokens is None and u.cost_usd is None


# --------------------------------------------------------------------------- #
# The page
# --------------------------------------------------------------------------- #


def test_the_page_leads_with_big_move_and_keeps_the_agreed_order() -> None:
    page = render(arms(session()))
    order = [
        page.find(f'id="{s}"') for s in ("big_move", "up", "equity", "usage", "trace")
    ]
    assert -1 not in order
    assert order == sorted(order)


def test_the_header_says_what_the_page_is() -> None:
    data = arms(session())
    page = render(data)
    for fact in (
        "SYN",
        "SYN_min5_fixture.parquet",
        "adjusted",
        "jev-test",
        "2026-09-29",
        "one draw",
        data.command,
    ):
        assert fact in page, fact


def test_the_page_shows_both_arms_briers() -> None:
    data = arms(session())
    page = render(data)
    for arm in (data.jev, data.heuristic):
        for q in (arm.scored.big_move, arm.scored.up):
            assert f"{question_stats(q).brier:.4f}" in page


def test_the_page_opens_offline() -> None:
    page = render(arms(session()))
    assert not re.search(r"""(src|href)\s*=\s*["']?https?:""", page)
    assert "url(http" not in page and "<link" not in page and "@import" not in page
    assert "<svg" in page


def test_the_page_refuses_arms_over_different_bars() -> None:
    data = arms(session())
    short = run_backtest(session(60), HeuristicModel(), symbol="SYN")
    other = replace(
        data, heuristic=Arm("Heuristic", short, score_run(short, session(60)))
    )
    with pytest.raises(ValueError, match="same bars"):
        render(other)


def test_the_page_refuses_arms_scored_on_different_decisions() -> None:
    """Scored alone, the flaky arm drops its rate-limited bars and the other
    does not: the review's 26 against 75. The page takes only a scored pair."""
    data = arms(session())
    frame = session()
    alone = replace(
        data,
        jev=Arm("Jev", data.jev.result, score_run(data.jev.result, frame)),
        heuristic=Arm(
            "Heuristic", data.heuristic.result, score_run(data.heuristic.result, frame)
        ),
    )
    with pytest.raises(ValueError, match="same decisions"):
        render(alone)


def cell(page: str, key: str) -> str:
    found = re.findall(rf'data-k="{re.escape(key)}"[^>]*>([^<]*)<', page)
    assert len(found) == 1, (key, found)
    return found[0]


def test_every_figure_sits_under_its_own_arm() -> None:
    """The review's six swap mutants: each figure is read back from the cell
    tagged with its arm and question, and compared with that arm's own value.
    The fixture's arms differ on every figure, so a swap cannot pass."""
    data = arms(session())
    page = render(data)
    for arm, key in ((data.jev, "jev"), (data.heuristic, "heur")):
        for q in ("big_move", "up"):
            st = question_stats(getattr(arm.scored, q))
            assert cell(page, f"{key}-{q}-n") == str(st.n)
            assert cell(page, f"{key}-{q}-base") == f"{st.base_rate:.3f}"
            assert cell(page, f"{key}-{q}-brier") == f"{st.brier:.4f}"
            assert st.skill is not None
            assert cell(page, f"{key}-{q}-skill") == f"{st.skill:+.4f}"
            excluded = ", ".join(f"{k} {v}" for k, v in sorted(st.excluded.items()))
            assert cell(page, f"{key}-{q}-excluded") == excluded
            for j, b in enumerate(st.bins):
                assert cell(page, f"{key}-{q}-bin{j}-n") == str(b.n)
                stated = "n/a" if b.mean_p is None else f"{b.mean_p:.3f}"
                assert cell(page, f"{key}-{q}-bin{j}-stated") == stated
                observed = "n/a" if b.freq is None else f"{b.freq:.3f}"
                assert cell(page, f"{key}-{q}-bin{j}-observed") == observed
                interval = "n/a" if b.n == 0 else f"{b.ci_lo:.2f}–{b.ci_hi:.2f}"
                assert cell(page, f"{key}-{q}-bin{j}-ci") == interval
            label = arm.label
            assert f"{label}: n={st.n}, Brier {st.brier:.4f}" in page  # chart title
        s = arm.result.summary
        assert cell(page, f"{key}-fills") == str(s.fills)
        assert cell(page, f"{key}-equity") == f"{s.final_equity:+.2f}"
    u = usage_stats(data.jev.result)
    assert cell(page, "usage-fresh") == f"{u.fresh} / {u.cached}"
    assert u.median_ms is not None
    assert cell(page, "usage-median") == f"{u.median_ms:.0f}"
    # Every trace row, each arm's cell against that arm's own row. The picks are
    # recomputed here, evenly spaced as the page says, not taken from the page code.
    n = len(data.jev.result.rows)
    picks = sorted({round(k * (n - 1) / 19) for k in range(20)})
    differing = 0
    for k, i in enumerate(picks):
        for arm, key in ((data.jev, "jev"), (data.heuristic, "heur")):
            r = arm.result.rows[i]
            assert cell(page, f"trace{k}-{key}-big") == (
                "n/a" if r.big_move is None else f"{r.big_move:.2f}"
            )
            assert cell(page, f"trace{k}-{key}-up") == (
                "n/a" if r.up is None else f"{r.up:.2f}"
            )
        differing += cell(page, f"trace{k}-jev-big") != cell(page, f"trace{k}-heur-big")
    assert differing > 0  # else a swap would pass


def test_the_fixture_arms_differ_on_every_figure() -> None:
    """Guards the guard above: equal figures would let a swap through."""
    data = arms(session())
    for q in ("big_move", "up"):
        a = question_stats(getattr(data.jev.scored, q))
        b = question_stats(getattr(data.heuristic.scored, q))
        assert a.brier != b.brier and a.skill != b.skill and a.excluded != b.excluded
        assert a.base_rate == b.base_rate  # the same decisions, the same market
    assert (
        data.jev.result.summary.final_equity
        != data.heuristic.result.summary.final_equity
    )


def test_the_page_is_deterministic() -> None:
    data = arms(session())
    assert render(data) == render(data)
