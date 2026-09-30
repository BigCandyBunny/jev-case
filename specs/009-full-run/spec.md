# Sprint 009 — Full Run

Status: done   Updated: 2026-09-30

## Outcome

Leif opens `docs/findings.md` and reads what one year of Jev decisions on AAPL shows: is
`big_move` calibrated, is it better than the heuristic, and how much does that answer move
between draws. Every number has the command that produced it and a report page behind it.
The README says how to reproduce the run, a one-page note says what folding this into
trade-flow would touch, and `v0.1.0` marks the release.

## Acceptance criteria

- [x] The two test gaps from the sprint 008 review are closed first: a pairing test where
      the heuristic arm is trimmed from the middle, and per-arm `data-k` tags on the bin
      table's "observed" and "95% CI" cells, read back by a test
- [x] `jev-case report --cache-dir` selects the response cache, so a second draw is a second
      cache and the first is never overwritten
- [x] A one-month run (AAPL 2026-08) before the year: its page in `docs/findings/`, and its
      fresh-call count, failures and wall time recorded, as the check on rate limits
- [x] Three draws of that month, each in its own cache: the spread of Brier and skill for
      `big_move` and `up` across draws is in the findings
- [x] The year run: AAPL 2025-09-02 to 2026-09-02, one draw, its page in `docs/findings/`
- [x] `docs/findings.md`: the verdict on `big_move` and `up` calibration, Jev against the
      heuristic, the draw spread, latency and cost, every exclusion by cause, and what the
      numbers do not show. Each figure carries its command
- [x] `docs/integration.md`: one page on what folding this into trade-flow would touch
- [x] README: status, how to reproduce the run, and a link to the findings
- [x] The provenance table is filled in
- [x] Adversary returns GO on the final diff, run after the last edit to `src/`, `scripts/`,
      `tests/` or `docs/findings.md`

## Deferred

- [ ] After merge, and with Leif's go-ahead, `v0.1.0` is tagged on main — a tag goes on
      main after the merge, which this branch cannot contain; done on Leif's go-ahead

## Scope / non-goals

- In: the two test gaps, `--cache-dir`, the runs, the findings, the integration note, the tag.
- Out: tuning the policy or `BIG_MOVE_K` to the results. A number chosen after seeing the
  answer would make the answer worthless.
- Out: other symbols. One liquid symbol, as the plan says; TRMD is a candidate afterwards.
- Out: repeated draws of the whole year. Three draws of one month measure the spread at a
  fifth of the cost.

## Approach

Test gaps first (TDD). Then `--cache-dir`. Then the month: one draw, check failures and pace,
then two more draws in their own caches. Then the year, in the background. The report pages
are committed: they are the evidence the findings cite.

## Tasks

- [x] the two test gaps
- [x] `--cache-dir`
- [x] the month, three draws
- [x] the year
- [x] findings, integration note, README

## Verification

`make check`; the pages open offline; every figure in `docs/findings.md` is traced to a page
or a command; the mutation harness covers the new option; adversary GO.

## Provenance

<!-- Every number this spec, its code or its docs state as fact gets a row. Status is one of:
     measured (give the command or script that reproduces it), derived (give the arithmetic and
     the measured inputs), reported (a third-party figure, not checked), or unverified.
     Docstrings state rules; the numbers behind them live here. Added after spec 005, where
     every late review blocker was a number written ahead of its evidence. -->

| Number | Status | Source |
|---|---|---|
| Year run, estimated: about 19,600 calls, about $2.02, about 80 minutes | derived | 78 bars x 252 days = 19,656; x 2,456 tokens x $0.042/M = $2.03; x 245 ms median = 80 min. Inputs from the spec 008 smoke row; the rate is reported |
| Month draws 1/2/3: `big_move` Brier 0.2652 / 0.2652 / 0.2651, skill −0.2294 / −0.2290 / −0.2289; `up` Brier 0.2527 / 0.2527 / 0.2522; heuristic 0.2090 and 0.2628 in all; 1,575 scored, 63 `no_outcome` each | measured | `docs/findings/aapl-2026-08-draw{1,2,3}/` pages |
| Year: 18,828 scored per arm, 756 `no_outcome`; `big_move` base 0.309, Brier 0.2658 (skill −0.2454) vs 0.2090 (+0.0208); `up` Brier 0.2545 (−0.0180) vs 0.2654 (−0.0618); Jev bins 449 / 17,826 / 553 at stated 0.486 / 0.541 / 0.609, observed 0.203 / 0.308 / 0.418 | measured | `docs/findings/aapl-year/` page |
| Year: 17,946 fresh + 1,638 cached; $1.8499; median 250 ms, p95 311 ms; 2,454 tokens; 103.6 min wall; no failure survived the SDK's two retries in any run (retries not counted) | measured | the year page (Excluded shows only `no_outcome`) and `run.log` |
| Year window: 252 sessions, 250 full and 2 half days, 19,584 bars; 756 = 3 x 252 | measured | a count over the snapshot by New York date |
| All four runs: 22,782 fresh calls, $2.35 | derived | 1,560 + 1,638 + 1,638 + 17,946 calls; $0.1608 + $0.1688 + $0.1688 + $1.8499 |
| Random-walk rate of a >1.5 rvol20 move over 3 bars: 0.386 (0.38648) | derived | 2(1 − Φ(1.5/√3)) |
| A constant 0.386 on the year: Brier about 0.219 | derived | b(1 − b) + (0.386 − b)², b = 0.309 |
| Jev mean stated `big_move` over the year 0.542; heuristic 0.304; 94.7% of Jev answers in one bin | derived | bin-count-weighted means of the year page's bin means (rounded inputs) |
| SDK default retry: 2 retries, backoff 0.5 to 5 s, honours Retry-After | measured | `inspect.signature(typesafe_sdk._core.retry.RetryPolicy)`, typesafe-sdk 0.7.2 |

## Decisions & learnings (living log)

<!-- Append a dated entry whenever reality contradicts the plan or a decision is made.
     A behavior change isn't done until it's reflected here. -->

- 2026-09-29: Sprint created. AAPL, as the plan's default: its coverage is verified, and it is
  the symbol the signal check measured. The year is the last full one in the snapshot, so
  history before its first bar exists. A 429 becomes an abstain only after the SDK's own two
  retries, so no retry layer is added here.
- 2026-09-29: The sprint 008 review's two gaps are closed. The pairing test passed on first
  run, as it should (the code was right); its job is the mutant `score.ps[:len(kept)]`, which
  it now kills. The observed and CI cells are tagged and read back per arm; both swap
  mutants are killed.
- 2026-09-29: `--cache-dir` added. A page's name is its symbol and window, so draws 2 and 3 of
  the month also take their own `--out-dir`, or each would overwrite the last.
- 2026-09-29: `docs/reports/*.html` has been gitignored since sprint 000, for ad-hoc pages.
  The pages the findings cite go to `docs/findings/<run>/`, tracked, with each run's log.
  `data/cache*/` is ignored, so draw caches are too.
- 2026-09-29: The month, draw 1: 1,560 fresh calls (the 78 of 2026-08-04 came from the
  sprint 008 cache), no transient failure, 9 min 40 s. Rate limits are no constraint at
  sequential pace, so the year runs as planned. The page's first answer: Jev states
  `big_move` near 0.54 on 1,495 of 1,575 decisions while the month's rate is 0.315, a
  Brier skill of −0.23 against the heuristic's +0.03. No wording or threshold is changed in
  response: the scope forbids tuning to the answer.
- 2026-09-30: Draws 2 and 3 and the year ran overnight through `docs/findings/run.sh`, no
  failure. The draw spread is tiny: `big_move` Brier 0.2652, 0.2652, 0.2651. Jev's
  non-determinism moves single answers and the handful of trades (6, 4, 6 fills), not the
  verdict. So three draws of a month were enough, and repeating the year would buy nothing.
- 2026-09-30: The year confirms the month: `big_move` skill −0.245, 94.7% of answers in one
  bin at 0.54 against a rate of 0.309. The bins are ordered right (0.203, 0.308, 0.418
  observed), so Jev ranks a little and levels far too high. `up`: no one has skill, as its
  role as the negative control predicts.
- 2026-09-30: Found while writing the findings: the heuristic's `big_move` is in-sample. Its
  0.30 level and both leanings came from the spec 006 signal check, over AAPL from
  2025-01-01 to 2026-09-02, which contains this year. The findings now say so, and rest
  Jev's verdict on skill against the base rate, not on the heuristic. A first draft had
  called the heuristic merely "the same kind of data"; that understated it.
- 2026-09-30: The first draft of the exclusions said 15:50 and 15:55; the window has two half
  days, where the dropped bars are 12:50 and 12:55. Counted: 250 full sessions, 2 half days,
  19,584 bars, 756 = 3 x 252. A cost total was also misstated in chat ($2.19); the four runs
  cost $2.35.
- 2026-09-30: Review round 1, NO-GO on wording; every figure matched its page. "No transient
  failure" (here, in the month entry above, and in the findings) claimed more than was
  measured: the SDK retries 408, 429, 5xx and timeouts twice and logs that only at INFO. What
  was shown is that no failure survived two retries; retries were not counted, and draw 2's
  p95 of 737 ms is unexplained. The random-walk rate is 0.386, not 0.387, and the gap to
  AAPL's 0.309 has several candidate causes (fat tails, an rvol20 lagging the overnight
  return, mean reversion), none measured; the findings named one as fact. The rank claim
  rested on one draw, and the month draws' top bin ranged 0.29 to 0.44; the findings now
  say the draw check covers Brier and skill only. The integration note carried stale
  sprint 008 figures and loose paths, and mapped `ABSTAIN` onto a model-level gate status.
  A test gap: the trimmed-arm test never asserted `big_move.ys`, and `up`'s outcomes on its
  bars read the same trimmed or not, so misaligned `ys` survived; it is killed now. Added,
  on the review's suggestion: a constant 0.386, which uses no data, scores about 0.219, so
  Jev's verdict does not depend on the in-sample base rate either.
- 2026-09-30: Review round 2: GO on d30a97c, and on 39d36a0 after one sentence was narrowed at
  its suggestion (the 1.5 × rvol20 threshold also came from data containing this year; it
  defines the event for both arms alike). The tag is deferred: it goes on main after merge.
- 2026-09-30: Sprint closed.
