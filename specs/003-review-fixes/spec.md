# Sprint 003 — Review fixes and house-rule adoption

Status: active   Updated: 2026-09-29

## Outcome

`compact_state` earns an adversary GO: no input renders a plausible wrong value or reads the
future, and every rendered number is asserted by a test that fails when it is wrong. The repo
runs under the house rules — hooks, SDD specs, commit trailers — so the process that let
Sprints 000–002 ship unreviewed cannot recur silently.

## Acceptance criteria

Round 1 (adversary NO-GO on 000–002):
- [x] A non-flat `Position` without a positive finite entry price is refused
- [x] `rangepos` and `recent_bps` pass the finite guard; the last bar is checked `low <= close <= high`
- [x] The session clock is derived in America/New_York; bars outside 04:00–20:00 raise
- [x] Every rendered number is asserted against an independent numpy implementation on real bars
- [x] A look-ahead test extends the frame bar by bar; the false slice-order docstring is corrected
- [x] The review's 12 surviving mutations are killed or shown equivalent at the output

Round 2 (adversary NO-GO on 3c5788e):
- [ ] A `now` between bar stamps is refused, with a test using an off-grid `now`
- [ ] Every bar a feature reads is validated (finite, OHLC-consistent, volume ≥ 0), with a test
      corrupting a bar earlier in the window
- [ ] `unrealised` passes the finite guard
- [ ] Timestamps render in UTC whatever the input frame's timezone

Carried from 001:
- [ ] `scripts/export_snapshot.py` has a testable seam and a test

Adoption:
- [x] `CLAUDE.md` imports the house rules; `.claude/guard.toml` enables tdd, spec, review, ci
- [x] Specs 000–002 migrated to the template with honest criteria

Ship:
- [ ] Adversary returns GO on the final diff, run after the last edit to `src/` or `scripts/`

## Scope / non-goals

- In: the two review rounds' must-fix lists; the house-rule wiring.
- Out: the four design questions below — decided by Leif before 004.

## Approach

Test-first for every fix. Re-run the mutation harness after each round and expect the new
mutants to die.

## Verification

`make check`; the mutation harness (baseline green, canary killed, 0 unexpected); adversary GO.

## Decisions & learnings (living log)

- 2026-09-29: Sprints 000–002 were pushed after a green `make check` with no adversary pass.
  The retroactive review returned NO-GO: 12 of 18 mutations to `state.py` survived 36 tests.
  Now a standing rule, enforced by `[review]` in `.claude/guard.toml`.
- 2026-09-29: The look-ahead guard was justified in prose by "slice before rolling". That is
  false: a trailing `.rolling(n)` is identical either way. The hazard is a non-trailing statistic;
  the test that catches it extends the frame bar by bar and demands the state never move.
- 2026-09-29: On real AAPL bars true range exceeds high−low on 3 of 119 bars by ≤ 0.01, even
  across the overnight gap — the opening bar's range swallows the previous close. The gap terms
  are pinned by a constructed-gap unit test instead of a state-level assertion.
- 2026-09-29: A high/low swap around a midpoint close leaves `rangepos` at exactly 0.5, so a
  bounds check on the ratio misses it. The invariant checked is `low <= close <= high`.
- 2026-09-29: Mutation re-testing found `recent_bps` had no guard at all (`f"{nan:+.0f}"` is
  `+nan`) — missed by both the author and the review. Fix one guard, grep for the rest.
- 2026-09-29: Mutation result for round 1: 19 mutations, 0 unexpected. Two survive and must:
  trailing VWAP on the full frame (identical by construction) and log- vs simple-return vol
  (differ by 1.75e-7 against a 1e-4 display).
- 2026-09-29: Round 2 NO-GO. Bars are stamped at their **start**, so bar T closes at T+5; a
  `now` between stamps admitted a close from 4 minutes after the decision. And validating only
  the last bar let a corrupt interior bar become a believable ATR (3.726% vs 0.156% clean).
- 2026-09-29: Adopted the house rules. None were wired into jev-case until now: no CLAUDE.md,
  no guard.toml, so the Makefile's "pre-push hook" comment described a hook that did not exist,
  and 0 of 6 commits carried the `Reported-by` trailer.

## Open design questions (for Leif, before 004)

- Overnight gaps: `ret1` at a session's first bar is the overnight return, labelled 5-minute.
- `rvol20` renders at one significant figure; `9.1bps` would carry 10x the information.
- `price_basis` is validated and never consumed.
- The token-budget test cannot fail on a fixed-width layout.
