# Findings: Jev on a year of AAPL 5-minute bars

Run 2026-09-29 on jev-1.13.0, against the heuristic baseline, over AAPL from 2025-09-02 to
2026-09-02 (dividend-adjusted lake snapshot). The month of 2026-08 was also run three times,
each draw in its own cache. Every figure below is read from a page in `docs/findings/`; the
command that made it is at the end.

## Verdict

- **`big_move` is not calibrated.** Jev states about 0.54 on nearly every bar; a move of more
  than 1.5 rvol20 in 15 minutes happens 0.309 of the time. Its Brier skill against the base
  rate is −0.245: it does worse than stating 0.309 on every bar. The heuristic, a fixed
  formula that leans on the time of day and volume, scores +0.021, but in-sample: its
  levels came from a signal check over data that contains this year (see below).
- **Jev's `big_move` carries rank, but almost no resolution.** Its three occupied bins are
  ordered the right way (observed 0.203, 0.308, 0.418 for stated 0.486, 0.541, 0.609), but
  94.7% of its answers sit in one bin. It separates a few bars, and states them all too high.
- **`up` has no skill for anyone, as expected.** It was chosen as the negative control
  (spec 006: direction has no signal at this horizon). Jev stays near 0.5 and loses less
  (−0.018) than the heuristic, which leans with momentum and is punished for it (−0.062).
- **The verdict does not depend on the draw.** Three draws of the month give `big_move` Brier
  0.2652, 0.2652, 0.2651. Jev's non-determinism moves individual answers, not the verdict.
  That check covers Brier and skill only. Which bars land in the outer bins does move: the
  top bin's observed rate was 0.442, 0.289 and 0.341 across the draws (n = 38 to 44), so the
  rank above rests on the year's one draw, where its intervals do separate.
- **What this means for use.** Do not use Jev, as asked here, to forecast AAPL over the next
  15 minutes. `up` offers nothing, and the signal check (spec 006) found no directional
  signal at this horizon. `big_move` does worse than a constant. Recalibrating it would not
  rescue it: mapped onto its bins' observed rates, it would state 0.308 on 94.7% of bars,
  with a Brier skill of +0.003, and that is measured in-sample. This verdict holds for this
  setup and does not reach further:
  - **The horizon is 15 minutes.** Every question asks about the close 15 minutes after the
    decision; a 5-minute horizon was not tested.
  - **One symbol, one wording, one model version**: AAPL, the fixed `big_move` wording, and
    jev-1.13.0. A thin name, another wording or a later model may behave differently; none
    was tested.
  - **`direction` was not scored.** The long, short or flat answer drove the backtest's
    entries, but its calibration was never measured.
  - **The equity curves settle nothing.** The policy is untuned, and Jev made 27 round trips
    (54 fills) in the year.

## The figures

### The year, 18,828 scored decisions per arm

| | Jev | Heuristic |
|---|---|---|
| `big_move` base rate | 0.309 | 0.309 |
| `big_move` Brier | 0.2658 | 0.2090 |
| `big_move` skill vs base rate | −0.2454 | +0.0208 |
| `big_move` mean stated (from the bins) | 0.542 | 0.304 |
| `up` base rate | 0.500 | 0.500 |
| `up` Brier | 0.2545 | 0.2654 |
| `up` skill vs base rate | −0.0180 | −0.0618 |
| Excluded | `no_outcome` 756 | `no_outcome` 756 |
| Fills / final equity (1 share, 1 bp) | 54 / −3.36 | 1,922 / −45.52 |

Page: `docs/findings/aapl-year/AAPL-20250902T0000Z-20260902T0000Z.html`.

`big_move` reliability, the year:

| Stated bin | Jev n | stated | observed (95% CI) | Heuristic n | stated | observed (95% CI) |
|---|---|---|---|---|---|---|
| [0.2, 0.3) | 0 | | | 11,777 | 0.274 | 0.256 (0.25–0.26) |
| [0.3, 0.4) | 0 | | | 5,657 | 0.337 | 0.380 (0.37–0.39) |
| [0.4, 0.5) | 449 | 0.486 | 0.203 (0.17–0.24) | 1,394 | 0.427 | 0.467 (0.44–0.49) |
| [0.5, 0.6) | 17,826 | 0.541 | 0.308 (0.30–0.31) | 0 | | |
| [0.6, 0.7) | 553 | 0.609 | 0.418 (0.38–0.46) | 0 | | |

### Three draws of 2026-08, 1,575 scored decisions each

| | Draw 1 | Draw 2 | Draw 3 | Heuristic |
|---|---|---|---|---|
| `big_move` Brier | 0.2652 | 0.2652 | 0.2651 | 0.2090 |
| `big_move` skill | −0.2294 | −0.2290 | −0.2289 | +0.0312 |
| `up` Brier | 0.2527 | 0.2527 | 0.2522 | 0.2628 |
| `up` skill | −0.0109 | −0.0110 | −0.0087 | −0.0514 |
| Jev fills / final equity | 6 / +1.30 | 4 / +0.71 | 6 / −0.66 | 162 / +1.11 |

Pages: `docs/findings/aapl-2026-08-draw{1,2,3}/`. The base rates are 0.315 (`big_move`) and
0.498 (`up`) in every draw: the same decisions, the same market.

## Why 0.54 is high by any reading

A random walk whose 5-minute moves have standard deviation rvol20 moves more than 1.5 rvol20
over three bars with probability 2(1 − Φ(1.5/√3)) = 0.386. AAPL's 0.309 is below that, as fat
tails, an rvol20 that lags (it carries the overnight return at the open) or mean reversion
over 15 minutes would each make it; which of them is not measured. Jev's 0.54 is above both.
A constant 0.386, which needs no data at all, would have scored a Brier of about 0.219 on the
year, against Jev's 0.2658: the verdict does not rest on the base rate read off this year.
(The 1.5 × rvol20 threshold was chosen in spec 006 over data that includes this year; it
defines the event for both arms alike.) The
threshold is in the question's wording, and the state carries rvol20 in basis points, so Jev
has what it needs to answer; it reads the question as asking about a more common event than
the one defined. That reading is a hypothesis, not a measurement.

## Cost and speed

| | Figure |
|---|---|
| Fresh calls, all four runs | 22,782 |
| Input-token cost, all four runs | $2.35 at the reported $0.042/M |
| The year alone | 19,584 decisions; 17,946 fresh, 1,638 from the month's cache; $1.85 fresh; 103.6 min wall |
| Latency per call, median / p95 | 250 / 311 ms over the year; draws 240–260 / 304–737 ms |
| Mean input tokens per call | 2,454 |
| Transient failures (rate limit, timeout, 5xx) | none survived the SDK's two retries, in any run; retries themselves were not counted |

## Exclusions

756 decisions per arm in the year have no outcome: 3 per trading day over 252 days. They are
the 09:30 bar, whose newest close is the previous session's, and the session's last two bars
(15:50 and 15:55, or 12:50 and 12:55 on the two half days), which have no bar 15 minutes on.
The window holds 250 full sessions and 2 half days: 19,584 bars. No decision was lost to a data refusal or an API failure,
so no `other_arm` pairing drop occurred.

## What these numbers do not show

- **One symbol, one year.** AAPL is liquid and well covered. A thin name such as TRMD is
  where the signal check found different base rates (spec 006); nothing here speaks to it.
- **One model version.** jev-1.13.0 throughout. The `jev-latest` route will move.
- **One wording.** The question was fixed before any run, and was not changed after the
  month showed the answer: a wording chosen after seeing the result would make the result
  worthless. Whether another wording calibrates better is a separate test, to be
  specified before it is run.
- **Not a strategy.** The policy is stated and untuned. The heuristic's −45.52 over 1,922
  fills is 1 bp costs against a signal that has no edge in direction; Jev made 54 fills,
  27 round trips.
- **The heuristic's `big_move` is in-sample.** It is `0.30 + 0.08 tanh(volz/2)`, plus 0.08
  in the last hour. The 0.30 and both leanings come from the spec 006 signal check, which
  measured AAPL from 2025-01-01 to 2026-09-02, a window that contains this year. Nothing was
  fitted, but the levels were read off the same bars. Its +0.021 is therefore not evidence
  that a simple formula forecasts better out of sample. Jev's verdict does not rest on the
  heuristic: −0.245 is measured against the base rate alone.

## Next steps

A reading, not a finding. TypeSafe describes Jev as a System One model: it takes an
unstructured text state and returns typed answers (reported, from its documentation). This
run gave it a state made mostly of numbers derived from bars, and asked for a statistical
estimate that needs those numbers. Jev did worse than a constant 0.386, which uses no data at
all. At least three explanations fit: Jev does not read the numbers in its state; it reads
them but does not turn them into a probability; or it falls back to an answer near 0.5 on
yes/no questions it cannot resolve (0.54 on nearly every bar for `big_move`, against a rate
of 0.309). A fourth, that this wording of the question failed, is not ruled out either. The data
so far cannot tell them apart. The steps below are ordered so that the cheapest useful one
comes first.

1. **Score `direction`.** Every cached response carries a `direction` answer, so this needs
   no new calls. It does need an outcome definition, which does not exist yet: the question
   asks which holding has the better expected return "after a small trading cost", and that
   cost and the flat band have to be fixed before scoring, or they could be tuned to the
   result. It closes a gap the verdict names, and says whether Jev's own directional call
   carries anything `up` does not.
2. **Check whether Jev reads the numbers in its state.** Ask questions whose answer the state
   itself fixes, such as "is rvol20 above 15 bps?" or "is vwapdev20 positive?", on a few
   hundred bars (about $0.03 at the current 2,454 tokens a call and the reported $0.042/M;
   a new question set changes the call size). The pass criterion is set before the run, for
   example a stated probability on the correct side of 0.5 on at least 95% of bars. A fail
   says Jev does not read these fields, and bar-based work that relies on them would mostly
   measure that. A pass says reading is not the fault; the fault is then the question or
   Jev's estimation. A rewording test, specified before it is run, can show whether the
   question was at fault.
3. **Move Jev to text, where it plausibly has an edge.** Headlines, earnings releases and
   call transcripts carry information that bars show only after the fact. Questions such as
   "is this news material for the stock?" or "does it raise the chance of a big move
   today?" can be scored exactly as here: outcomes defined as code, paired scoring, the
   reliability report. Whether trade-flow holds such text is not yet checked, and decides
   whether this step can be planned.
4. **Use Jev as a filter, not a forecaster.** Let it label sessions ("news day", "abnormal
   open") and let an existing trade-flow model trade only inside or outside those labels.
   That tests whether the judgement improves a strategy, which is how trade-flow's gate
   judges models (deflated Sharpe and PBO). Inside and outside are two variants, which the
   gate's deflation must count as trials. Whether any trade-flow model passes the gate today,
   to serve as the baseline, is not checked.
5. **Breadth last.** TRMD, a 5-minute horizon and later model versions add little until
   step 2 has said whether Jev reads a numeric state at all.

Steps 1 and 2 cost almost nothing and fit one small sprint. Step 2 decides whether
bar-based work goes on; step 1 closes the verdict's open gap.

## Reproduce

```bash
SNAP=data/snapshot/AAPL_min5_20250101T0000Z_20260902T0000Z.parquet
uv run jev-case report --snapshot $SNAP --symbol AAPL --start 2026-08-01 --end 2026-09-01
docs/findings/run.sh   # draws 2 and 3 of the month, then the year
```

Each run's page and `run.log` are in its directory under `docs/findings/`. The snapshot is
exported from the trade-flow lake with `scripts/export_snapshot.py`. Answers are cached in
`data/cache*/`, so on this machine, with these caches, a re-run of any window replays the same
draw at no cost. The caches and snapshots are not committed: a fresh clone draws anew, and a
snapshot re-exported after a later dividend has different adjusted prices, so different keys.
