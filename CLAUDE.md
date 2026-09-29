# CLAUDE — jev-case

**Project**: a standalone showcase of TypeSafe AI's Jev (a "System One" typed-decision model) as a
calibrated decision gate on 5-minute equity bars from the trade-flow lake. **Updated**: 2026-09-29

@~/.claude/house/python.md
@~/.claude/house/verification.md
@~/.claude/house/git.md
@~/.claude/house/sdd.md
@~/.claude/house/ci.md
@~/.claude/house/data.md
@~/.claude/house/enforcement.md

The house rules above are imported, never pasted. Everything below is specific to this repo.

## 1. What this is

One question answered with evidence: do Jev's typed probabilities mean anything on real bars?
The pipeline is snapshot → state → one parallel Jev call → policy → backtest → calibration report.
The **calibration report** (Brier score, reliability diagram on the `continuation` Noul) is the
payload. A flattering equity curve can happen by accident; accidental calibration cannot.

The plan is `docs/plans/jev-case-plan.md`. Sprint state is `/sprint status`, not this file.

## 2. Boundaries

- **Reads the lake, never writes it** (`house/data.md`). `scripts/export_snapshot.py` is the only
  code that knows `/mnt/data` exists; everything else runs from `data/snapshot/`, so the showcase
  reproduces on a machine that has never seen the lake.
- **No runtime dependency on trade-flow.** Logic borrowed from it (`bar_source.py`,
  `feature_engine.py`, `gate.py`) is copied with a file:line citation, not imported.
- **The gate never needs the network.** Live API tests carry `@pytest.mark.live`, deselected by
  default, and `make live` runs them. None exist yet — the first arrives with the Jev client in
  sprint 004. `.env` holds `TYPESAFE_API_KEY` and is never committed.

## 3. The Jev contract — measured 2026-09-29, not taken from docs

- `Score(criteria=[...])` takes an **ordered sequence**; `Choice(criteria={...})` a mapping.
- `Score` returns a **continuous** value against a **zero-indexed** legend. Indexing the legend
  with it is an off-by-one that looks plausible in a report.
- `Noul` returns only `noul` — **no confidence field**.
- Question definitions cost **430 input tokens per call**, more than the state (~163). The cost
  lever is fewer calls or terser criteria, not a shorter state.
- Dense numeric text tokenizes at **1.61 chars/token**, not the prose rule of 4.

## 4. The two failure classes this repo is organised against

**Look-ahead.** The state at `now` must not move when bars at or after `now` change or arrive.
Slicing before a *trailing* rolling window proves nothing — they give identical values either
way. What leaks is anything non-trailing, or a `now` that falls between bar stamps. Bars are
stamped at their **start**: the bar stamped T closes at T+5min.

**Plausible wrong values.** A NaN, a fabricated entry price, a summer-only clock — each renders
as a valid-looking state, Jev answers it, the policy acts, and nothing errors. Every rendered
number passes through a finite guard; every input the features read is validated.

## 5. Working agreement

- **Adversary before every push** of `src/` or `scripts/` — enforced by `[review]` in
  `.claude/guard.toml`. The hook only proves a review ran this session; re-run it after any edit
  made in response to one.
- **Mutation-check any guard you add** (`house/verification.md` §2). Name an input that fires it.
- Commits carry `--trailer "Reported-by: Leif Naess"`, per `house/git.md`.
