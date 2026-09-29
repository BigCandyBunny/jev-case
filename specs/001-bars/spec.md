# Sprint 001 — Snapshot export and bar loading

Status: done   Updated: 2026-09-29

## Outcome

5-minute bars leave the trade-flow lake as a local snapshot and load behind a contract strict
enough that a later sprint cannot misread them.

## Acceptance criteria

- [x] `load_bars` returns exactly `BAR_COLUMNS`, `timestamp` as a tz-aware UTC column, sorted
- [x] An unstamped `price_basis` raises rather than defaulting
- [x] The window is half-open, naive bounds are read as UTC, reversed or NaT bounds raise
- [x] Out-of-order input is sorted before masking
- [x] The contract is tested against a real lake export, not only synthetics

## Deferred

- [ ] A test for `scripts/export_snapshot.py` — shipped untested, against `house/python.md`
      ("scripts are code"). Its logic is window + stamp + write; carried into 003.

## Scope / non-goals

- In: `scripts/export_snapshot.py`, `src/jevcase/bars.py`.
- Out: any feature computation.

## Verification

Real export: `AAPL 2026-08-01 → 2026-09-01` = 1,638 bars, `price_basis=adjusted`. 120 of them
are committed as `tests/fixtures/AAPL_min5_sample.parquet`.

## Decisions & learnings (living log)

- 2026-09-29: Read the lake, not Postgres: one parquet per symbol, no credentials. The lake is
  dividend-adjusted, Postgres raw; they are not interchangeable.
- 2026-09-29: Contract copied from `trade-flow/src/research/bar_source.py` (:44, :95, :321), not
  imported, so jev-case stays standalone.
- 2026-09-29: pyright, not a test, found that a `NaT` bound silently widens the window to
  unbounded (a NaT comparison is always False). It now raises.
