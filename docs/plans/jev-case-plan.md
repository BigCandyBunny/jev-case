> **Approved 2026-09-29.** Copied from the planning session into the repo, where deliverables belong.
> Sprint numbers below are the plan's original ones. The specs use NNN numbering and three unplanned
> sprints were inserted, so the mapping is:
> - plan Sprints 0-2 = specs 000-002;
> - **spec 003 = review fixes, spec 004 = state disclosure** (both unplanned);
> - plan Sprint 3 = spec 005;
> - **spec 006 = big move** (unplanned);
> - plan Sprints 4-6 = specs 007-009.
>
> `/sprint status` is the source of truth for sprint state.

# jev-case — a standalone Jev showcase on trade-flow 5-min bars

## Context

Jev (TypeSafe AI, released 2026-09-19) is a "System One" model: it takes an unstructured
**text** state plus a dict of **typed questions** and returns typed, calibrated answers in a
single parallel pass — no token-by-token generation, no text output, no schema errors.
Verified contract (docs.typesafe.ai, fetched this session):

- `pip install typesafe-sdk`, Python ≥3.10, env var `TYPESAFE_API_KEY`
- `TypeSafeClient().system_one(model="jev-latest", state=<str>, questions={<name>: <primitive>})`
- `POST https://api.typesafe.ai/v1/systemone`, `Authorization: Bearer`
- Primitives: `Choice` (one of N + per-option probabilities + confidence), `Score`
  (ordered 2–10 levels + confidence), `Noul` (P(yes) ∈ [0,1], *no* separate confidence —
  the distribution has only two outcomes), `NoulCriteria(true=…, false=…)`
- Mixed primitives in **one** call, answered in parallel
- ~$0.042 / M input tokens, output free

The goal is a small, real, standalone demo that proves the thing Jev actually offers and an
LLM does not: **typed decisions with calibrated probabilities, cheap and fast enough to fire
on every bar**. Later this folds into trade-flow; for now it must stand alone.

Two things worth stating up front, because they shape the whole design:

1. **Jev's state is text-only.** It does not ingest OHLCV. The real engineering in this
   project is compacting a 5-min bar window into a dense (<400-token) state string. That is
   where the showcase lives or dies, and it is pure logic — ideal for TDD.
2. **`jev-sources.md` is an AI-generated summary.** Its account of the model checks out. Its
   ten-repo list does not: I confirmed `jarrodwatts/jev-trader` exists and mirrors the
   mock-default design used below. The other nine are **UNVERIFIED** and several read as
   padding. The plan borrows one idea from that document — buberlo's "<400-token dense state,
   one parallel call, six atomic variables" — on its merits, not its provenance.

## Decisions taken (from the discussion)

| | |
|---|---|
| API access | Key confirmed present in `~/projects/jev-tests/.env` (`TYPESAFE_API_KEY`, 108 chars, `apikey_2…`) — live calls from Sprint 3 |
| Showcase | Calibrated decision gate + backtest, with a reliability report |
| Data | Snapshot to a local file; **zero** runtime dependency on trade-flow |
| Deliverable | CLI + HTML report in `docs/reports/` |

**Repo location.** The gh repo is `BigCandyBunny/jev-case`; cwd is `~/projects/jev-tests`,
which already holds `jev-sources.md` and the `.env` carrying the key. Recommend cloning into
`~/projects/jev-case`, moving both files across, and leaving `jev-tests` behind — so directory
and remote agree and the key is not duplicated in two trees. `.env` stays gitignored; only
`.env.example` is committed. Say otherwise at approval and I'll `git init` in place instead.

**First action after approval, before Sprint 0:** one live `system_one` call with a trivial
`Noul` to confirm the key authenticates and the response shape matches the docs. Costs
~$0.00002 and removes the largest unknown in the plan.

## Data source — resolved

Use the **lake**, not Postgres: `/mnt/data/lake/min5/<SYM>.parquet` (symlink to the nightly
generation; 143 symbols, `price_basis=adjusted` stamped in the parquet footer, 2.1 GB total).
`AAPL.parquet` = 212,034 rows, 2015-11-18 → 2026-09-28, tz-aware UTC `datetime` index,
columns `open high low close volume wap trade_count` + three pre-baked features. No DB, no
credentials, one file per symbol.

`trade-flow/nfs-schema.sql` is dead MySQL legacy — ignore it. The live DDL is
`scripts/schema_postgres.sql:37` (`bars_5min`), relevant only for the later integration.

**Reuse, copied not imported** (jev-case must not depend on trade-flow):

- `trade-flow/src/research/bar_source.py:44` `BAR_COLUMNS`, `:95` `utc_bounds`, `:321`
  `make_lake_fetcher` — the half-open `[start, end)` UTC window contract, and the
  sort-before-mask ordering its `:396` comment exists to protect.
- `trade-flow/src/services/feature_engine.py:143` `vwap_deviation`, `:197`
  `realized_volatility` — the state's volatility and stretch terms.
- `trade-flow/src/research/gate.py:43` `GateThresholds` / `:34` tri-state `GateStatus` — the
  pattern for the policy thresholds: reasoning in the docstring, and `not-evaluated` is not a
  synonym for either outcome.
- `trade-flow/tests/test_no_silent_success.py` — copy the AST meta-gate verbatim. This bug
  class is exactly what an API-calling backtest invites.

## Sprints

Branch per sprint (`sprint/NN-slug`), conventional commits, PR to `main`, `make check` green
before merge. Per `house/git.md`: **no AI attribution in commit messages or PR bodies.**
Each sprint gets `specs/NN-slug/spec.md` (SDD level 2, via `/sprint`), updated as it runs —
the spec log is the durable record, not chat.

### Sprint 0 — Scaffold (infra, TDD-exempt)

Clone; `uv init`; Python 3.13 pinned by `.python-version`, `requires-python = ">=3.12"`.
Mirror trade-flow's `pyproject.toml`: ruff (line 88, `select = ["E","F","I","W","UP"]`,
`ignore = ["E501"]`, py312), pyright `basic` over `src`/`tests`, pytest `testpaths=["tests"]`.
`Makefile` with `check = format → lint → typecheck → test`; `.github/workflows/ci.yml` and the
pre-push guard both call exactly `make check` (house `ci.md` contract). `.env.example` with
`TYPESAFE_API_KEY=`. `.gitignore` covering `data/` and `.env`, **not** `.gitkeep`.
Copy `test_no_silent_success.py`. Deps: `typesafe-sdk`, `pandas`, `pyarrow`, `typer`,
`jinja2`, `matplotlib`; dev: `pytest`, `ruff`, `pyright`.

**Done when:** `make check` is green on an empty test suite and CI passes on the first push.

### Sprint 1 — Snapshot export + bar loading (TDD)

- `scripts/export_snapshot.py` — reads `/mnt/data/lake/min5/<SYM>.parquet`, applies a
  half-open UTC window, writes `data/snapshot/<SYM>_min5_<start>_<end>.parquet` preserving the
  `price_basis` footer key. Gitignored; one small committed fixture under `tests/fixtures/`.
- `src/jevcase/bars.py` — `load_bars(path) -> pd.DataFrame` returning the `BAR_COLUMNS`
  contract with `timestamp` as a **column**, tz-aware UTC, sorted. **Raises** on a parquet with
  no `price_basis` stamp (never defaults — trade-flow's `bar_source` makes the same choice).

**Red tests first:** unstamped parquet raises; window is half-open at both ends; out-of-order
input is sorted before masking; columns and dtypes match the contract exactly.

### Sprint 2 — State compaction (TDD; the core of the showcase)

`src/jevcase/state.py` — `compact_state(window, position, now) -> str`. A dense, fixed-layout
text state under a 400-token budget, carrying: last-N bar closes as returns, 1/3/12-bar
returns, ATR, `realized_volatility`, `vwap_deviation`, volume z-score, position in the bar's
range, minutes into the session, and current position/unrealised P&L.

**Red tests first:**
- golden-file test of the exact rendered string for a fixed fixture window;
- token budget asserted (char/4 proxy — no extra dependency);
- determinism: same input → byte-identical output;
- **look-ahead guard**: `compact_state` given a window is proven to touch no bar at or after
  `now`. This is the silent-success bug class for this project — a leak here produces a
  beautiful backtest and a worthless one.

### Sprint 3 — Jev client, typed questions, recording (TDD)

`src/jevcase/decide.py`:

- `DecisionModel` Protocol → `decide(state: str) -> Decision`.
- `JevModel` — **one** `system_one` call carrying four questions answered in parallel (five
  from spec 006, which added `big_move`):
  `regime` Choice{trend_up, trend_down, chop} · `direction` Choice{long, short, flat} ·
  `continuation` Noul("will the next 15 minutes extend the current move?", with explicit
  `NoulCriteria`) · `vol_stress` Score 1–5.
  **Changed in spec 005 (2026-09-29):**
  - `continuation` became `up`, the probability that the close 15 minutes after the decision is
    strictly higher than the newest close. `ret3` is exactly zero in 5.9% of lake bars, and there
    "the current move" has no direction.
  - `decide()` takes `StateFeatures`, not a string.
- `Decision` — frozen dataclass: typed values, full probability vectors, confidences,
  `latency_ms`, input-token count, and the raw payload.
- `HeuristicModel` — deterministic momentum/vol baseline. Serves twice: the backtest's
  comparison arm, and the offline test double.
- `CachedModel` — decorator keyed on `sha256(state)`, JSON under `data/cache/`. Makes runs
  replayable and keeps `make check` network-free.

**Red tests first:** against a fake client and recorded fixtures — question payload shape,
`Noul` carries no confidence field, cache hit/miss, a malformed response raises rather than
returning a neutral `Decision`. Plus **one** `@pytest.mark.live` test, deselected by default,
that hits the real API once. Nothing else proves the contract is still true.

### Sprint 4 — Policy engine + backtest (TDD, pure logic)

- `src/jevcase/policy.py` — `(Decision, Position) -> Action ∈ {enter_long, enter_short,
  exit, hold, abstain}`, driven by a frozen `PolicyThresholds` with the reasoning in the
  docstring (`gate.py:43` pattern). `abstain` is distinct from `hold` and is never collapsed
  into it.
- `src/jevcase/backtest.py` — bar-by-bar loop, next-bar-open fill, fixed bps cost, one trace
  row per bar (state hash, decision, probabilities, action, position, equity).

**Red tests first:** hand-built 20-bar sequences asserting exact P&L to the cent; costs
actually deducted; a regression test that the loop never reads bar `i+1` when deciding at `i`.

**Price basis (decided 2026-09-29, spec 004).** The backtest refuses a snapshot whose
`price_basis` is not `adjusted`, and writes the basis into every run's output. This is where raw
and dividend-adjusted prices change a result — P&L across an ex-dividend date — so the check
lives here, not in the state. `load_bars` already carries the stamp on `df.attrs["price_basis"]`.
Red test first: a `raw` snapshot is refused.

**Concurrent cache writers (found 2026-09-29, spec 005 review).** If two processes ask the same
state at once, both call the API, and `os.replace` keeps the last answer. The first process's run
used sample 1, but a replay returns sample 2. If this sprint's backtest runs in more than one
process, the cache must refuse to overwrite an existing entry (create it with `O_EXCL`) and return
what is stored. A single-process backtest is unaffected. **Resolved in spec 007:**
`run_backtest` is single-process, so no cache change is needed. Any future parallel runner must
take this item back up.

**Zero-volume windows (found 2026-09-29, spec 004 review).** When all 20 bars in the window have
zero volume, VWAP is 0/0 and `compact_state` raises. The message is currently a generic
`vwapdev is nan`. This happened in 1,455 of 2.19M real decisions, 885 of them on TRMD (e.g.
`now=2019-02-08 18:00Z`). Raising is right, because no VWAP exists, so the state does not
invent one. This sprint:
- gives it a specific error type (e.g. `NoVolumeError`, subclassing `ValueError`) with a clear
  message;
- has the backtest record those decisions as `abstain`, with the reason in the trace row, rather
  than stopping the run or silently skipping the bar.

Red tests first:
- a 20-bar zero-volume window raises the specific error;
- the backtest's trace shows `abstain` for it and the run completes.

### Sprint 5 — Calibration + report (TDD + deliverable)

- `src/jevcase/calibration.py` — Brier score and reliability bins for the `up` and `big_move`
  Nouls against their outcomes, from `jevcase.outcomes` (spec 006). `up` is the negative
  control. Direction has no signal at this horizon, so a calibrated Jev stays near 0.5.
  `big_move` is the real test. The spec 006 signal check measured its rate at 28–29% midday and
  38–45% in the last hour, across three sampling offsets. **This is the scientific payload**: it answers
  whether the stated probabilities mean anything, which is the one claim an LLM returning JSON
  cannot make.
  - **Outcomes are code, not prose:** `up_outcome` and `big_move_outcome` in
    `src/jevcase/outcomes.py` (spec 006). Each compares the close of the bar stamped
    `now - 5min` with that of the bar stamped `now + 10min`. They return None, meaning no
    answer, when either bar is missing: near the close, where a bar is missing, or in a stale
    state. Such decisions are excluded, and the report states how many.
  - **One draw.** Jev is not deterministic, so the report must present its result as one draw
    from the cache.
  - **Assert one model version per run** (from spec 005 review). The cache is keyed on the route
    `jev-latest`, which is an alias. When it moves to a new model, cache hits keep returning the
    old model's answers while misses get the new one, so a run could silently mix models.
    `Decision.model` records the version; the report must refuse a run that carries more than
    one.
  - **Beware the exclusion bias** (from spec 005 review). The intervals most likely to lack an
    outcome bar are no-trade intervals, which would have scored "no" (a tie is no). Excluding
    them raises the observed base rate on thin names like TRMD and MFA. Report the base rate
    with and without them, or score a missing bar as "no" and say so.
  - **Clip before binning.** A probability may arrive a float residue below 0 (about -1e-16),
    which the client accepts. Reliability bins need closed edges, or a clip to [0, 1], so no
    value falls outside every bin.
- `src/jevcase/report.py` + CLI `jev-case backtest --symbol AAPL --start … --end … --model
  {jev,heuristic} --limit N` → `docs/reports/<symbol>-<date>.html`: metrics table, equity
  curve vs baseline, reliability diagram, latency and cost summary, sampled decision trace.

**Red tests first:** Brier against hand-computed values; perfectly-calibrated and
deliberately-miscalibrated synthetic inputs land where expected; report renders from a
fixture run.

### Sprint 6 — Run, document, publish

Execute on one liquid symbol, one year of 5-min bars (~19k bars). Write `docs/findings.md`
with the numbers **and the command that produced them**, `README.md` (what Jev is, what the
demo shows, how to run it), tag `v0.1.0`. A one-page "what integration into trade-flow would
touch" note closes it out.

**Cost check:** ~19k bars × ~400 tokens ≈ 7.6 M input tokens ≈ **$0.32**, output free. Cheap
enough that cost is not a constraint — but early-access **rate limits are unknown**, so
Sprint 3 ships the cache and `--limit`, and Sprint 6 starts on one month (~1,700 bars) before
the full year.

## Verification

1. `make check` green at every sprint boundary; CI green on every PR.
2. `uv run pytest -m live` — the single real API call, run manually at the end of Sprint 3 and
   again in Sprint 6. If the contract has drifted, this is what says so.
3. `uv run jev-case backtest --symbol AAPL --start 2026-08-01 --end 2026-09-01 --model heuristic`
   — full pipeline, no network, deterministic; then the same with `--model jev`.
4. Diff the two reports: identical bar count, identical trade accounting mechanics, different
   decisions. If they match exactly, the Jev path is not wired in.
5. Look-ahead audit: re-run the backtest with the input truncated at the midpoint and confirm
   the first-half trace rows are byte-identical.
6. `/code-challenge` on the backtest + policy diff before tagging `v0.1.0`.

## Open items, flagged not guessed

- **Rate limits and early-access quotas are undocumented** — the plan is resilient to them
  (cache, `--limit`, offline-by-default tests) but the first live run may surprise us.
- Symbol choice for Sprint 6 is unfixed; AAPL is the default because its coverage is verified
  (212,034 rows through 2026-09-28).
- The 15-minute `up` horizon is a starting assumption, not a measured one. Sprint 5's
  calibration output is what should decide it.
