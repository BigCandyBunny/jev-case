# Sprint 2 — State compaction

Status: complete
Branch: `sprint/02-state`

## Goal

Turn a 5-minute bar window into the text state Jev reads. Jev does not ingest OHLCV,
so this string is everything the model will ever know about the market.

## Enforced, not documented

- **Blind to the future.** Bars are sliced to `timestamp < now` *before* any rolling
  window is computed. Two tests hold this: truncating future bars must leave the state
  byte-identical, and setting every future close to 1e6 and volume to 1e12 must also
  leave it byte-identical. The second is the one that matters — it catches a rolling
  mean taken over the full frame and sliced afterwards, which the first would miss.
- **Half-open at `now`.** The bar stamped `now` has not closed. Including it hands the
  model the outcome it is being asked to predict.
- **Never blank.** Any non-finite feature raises. A state full of `nan` is still a valid
  string: Jev would answer it, the policy would act, and nothing would report an error.
- **Byte-stable.** The response cache is keyed on a hash of this string.

## Measured — two corrections to the plan

A cost probe (two live calls differing only in the state) on 2026-09-29:

| | tokens |
|---|---|
| 1-character state | 430 |
| 262-character state | 593 |
| **state contributes** | **163 tokens / 262 chars = 1.61 chars/token** |

1. **The question definitions cost 430 input tokens per call and dominate the state.**
   Sprint 0 read the probe's 539 tokens as a state measurement; it was mostly question
   overhead. The lever on cost is fewer calls or terser criteria, not a shorter state.
2. **Dense numeric text tokenizes at 1.61 chars/token, not the prose rule of 4.**
   `estimate_tokens` was under-counting by 2.5x, which would have made the budget test
   decorative. `CHARS_PER_TOKEN = 1.5` (rounded down so the estimate errs high) and a
   test pins it to the measurement.

Revised full-year cost: 19k bars x 593 tokens ≈ **$0.47**.

## The state, on real bars

```
AAPL 5min last_closed=2026-08-03T18:25Z bars=60
ret1=-0.137% ret3=-0.150% ret12=-0.553%
atr14=0.156% rvol20=0.0009 vwapdev20=-0.314% volz20=-0.15 rangepos=0.05
session_min=295/390
recent_bps[oldest->newest]= -14 -9 +8 -18 -10 +4 +4 -5 -2 +8 -10 -14
position=flat
```

262 chars, ~175 estimated tokens against a 600-token budget. `vwap_deviation` and
`realized_volatility` are copied from `trade-flow/src/services/feature_engine.py`
(:143, :197) so the numbers mean the same thing after the eventual integration.

## Notes

`_last()` exists because pandas-stubs types some rolling reductions as ndarray and
others as Series, so `.iloc[-1]` type-checks in one place and not the next. One helper
beat scattering casts. A flat-volume window makes the volume z-score 0/0; zero is
returned as the honest reading of "no deviation from a constant" rather than inherited
from a nan.

## Verified

`make check`: **36 passed**, ruff clean, pyright 0 errors. The true-range refactor was
confirmed not to change the rendered state.

## Next

Sprint 3 — the Jev client, the four typed questions, and the response cache.
