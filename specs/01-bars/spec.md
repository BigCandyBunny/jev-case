# Sprint 1 — Snapshot export and bar loading

Status: complete
Branch: `sprint/01-bars` (stacked on `sprint/00-scaffold`; `main` not yet established)

## Goal

Get 5-minute bars out of the trade-flow lake and into a local snapshot, behind a
loader with a contract strict enough that a later sprint cannot misread it.

## What was built

- `scripts/export_snapshot.py` — the only code in jev-case that knows the lake exists.
  Carries the `price_basis` footer stamp across verbatim; refuses to write an empty
  snapshot.
- `src/jevcase/bars.py` — `load_bars`, `utc_bounds`, `read_price_basis`, `BAR_COLUMNS`.
  Contract copied, not imported, from `trade-flow/src/research/bar_source.py`
  (`:44`, `:95`, `:321`).

## Three deliberate refusals

Each is a case where the benign default produces a plausible wrong answer rather than
an error — the silent-success shape the meta-gate exists to catch:

1. **No `price_basis` stamp → raise.** Raw and dividend-adjusted prices are
   indistinguishable once loaded; defaulting to "adjusted" would make every downstream
   return quietly wrong.
2. **Reversed window → raise.** `end <= start` yields an empty frame that reads exactly
   like "no bars in this period".
3. **`NaT` bound → raise.** Found by pyright, not by a test. A `NaT` comparison is
   always False, so the bound would silently widen the window to unbounded.

`utc_bounds` *localises* naive bounds to UTC rather than converting from local time.
In Europe/Oslo summer that is a two-hour error that moves bars in and out of the window
depending on the season.

The masks use `.loc[]`. A boolean mask built against a differently-ordered index aligns
positionally and drops the wrong rows — hence sort-before-mask, per the comment at
`bar_source.py:396`.

## Verified

- `make check`: **24 passed**, ruff clean, pyright 0 errors.
- Real export: `AAPL 2026-08-01 → 2026-09-01` = **1,638 bars**, `price_basis=adjusted`,
  span `2026-08-03 13:30Z .. 2026-08-31 19:55Z`.
- `tests/fixtures/AAPL_min5_sample.parquet` (120 real bars, 17.9 kB) is committed, so
  the contract is checked against what trade-flow actually writes and not only against
  synthetic fixtures. An OHLC-consistency test guards against a transposed column map,
  which would otherwise compute wrong numbers without erroring.

## Next

Sprint 2 — `compact_state`. Budget raised to 600 tokens on the Sprint 0 measurement.
