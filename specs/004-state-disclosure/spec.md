# Sprint 004 — State Disclosure

Status: done     Updated: 2026-09-29

## Outcome

The state tells the model everything that bears on reading it: where the bar series has gaps and
which returns span them, volatility at a precision the model can use, and a token budget that
fails when the layout grows. The backtest's price-basis requirement is recorded for the sprint
that builds it.

## Acceptance criteria

- [x] Every gap inside the validated window is listed in a `window_gaps` field, with the return it
      sits under and its length in minutes; `window_gaps=none` when the window is contiguous
- [x] `recent_bps` marks the position of a gap with `|`, so an overnight return is never read as a
      5-minute one
- [x] Gap minutes use the same definition as `stale_min`: time from one bar's close to the next
      bar's start
- [x] `rvol20` renders in basis points to one decimal (`rvol20=9.1bps`)
- [x] The header no longer carries `bars=`, which reported the caller's frame length, not a market
      fact, and grew without bound
- [x] `TOKEN_BUDGET` is set from a measured worst case, and a test rendering that worst case fails
      if any field widens or a line is added
- [x] The backtest sprint's plan carries the price-basis requirement: refuse a non-`adjusted`
      snapshot and record the basis in the run output
Review round 1 (adversary NO-GO on 3d710ab):
- [x] `WORST_CASE` is the widest state *found* within its bounds, and says so rather than
      claiming proof: bounds stated as rendered widths, every numeric field bounded,
      `MAX_WINDOW_GAPS = 3` gaps all inside `recent_bps`; checked by a per-field sweep, 3,000
      random states and 2.19M real decisions
- [x] The spec and `compact_state` docstring no longer overclaim the budget
- [x] `StateFeatures` validates every value it carries, so `render_state` cannot print a bad one
- [x] Multi-gap paths are tested: a single missing bar, two gaps, oldest-first order, both marked
- [x] `CHARS_PER_TOKEN` re-measured live on the new layout
- [x] `window_gaps` and `recent_bps` carry legends the model can read
- [x] `README.md` describes what exists today, and only that

Review round 2 (adversary NO-GO on d8f7c5c):
- [x] Exact negative zero is normalised in every numeric field, so a zero never renders as `-0`;
      a value that rounds to zero keeps its true sign (`volz20=-0.00`)
- [x] The budget claim is stated as checked, not proven, in the README, spec and docstrings
- [x] The `last_closed` UTC check and the `entry_price` check each have a test that kills them
- [x] The module docstring says which two fields are not checked: `symbol` and `session_min`
- [x] The zero-volume VWAP failure and its handling are in the plan's backtest sprint

- [x] Adversary returns GO on the final diff, run after the last edit to `src/`, `scripts/` or
      `tests/`

## Scope / non-goals

- In: the four design questions left open by 003, decided by Leif on 2026-09-29 as recommended.
- Out: the Jev client (plan Sprint 3, now spec 005). `price_basis` enforcement itself — it belongs
  where raw versus adjusted prices change a result, which is the backtest.
- Out: the two remaining 003 hardening follow-ups (range-checking `now`, the stale `EXTENDED_*`
  docstring). Not part of this decision; still listed in spec 003.

## Approach

`src/jevcase/state.py` only. Gaps are found over the validated `MIN_BARS` window, the same bars
every feature reads, so the disclosure covers exactly what the model's numbers are built from.
Test-first, then re-run the mutation harness with mutants for each new field.

## Verification

`make check`; mutation harness (baseline green, canary killed, 0 unexpected); the worst-case
budget test; adversary GO.

## Decisions & learnings (living log)

<!-- Append a dated entry whenever reality contradicts the plan or a decision is made.
     A behavior change isn't done until it's reflected here. -->

- 2026-09-29: Sprint created.
- 2026-09-29: Leif chose the recommendations for all four open questions from 003: mark gaps
  rather than restrict windows to the session; `rvol20` in bps; `price_basis` enforced by the
  backtest, not rendered into the state; budget from a measured worst case.
- 2026-09-29: Session-only windows were rejected on measurement. They would leave the model with
  no state for the first 21 bars (105 minutes) of every session, which is the open. That is the
  most active stretch of the day.
- 2026-09-29: Measured over all 212,013 AAPL decisions: **25.7% have a gap inside their 21-bar
  window**. The gap is not only at the opening bar. The first 20 bars of every day fold the
  overnight move into `ret12`, `rvol20`, VWAP and the volume z-score. All 2,728 AAPL gaps are
  overnight or weekend; none is under 6 h, so there are no intraday halts.
- 2026-09-29: Measured over 4,000 random AAPL decisions with a long position: the rendered state
  is 297–314 chars (≤ 210 estimated tokens) against `TOKEN_BUDGET = 600`, so the budget test had
  2.9x headroom and could not fail.
- 2026-09-29: `bars=` in the header is `len(closed)`, the number of rows the caller passed in. It
  is not a property of the market. The same window renders `bars=60` or `bars=184233` depending
  on how the frame was sliced, and its width grows without bound, so no worst-case budget exists
  while it is rendered. Removed.
- 2026-09-29: Gaps are reported as `window_gaps=<return index>:<minutes>m`, with a `|` in
  `recent_bps` before the return that spans one. On the fixture's overnight gap, one bar after
  the open reads `window_gaps=-1:1050m`, matching `stale_min=1050` at the open itself: one
  definition, two places. The edges are pinned. Twenty bars after the open reads `-20:1050m`,
  which is the last decision whose rolling vol still spans the gap. Twenty-one after reads
  `none`.
- 2026-09-29: Disclosure exposes what the gap does to the numbers. The same state reports
  `rvol20=15.7bps`, inflated by the +35 bps overnight move in its window; the model can now see
  why.
- 2026-09-29: Rendering was split from computing (`StateFeatures` → `render_state`) so the
  budget's worst case could be rendered from chosen values. Constructing bars that hit every
  field's widest value at once is not practical. `WORST_CASE` states a bound for every field.
  It renders to 391 chars, **261 tokens**, which is now `TOKEN_BUDGET` (was 600). The test
  asserts equality, so a layout change in either direction must move the constant. Real AAPL
  states after this sprint: 206–222 tokens over 4,000 decisions, none over.
- 2026-09-29: Mutation result: **51 mutations, 0 unexpected**. Every new field has a mutant.
  "A field widened" and "a line added" are killed only by the budget equality, which confirms
  the budget test can now fail.
- 2026-09-29: `price_basis` enforcement is written into the plan's backtest sprint (spec 006):
  refuse a non-`adjusted` snapshot and record the basis in every run's output.
- 2026-09-29: **Correction to the entry above on `WORST_CASE`.** "States a bound for every field"
  was false, and so was "the widest state". The review built wider states inside the stated
  bounds. With two gaps both inside `recent_bps` the state was 262 tokens against a budget of 261.
  With values just under a bound that round up (`-9.999996` renders `-1000.000%`) it was 270.
  `symbol`, `entry_price` and `unrealised_bps` had no bound at all. Bounds are now stated as
  rendered widths, and the claim is tested by drawing states rather than asserted.
- 2026-09-29: Two gaps was not the lake's maximum either: TRMD has 11 windows with three.
  `MAX_WINDOW_GAPS = 3`, and all three sit inside `recent_bps` in `WORST_CASE`, so each also
  renders a `|`.
- 2026-09-29: Re-measured live, with the same questions, the same 430-token overhead and
  `jev-1.13.0`. A real gap state is 323 chars for 188 tokens (1.72 chars/token). `WORST_CASE` is
  438 chars for 276 tokens (1.59), the densest text measured so far. `CHARS_PER_TOKEN = 1.5`
  still errs high, by 6% on the worst case, so it stands. `TOKEN_BUDGET = 292` is its estimate.
- 2026-09-29: `render_state` was public and checked nothing, so a hand-built record rendered
  `atr14=inf%`. `StateFeatures.__post_init__` now owns every rendered-value check. That made
  `compact_state`'s own `unrealised` guard a second copy of the same decision, which mutation
  exposed when removing it changed nothing. The copy is gone; one place decides.
- 2026-09-29: Legends were added because nothing told the model what `-3:1050m` or a bare `|`
  meant: `window_gaps[ret_from_newest:min]=` and `recent_bps[oldest->newest,|marks_gap]=`. The
  labels contain no `=`, so a parser splitting on `]=` stays unambiguous.
- 2026-09-29: Mutation result: **64 mutations, 0 unexpected**. That includes the four the review
  found surviving: a single missing bar, only the first gap reported, only the first marked, and
  newest-first order.
- 2026-09-29: Round 2 NO-GO, and the same claim again. `WORST_CASE` was "the widest state its
  bounds allow" for the second time, and it was false for the second time. `range_pos=-0.0`
  passed `0.0 <= -0.0` and rendered `rangepos=-0.00`, which is 293 tokens against 292. The
  pattern matters more than the instance: each version asserted a proof, and each review found
  an edge. The claim now says what was checked (a per-field sweep, every gap placement, 3,000
  random states, 2.19M real decisions) and gives up on proof. That is the part that kept failing.
- 2026-09-29: Negative zero was wider than the review found. A short position at exactly its
  entry price computes `-move` with `move == 0.0`, which is -0.0, and it rendered
  `unrealised=-0bps`. That is a real `compact_state` path, not only a hand-built record. -0.0 and
  +0.0 also render as different strings for the same market, so they would take two cache
  entries. Every numeric field is now normalised with `x + 0.0`, which leaves NaN as NaN for the
  finite check to catch.
- 2026-09-29: The review scanned 2.19M real `compact_state` calls across all 144 symbols. It
  sampled multi-gap windows, gaps at -20, after-hours bars, three `now` offsets and three
  positions. Not one tripped the new `StateFeatures` validation, and the largest real state was
  254 tokens. The only errors were the known CPB off-grid stamps and 1,455 zero-volume windows.
  Those raise a generic `vwapdev is nan`, which is correct, because no VWAP exists. The
  backtest sprint's plan now gives them a specific error and records them as `abstain`.
- 2026-09-29: Mutation result: **69 mutations, 0 unexpected**.
- 2026-09-29: Round 3 NO-GO on one line of this spec, and the author had predicted it. The
  criterion "no value renders as `-0`" overclaimed. Normalisation removes exact -0.0 only. A tiny
  negative, such as a one-tick drop on a stock above $200 (under 0.5 bps), still renders `-0`.
  The review found 46 such scalar renders and 96 `recent_bps` tokens in 16,030 real states. That
  is truthful sign information. It costs no width, since signed formats always carry a sign
  character, and it does not split the cache, since the values really differ. The code is right;
  the criterion is reworded.
- 2026-09-29: GO at 2972afa, after three NO-GO rounds on this sprint. Each blocker was a false
  claim, not a code defect: a worst case that was not the worst, then a `-0.0` edge, then a
  sentence overclaiming the `-0` fix. The code itself cleared every round's checks. Among them:
  2.19M real decisions with no validation failure, and 69 mutations with 0 unexpected.
- 2026-09-29: Sprint closed.

## Follow-ups from spec 004 review round 3 (hardening, not blocking)

- `StateFeatures.__post_init__` accepts non-float types. `ret1="0.1"` renders, which is new in
  50c1d64: the `float()` coercion added there turns the string into a number, where before
  `math.isfinite` raised on it. `ret1=True` renders as `+100.000%`, and that predates
  50c1d64: bool is an int, so `math.isfinite(True)` is true. `compact_state` never passes
  either. Check the type before coercing.
- `test_an_open_position_needs_a_positive_finite_entry` does not kill its guard. NaN already fails
  `> 0`, so removing `math.isfinite` survives. Add `float("inf")` to the parametrize list.
