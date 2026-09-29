# Folding jev-case into trade-flow

What this would touch, checked on 2026-09-29 against trade-flow at `05642ac` (committed 2026-09-13).
Paths below are under trade-flow's `src/`. This is a note,
not a plan: it names the seams, and the plan is a separate piece of work.

## What moves, and where it lands

| jev-case | trade-flow | Change |
|---|---|---|
| `bars.load_bars` over a snapshot | `research/bar_source.make_lake_fetcher` (`:321`) | Drop the snapshot step. jev-case copied the lake fetcher's `[start, end)` UTC contract and its `price_basis` refusal, so the fetcher is a drop-in source. `bars.utc_bounds` duplicates `bar_source.utc_bounds` (`:95`) and goes |
| `state.compute_features` / `render_state` | new `research/jev_state.py` | Moves as is. Its rvol and VWAP terms were copied from `services/feature_engine.py` (`realized_volatility` `:197`, `vwap_deviation` `:143`); import those instead of the copies, and keep the golden-state test, which will say whether they still agree |
| `decide.JevModel`, `ResponseCache`, questions | new `research/jev_client.py` | Moves as is. The cache directory becomes a lake-side path, keyed as today (state, questions, route), so a cached answer can never answer a different question |
| `policy.py` | `research/gate.py` pattern | The thresholds follow `GateThresholds` (`gate.py:42`): stated, with reasons. `ABSTAIN` is per decision and has no gate counterpart: `not-evaluated` is a model-level status. What carries over is the rule behind both, that the absence of a judgement is never read as a favourable one |
| `backtest.py` | `services/backtester.py` | Not merged. trade-flow's backtester is the one that ships; jev-case's loop is the reference that says what Jev's decisions did, and its look-ahead and session tests are what any port must still pass |
| `calibration.py`, `scoring.py`, `report.py` | `research/run_evidence.py` | Calibration becomes run evidence: a Jev-backed model is judged on Brier skill and reliability as well as on the deflated Sharpe and PBO the gate already reads |

## What the move must keep

- **The look-ahead guard.** `compute_features` never sees a bar at or after `now`, and
  scoring runs after the loop. `backtest.py` never imports `outcomes`.
- **Refusals as refusals.** A data refusal or transient API failure is an abstain with its
  reason; a bad key or malformed response stops the run.
- **One model version per judged run.** The report refuses a mix; a gate must too.
- **Paired comparison.** Any arm compared with Jev is scored on the decisions both made.

## What it would cost to run live

At the measured 2,454 input tokens and 240–260 ms median per call, one symbol at 5-minute
bars is about 19,600 calls and $2 a year (the year run: 19,584 decisions), and one call per
bar fits inside the bar by three orders of magnitude. Rate limits have not been measured
under concurrency: the sprint 009 runs made 22,782 sequential calls, and no failure survived
the SDK's two retries, which were not counted. A multi-symbol live feed would need both
measured first.

## Not examined

`services/labeler.py`, `research/model_registry.py` and `research/pipeline.py` are the likely
consumers of a Jev signal, and were not read for this note.
