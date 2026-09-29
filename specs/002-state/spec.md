# Sprint 002 — State compaction

Status: done   Updated: 2026-09-29

## Outcome

A 5-minute bar window renders as the text state Jev reads — dense, byte-stable, and blind to
the future.

## Acceptance criteria

- [x] `compact_state` renders returns, ATR, realized vol, VWAP deviation, volume z-score, range
      position, session progress and the open position
- [x] Byte-stable: the same input renders the same bytes
- [x] `estimate_tokens` is calibrated to a live measurement and pinned by a test

## Deferred

These were claimed delivered in this sprint. An adversary review the same day proved each one
false; all are carried into 003.

- [ ] Blind to the future — the tamper tests could not see a non-trailing statistic, and the
      docstring's justification (slice before rolling) was wrong as written
- [ ] Never renders a non-finite value — `rangepos` and `recent_bps` bypassed the guard
- [ ] Correct session clock — hardcoded the summer UTC open, wrong November to March
- [ ] Refuses an unmarkable position — `Position(side=LONG)` fabricated its entry price
- [ ] Tests that fail when a feature is wrong — 12 of 18 mutations survived; no rendered number
      was asserted anywhere

## Scope / non-goals

- In: `src/jevcase/state.py`.
- Out: the Jev client and everything downstream.

## Verification

`make check` green at 36 tests at merge — which, per the review, proved much less than it read.

## Decisions & learnings (living log)

- 2026-09-29: Two live calls differing only in the state (1 char vs 262 chars) cost 430 and 593
  input tokens. **Question definitions cost 430 per call and dominate the state.** The 539 in
  000 was mostly this overhead.
- 2026-09-29: Dense numeric text tokenizes at **1.61 chars/token**, not the prose rule of 4.
  `estimate_tokens` was under-counting 2.5x; its docstring also cited a 2,104-character state
  that never existed. Fixed and pinned.
- 2026-09-29: Pushed without an adversary pass. The retroactive review returned NO-GO — see 003.
