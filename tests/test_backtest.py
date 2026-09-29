"""The backtest loop: decide at each bar on earlier bars only, fill at the open,
mark at the close, one trace row per bar.

The hand-built sessions below let every P&L be worked out on paper. One share
is traded, so P&L is in dollars per share, and costs are `cost_bps` of the fill
price on each fill.
"""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import httpx2
import hypothesis.strategies as st
import pandas as pd
import pytest
from hypothesis import given, settings
from typesafe_sdk import (
    RetryPolicy,
    TypeSafeAuthenticationError,
    TypeSafeClient,
    TypeSafeInternalServerError,
    TypeSafeRateLimitError,
)

from jevcase.backtest import run_backtest
from jevcase.bars import BAR_COLUMNS, load_bars
from jevcase.decide import (
    ChoiceResult,
    Decision,
    HeuristicModel,
    JevModel,
    MalformedResponseError,
    ScoreResult,
)
from jevcase.policy import Action
from jevcase.questions import QUESTIONS
from jevcase.state import StateFeatures

FIXTURES = Path(__file__).parent / "fixtures"
VOL_LEGEND = tuple(str(c) for c in QUESTIONS["vol_stress"].criteria)  # type: ignore[union-attr]


def session(
    opens: list[float], closes: list[float], day: str = "2026-07-15"
) -> pd.DataFrame:
    """One regular session from 09:30 New York, with the given opens and closes."""
    n = len(opens)
    first = pd.Timestamp(f"{day} 09:30", tz="America/New_York").tz_convert("UTC")
    idx = pd.date_range(first, periods=n, freq="5min")
    frame = pd.DataFrame(
        {
            "timestamp": idx,
            "open": opens,
            "high": [max(o, c) + 0.05 for o, c in zip(opens, closes, strict=True)],
            "low": [min(o, c) - 0.05 for o, c in zip(opens, closes, strict=True)],
            "close": closes,
            "volume": [1000.0 + 7 * (i % 5) for i in range(n)],
            "wap": closes,
            "trade_count": [10] * n,
        }
    ).loc[:, list(BAR_COLUMNS)]
    frame.attrs["price_basis"] = "adjusted"
    return frame


def flat_prices(n: int, level: float = 100.0) -> tuple[list[float], list[float]]:
    """Gently varying prices, so rvol is never zero."""
    closes = [level + 0.01 * ((i * 7) % 5) for i in range(n)]
    return list(closes), list(closes)


def _decision(direction: str, up: float, big_move: float = 0.6) -> Decision:
    others = [o for o in ("long", "short", "flat") if o != direction]
    return Decision(
        regime=ChoiceResult(
            "chop", {"trend_up": 0.0, "trend_down": 0.0, "chop": 1.0}, 1.0
        ),
        direction=ChoiceResult(
            direction, {direction: 0.8, others[0]: 0.1, others[1]: 0.1}, 0.8
        ),
        up=up,
        big_move=big_move,
        vol_stress=ScoreResult(2.0, (0.0, 0.0, 1.0, 0.0, 0.0), 1.0, VOL_LEGEND),
        model="scripted",
        input_tokens=None,
        latency_ms=None,
        cached=False,
    )


LONG, SHORT, NOTHING = (
    _decision("long", 0.7),
    _decision("short", 0.3),
    _decision("flat", 0.5),
)


class Scripted:
    """Answers from a script keyed by decision time; `NOTHING` otherwise.
    Records every state it is shown, to check what the loop hands over."""

    def __init__(self, script: dict[pd.Timestamp, Decision | BaseException]) -> None:
        self.script = script
        self.seen: list[tuple[pd.Timestamp, StateFeatures]] = []

    def decide(self, features: StateFeatures) -> Decision:
        now = features.last_closed + pd.Timedelta(minutes=5 + features.stale_min)
        assert isinstance(now, pd.Timestamp)
        self.seen.append((now, features))
        answer = self.script.get(now, NOTHING)
        if isinstance(answer, BaseException):
            raise answer
        return answer


def at(frame: pd.DataFrame, i: int) -> pd.Timestamp:
    return frame["timestamp"].iloc[i]


def row_at(result: object, frame: pd.DataFrame, i: int) -> object:
    rows = {r.timestamp: r for r in result.rows}  # type: ignore[attr-defined]
    return rows[at(frame, i)]


# --------------------------------------------------------------------------- #
# P&L, exact to the cent
# --------------------------------------------------------------------------- #


def test_a_long_trade_books_exactly_open_to_open_less_two_costs() -> None:
    """Enter at bar 25's open (100.00), hold three bars, exit at bar 28's open
    (101.00). P&L 1.00, costs 10 bps of 100.00 and of 101.00: 0.10 + 0.101."""
    opens, closes = flat_prices(40)
    opens[25], opens[28] = 100.00, 101.00
    frame = session(opens, closes)
    model = Scripted({at(frame, 25): LONG})
    result = run_backtest(
        frame, model, symbol="SYN", cost_bps=10.0, start=at(frame, 25)
    )

    assert row_at(result, frame, 25).action is Action.ENTER_LONG  # type: ignore[attr-defined]
    assert row_at(result, frame, 28).action is Action.EXIT  # type: ignore[attr-defined]
    assert row_at(result, frame, 28).fill_price == 101.00  # type: ignore[attr-defined]
    assert round(result.summary.final_equity, 2) == round(1.00 - 0.10 - 0.101, 2)
    assert round(result.summary.total_cost, 3) == 0.201


def test_a_short_trade_books_the_mirror_image() -> None:
    opens, closes = flat_prices(40)
    opens[25], opens[28] = 100.00, 99.00
    frame = session(opens, closes)
    result = run_backtest(
        frame,
        Scripted({at(frame, 25): SHORT}),
        symbol="SYN",
        cost_bps=10.0,
        start=at(frame, 25),
    )
    assert row_at(result, frame, 25).action is Action.ENTER_SHORT  # type: ignore[attr-defined]
    assert round(result.summary.final_equity, 2) == round(1.00 - 0.10 - 0.099, 2)


def test_costs_are_charged_on_every_fill() -> None:
    opens, closes = flat_prices(40)
    opens[25], opens[28] = 100.00, 101.00
    frame = session(opens, closes)
    free = run_backtest(
        frame,
        Scripted({at(frame, 25): LONG}),
        symbol="S",
        cost_bps=0.0,
        start=at(frame, 25),
    )
    paid = run_backtest(
        frame,
        Scripted({at(frame, 25): LONG}),
        symbol="S",
        cost_bps=10.0,
        start=at(frame, 25),
    )
    assert round(free.summary.final_equity - paid.summary.final_equity, 3) == 0.201
    assert free.summary.total_cost == 0.0


def test_equity_is_marked_at_each_close_while_a_position_is_open() -> None:
    opens, closes = flat_prices(40)
    opens[25], closes[25], closes[26] = 100.00, 100.50, 99.75
    frame = session(opens, closes)
    result = run_backtest(
        frame,
        Scripted({at(frame, 25): LONG}),
        symbol="S",
        cost_bps=0.0,
        start=at(frame, 25),
    )
    assert round(row_at(result, frame, 25).equity, 2) == 0.50  # type: ignore[attr-defined]
    assert round(row_at(result, frame, 26).equity, 2) == -0.25  # type: ignore[attr-defined]


# --------------------------------------------------------------------------- #
# Sessions
# --------------------------------------------------------------------------- #


FULL = 78  # a regular session: 09:30 to 15:55 New York, 5-minute bars


def test_an_open_position_is_closed_at_the_scheduled_close() -> None:
    """Entered at 15:50, the position cannot reach its horizon. It is closed at
    the close of the 15:55 bar, which is known in advance. The accounting is
    checked with a real cost and an open that differs from the close."""
    opens, closes = flat_prices(FULL)
    opens[FULL - 2], closes[FULL - 1] = 100.00, 101.00
    frame = session(opens, closes)
    last = FULL - 1
    model = Scripted({at(frame, last - 1): LONG})
    result = run_backtest(frame, model, symbol="S", cost_bps=10.0, start=at(frame, 22))
    final = row_at(result, frame, last)
    assert final.action is Action.EXIT  # type: ignore[attr-defined]
    assert final.reason == "session_close"  # type: ignore[attr-defined]
    assert final.fill_price == 101.00  # type: ignore[attr-defined]
    assert final.side == "flat"  # type: ignore[attr-defined]
    assert round(final.cost, 3) == 0.101  # type: ignore[attr-defined]
    assert result.summary.fills == 2
    assert round(result.summary.final_equity, 3) == round(1.00 - 0.10 - 0.101, 3)


def test_no_position_is_opened_on_the_scheduled_last_bar() -> None:
    frame = session(*flat_prices(FULL))
    last = FULL - 1
    result = run_backtest(
        frame, Scripted({at(frame, last): LONG}), symbol="S", start=at(frame, 22)
    )
    final = row_at(result, frame, last)
    assert final.action is Action.HOLD  # type: ignore[attr-defined]
    assert final.reason == "no_entry_on_last_bar"  # type: ignore[attr-defined]
    assert result.summary.fills == 0


def test_the_1555_bar_closes_even_when_more_data_follows() -> None:
    """The clock, not the end of the data, closes the session: with day 2 in
    the frame, day 1's 15:55 bar is not the run's last, and must still close."""
    opens, closes = flat_prices(FULL)
    closes[FULL - 1] = 100.70
    day1 = session(opens, closes, "2026-07-15")
    day2 = session(*flat_prices(10), "2026-07-16")
    frame = pd.concat([day1, day2], ignore_index=True)
    frame.attrs["price_basis"] = "adjusted"
    result = run_backtest(
        frame, Scripted({at(frame, FULL - 2): LONG}), symbol="S", start=at(frame, 22)
    )
    close = row_at(result, frame, FULL - 1)
    assert close.reason == "session_close"  # type: ignore[attr-defined]
    assert close.fill_price == 100.70 and close.side == "flat"  # type: ignore[attr-defined]
    assert row_at(result, frame, FULL).side == "flat"  # type: ignore[attr-defined]
    assert result.summary.days_ended_early == 0


def test_the_clock_follows_new_york_in_winter() -> None:
    """In January 15:55 New York is 20:55Z, not 19:55Z: a fixed offset would
    close an hour early and block the last hour's entries."""
    frame = session(*flat_prices(FULL), "2026-01-15")
    result = run_backtest(
        frame, Scripted({at(frame, FULL - 2): LONG}), symbol="S", start=at(frame, 22)
    )
    assert row_at(result, frame, FULL - 13).reason == ""  # type: ignore[attr-defined]
    assert row_at(result, frame, FULL - 2).action is Action.ENTER_LONG  # type: ignore[attr-defined]
    last = row_at(result, frame, FULL - 1)
    assert last.reason == "session_close"  # type: ignore[attr-defined]
    assert last.timestamp == pd.Timestamp("2026-01-15T20:55Z")  # type: ignore[attr-defined]


def test_no_position_is_opened_on_the_runs_last_bar() -> None:
    frame = session(*flat_prices(FULL))
    model = Scripted({at(frame, 31): LONG})
    result = run_backtest(
        frame, model, symbol="S", start=at(frame, 22), end=at(frame, 32)
    )
    last = result.rows[-1]
    assert last.action is Action.HOLD and last.reason == "no_entry_on_last_bar"  # type: ignore[attr-defined]
    assert result.summary.fills == 0


def _halted(bars_day1: int) -> pd.DataFrame:
    """Day 1 stops after `bars_day1` bars (a halt, or a thin name going quiet);
    day 2 is a normal morning."""
    opens, closes = flat_prices(bars_day1)
    day1 = session(opens, closes, "2026-07-15")
    o2, c2 = flat_prices(10)
    o2[0] = 102.00
    day2 = session(o2, c2, "2026-07-16")
    frame = pd.concat([day1, day2], ignore_index=True)
    frame.attrs["price_basis"] = "adjusted"
    return frame


def test_a_position_caught_by_early_data_end_exits_at_the_next_print() -> None:
    """Day 1's data stops at 11:55. Nothing at the time says the session is
    over, so the position is not closed at 11:55: that would read the future.
    It is exited at the next bar's open, the first price anyone could get."""
    frame = _halted(30)
    model = Scripted({at(frame, 28): LONG})  # at 30, one bar short of the horizon
    result = run_backtest(frame, model, symbol="S", cost_bps=0.0, start=at(frame, 22))
    assert row_at(result, frame, 29).action is not Action.EXIT  # type: ignore[attr-defined]
    carried = row_at(result, frame, 30)
    assert carried.action is Action.EXIT  # type: ignore[attr-defined]
    assert carried.reason == "carried_over_gap"  # type: ignore[attr-defined]
    assert carried.fill_price == 102.00  # type: ignore[attr-defined]
    assert result.summary.days_ended_early == 1


def test_whether_the_data_continues_changes_nothing_before_it_stops() -> None:
    """The review's probe: identical history to 11:55, then the data either
    stops for the day or carries on. Every row up to 11:55 must be identical.
    The old rule ("is there a later bar today?") closed the position at 11:55
    in one case and held it in the other."""
    stops = _halted(30)
    goes_on = session(*flat_prices(FULL), "2026-07-15")
    script: dict[pd.Timestamp, Decision | BaseException] = {at(stops, 27): LONG}
    a = run_backtest(stops, Scripted(script), symbol="S", start=at(stops, 22))
    b = run_backtest(goes_on, Scripted(script), symbol="S", start=at(stops, 22))
    cutoff = at(stops, 29)
    assert [r for r in a.rows if r.timestamp <= cutoff] == [
        r for r in b.rows if r.timestamp <= cutoff
    ]


def test_a_run_that_ends_mid_position_closes_it_and_says_so() -> None:
    """With `end` set mid-session, the last row closes the position at its
    close, so final equity includes every cost."""
    opens, closes = flat_prices(FULL)
    frame = session(opens, closes)
    model = Scripted({at(frame, 30): LONG})
    result = run_backtest(
        frame, model, symbol="S", cost_bps=10.0, start=at(frame, 22), end=at(frame, 32)
    )
    last = result.rows[-1]
    assert last.action is Action.EXIT and last.reason == "run_end"  # type: ignore[attr-defined]
    assert last.side == "flat" and result.summary.fills == 2  # type: ignore[attr-defined]


# --------------------------------------------------------------------------- #
# Refusals: abstain with a reason, or stop
# --------------------------------------------------------------------------- #


def test_a_snapshot_that_is_not_adjusted_is_refused() -> None:
    frame = session(*flat_prices(30))
    frame.attrs["price_basis"] = "raw"
    with pytest.raises(ValueError, match="price_basis"):
        run_backtest(frame, Scripted({}), symbol="S")


def test_the_price_basis_is_recorded_in_the_result() -> None:
    frame = session(*flat_prices(30))
    assert (
        run_backtest(
            frame, Scripted({}), symbol="S", start=at(frame, 22)
        ).summary.price_basis
        == "adjusted"
    )


def test_a_zero_volume_window_is_an_abstain_and_the_run_completes() -> None:
    frame = session(*flat_prices(40))
    frame.loc[5:26, "volume"] = 0.0
    result = run_backtest(frame, HeuristicModel(), symbol="S", start=at(frame, 22))
    assert row_at(result, frame, 26).action is Action.ABSTAIN  # type: ignore[attr-defined]
    assert row_at(result, frame, 26).reason == "NoVolumeError"  # type: ignore[attr-defined]
    assert result.summary.no_decision_reasons["NoVolumeError"] >= 1
    assert len(result.rows) == len(frame) - 22


def _headers() -> httpx2.Headers:
    return httpx2.Headers({})


@pytest.mark.parametrize(
    "error",
    [
        TypeSafeRateLimitError(429, {}, _headers()),
        TypeSafeInternalServerError(503, {}, _headers()),
    ],
)
def test_a_transient_api_failure_is_an_abstain(error: BaseException) -> None:
    frame = session(*flat_prices(30))
    result = run_backtest(
        frame, Scripted({at(frame, 24): error}), symbol="S", start=at(frame, 22)
    )
    assert row_at(result, frame, 24).action is Action.ABSTAIN  # type: ignore[attr-defined]
    assert row_at(result, frame, 24).reason == type(error).__name__  # type: ignore[attr-defined]


@pytest.mark.parametrize(
    "error",
    [
        TypeSafeAuthenticationError(401, {}, _headers()),
        MalformedResponseError("the response has no answer for up"),
        RuntimeError("a bug"),
        ValueError("a caller error"),
    ],
)
def test_anything_else_stops_the_run(error: BaseException) -> None:
    """A broken key must not become a quiet run of abstains that reads like
    "no trades"; nor may a bug or a malformed response."""
    frame = session(*flat_prices(30))
    with pytest.raises(type(error)):
        run_backtest(
            frame, Scripted({at(frame, 24): error}), symbol="S", start=at(frame, 22)
        )


def test_a_real_rate_limit_through_the_sdk_is_an_abstain() -> None:
    def limited(request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(429, json={"error": {"message": "slow down"}})

    client = TypeSafeClient(
        api_key="k",
        transport=httpx2.MockTransport(limited),
        retry=RetryPolicy(max_retries=0),
    )
    frame = session(*flat_prices(24))
    result = run_backtest(frame, JevModel(client), symbol="S", start=at(frame, 22))
    assert {r.reason for r in result.rows} == {"TypeSafeRateLimitError"}  # type: ignore[attr-defined]


def test_a_failure_on_the_session_close_bar_is_still_counted() -> None:
    """The review's P1: in a position, a rate limit on the 15:55 bar. The row
    becomes a session close, but the failure must not vanish from the counts."""
    frame = session(*flat_prices(FULL))
    last = FULL - 1
    rate = TypeSafeRateLimitError(429, {}, _headers())
    model = Scripted({at(frame, last - 1): LONG, at(frame, last): rate})
    result = run_backtest(frame, model, symbol="S", start=at(frame, 22))
    final = row_at(result, frame, last)
    assert final.reason == "session_close"  # type: ignore[attr-defined]
    assert final.refusal == "TypeSafeRateLimitError"  # type: ignore[attr-defined]
    assert result.summary.no_decision_reasons == {"TypeSafeRateLimitError": 1}


def test_a_failure_on_the_horizon_bar_is_still_counted() -> None:
    """The review's P2."""
    frame = session(*flat_prices(40))
    rate = TypeSafeRateLimitError(429, {}, _headers())
    model = Scripted({at(frame, 25): LONG, at(frame, 28): rate})
    result = run_backtest(frame, model, symbol="S", start=at(frame, 25))
    assert row_at(result, frame, 28).refusal == "TypeSafeRateLimitError"  # type: ignore[attr-defined]
    assert result.summary.no_decision_reasons == {"TypeSafeRateLimitError": 1}


def test_an_unsorted_or_duplicated_frame_stops_the_run() -> None:
    """A broken join, not bad data: it must not become an abstain on every bar."""
    frame = session(*flat_prices(40))
    dup = pd.concat(
        [frame.iloc[:30], frame.iloc[29:30], frame.iloc[30:]], ignore_index=True
    )
    dup.attrs["price_basis"] = "adjusted"
    with pytest.raises(ValueError, match="duplicate"):
        run_backtest(dup, Scripted({}), symbol="S", start=at(frame, 22))
    backwards = frame.iloc[::-1].reset_index(drop=True)
    backwards.attrs["price_basis"] = "adjusted"
    with pytest.raises(ValueError, match="sorted"):
        run_backtest(backwards, Scripted({}), symbol="S")


def test_an_abstain_with_a_position_past_its_horizon_still_exits() -> None:
    """The time exit needs no decision. Abstaining must not hold a position
    past the horizon it was entered for."""
    frame = session(*flat_prices(40))
    rate = TypeSafeRateLimitError(429, {}, _headers())
    model = Scripted({at(frame, 25): LONG, at(frame, 28): rate})
    result = run_backtest(frame, model, symbol="S", start=at(frame, 25))
    exit_row = row_at(result, frame, 28)
    assert exit_row.action is Action.EXIT  # type: ignore[attr-defined]
    assert exit_row.reason == "horizon_without_decision"  # type: ignore[attr-defined]


# --------------------------------------------------------------------------- #
# The summary
# --------------------------------------------------------------------------- #


def test_the_trace_carries_latency_tokens_and_cache_status() -> None:
    """The report measures latency and cost on fresh calls, so each row keeps
    what its Decision measured. No decision: all three None."""
    frame = session(*flat_prices(40))
    fresh = replace(NOTHING, latency_ms=251.5, input_tokens=2450, cached=False)
    hit = replace(NOTHING, cached=True)
    rate = TypeSafeRateLimitError(429, {}, _headers())
    model = Scripted({at(frame, 25): fresh, at(frame, 26): hit, at(frame, 27): rate})
    result = run_backtest(
        frame, model, symbol="S", start=at(frame, 25), end=at(frame, 28)
    )
    a, b, c = result.rows
    assert (a.latency_ms, a.input_tokens, a.cached) == (251.5, 2450, False)
    assert (b.latency_ms, b.input_tokens, b.cached) == (None, None, True)
    assert (c.latency_ms, c.input_tokens, c.cached) == (None, None, None)


def test_the_summary_counts_actions_models_and_fills() -> None:
    opens, closes = flat_prices(40)
    frame = session(opens, closes)
    rate = TypeSafeRateLimitError(429, {}, _headers())
    result = run_backtest(
        frame,
        Scripted({at(frame, 25): LONG, at(frame, 30): rate}),
        symbol="SYN",
        start=at(frame, 22),
    )
    s = result.summary
    assert s.symbol == "SYN" and s.bars == len(frame) - 22
    assert s.models == ("scripted",)
    assert s.fills == 2
    assert s.actions["enter_long"] == 1 and s.actions["exit"] == 1
    assert s.actions["abstain"] == 1 and s.no_decision_reasons == {
        "TypeSafeRateLimitError": 1
    }
    assert sum(s.actions.values()) == s.bars


# --------------------------------------------------------------------------- #
# No look-ahead
# --------------------------------------------------------------------------- #


def test_the_model_is_shown_only_bars_before_the_decision() -> None:
    """Checked against the frame, not against anything the model reports: the
    decision at bar i must see bar i-1 as its newest bar, never bar i or later."""
    frame = session(*flat_prices(40))
    model = Scripted({})
    run_backtest(frame, model, symbol="S", start=at(frame, 22))
    newest_seen = [features.last_closed for _, features in model.seen]
    assert newest_seen == [at(frame, i - 1) for i in range(22, len(frame))]


closes_strategy = st.lists(
    st.floats(min_value=90.0, max_value=110.0, allow_nan=False),
    min_size=45,
    max_size=45,
)


@settings(max_examples=40, deadline=None)
@given(
    closes=closes_strategy,
    cut=st.integers(min_value=24, max_value=40),
    jump=st.floats(0.5, 2.0),
)
def test_changing_the_future_changes_nothing_before_it(
    closes: list[float], cut: int, jump: float
) -> None:
    """Scale every bar from `cut` on: every row before `cut` must be identical."""
    frame = session(closes[:], closes[:])
    tampered = frame.copy()
    for col in ("open", "high", "low", "close", "wap"):
        tampered.loc[cut:, col] = tampered.loc[cut:, col] * jump
    tampered.attrs["price_basis"] = "adjusted"
    a = run_backtest(frame, HeuristicModel(), symbol="S", start=at(frame, 22))
    b = run_backtest(tampered, HeuristicModel(), symbol="S", start=at(frame, 22))
    before = lambda r: r.timestamp < at(frame, cut)  # noqa: E731
    assert [r for r in a.rows if before(r)] == [r for r in b.rows if before(r)]


# --------------------------------------------------------------------------- #
# Live
# --------------------------------------------------------------------------- #


@pytest.mark.live
def test_live_short_backtest_through_the_cache(tmp_path: Path) -> None:
    """Ten decisions on real AAPL bars against the real API."""
    import os

    from jevcase.decide import ResponseCache

    if not os.environ.get("TYPESAFE_API_KEY"):
        env = Path(__file__).resolve().parent.parent / ".env"
        for line in env.read_text().splitlines() if env.exists() else []:
            if line.startswith("TYPESAFE_API_KEY="):
                os.environ["TYPESAFE_API_KEY"] = line.split("=", 1)[1].strip()
    bars = load_bars(FIXTURES / "AAPL_min5_sample.parquet")
    with TypeSafeClient() as client:
        model = JevModel(client, cache=ResponseCache(tmp_path))
        result = run_backtest(
            bars,
            model,
            symbol="AAPL",
            start=bars["timestamp"].iloc[50],
            end=bars["timestamp"].iloc[60],
        )
    assert result.summary.bars == 10
    assert all(m.startswith("jev-") for m in result.summary.models)
    assert result.summary.no_decision_reasons == {}
