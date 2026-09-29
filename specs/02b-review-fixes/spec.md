# Sprint 2b — Adversary review fixes

Status: complete, pending adversary re-review before push
Branch: `sprint/02b-review-fixes`

## Why this sprint exists

Sprints 0–2 were pushed after a green `make check` without an adversary pass —
a process miss, now a standing rule (run adversary before every push). The
retroactive review returned **NO-GO**: 12 of 18 mutations to `state.py`
survived the 36-test suite, and three blockers were live.

## Blockers fixed

1. **Fabricated entry price.** `Position(side=LONG)` rendered `entry=<last>
   unrealised=+0bps`. `Position.__post_init__` now refuses a non-flat side
   without a positive finite `entry_price`; the `or last` fallback is gone.
2. **Unguarded features.** `rangepos` bypassed `_finite` (a NaN `low` rendered
   `rangepos=nan`). The last bar is now checked for `low <= close <= high` —
   the real invariant, since swapping high and low on a midpoint close leaves
   the ratio at exactly 0.5 and a bounds check on it alone would miss it.
   Mutation re-testing then found `recent_bps` had **no guard at all**
   (`f"{nan:+.0f}"` is `+nan`), missed by both the author and the review.
3. **Session clock wrong in winter.** The hardcoded 13:30Z open is the EDT
   open. Now derived in `America/New_York`; bars outside 04:00–20:00 New York
   raise as bad data. Verified same bar position → `session_min=145` in both
   July (13:30Z open) and January (14:30Z open).

## A false claim corrected

`state.py`'s docstring said slicing before rolling was the look-ahead
protection. It is not: a trailing `.rolling(n)` gives the same value either
way, so slice order proves nothing. The hazard is a **non-trailing** statistic.
`test_the_state_is_unchanged_as_the_frame_extends_into_the_future` is the test
that catches it; the docstring now says so.

## Test adequacy

`tests/test_state_numerics.py` asserts every rendered number against an
**independent** numpy implementation over the real AAPL fixture, so a bug in
`state.py` cannot bake itself into its own expectations.

On that data true range exceeds high−low on only **3 of 119 bars, by ≤ 0.01**,
even across the overnight gap — the opening bar's range swallows the previous
close. The gap terms are therefore pinned by a constructed-gap unit test on
`_true_range`, where they can actually bite.

## Mutation result

Harness bypasses `uv` (which resolves the original project from a copy — the
reason the review's first attempt showed everything green). Baseline must be
green and a module-level-raise canary must die before any result counts.

| class | count | result |
|---|---|---|
| the review's 12 survivors | 12 | 11 killed, 1 equivalent |
| blocker regressions (B1–B3) | 3 | 3 killed |
| non-trailing look-ahead (session-wide mean, centred window) | 2 | 2 killed |
| trailing-on-full-frame (equivalent by construction) | 1 | survives, as it must |

**19 mutations, 0 unexpected.** The two survivors are equivalent at the output:
trailing VWAP is identical before or after the slice, and log- vs simple-return
volatility differ by **1.75e-7** against a **1e-4** display resolution.

## Silent-success gate

Added a narrow `if not x: return <benign>` shape. Carries the exact Sprint 2
`unrealised_bps` code as a must-catch case, plus three must-not-flag cases
(explicit `is None`, a guard that raises, a guard returning a computed value).
Diverges from trade-flow's copy; worth upstreaming.

## Not fixed — decisions for Leif

- **Overnight gaps** (review major 6). `ret1` at the first bar of a session is
  the overnight return, labelled a 5-minute one. Fix is either session-only
  windows (loses the first 21 bars of every day) or marking the gap in the
  state. A design choice, not a bug fix.
- **`rvol20` renders at one significant figure** (`0.0009`). Found while
  classifying the equivalent mutant. `9.1bps` would carry 10x the information
  to the model at no token cost.
- **`price_basis` is validated and never consumed** (review minor 10).
- **The budget test cannot fail** (minor 9): 175 estimated tokens vs 600 on a
  fixed-width layout. Harmless now; would matter if the layout grew.

## Verified

`make check`: **73 passed**, ruff clean, pyright 0 errors.
