# Sprint 007 — Backtest

Status: done   Updated: 2026-09-29

## Outcome

A run replays a snapshot bar by bar. At each bar it asks a DecisionModel about the state, turns
the answer into an action through an explicit policy, fills at the next open, and records one
trace row. Every decision has an action, and every action that is not a trade says why. Nothing
the loop does at a bar can see that bar or any later one, and the run's P&L is exact to the
cent.

## Acceptance criteria

- [x] `policy.py`: `choose_action(decision, position, bars_held, thresholds) -> Action`. `PolicyThresholds`
      is frozen, with the reasoning for each value in its docstring. `abstain` is its own action,
      never collapsed into `hold`
- [x] `backtest.py`: at bar i the model sees only bars stamped before bar i. The fill is at bar
      i's open (the first price after the decision), and marking is at bar i's close. There is
      one trace row per bar
- [x] P&L is exact to the cent on hand-built bar sequences, and costs are deducted on every fill
- [x] No position is held overnight, by the clock: no entry on the 15:55 New York bar, and an
      open position is closed at that bar's close. The run never asks whether more bars follow.
      A position the data strands (a halt, a half day) exits at the next bar's open with its own
      reason, the summary counts days that ended early, and the run's last bar closes whatever
      is open
- [x] A snapshot whose `price_basis` is not `adjusted` is refused, and the run's result records
      the basis
- [x] A window whose 20 bars have zero volume raises `NoVolumeError`, a specific error. The
      backtest records `abstain` with that reason and the run completes
- [x] Known data refusals (`InsufficientHistoryError`, `NoVolumeError`, and `InvalidBarsError`
      for a bar that fails validation) become an `abstain` with the reason. Any other exception
      stops the run
- [x] Transient API failures (rate limit, timeout, connection, 5xx) become an `abstain` with the
      reason. Authentication, permission, bad-request and malformed-response errors stop the run
- [x] The result summary carries: the price basis, every model version seen, counts by action
      and by no-decision reason (kept even when a forced exit replaces the abstain), total cost,
      final equity, and days that ended early
- [x] A property test: tampering with every bar from bar i on leaves every decision and action
      before bar i unchanged
- [x] The concurrent-cache item from the plan is resolved for this sprint's single-process
      backtest, and the reason is recorded here
- [x] One `@pytest.mark.live` test runs a short backtest against the real API through the cache
- [x] The provenance table is filled in
- [x] An unsorted or duplicate-stamped frame stops the run
- [x] Adversary returns GO on the final diff, run after the last edit to `src/`, `scripts/` or
      `tests/`

## Scope / non-goals

- In: the policy, the backtest loop, typed data refusals, and the run summary.
- Out: scoring. Outcomes and calibration are sprint 008's job. The backtest never calls an
  outcome function, so no outcome label can leak into a decision.
- Out: profit. The thresholds are stated and untuned. The showcase is calibration, not a
  strategy.

## Approach

Pure logic first (`policy.py`), then the loop. The loop receives the bars and a DecisionModel,
and hands the model only `bars.iloc[:i]`, so a look-ahead cannot come from the loop even by
accident.

## Verification

`make check`; `make live`; the mutation harness extended to `policy.py` and `backtest.py`;
adversary GO.

## Provenance

<!-- Every number this spec, its code or its docs state as fact gets a row. Status is one of:
     measured (give the command or script that reproduces it), derived (give the arithmetic and
     the measured inputs), reported (a third-party figure, not checked), or unverified.
     Docstrings state rules; the numbers behind them live here. Added after spec 005, where
     every late review blocker was a number written ahead of its evidence. -->

| Number | Status | Source |
|---|---|---|
| AAPL 2026-08 (`AAPL_min5_20260801T0000Z_20260901T0000Z.parquet`), heuristic: 1,638 bars; 21 abstains (all `InsufficientHistoryError`); 80 entries / 80 exits (9 at session close); 0 days ended early; final equity +3.99 at 1 bp | measured | the smoke command in this log's entry of the same name, re-run under the clock rule |
| TRMD 2025-01 to 2026-09 (`TRMD_min5_20250101T0000Z_20260902T0000Z.parquet`), heuristic: 32,418 bars in 238 s; 21 abstains, 0 `NoVolumeError`; 113 session closes; 3 days ended early (2025-07-03, 2025-11-28, 2025-12-24, all at 12:55), 0 positions carried | measured | same command |
| TRMD 2019-02 (`TRMD_min5_20190201T0000Z_20190301T0000Z.parquet`), heuristic: 190 bars, 186 of them zero-volume; 128 `NoVolumeError` abstains; 1 day ended early (2019-02-07, 13:25); run completes | measured | same command; the zero-volume count by `(volume == 0).sum()` |

## Decisions & learnings (living log)

<!-- Append a dated entry whenever reality contradicts the plan or a decision is made.
     A behavior change isn't done until it's reflected here. -->

- 2026-09-29: Sprint created. Three items carried from the plan: price basis (spec 004),
  zero-volume windows (spec 004 review), and concurrent cache writers (spec 005 review).
- 2026-09-29: API errors: a transient failure is an `abstain`, and a permanent one stops the
  run. A broken key must not show up as a quiet run of abstains that reads like "no trades".
  The summary counts abstains by reason, so a run full of transient failures is visible too.
- 2026-09-29: No overnight positions. `up`'s 15-minute horizon then never straddles a gap, and
  no P&L comes from overnight moves, which the 5-minute state cannot see.
- 2026-09-29: Typed data refusals. `InvalidBarsError` and `NoVolumeError` subclass `ValueError`,
  so every existing test still holds. The distinction is what lets the backtest abstain on bad
  data and stop on a bug. A naive or off-grid `now` stays a plain `ValueError`, because it is
  a caller error. So does a `StateFeatures` rejection, which `compute_features` should never
  trigger and which would therefore mean a bug.
- 2026-09-29: (Superseded by the clock-rule entry below: this rule read the future.) "The
  session's last bar" is the one whose next bar falls on a different New York
  date. That is calendar knowledge, which a live trader has. Using "the next bar is more than
  5 minutes away" instead would read the future: it would treat a bar missing mid-session as
  a close, knowledge nobody has at decision time.
- 2026-09-29: A position with no decision past its horizon exits ("horizon_without_decision").
  The time exit doesn't need the model. Without that rule, a run of transient API failures
  would hold a position for as long as the failures lasted.
- 2026-09-29: One test was circular. "The model sees only earlier bars" derived the decision
  time from the features it had received, then checked the features against that. It now
  checks against the frame: the decision at bar i must see bar i-1 as its newest bar.
- 2026-09-29: The loop hands the model `bars.iloc[:i]`, but `compute_features` already drops
  every bar at or after `now`. So passing the whole frame is an equivalent mutant: the slice
  is belt and braces, not the only defence. The harness records it as a designed survivor.
  "The decision sees bar i" is killed.
- 2026-09-29: Smoke runs on real data, with the heuristic model, offline:

  ```python
  from jevcase.backtest import run_backtest
  from jevcase.bars import load_bars
  from jevcase.decide import HeuristicModel

  r = run_backtest(load_bars(PATH), HeuristicModel(), symbol=SYM, cost_bps=1.0)
  print(r.summary)
  ```

  Results are in the provenance table. Entries balance exits on both symbols. TRMD 2025–26 had
  no zero-volume window, so the plan's zero-volume case was at first exercised only
  synthetically. TRMD February 2019, the period where the spec 004 review found them, gives
  128 `NoVolumeError` abstains out of 190 bars, and the run completes. (Corrected after
  review: this entry first said the lake records a thin name only where it traded. In fact 186
  of the 190 bars have zero volume, forward-filled.) These are smoke runs,
  not results: the heuristic is a baseline, and profit is not the showcase.
- 2026-09-29: Concurrent cache writers (from the spec 005 review): resolved as not applicable.
  `run_backtest` is single-process. The plan now says so, and says that any parallel runner
  must take the item back up.
- 2026-09-29: Mutation, extended to `policy.py`, `backtest.py` and the typed refusals in
  `state.py`: 21 new mutants. 20 are killed, and one survives by design: the loop slice, which
  is equivalent, as the entry above explains. (A first draft of this entry said 22 and 21; a
  count against the harness corrected it before commit.)
- 2026-09-29: Review round 1, NO-GO. The session rule read the future. "Is the next bar on
  another date?" is not calendar knowledge: on TRMD 2019-02-07 the data stops at 13:25, and
  the rule closed a position at 13:25 because it could see nothing followed. Replaced by the
  clock: the last bar is 15:55 New York, known in advance, and whether the data continues is
  never asked. Half days (12:55) and halts then leave a position open into the next bar, which
  exits it at its open ("carried_over_gap"). That fill is later and worse than a real trader
  would get on a half day, but it uses nothing unknown at the time; a holiday calendar would
  fix it at the cost of a dependency, and was declined. A test pins the equivalence: the same
  history, with the data stopping at 11:55 or carrying on, yields identical rows to 11:55.
- 2026-09-29: Refusals no longer vanish. A rate limit on a session-close or horizon bar used to
  have its reason overwritten by the forced exit, so it dropped out of the counts. `TraceRow`
  now carries `refusal`, and `Summary.no_decision_reasons` counts from it.
- 2026-09-29: Also from the review: a run cut by `end` mid-position closes it on its last bar
  ("run_end"); an unsorted or duplicated frame is a broken join and stops the run instead of
  abstaining on every bar; the horizon predicate lives once, in `policy.horizon_reached`. A 408
  reaches us as the base `TypeSafeAPIError` in typesafe-sdk 0.7.2 and stops the run; the
  module docstring says so.
- 2026-09-29: Mutation after the fixes: 15 new mutants cover the clock rule, the session-close
  and run-end accounting (P&L, fill, cost and count each removed), the carried exit, refusal
  preservation, the early-day count, the frame checks, the short-side margin and the typed
  extended-session refusal. Four old targets moved with the refactor and were retargeted.
  Filtered to policy, backtest and the typed refusals: 36 run, 35 killed, 1 designed survivor
  (the loop slice). The session-close mutants that survived round 1 are now killed by a test
  with a 10 bp cost and an open that differs from the close.
- 2026-09-29: Review round 2, NO-GO on tests alone: the code was right, but three mutants
  that break the clock rule survived. Every session-close test used a one-day frame, so its
  15:55 bar was also the run's last and `i == final` did the closing: a strict `>` held every
  position overnight and stayed green. The carried-exit test entered at a bar that hit the
  horizon anyway, so the forced exit never had to act. All fixtures were in July, so a fixed
  EDT offset passed. New tests: a two-day frame whose 15:55 bar must close and count no early
  day, an entry one bar short of the horizon before the gap, a January session closing at
  20:55Z, and no entry on a `run_end` bar. The reviewer's 9 mutants joined the harness:
  filtered as before, 45 run, 44 killed, 1 designed survivor. The test helper `session` now
  starts at 09:30 New York rather than 13:30Z, which is the same instant in July.
- 2026-09-29: Review round 3: GO on dd1e606. The reviewer's own 9 mutants all killed; 329
  tests pass. The empty run (no bars selected) keeps returning `bars=0`, by decision.
- 2026-09-29: Sprint closed.
