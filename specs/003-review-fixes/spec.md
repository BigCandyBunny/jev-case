# Sprint 003 — Review fixes and house-rule adoption

Status: done     Updated: 2026-09-29

## Outcome

`compact_state` earns an adversary GO: no input renders a plausible wrong value or reads the
future, and every rendered number is asserted by a test that fails when it is wrong. The repo
runs under the house rules — hooks, SDD specs, commit trailers — so the process that let
Sprints 000–002 ship unreviewed cannot recur silently.

## Acceptance criteria

Round 1 (adversary NO-GO on 000–002):
- [x] A non-flat `Position` without a positive finite entry price is refused
- [x] `rangepos` and `recent_bps` pass the finite guard; the last bar is checked `low <= close <= high`
- [x] The session clock is derived in America/New_York; bars outside 04:00–20:00 raise
- [x] Every rendered number is asserted against an independent numpy implementation on real bars
- [x] A look-ahead test extends the frame bar by bar; the false slice-order docstring is corrected
- [x] The review's 12 surviving mutations are killed or shown equivalent at the output

Round 2 (adversary NO-GO on 3c5788e):
- [x] A `now` between bar stamps is refused, with a test using an off-grid `now`
- [x] Every bar a feature reads is validated (finite, OHLC-consistent, volume ≥ 0), with a test
      corrupting a bar earlier in the window
- [x] `unrealised` passes the finite guard
- [x] Timestamps render in UTC whatever the input frame's timezone

Round 3 (adversary NO-GO on bc6bf1b):
- [x] Duplicate timestamps are refused, with tests for a repeated bar and a shared stamp
- [x] The validation window's size is pinned at both edges (bar −21 refused, bar −22 unread)
- [x] A zero or negative price is refused
- [x] `session_min` is read from `now`, and `stale_min` states how old the newest bar is
- [x] The naive-`now`, `open`-term and snapshot-sort guards each have a test that kills them
- [x] Snapshot names carry the full UTC window, and an existing snapshot is not overwritten

Carried from 001:
- [x] `scripts/export_snapshot.py` has a testable seam and a test

Adoption:
- [x] `CLAUDE.md` imports the house rules; `.claude/guard.toml` enables tdd, spec, review, ci
- [x] Specs 000–002 migrated to the template with honest criteria

Ship:
- [x] Adversary returns GO on the final diff, run after the last edit to `src/` or `scripts/`

## Scope / non-goals

- In: the three review rounds' must-fix lists; the house-rule wiring.
- Out: the design questions below — decided by Leif before 004.

## Approach

Test-first for every fix. Re-run the mutation harness after each round and expect the new
mutants to die.

## Verification

`make check`; the mutation harness (baseline green, canary killed, 0 unexpected); adversary GO.

## Decisions & learnings (living log)

- 2026-09-29: Sprints 000–002 were pushed after a green `make check` with no adversary pass.
  The retroactive review returned NO-GO: 12 of 18 mutations to `state.py` survived 36 tests.
  Now a standing rule, enforced by `[review]` in `.claude/guard.toml`.
- 2026-09-29: The look-ahead guard was justified in prose by "slice before rolling". That is
  false: a trailing `.rolling(n)` is identical either way. The hazard is a non-trailing statistic;
  the test that catches it extends the frame bar by bar and demands the state never move.
- 2026-09-29: On real AAPL bars true range exceeds high−low on 3 of 119 bars by ≤ 0.01, even
  across the overnight gap — the opening bar's range swallows the previous close. The gap terms
  are pinned by a constructed-gap unit test instead of a state-level assertion.
- 2026-09-29: A high/low swap around a midpoint close leaves `rangepos` at exactly 0.5, so a
  bounds check on the ratio misses it. The invariant checked is `low <= close <= high`.
- 2026-09-29: Mutation re-testing found `recent_bps` had no guard at all (`f"{nan:+.0f}"` is
  `+nan`) — missed by both the author and the review. Fix one guard, grep for the rest.
- 2026-09-29: Mutation result for round 1: 19 mutations, 0 unexpected. Two survive and must:
  trailing VWAP on the full frame (identical by construction) and log- vs simple-return vol
  (differ by 1.75e-7 against a 1e-4 display).
- 2026-09-29: Round 2 NO-GO. Bars are stamped at their **start**, so bar T closes at T+5; a
  `now` between stamps admitted a close from 4 minutes after the decision. And validating only
  the last bar let a corrupt interior bar become a believable ATR (3.726% vs 0.156% clean).
- 2026-09-29: Adopted the house rules. None were wired into jev-case until now: no CLAUDE.md,
  no guard.toml, so the Makefile's "pre-push hook" comment described a hook that did not exist,
  and 0 of 6 commits carried the `Reported-by` trailer.
- 2026-09-29: Before making whole-window validation strict, scanned the entire lake — 143
  symbols, 29,605,315 bars: zero non-finite values, zero OHLC violations, zero negative volumes,
  zero bars outside 04:00–20:00 New York. So the checks fire only on genuinely bad data.
- 2026-09-29: The same scan found exactly **two off-grid stamps**: CPB, `2024-06-10 19:37:31Z`.
  A lake defect, and trade-flow owns the lake (`house/data.md`) — reported, not worked around.
  The window check refuses an off-grid bar, so a backtest crossing it raises.
- 2026-09-29: No outlier bound on bar range. The review's example (high = 1.5 × close) is
  structurally valid, and a real 5-minute bar reached a **59.5%** range (MFA, 2020-03-24); 50
  symbols have bars over 10%. A bound tight enough to catch the example refuses real March 2020
  data. Validation is structural by decision, pinned by
  `test_a_structurally_valid_spike_is_not_refused`.
- 2026-09-29: Validation covers exactly the `MIN_BARS` window the features read, not all
  history — a defect far back must not halt every later decision. Both directions are
  mutation-tested: last-bar-only and all-history are each killed.
- 2026-09-29: Swapping `np.nanmax` for `np.fmax` survived mutation, because validation now
  refuses NaN before true range sees it. The docstring's NaN-propagation promise was untested;
  a direct unit test now holds it. Round-2 mutation result: **28 mutations, 0 unexpected**.
- 2026-09-29: `export_snapshot.py` logic moved to `jevcase.snapshot` with seven tests, written
  red against a stub. The real AAPL August export is unchanged: 1,638 bars, same span.
- 2026-09-29: Round 3 NO-GO, and the round-2 entry above overclaimed. "Both directions are
  mutation-tested" was true of the two mutants tried, but shrinking the window to 6 bars left
  all 95 tests green — every corruption test hit the same interior bar. Now pinned at both edges.
- 2026-09-29: Two input invariants were missing from my own lake scan, and the review found
  them: duplicate stamps (`is_monotonic_increasing` is non-strict) and non-positive prices
  (`low=0` rendered `atr14=7.307%`). Its re-scan found zero of either in 29.6M bars, so both
  checks are free. Duplicates are checked over the whole frame, unlike bar values: a repeated
  stamp is a broken join, not a data blip.
- 2026-09-29: Leif chose the clock fix. `session_min` now reads `now`, not the last bar's start
  stamp, which ran one bar behind and at every open reported yesterday's `385/390`. A new
  `stale_min` field states the gap from the newest bar's close to `now`: 0 mid-session, 1050 at a
  normal open (17.5 h), more across a weekend. The same bars at a later `now` used to render
  byte-identical state — stale data presented as current.
- 2026-09-29: Two tests that looked sufficient were not. The snapshot-sort test read its output
  back through `load_bars`, which sorts again, so it could not see an unsorted file; it now reads
  the raw parquet. And the extended-hours guard had no winter test: a 03:30 EST bar read with a
  fixed daylight offset becomes 04:30 and passes. Round-3 mutation result, now covering
  `snapshot.py` too: **43 mutations, 0 unexpected**.
- 2026-09-29: `tests/*` added to `[review]` paths: here the tests are the guards, and a push
  deleting the look-ahead tests needed no review. `jev-case = "jevcase.cli:app"` removed from
  `pyproject.toml` — it named a module that does not exist; the CLI arrives in the report sprint.
- 2026-09-29: Round 4: **GO**. No defect puts a wrong number or future data into the state. The
  reviewer confirmed that bad data before the window cannot leak in: zero, negative, NaN and inf
  values planted 22 to 200 bars back left the state byte-identical. `stale_min` counts real UTC
  minutes, so DST is handled: a Friday close to a Monday open across the 2026-03-08 change gives
  3870. It cannot go negative, because both stamps are on the grid.
- 2026-09-29: A correction to the entry on duplicates above. They are refused anywhere in the
  frame, **including bars after `now`**. A duplicate among future bars halts a decision whose
  closed bars are clean. That is the one exception to "a defect far back must not halt later
  decisions". It fails loudly from the first decision, so it can never produce a wrong value.
  Either scope is safe, and the whole-frame scope is not pinned by a test.
- 2026-09-29: Sprint closed.

## Follow-ups from round 4 (hardening, not blocking)

- `now` itself is never range-checked, only the last bar is. A Saturday `now` renders
  `session_min=30/390` next to `stale_min=1080`. The staleness is disclosed, and a backtest that
  takes `now` from bar stamps cannot reach it. Cheap option: refuse a `now` outside 04:00–20:00
  New York (20:00 inclusive).
- The `EXTENDED_*` docstring still says an out-of-hours bar "would hand the model a nonsense
  clock". The clock no longer reads the bar, so that reason is out of date.
- A gap *inside* the window (a halt, missing bars) is not disclosed: `ret1`/`ret3` span it
  labelled as 5-minute returns. This extends the overnight-gap question below.

## Open design questions (for Leif, before 004)

- Overnight gaps: `ret1` at a session's first bar is the overnight return, labelled 5-minute.
  `stale_min` now discloses the gap, but the returns themselves still span it.
- `rvol20` renders at one significant figure; `9.1bps` would carry 10x the information.
- `price_basis` is validated and never consumed.
- The token-budget test cannot fail on a fixed-width layout.
