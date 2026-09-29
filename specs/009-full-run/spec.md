# Sprint 009 — Full Run

Status: active   Updated: 2026-09-29

## Outcome

Leif opens `docs/findings.md` and reads what one year of Jev decisions on AAPL shows: is
`big_move` calibrated, is it better than the heuristic, and how much does that answer move
between draws. Every number has the command that produced it and a report page behind it.
The README says how to reproduce the run, a one-page note says what folding this into
trade-flow would touch, and `v0.1.0` marks the release.

## Acceptance criteria

- [ ] The two test gaps from the sprint 008 review are closed first: a pairing test where
      the heuristic arm is trimmed from the middle, and per-arm `data-k` tags on the bin
      table's "observed" and "95% CI" cells, read back by a test
- [ ] `jev-case report --cache-dir` selects the response cache, so a second draw is a second
      cache and the first is never overwritten
- [ ] A one-month run (AAPL 2026-08) before the year: its page in `docs/reports/`, and its
      fresh-call count, failures and wall time recorded, as the check on rate limits
- [ ] Three draws of that month, each in its own cache: the spread of Brier and skill for
      `big_move` and `up` across draws is in the findings
- [ ] The year run: AAPL 2025-09-02 to 2026-09-02, one draw, its page in `docs/reports/`
- [ ] `docs/findings.md`: the verdict on `big_move` and `up` calibration, Jev against the
      heuristic, the draw spread, latency and cost, every exclusion by cause, and what the
      numbers do not show. Each figure carries its command
- [ ] `docs/integration.md`: one page on what folding this into trade-flow would touch
- [ ] README: status, how to reproduce the run, and a link to the findings
- [ ] The provenance table is filled in
- [ ] Adversary returns GO on the final diff, run after the last edit to `src/`, `scripts/`,
      `tests/` or `docs/findings.md`
- [ ] After merge, and with Leif's go-ahead, `v0.1.0` is tagged on main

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

- [ ] the two test gaps
- [ ] `--cache-dir`
- [ ] the month, three draws
- [ ] the year
- [ ] findings, integration note, README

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
