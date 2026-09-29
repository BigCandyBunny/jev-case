# Sprint 008 — Calibration Report

Status: done   Updated: 2026-09-29

## Outcome

One command turns one symbol and one period into one self-contained HTML page in
`docs/reports/`, read by Leif. It runs the Jev and heuristic arms over the same bars and puts
them side by side. The page leads with calibration: does `big_move` mean what it says, for each
arm, against the realised outcome? `up` comes second. P&L, latency and cost follow as
secondary. Every figure on the page carries its count, and the page states what it is: one
draw of a non-deterministic model, on one symbol and period.

## Acceptance criteria

- [x] `calibration.py` (pure): Brier score, the base rate, Brier skill against the base rate,
      and reliability bins with closed edges after a clip to [0, 1]. Each bin gives its count
      and a 95% Wilson interval. Tested against hand-computed values, and against synthetic
      perfectly calibrated and deliberately miscalibrated inputs that land where expected
- [x] Scoring joins trace rows to `up_outcome` / `big_move_outcome` after the run, from the
      full frame. `backtest.py` still never imports `outcomes`. Excluded decisions are counted
      by cause: no decision (by refusal), and no outcome (near the close, missing bar)
- [x] Both arms run over identical bar timestamps; the report refuses otherwise. It also
      refuses a Jev arm that carries more than one model version
- [x] Page order: `big_move` reliability, Jev beside heuristic (diagram, Brier, skill, base
      rate, n); then `up` the same way; then equity curves of both arms; then Jev latency and
      cost; then a sample of the decision trace
- [x] A header states: symbol, period, snapshot file, price basis, model version, run date,
      the exact command, and that the Jev arm is one draw
- [x] The page is one file with no network dependencies: charts are inline SVG or data-URI PNG
- [x] CLI: `jev-case report --snapshot PATH --symbol SYM [--start] [--end] [--limit N]` writes
      `docs/reports/<SYM>-<start>-<end>.html` and prints its absolute path. The Jev arm goes
      through the response cache, so a re-run costs nothing
- [x] The report renders from a fixture run in `make check`, offline
- [x] One `@pytest.mark.live` test renders a report over one trading day through the real API
- [x] The provenance table is filled in
- [x] Adversary returns GO on the final diff, run after the last edit to `src/`, `scripts/` or
      `tests/`

## Scope / non-goals

- In: scoring, the calibration maths, the HTML page, the CLI.
- Out: the full-period run and its findings. That is sprint 009, which uses this command.
- Out: multi-symbol reports. One symbol and one period per page, by decision.
- Out: tuning the policy. The equity curves are shown, not optimised.
- Out: repeated Jev draws. The page says it is one draw; measuring draw-to-draw spread is a
  candidate for 009.

## Approach

`calibration.py` first (pure, TDD), then scoring (trace + frame → scored rows), then
`report.py` (jinja2 template, matplotlib to inline SVG), then the typer CLI wired in
`pyproject.toml`. The plan's `--model {jev,heuristic}` flag is dropped: the page always shows
both arms.

## Tasks

- [x] `calibration.py` + tests
- [x] scoring + tests
- [x] `report.py` + template + render test
- [x] CLI + test
- [x] live test; one-day real report as a smoke check

## Verification

`make check`; `make live`; the mutation harness extended to `calibration.py` and scoring;
open the smoke report and check every number against the trace; adversary GO.

## Provenance

<!-- Every number this spec, its code or its docs state as fact gets a row. Status is one of:
     measured (give the command or script that reproduces it), derived (give the arithmetic and
     the measured inputs), reported (a third-party figure, not checked), or unverified.
     Docstrings state rules; the numbers behind them live here. Added after spec 005, where
     every late review blocker was a number written ahead of its evidence. -->

| Number | Status | Source |
|---|---|---|
| Smoke, AAPL 2026-08-04: 78 decisions, 75 scored, 3 `no_outcome`; `big_move` base rate 0.373, Brier Jev 0.2611 (skill −0.1158) vs heuristic 0.2234 (+0.0449); `up` Brier 0.2581 vs 0.2650; 78 fresh calls, latency median 245 ms / p95 285 ms, 2,456 mean input tokens, $0.0080; 24 s wall. A re-run: 78 of 78 from cache | measured | the README's report command |
| $0.042 per million input tokens | reported | TypeSafe pricing, as in spec 006; not checked against an invoice |
| Wilson 95%: 0/10 → (0, 0.2775), 5/10 → (0.2366, 0.7634) | reported | standard published values; `test_wilson_matches_published_values` reproduces them to 1e-4 |
| Wilson misses k/n by a float residue at k = 0 or k = n for some n ≤ 300 before the fix; none after | measured | `test_wilson_always_contains_the_observed_frequency` |
| Live report test: 57 fresh calls over AAPL 2026-08-03 | measured | `uv run pytest -m live tests/test_cli.py` |

## Decisions & learnings (living log)

<!-- Append a dated entry whenever reality contradicts the plan or a decision is made.
     A behavior change isn't done until it's reflected here. -->

- 2026-09-29: Sprint created. Presentation decided with Leif: the reader is Leif; calibration
  is the headline and P&L secondary; Jev and the heuristic side by side; one symbol and period
  per report.
- 2026-09-29: Skill against the base rate sits beside every Brier. `big_move` runs near 30%, and
  a constant 0.3 already scores about 0.21; a Brier read alone flatters a model that has
  learned nothing but the base rate. Skill is None when every outcome is the same (the
  reference scores 0), and the page prints n/a, never 0.
- 2026-09-29: Each bin carries a 95% Wilson interval, not a normal one: bins of 1 to 16
  decisions are the norm on a one-day page, where a normal interval runs outside [0, 1] and
  collapses to zero width at 0 or n successes.
- 2026-09-29: A real bug, caught by the first render: at k = n the Wilson upper bound came out
  a float residue below 1, below k/n itself, and matplotlib refused the negative error bar.
  The ends are now pinned exactly (0 at k = 0, 1 at k = n); a sweep over n ≤ 300 checks
  containment.
- 2026-09-29: Latency and cost are over fresh calls only. A cached answer carries neither
  (spec 005), so averaging over all answers would report a replay as free and instant.
  `TraceRow` now carries `latency_ms`, `input_tokens` and `cached`; the page states the cache
  share.
- 2026-09-29: The plan's `--model {jev,heuristic}` flag is dropped: every page shows both arms.
  Both run over the identical window, and the page refuses arms whose bars differ.
- 2026-09-29: A question with nothing scored, and a run with no decision at all, raise. An
  empty reliability table would read as "no evidence of miscalibration", which is the
  silent-success shape.
- 2026-09-29: The CLI parses `--start`/`--end` with `bars.utc_bounds`, which already refuses NaT
  and localises a naive bound to UTC. A first draft wrote its own parser; it was removed.
- 2026-09-29: The smoke page is one day, n = 75. It shows Jev stating `big_move` at 0.49–0.61
  on every bar while the day's rate was 0.37, and the heuristic scoring better. One day of
  one draw is not a finding; it shows the page does its job. Sprint 009 is the run.
- 2026-09-29: Mutation, extended to calibration, scoring, report and cli: 29 new mutants. The
  first run left two alive. "Empty score allowed" survived because the test matched
  "empty", which calibration's own refusal also says; it now matches the report's message.
  "Arms swapped" survived because nothing checked which model sat under which label; the CLI
  test now asserts "jev-test beside heuristic-v1". One target had moved under ruff and was
  retargeted. After the fixes all 29 are killed.
- 2026-09-29: Review round 1, NO-GO. The arms could be scored on different decisions. The bar
  check compared the runs' stamps, which the CLI path can never make differ; what differs is
  the scored set, because a rate limit is an abstain in the Jev arm only. The reviewer's probe
  rendered Jev on 26 decisions beside the heuristic on 75, base rates 0.615 against 0.373,
  under a note saying "the same bars". Fixed by `score_pair`: both arms are scored on the
  decisions both made, and a drop is counted against the other arm as `other_arm`. The page
  refuses a pair whose scored stamps differ. Paired rather than refused outright, because a
  single 429 in sprint 009's run of about 1,600 calls would otherwise block the page.
- 2026-09-29: Also round 1: nothing pinned which arm's figure sat in which column. The "arms
  swapped" fix above checked only the model-name header. Every per-arm cell now carries a
  `data-k` tag, the fixture's arms differ on every figure (a test guards that), and a test
  reads each figure back from its own cell. Chart titles carry n and Brier, with SVG text kept
  as text so the test can find it. Seven swap mutants were retargeted to the tagged template.
  The tolerance docstring was loose: on p it is TOLERANCE / bins wide, now said, and
  TOLERANCE is imported from `decide.FLOAT_EPS` instead of restated. For sprint 009: if the
  `jev-latest` route changes version mid-run, the mixed answers stay in `data/cache/` and
  every re-run of the window keeps refusing until those entries are removed.
- 2026-09-29: The smoke page re-rendered from the cache after these fixes gives the figures
  in the provenance table unchanged (80 cache files before and after, so no calls).
- 2026-09-29: Mutation after round 1: 16 new mutants (the seven column swaps, pairing, p95,
  skill reference, bin mean, CLI scoring arms alone). Two survived at first. The trace swap
  lived because the test read only the first trace row, where both arms had abstained; it now
  reads every row and requires at least one to differ between arms. A bin mean taken over
  unclipped values lived because no test put a residue in a bin; one now does
  (1 + 5e-10 must average to 1.0). One designed survivor: tolerance applied on p instead of
  p * bins, equivalent at real 1e-16 residues. Sprint 008 totals: 45 mutants, 44 killed,
  1 designed survivor.
- 2026-09-29: Review round 2: GO on 6fd9536. The reviewer re-ran the round-1 probe: both arms
  now score n = 26 at base rate 0.615, the heuristic shows `other_arm 49`, and its restricted
  Brier of 0.2946 matches an independent numpy recomputation. Two test gaps, code correct
  today, carried to the start of sprint 009 rather than fixed here, since a test edit after
  the GO would need another round: (1) `_restrict` could misalign the heuristic's `ps`
  (`score.ps[:len(kept)]` survives); add a pairing test where the heuristic arm is trimmed
  from the middle. (2) The bin table's "observed" and "95% CI" cells carry no `data-k` tag,
  so an arm swap there survives; tag and read them back per arm.
- 2026-09-29: Sprint closed.
