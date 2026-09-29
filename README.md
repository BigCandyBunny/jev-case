# jev-case

A standalone showcase of [TypeSafe AI's Jev](https://docs.typesafe.ai/introduction) as a
calibrated decision gate on 5-minute equity bars.

Jev is a "System One" model. It does not generate text. It reads a text *state*, answers a set of
typed questions in one parallel pass, and returns probabilities with each answer:
- `Choice`: one of several options;
- `Score`: a position on an ordered scale;
- `Noul`: the probability that a yes/no question is yes.

This project asks one question and answers it with evidence: **on real market data, do Jev's
probabilities mean anything?** The deliverable is a calibration report: a Brier score and
reliability diagram for Jev's probabilities of a big move, and of a higher price, 15 minutes on,
against what the market actually did, beside a heuristic baseline. A flattering
equity curve can happen by accident. Accidental calibration cannot.

## Status

| | |
|---|---|
| Built | Bar snapshots from the trade-flow lake; the state Jev reads; the Jev client, with typed questions, validation, a response cache and a heuristic stand-in; outcome functions and a signal check; the policy and the backtest; the calibration report; a year's run and its findings |
| Result | On a year of AAPL, Jev's `big_move` is not calibrated: it states about 0.54 where the rate is 0.309 (Brier skill −0.245). See [docs/findings.md](docs/findings.md) |

`specs/` is the source of truth for progress, and `docs/plans/jev-case-plan.md` is the approved
plan.

## The state

Jev reads text, not OHLCV, so everything it will know about the market has to survive being
compacted into a short string. This is a real state for AAPL, one bar after an overnight gap:

```text
AAPL 5min last_closed=2026-08-04T13:40Z
ret1=+0.181% ret3=+0.176% ret12=-0.688%
atr14=0.312% rvol20=15.7bps vwapdev20=-0.109% volz20=+0.40 rangepos=0.93
session_min=15/390 stale_min=0 window_gaps[ret_from_newest:min]=-3:1050m
recent_bps[oldest->newest,|marks_gap]= -11 -18 +1 -5 +3 -6 -27 -20 -4 | +35 -35 +18
position=flat
```

`window_gaps` and the `|` say that the return three bars back spans the 17.5-hour overnight gap.
Without them, `+35` reads as a 5-minute move. That is also why `rvol20` is elevated here. A quarter
of all AAPL decisions have a gap like this inside their window.

The state is built so that the failures which would make a backtest worthless raise an error rather
than render.

**Look-ahead.** The state at decision time `now` is proven not to move when future bars change or
arrive. Bars are stamped at their start, and a `now` between stamps is refused.

**Plausible wrong values.** Every rendered number is validated. Any of these raises an error:
- NaN, inf, or an out-of-range value;
- a bar outside its own range;
- a duplicate timestamp;
- a price of zero or less;
- an off-grid bar;
- a position with no entry price.

The session clock is derived in New York time, so it is right in winter too, and stale data is
labelled with `stale_min`.

While every field is inside its stated bound, the rendered state is at most **292 estimated
tokens**. That is the size of the widest state found by sweeping each field to its bound, drawing
random states, and rendering 2.19M real decisions across the lake. It is checked, not proven. A
value past a bound, such as a symbol longer than six characters, renders wider but never wrong. The
live API charged 276 tokens for that widest state, and the largest real state was 254.

## Asking Jev

Each decision is one API call that answers five typed questions:

| Question | Type | What it asks |
|---|---|---|
| `regime` | Choice | trend up, trend down, or chop |
| `direction` | Choice | long, short, or flat |
| `up` | Noul | the probability that the close 15 minutes on is higher |
| `big_move` | Noul | the probability that the price moves more than 1.5 × `rvol20` in those 15 minutes, either way |
| `vol_stress` | Score | stress, from 0 (calm) to 4 (extreme) |

The calibration report will score `up` and `big_move`. Each is defined first as code, in
`src/jevcase/outcomes.py`, and the wording Jev sees is written from that code. A test fails if the
threshold Jev is told drifts from the one the outcome uses. Both compare the close 15 minutes after
the decision with the newest close in the state. A tie is not up and not a big move.

The market doesn't always answer. Near the close, where a bar is missing, or at a session open,
there is no outcome. At the open the newest close is yesterday's, so the question would measure
the overnight gap. Those decisions are excluded and counted. On a full 78-bar regular session that is 3 decisions:
the 09:30 open, and 15:50 and 15:55. Measured over AAPL 2025–26, half-days included, it comes to
3.9%.

**Why two questions.** Before any wording was written, `scripts/signal_check.py` measured each
event on AAPL for 2025–26. It takes one decision per 15-minute window, and does so at all three
sampling offsets, so every clock time is covered:
- **`up` is the negative control.** Direction has no memory at this horizon. Across session
  segment, volume and recent move size, the largest gap between groups was 2 to 4 points at each
  offset. A calibrated Jev should stay near 0.5.
- **`big_move` has signal.** Midday its rate is 28–29%; in the last hour it is 38–45%, depending
  on the offset. Between low and high volume z it runs from 25–27% to 39–40%. This is where
  calibration is a real test.

An earlier question asked whether the move in the direction of `ret3` would continue. It had no
answer when `ret3` is exactly zero, which happens in 5.9% of all bars in the lake and 25% for some
symbols. It was replaced.

```python
from pathlib import Path

from typesafe_sdk import TypeSafeClient

from jevcase.bars import load_bars
from jevcase.decide import JevModel, ResponseCache
from jevcase.state import Position, compute_features

bars = load_bars("data/snapshot/AAPL_min5_20260801T0000Z_20260901T0000Z.parquet")
features = compute_features(
    bars, bars["timestamp"].iloc[100], Position(), symbol="AAPL"
)

with TypeSafeClient() as client:  # reads TYPESAFE_API_KEY
    jev = JevModel(client, cache=ResponseCache(Path("data/cache")))
    d = jev.decide(features)

print(d.direction.choice, d.up, d.model, d.cached)  # flat 0.43 jev-1.13.0 False
```

A `Decision` is fully valid or it never exists. Any of these raises `MalformedResponseError`:
- a missing answer, or an answer to a question that wasn't asked;
- an option that was never offered;
- probabilities that don't sum to 1 beyond what 2 dp rounding explains. Measured over 60 live
  vectors: most sum to exactly 1, and one summed to 0.99.

So do three rules the API's own schema defines but never checks:
- a choice that isn't the most likely option;
- a score that isn't the probability-weighted mean of its levels;
- a legend that isn't the criteria that were asked. A reversed legend would silently invert the
  score's meaning. An API or network error propagates rather than becoming a
neutral answer. `HeuristicModel` answers the same five questions deterministically from the numbers,
with no network.

Measured on `jev-1.13.0`:
- **A call takes about 230 ms (222 to 272 ms over four calls) and about 2,450 input tokens.**
  Most of the tokens are the question definitions, 2,274 of them. Each definition carries a guide
  to reading every field of the state, because Jev answers the questions in parallel, so none can
  rely on another. At the reported $0.042 per million input tokens, a year of regular-hours
  5-minute decisions on one symbol costs about $2.00 in input tokens. Each call also returns 127
  output tokens; their price is unverified.
- **Jev is not deterministic.** Identical calls return slightly different answers. On one state,
  three calls gave the yes/no probability as 0.42, 0.42 and 0.43. The cache freezes one sample per
  state, so a replayed run is reproducible and any result from it is one draw.

The cache key covers the rendered state, the exact question wording and the model route. Changing
any of them fetches a fresh answer, and a cached answer is re-validated every time it is read.

## The backtest

`run_backtest(bars, model, symbol=...)` replays a snapshot bar by bar:
- **At each bar the model sees only the bars before it.** The fill is at that bar's open, the
  first price after the decision, and the position is marked at its close.
- **The policy** (`jevcase.policy`) enters on a confident `direction` call when `up` agrees and
  `big_move` clears a floor. It exits after three bars, the questions' 15-minute horizon, or
  earlier on a confident reversal. Its thresholds are stated and untuned: the showcase is
  calibration, not a strategy.
- **Nothing is held overnight, by the clock.** No entry on the 15:55 New York bar, and an open
  position is closed at its close. The run never asks whether more bars follow, which would
  read the future. If the data stops earlier (a halt, a half day), the position exits at the
  next bar's open, and the summary counts the days that ended early.
- **Every bar gets a trace row, and every non-trade says why.** A known data refusal or a
  transient API failure is recorded as `abstain` with its reason, and the reason is counted
  even when a forced exit replaces the abstain. Anything else, such as a bad
  key or a malformed response, stops the run rather than becoming a quiet run of abstains.
- **A snapshot that is not dividend-adjusted is refused.**

## The report

```bash
uv run jev-case report --snapshot data/snapshot/AAPL_min5_20260801T0000Z_20260901T0000Z.parquet \
    --symbol AAPL --start 2026-08-04 --end 2026-08-05
```

This runs Jev and the heuristic over the same bars and writes one HTML page to `docs/reports/`,
then prints its path. The page opens offline. It leads with `big_move`: Brier score, skill against
always stating the base rate, and a reliability diagram whose bins carry their counts and 95%
Wilson intervals, Jev beside the heuristic. `up` follows, then both equity curves, then Jev's
latency and cost, then a sample of the trace. Every excluded decision is counted by cause. Jev
is not deterministic, so each page is one draw. Answers are cached in `data/cache/`, so a re-run
is free and returns the same draw. `--limit N` caps a run at N bars, which bounds the bill.

## Reproducing the findings

```bash
SNAP=data/snapshot/AAPL_min5_20250101T0000Z_20260902T0000Z.parquet
uv run python scripts/export_snapshot.py AAPL --start 2025-01-01 --end 2026-09-02  # needs the lake
uv run jev-case report --snapshot $SNAP --symbol AAPL --start 2026-08-01 --end 2026-09-01
docs/findings/run.sh    # two more draws of the month, then the year: about 2 hours, about $2.20
```

The pages and run logs behind every figure in `docs/findings.md` are in `docs/findings/`.
`docs/integration.md` says what folding this into trade-flow would touch.

## Setup

Requires [uv](https://docs.astral.sh/uv/) and Python 3.13.

```bash
uv sync --all-groups
cp .env.example .env        # then set TYPESAFE_API_KEY (from console.typesafe.ai/keys)
make check                  # format, lint, typecheck, test: the one gate CI also runs
```

The test suite needs neither the network nor the API key. It runs the real SDK against recorded
live response bodies (`tests/fixtures/jev_response_*.json`), stored and served exactly as the API
sent them. `make live` makes one real call to check that a live answer still passes every check.
After changing a question or the state layout, re-record with
`uv run python scripts/record_jev_fixtures.py`. The tests fail until you do.
`uv run python scripts/measure_jev_cost.py` re-measures the token and latency figures above, and
`uv run python scripts/signal_check.py` re-measures the signal figures. It needs the AAPL and TRMD
snapshots for 2025-01-01 to 2026-09-02.

## Getting bars

The app reads a local parquet snapshot, never the lake directly, so it reproduces on any machine
that has the snapshot. Only `scripts/export_snapshot.py` reads the lake:

```bash
uv run python scripts/export_snapshot.py AAPL --start 2026-08-01 --end 2026-09-01
# -> data/snapshot/AAPL_min5_20260801T0000Z_20260901T0000Z.parquet  (1,638 bars)
```

The export has three safeguards:
- It carries the lake's `price_basis` stamp across unchanged. Loading a snapshot without one
  raises, because raw and dividend-adjusted prices are indistinguishable once loaded.
- It refuses to write an empty snapshot.
- It refuses to overwrite an existing one unless you pass `--overwrite`.

`tests/fixtures/AAPL_min5_sample.parquet` holds 120 real bars, so the tests run without the lake.

## Layout

```text
src/jevcase/bars.py      load a snapshot under a strict column, timezone and window contract
src/jevcase/snapshot.py  export a lake window to data/snapshot/
src/jevcase/state.py     compact a bar window into the state Jev reads
src/jevcase/questions.py the five typed questions, and the guide to reading the state
src/jevcase/outcomes.py  what the market answered: up and big_move, as code
src/jevcase/policy.py    a Decision and the current position in, one action out
src/jevcase/backtest.py  replay a snapshot: decide, fill, mark, one trace row per bar
src/jevcase/calibration.py Brier, skill, reliability bins and Wilson intervals
src/jevcase/scoring.py   join each decision to its outcome, count every exclusion
src/jevcase/report.py    the calibration report page, Jev beside the heuristic
src/jevcase/cli.py       `jev-case report`
src/jevcase/decide.py    the Jev client, validation, response cache and heuristic stand-in
scripts/                 thin CLIs over the modules above
tests/                   the guards: look-ahead, validation, numerics, mutation-tested
specs/NNN-*/spec.md      one spec per sprint, with a log of what was learned and why
```

## How it is built

Each sprint is spec-driven (`specs/`) and test-first. A behavioural test goes red before any code
is written.

Every change to `src/`, `scripts/` or `tests/` gets an adversarial review by a fresh-context agent
before it is pushed. A hook in `.claude/guard.toml` enforces this.

A mutation harness breaks each guard on purpose and confirms that a test catches it. Tests that
cannot fail have been found and fixed that way more than once. Each spec's log records them, so the
same mistake is visible rather than repeated.
