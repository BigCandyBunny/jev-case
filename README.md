# jev-case

A standalone showcase of [TypeSafe AI's Jev](https://docs.typesafe.ai/introduction) as a
calibrated decision gate on 5-minute equity bars.

Jev is a "System One" model. It does not generate text. It reads a text *state*, answers a set of
typed questions in one parallel pass, and returns probabilities with each answer:
- `Choice`: one of several options;
- `Score`: a position on an ordered scale;
- `Noul`: the probability that a yes/no question is yes.

This project asks one question and answers it with evidence: **on real market data, do Jev's
probabilities mean anything?** The planned deliverable is a calibration report: a Brier score and
reliability diagram for a Jev probability against what the market actually did next. A flattering
equity curve can happen by accident. Accidental calibration cannot.

## Status

| | |
|---|---|
| Built | Bar snapshots from the trade-flow lake; the state Jev reads |
| Next | The Jev client and typed questions (spec 005), then policy and backtest (006), calibration report (007), and a full run (008) |

Nothing here calls Jev in the normal test run yet. `specs/` is the source of truth for progress,
and `docs/plans/jev-case-plan.md` is the approved plan.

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
live API charged 276 tokens for that widest state, and the largest real state was 254. Jev's
question definitions cost a further ~430 tokens per call. At the reported $0.042 per million input
tokens, a year of regular-hours 5-minute decisions on one symbol is about half a dollar.

## Setup

Requires [uv](https://docs.astral.sh/uv/) and Python 3.13.

```bash
uv sync --all-groups
cp .env.example .env        # then set TYPESAFE_API_KEY (from console.typesafe.ai/keys)
make check                  # format, lint, typecheck, test: the one gate CI also runs
```

The test suite needs neither the network nor the API key. Live API tests will carry
`@pytest.mark.live`, which is deselected by default; `make live` runs them. None exist yet.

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
