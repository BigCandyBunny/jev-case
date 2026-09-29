# Sprint 0 — Scaffold

Status: in progress
Branch: `sprint/00-scaffold`

## Goal

A repo whose gate runs green and whose CI invokes exactly that gate, so every later
sprint has one unambiguous definition of "done".

## Verified before starting

A live `system_one` call against the real API on 2026-09-29, from a hand-built
5-minute-bar state, returned in **343 ms** for **539 input tokens** on `jev-1.13.0`:

| question | primitive | answer |
|---|---|---|
| `regime` | Choice{trend_up, trend_down, chop} | `trend_up`, confidence 0.97, P(trend_up)=0.98 |
| `vol_stress` | Score, 5 ordered levels | **1.85**, confidence 0.25 |
| `continuation` | Noul | **0.53** |

Three corrections to the plan's assumptions, each found by running the call rather than
reading the docs:

1. `Score(criteria=[...])` takes an **ordered sequence of level descriptions**, not a
   `levels=N` integer. `Choice(criteria={...})` takes a **mapping**.
2. `Score` returns a **continuous** value (1.85, not 2) against a **zero-indexed**
   legend. Treating it as an integer index would be an off-by-one against the legend.
3. `Noul` returns only `noul` — **no `confidence` field**, as documented. Code must not
   reach for one.

Cost implication: 539 tokens for a state budgeted at <400. The Sprint 2 budget is raised
to 600 tokens. At ~19k bars that is ~10.2 M input tokens ≈ **$0.43** per full-year run.

## Done when

- [x] Repo cloned, tree created, `jev-sources.md` moved to `docs/`
- [x] `pyproject.toml` mirrors trade-flow conventions (ruff py312 E/F/I/W/UP, pyright
      basic, pytest with a deselected-by-default `live` marker)
- [x] `Makefile` defines the single gate: `check = format → lint → typecheck → test`
- [x] `.github/workflows/ci.yml` invokes `make check` and nothing else
- [x] `tests/test_no_silent_success.py` copied verbatim from trade-flow
- [x] `make check` green — 12 passed, ruff clean, pyright 0 errors
- [ ] CI green on first push

## Notes

- `.env` holding the real key was **not** moved into this repo — the move was refused by
  the sandbox's secret-provenance rule. It remains at `~/projects/jev-tests/.env` and
  must be moved by hand. `.gitignore` already covers `.env`.
- `gh` is not authenticated on this host; SSH is. Clone and push work; opening PRs will
  need `gh auth login` in a real terminal.
