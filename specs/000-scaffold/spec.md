# Sprint 000 — Scaffold

Status: done   Updated: 2026-09-29

## Outcome

A repo whose single gate (`make check`) runs green locally and in CI, so every later sprint has
one unambiguous definition of "done".

## Acceptance criteria

- [x] `pyproject.toml` mirrors trade-flow conventions (ruff py312 E/F/I/W/UP, pyright basic,
      pytest with a `live` marker deselected by default)
- [x] `make check` = format → lint → typecheck → test, green
- [x] `.github/workflows/ci.yml` invokes `make check` and nothing else
- [x] CI green on GitHub — both pushes to `main` succeeded
- [x] `tests/test_no_silent_success.py` copied from trade-flow

## Deferred

- [ ] The pre-push hook invoking the same gate — the Makefile and `ci.yml` comments claimed it
      from this sprint on, but no `.claude/guard.toml` existed until sprint 003. Delivered there.

## Scope / non-goals

- In: repo skeleton, toolchain, gate, CI.
- Out: any application code.

## Verification

`make check`; `gh run list` shows both `main` pushes `success`.

## Decisions & learnings (living log)

- 2026-09-29: A live `system_one` probe before the sprint corrected three assumptions from the
  docs: `Score(criteria=[...])` takes an ordered sequence, not `levels=N`; `Score` returns a
  continuous value (1.85) against a zero-indexed legend; `Noul` has no confidence field. 343 ms,
  `jev-1.13.0`.
- 2026-09-29: The probe's 539 input tokens was recorded here as a state measurement. It was
  mostly question overhead — see 002.
- 2026-09-29: The `.env` move into the repo was refused by the sandbox's secret-provenance rule;
  Leif moved it by hand. `gh` was unauthenticated; SSH was not, so clone and push worked first.
