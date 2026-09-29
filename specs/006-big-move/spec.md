# Sprint 006 — Big Move

Status: done     Updated: 2026-09-29

## Outcome

Jev is asked, alongside `up`, whether the next 15 minutes will bring a big move. The market
answers that question with signal. Each question starts as an outcome function with worked edge
cases. A committed signal check measures the event before any wording is written. A test binds
the wording to the function. Property-based tests and exact decimal checks join the suite, and
every spec carries a provenance table.

## Acceptance criteria

- [x] `src/jevcase/outcomes.py` defines `up_outcome` and `big_move_outcome` as
      `(bars, now) -> bool | None`, with worked examples covering a tie, a missing outcome bar,
      the session close and a zero move
- [x] Neither outcome function reads any bar after the one that closes 15 minutes after `now`.
      A Hypothesis property holds this
- [x] `scripts/signal_check.py` is committed and reproduces the direction-vs-size table in
      `docs/reflections-2026-09-29.html`. It also measures `big_move`'s base rate and how that
      rate varies with what the state shows, before the question is worded
- [x] The `big_move` threshold is chosen from the signal check's output, and the choice and its
      numbers are logged here
- [x] `QUESTIONS` gains a `big_move` Noul. A test binds its wording to `big_move_outcome`, so the
      threshold stated to Jev is the threshold the outcome uses
- [x] `Decision` carries `big_move`, validated like `up`. The heuristic gives a deterministic
      `big_move`
- [x] Hypothesis is a dev dependency. Property tests cover the outcome functions and at least one
      existing check in `decide.py`
- [x] The probability-sum and weighted-mean checks run in exact decimal arithmetic, and the
      float-accumulation padding they carried is gone
- [x] `specs/TEMPLATE.md` has a provenance section, and this spec's table is filled in
- [x] Fixtures are re-recorded and cost is re-measured with the five questions
- [x] The plan is renumbered: backtest is 007, calibration 008, the full run 009
- [x] Adversary returns GO on the final diff, run after the last edit to `src/`, `scripts/` or
      `tests/`

## Scope / non-goals

- In: the outcome functions, the signal check, the `big_move` question, Hypothesis, exact decimal
  checks, and the provenance template.
- Out: scoring. Outcome functions produce the labels; Brier scores and reliability bins are the
  calibration sprint's job (008).

## Approach

The order is the lesson of spec 005:
1. Outcome function, with worked edge cases.
2. Signal check on that exact function.
3. Wording.
4. A test binding the wording to the function.

`up_outcome` codifies the definition already in the plan.

## Verification

- `make check`
- `make live`
- `uv run python scripts/signal_check.py`
- `uv run python scripts/measure_jev_cost.py`
- The mutation harness, extended to `outcomes.py`
- Adversary GO

## Provenance

<!-- Every number this spec, its code or its docs state as fact gets a row. Status is one of:
     measured (give the command or script that reproduces it), derived (give the arithmetic and
     the measured inputs), reported (a third-party figure, not checked), or unverified.
     Docstrings state rules; the numbers behind them live here. Added after spec 005, where
     every late review blocker was a number written ahead of its evidence. -->

| Number | Status | Source |
|---|---|---|
| Direction vs size table, 15/30/60 min (incl. 60-min corr +0.005 / −0.020) | measured | `scripts/signal_check.py` Part A; identical to the inline run behind `docs/reflections-2026-09-29.html` |
| P(up) 49.7–50.2%, TRMD ties 7.7% → 4.0%, overlapping intervals | measured | `signal_check.py` Part A |
| ~6,000 / 1,124 independent samples a year (15 / 60 min) | measured | `signal_check.py` Part A |
| `up`: largest group spread 2–4 points (AAPL, three offsets) | measured | `signal_check.py` Part B |
| `big_move` K=1.5, AAPL: base 30.3–31.2%; midday 28–29% vs last hour 38–45%; volz 25–27% vs 39–40% | measured | `signal_check.py` Part B, three offsets |
| `big_move` K=1.5, TRMD: base 28.4–29.5%, spreads 7–14 points | measured | `signal_check.py` Part B, three offsets |
| 3 of 78 decisions a session without an outcome (09:30 stale; 15:50, 15:55 no bar), 3.9% per offset | measured | `signal_check.py` Part B: 416 of ~10,797 in each offset, reason split printed |
| 2,274 question tokens (five questions) | measured | `scripts/measure_jev_cost.py`, 2026-09-29T16:06Z, 3 of 3 calls |
| 2,450 / 2,462 input and 127 output tokens per call | measured | same run |
| 222–272 ms, median 229 | measured | same run, 4 calls |
| ~405 tokens added by `big_move` | derived | 2,274 - 1,869, both measured |
| ~$2.00 per symbol-year | derived | 2,450 x 78 x 252 x $0.042/M = $2.02; the rate is reported, not verified |
| Float gap 0.020000000000000018 for four options at 1.02 | measured | Python arithmetic, quoted in the property test |
| Jev's `big_move` 0.52 / 0.57 on the two fixtures | measured | fixtures; two samples, **not** a calibration result |

## Decisions & learnings (living log)

<!-- Append a dated entry whenever reality contradicts the plan or a decision is made.
     A behavior change isn't done until it's reflected here. -->

- 2026-09-29: Sprint created.
- 2026-09-29: Why this sprint exists: a signal check, recorded in
  `docs/reflections-2026-09-29.html`, found that the direction `up` asks about has no memory at
  15, 30 or 60 minutes (|corr| < 0.03). The size of a move does have memory (corr 0.21–0.33). So
  a calibrated Jev would answer `up` ≈ 0.5 every time, and calibration would prove nothing.
  `up` stays as the negative control; `big_move` is where calibration is a real test. Leif
  approved this, together with adopting Hypothesis, exact decimal checks, and a provenance
  template.
- 2026-09-29: `specs/TEMPLATE.md` gained a Provenance section before this spec was written, so this
  is the first spec to carry the table from day one. The repo's template now differs from the
  sdd-start skill's copy (`~/.claude/skills/sdd-start/templates/TEMPLATE.md`). Upstreaming the
  section there is Leif's call; it was not edited.
- 2026-09-29: Outcomes are defined only for fresh states. At a session open the newest close is
  yesterday's, so a 15-minute question about it would measure the overnight gap; for
  `big_move` that is almost always "yes", and trivially predictable from `stale_min`. The rule
  excludes one decision per session.
- 2026-09-29: **Hypothesis found a real crash on its first run.** A flat stretch (closes
  unchanged for 20 bars, as thin names show) gives rvol20 = 0, and a guard added in the same
  change raised on it. That would have crashed the calibration on legitimate data. The
  formula already defines the case: the threshold is K x 0 = 0, so any move is big and no move
  is not. `move_in_rvol_units` returns infinity or 0 accordingly, and a test pins it.
- 2026-09-29: The signal check ran the outcome functions themselves: 10,381 AAPL decisions, one
  every third bar so outcome windows don't overlap. Part A reproduced the reflections table
  digit for digit. That took one fix. The first snapshot used an exclusive end (32,340 bars),
  while the inline command had included all of 1 September (32,418), so it was re-exported to
  the same window.
- 2026-09-29: **K = 1.5 chosen.** Among 1.0, 1.5, 1.73, 2.0 and 2.5, K=1.5 gives the widest
  absolute spread between groups (16 points on AAPL) at a 30% base rate. That leaves room for
  probabilities across roughly 0.2–0.5, so the reliability bins stay well filled. K=2.5 has a
  larger ratio between groups, but at 12% the event is rare and the bins go thin.
- 2026-09-29: The first hour is not elevated for `big_move` (AAPL 29%, against 28% midday and
  45% in the last hour). This is reasoned, not measured: the opening windows include the
  overnight move, which inflates rvol20 and so shrinks the normalised move. The state discloses
  this through `window_gaps`.
- 2026-09-29: **Exact decimal, framed honestly.** The Hypothesis property on the sum rule already
  passed against the old float code with its 1e-9 padding: on 2 dp inputs the float check was
  correct. The padding existed for one case: a total exactly on the tolerance. For four options
  summing to 1.02, the float gap is 0.020000000000000018, past 0.02. Decimal makes that exact
  with no padding. Random draws almost never land there, so the boundaries are explicit
  `@example`s; without them the float mutant would likely survive. The weighted-mean check was
  moved to decimal too, but there it changes nothing. A 2 dp score and a 2 dp mean differ by a
  multiple of 0.01, which can never equal the 0.055 tolerance, so the float version is an
  equivalent mutant and the harness marks it one.
- 2026-09-29: Cost, re-measured with five questions (`scripts/measure_jev_cost.py`): the
  overhead is 2,274 tokens, up about 405 for `big_move`. Calls run 2,450–2,462 input and 127
  output tokens, 222–272 ms. That is about $2.00 per symbol-year in input tokens.
- 2026-09-29: Mutation, now covering `outcomes.py` as well, over 126 mutants in two runs.
  - The full run: 119 behaved as expected, and 7 were broken mutants.
  - Six of the broken ones targeted the old float sum and mean code.
  - The seventh, "sum in float", modelled the bug wrongly. It summed in float, but the float sum
    of 0.26 + 0.26 + 0.25 + 0.25 prints as exactly 1.02; the error is in the subtraction,
    `1.02 - 1.0` = 0.020000000000000018.
  - Rewritten as "sum compared in float", it is killed by the explicit 1.02 boundary example.
  - The 7 were then re-run on their own, all as expected. The code had not changed in between.

  Result: **126 mutations, 0 unexpected**. The one designed survivor is the weighted-mean check
  in float, which is equivalent, as the entry above explains.

  The filtered re-run printed "126 mutations" although it ran 17, because the harness reports
  the number defined, not the number run. Read its total with that in mind.
- 2026-09-29: Review round 1 NO-GO. It found no look-ahead, and the reviewer's re-run of the signal
  check matched mine byte for byte. It blocked on two false claims, both mine.
  - `QUESTION_OVERHEAD_TOKENS` still said 1,869 and "four questions": the incomplete-fix shape.
  - "Every number is labelled" was false in both the commit message and the reflections. P(up),
    the tie rates, the 60-minute correlations and the samples-a-year figures had no provenance.
    The reflections also said `signal_check.py` re-runs them when it re-ran only the table.
- 2026-09-29: The measurement-quality finding mattered more. The check took every third bar, and
  a session is 78 bars, so one offset always sampled the same clock times. 09:30 and 09:35 were
  never sampled, so the stale-state exclusion never fired. The "last hour" group was three slots
  a day, and the README's "3.9% excluded, including the open" described a population the sample
  never saw. The check now runs all three offsets. Across them:
  - `big_move`'s signal holds: 28–29% midday against 38–45% in the last hour, and 25–27% against
    39–40% between low and high volume z. The size of that gap depends on which slots fall in
    the last hour; the first reported offset was the most favourable of the three.
  - `up` stays flat: at most a 4-point spread.
  - K = 1.5 holds up, but not as a clear winner. K = 1.0 and 1.73 give similar spreads at every
    offset, and no value beats 1.5 at all three. It is a reasonable choice, not an optimum.
  - Exclusions are 3 of 78 per session: 09:30 stale, 15:50 and 15:55 with no outcome bar. That
    is 3.9% at each offset.
- 2026-09-29: Part A now reproduces every number in the reflections, each with its own method.
  The direction table uses non-overlapping intervals. P(up) and the tie rate use overlapping
  same-session intervals, as the original inline command did, and the reflections now say so.
- 2026-09-29: Two look-ahead mutants survived the whole suite, both with rvol computed on the
  wrong bars: one bar stale, and one reading past the outcome bar. The property compared
  booleans, which rarely flip. It now compares `move_in_rvol_units` exactly, and a worked
  example pins rvol to the state at `now`. Both mutants are now killed. A duplicated stamp in
  `_closes` now raises, because it is a broken join, not "no answer".
- 2026-09-29: A decimal subtlety in my own fix. First I allowed the API's float residue by adding
  1e-9 to the *total's* tolerance. That made the exact-decimal sum behave exactly like float:
  the float gap at the 1.02 boundary is 1.8e-17, far inside 1e-9. So decimal changed nothing
  again, and the "sum compared in float" mutant would have survived. The residue is now allowed
  per value, where it arises: `_exact` snaps a value within 1e-9 of a 2 dp number to that
  number. The total's tolerance stays exact. Removing the snap is killed, and so is comparing
  the sum in float.
- 2026-09-29: Mutation: every mutant added or retargeted this round runs as expected, including
  the reviewer's two rvol mutants and the snap. That was checked in a filtered run over the
  affected prefixes. The full-run result above stands for the rest; that code did not change.
- 2026-09-29: The `spec` guard refused the amend that followed the entries above. It said this
  log "has not been touched this session", when it had been, by a Python script run through
  Bash. The guard evidently counts only edits made with the Edit and Write tools. So a log
  written by script reads to it as an unwritten log, and it refuses the commit. This entry is
  made with the Edit tool. That is legitimate here only because it is a real entry, not a touch
  to unlock the guard. Reported to Leif as a guard gap.
- 2026-09-29: Review round 2 (scoped) NO-GO, on four sentences. The code checked out.
  - **The reflections lede failed a second time:** "each measured number names its source",
    while two still named none. Worse, one of the two was false, not only unsourced.
    "`continuation` still got 0.42 on states where it had no answer" was unbacked. The spec 005
    log doesn't name the state behind that 0.42, but both recorded states have ret3 ≠ 0 (bar 60
    at -0.150%, bar 81 at +0.176%), so it cannot have come from a state with no answer. The
    example is removed. The page now cites the 5.9% of bars where ret3 = 0, which a spec 005
    reviewer measured.
  - The `BIG_MOVE_K` docstring still said "the widest spread", after everything else had been
    re-justified as "reasonable, not an optimum". This is the incomplete-fix shape again, one
    round after `QUESTION_OVERHEAD_TOKENS`.
  - The signal check's docstring put samples a year under overlapping intervals, but the code
    and its own printout use non-overlapping ones.
  - `FLOAT_EPS`'s "only just below zero" stopped being true once `_exact` reused it as the snap
    radius.
- 2026-09-29: **Retraction.** The entry above that says "the first hour is not elevated for
  `big_move`" held only at offset 0. At offset 2, which includes 09:35, the first hour is 35%
  against 28% midday. The reasoned explanation given there (overnight gaps inflating rvol20)
  is therefore unsupported. The three-offset ranges in the README and the provenance table do
  not rely on it.
- 2026-09-29: Two tests the review showed could not fail now can. The snap radius is pinned:
  a value 2e-9 past 2 dp is not snapped, and the review showed a snap widened to 0.004 had
  survived. A duplicate on the last-close bar is also covered, not only one on the outcome
  bar. Both mutants are killed.
- 2026-09-29: GO at b612001, from the scoped round-2 review. Its two remaining nits were fixed
  in docs before closing. The −1.1e-16 value is relabelled derived, because it is float
  arithmetic, not a value the API was seen returning. And "came from bar 60" is replaced by
  what the evidence supports.
- 2026-09-29: Sprint closed.
