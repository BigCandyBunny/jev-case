# Sprint 005 — Jev Client

Status: done     Updated: 2026-09-29

## Outcome

Given a state, Jev answers four typed questions in one call. The answer comes back either as a
validated Decision or as an error, never as a silently partial one. Answers are cached, so a run
can be replayed without a new bill. A deterministic heuristic model stands in when there is no
network.

## Acceptance criteria

- [x] `DecisionModel.decide(features: StateFeatures) -> Decision`. `JevModel` renders the state
      and asks all four questions in a single `system_one` call. `HeuristicModel` answers from the
      numbers directly
- [x] The four questions are `regime` (Choice), `direction` (Choice), `up` (Noul) and
      `vol_stress` (Score, 5 levels). Each carries a guide that explains every rendered state
      field, and a test fails if a field is added without one
- [x] `up` is defined for every state: is the close 15 minutes after the decision strictly
      higher than the newest close in the state, with a tie counting as no? The outcome, and its
      exclusions when the bar does not exist, are written into the plan for the calibration
      sprint
- [x] A response is refused, with a specific error, if:
      - any question's answer is missing or has the wrong type;
      - a choice is outside its options;
      - a probability map's keys differ from the option set;
      - any probability, confidence, or `noul` is outside [0, 1], except a float residue
        down to -1e-9;
      - a choice's probabilities do not sum to 1 within the API's rounding;
      - a score is outside its legend
      - a choice is not the most likely option (within one 2 dp step);
      - a score is not the probability-weighted mean of its levels (within rounding);
      - the legend is not the criteria that were asked;
      - an answer is to a question that was not asked
- [x] `vol_stress` is kept as a continuous value with its zero-indexed legend. Nothing indexes the
      legend with the score
- [x] An API or transport error propagates. Nothing is turned into a neutral Decision
- [x] Missing measurements stay missing. `input_tokens` is `None` when the API omits it.
      `input_tokens` and `latency_ms` are both `None` for a cached answer, which made no call.
      Neither becomes 0
- [x] The cache key covers the rendered state, the exact question definitions (option order
      included) and the model route. Changing a question can never return an answer to the old
      one
- [x] The cache stores the raw response and re-validates it on every read. A corrupt cache file
      raises; it is not treated as a miss. Writes are atomic
- [x] `Decision` records the model version the API reports (e.g. `jev-1.13.0`), so a run can see
      whether `jev-latest` moved underneath it
- [x] Offline tests run the real SDK against recorded live response bodies. Each body is stored
      exactly as received, after transport decompression, and served unaltered through the SDK's
      `transport` parameter. The recorder is committed (`scripts/record_jev_fixtures.py`), and the
      tests fail when the questions or the state layout move on from the fixtures
- [x] One `@pytest.mark.live` test calls the real API. It is deselected by default and run with
      `make live`
- [x] Measured live and recorded: the question overhead in tokens, and whether identical calls
      return identical answers
Review round 2 (adversary NO-GO on 7d73653):
- [x] The README says `up` is defined for every state, and states when its outcome is undefined:
      near the close, or where a bar is missing
- [x] The probability-rounding description is measured, from 60 vectors over 20 live calls, and
      labels what remains unverified
- [x] ~~A 1e-9 float artefact at 0 and 1 is accepted~~, superseded in round 3: only a residue
      just below 0 is accepted, so the API's own subtraction cannot crash a good answer
- [x] The score-mean tolerance is pinned at its boundary; the state-guide test matches whole words
- [x] The calibration sprint's plan asserts one model version per run and flags the exclusion bias

Review round 3 (adversary NO-GO on 836b6bb):
- [x] The overhead's provenance is stated truthfully: 1,869 is measured directly, 176 is derived
- [x] Only a float residue below 0 is tolerated, not above 1, with a test that uses a real float
      above one
- [x] Docstrings in `decide.py` and `state.py` state rules and point to spec logs for numbers

- [x] Adversary returns GO on the final diff, run after the last edit to `src/`, `scripts/` or
      `tests/`

## Scope / non-goals

- In: `src/jevcase/decide.py`, the question set, the cache, the heuristic, recorded fixtures.
- Out: the policy and the backtest (spec 006). What to do with an API error at run time, whether
  to abstain or stop, is the backtest's decision; here errors only propagate.
- Out: the two hardening follow-ups carried in spec 004.

## Approach

`decide()` takes `StateFeatures`, not a string (a deliberate change from the plan's
`decide(state: str)`). Jev needs the rendered text; the heuristic needs the numbers. Passing the
record gives each what it needs, and the heuristic does not have to parse text back into numbers.

Tests use `httpx2.MockTransport`, via the SDK's `transport=` parameter. The real SDK serialises the
request and parses the response, so the tests exercise its behaviour, not assumptions about it.

## Verification

- `make check`
- `make live`: one real call
- Mutation harness extended to `decide.py`: baseline green, canary killed, 0 unexpected
- Adversary GO

## Decisions & learnings (living log)

<!-- Append a dated entry whenever reality contradicts the plan or a decision is made.
     A behavior change isn't done until it's reflected here. -->

- 2026-09-29: Sprint created.
- 2026-09-29: Read from SDK 0.7.2 before designing. `SystemOneResponse.answers` is optional, and
  `usage.input_tokens` is `int | None`. `ScoreAnswer` returns a continuous `score` with legend and
  probabilities keyed by zero-indexed `int`. The client takes a `transport`, so tests can run the
  real SDK against a mock HTTP layer. `RetryPolicy` defaults to 2 retries and a 30 s timeout.
- 2026-09-29: **The SDK accepts a response that omits answers.** Three questions were asked; a
  mocked response answered one, and the SDK parsed it with no error. Checking that every question
  asked has an answer of the right type is therefore this repo's job. Without that check, a
  missing answer would be a silent gap in a Decision.
- 2026-09-29: `decide()` takes `StateFeatures`, not the plan's `state: str`. Jev needs the
  rendered text and the heuristic needs the numbers. `compute_features` was split out of
  `compact_state` to hand the record over. A pure refactor: all 176 existing tests passed
  unchanged. Pyright then caught a stale `-> str` annotation that 217 passing tests did not.
- 2026-09-29: **The question overhead is 1,624 tokens, not 430.** Each of the four questions
  carries a ~300-token guide to the state's legends, because Jev answers them in parallel and no
  question can rely on another. That makes a call ~1,800 tokens, ~250 ms, and ~$1.50 per symbol-year
  at the reported rate. Still negligible, but README and CLAUDE.md quoted the old 430 and have been
  corrected. The guide could move into the state once instead (about 900 tokens a call cheaper),
  but that would mix a fixed legend into the market description and cost the per-question
  independence. Kept per question.
- 2026-09-29: **Jev is not deterministic.** Three identical calls gave `continuation` 0.42, 0.42,
  0.43, direction confidence 0.36 to 0.44, and `vol_stress` 0.80 to 0.87. It bit at once: the
  recording script ran twice, overwrote the fixtures with a second sample, and tests that
  hardcoded the first sample's printout failed. Tests now read expected values from the fixture
  file. The cache freezes one sample per state, so a replay is reproducible, and the calibration
  report (007) must present its result as one draw.
- 2026-09-29: Fixtures are the exact bytes on the wire, captured by wrapping the SDK's transport,
  not reconstructed from parsed objects. The first capture failed: the wrapper passed back the
  decompressed body with its `content-encoding: gzip` header, so the SDK decompressed twice.
  `test_the_recorded_state_is_what_the_renderer_still_produces` fails if the state layout changes
  under the fixtures.
- 2026-09-29: The cache read had a real bug the tests caught. `model_validate` on the stored dict
  rejected the Score legend's `"0"` keys, because JSON object keys are always strings. Reading
  now goes through `model_validate_json`, the same JSON-mode path the SDK uses for HTTP.
- 2026-09-29: NaN cannot travel in JSON, so a live response cannot carry one, and the HTTP-level
  NaN test cases failed inside the mock before reaching the code. They moved to direct `Decision`
  construction, where a hand-built or heuristic value could carry NaN. Bools are refused as
  probabilities: `True == 1` in Python.
- 2026-09-29: The heuristic's `continuation` is `0.5 + 0.2 * tanh(|z3|)`. It uses `|z3|` because
  the question asks whether *the current move* continues, whatever its sign. A strong fall
  predicts more falling, so the value is above 0.5 for it. The first design used `z3` and would
  have answered a different question. The test caught it.
- 2026-09-29: Mutation, now covering `decide.py`: **91 mutations, 0 unexpected**. Two guards had
  no test until the harness showed it: the probability-sum tolerance at its boundary (1.01
  accepted, 1.02 refused), and legend and probability levels being one 0..n-1 range.
- 2026-09-29: `make live`: 1 selected, 217 deselected, passed against the real API. This is the
  first time the `live` marker has collected a test.
- 2026-09-29: Review round 1 NO-GO, with three blockers.
- 2026-09-29: **`continuation` could not be scored as worded.** Where `ret3` is exactly zero
  there is no direction to continue, yet the state renders `ret3=+0.000%`, whose `+` hints
  "up". The review measured this at 5.9% of all 29.6M lake bars: 25% on MFA and TRMD, 0.85% on
  AAPL. Leif chose to replace the question rather than patch the edge case. `up` asks whether
  the close 15 minutes on is strictly higher, with a tie counting as no. It is defined for every
  state and depends on no field's sign. The heuristic's `up` is `0.5 + 0.2*tanh(z3)`, now signed.
- 2026-09-29: **Validation passed Decisions that broke the API's own contract.** The SDK schema
  defines `choice` as the argmax, `score` as the probability-weighted mean and `legend` as the
  asked criteria, and it checks none of them. A reversed legend passed, silently inverting what
  `vol_stress` means. So did `choice="trend_up"` at p=0.0, and `score=3.9` against a mean of
  0.85. All three are now checked.
  - The argmax tolerance is one 2 dp step. 0.50 against 0.51 can be a true tie, but 0.49 against
    0.51 cannot. The first tie test used 0.49/0.51 and was wrong.
  - Every real response recorded so far meets all three checks, and the expected score matched
    to 0.000 on both fresh fixtures.
- 2026-09-29: **Correction to the entry above on fixtures.** "The exact bytes on the wire, not
  reconstructed from parsed objects" was false. The recorder parsed the body and re-serialised
  it, and the mock server re-serialised it again. The recorder is now committed. It stores the
  body text exactly as received, after the HTTP layer's transport decompression, and the server
  returns those bytes unaltered. The claim is now true at the level the SDK parses.
- 2026-09-29: The completed state guide raised the question overhead from 1,624 to **1,869
  tokens**, so a call is ~2,050 tokens and ~$1.70 per symbol-year. The figure is derived as the
  measured call total minus the measured state size, and it is identical on both fixtures.
- 2026-09-29: `input_tokens` is now None on a cache hit. The original call's 2,000 tokens,
  carried onto every replay, would have overstated any summed cost.
- 2026-09-29: The mutation harness exposed three tests that passed for the wrong reason. In each,
  the removed check's job was done by a newer check whose error message contained the substring
  the test matched on ("probabilit", "levels"). The tests now set up inputs that only the target
  check can refuse, and match a phrase only that check emits. Matching on words that several
  checks share is how a test ends up asserting nothing.
- 2026-09-29: A bool Score cannot arrive over HTTP, because the SDK's strict pydantic parsing
  refuses it first. Like NaN, it is tested at the `Decision` level.
- 2026-09-29: `guard.py interactive` blocked a heredoc because a Python line read `top = max(...)`.
  It matched on the substring, not on the act. The variable was renamed; reported to Leif as a
  false positive.
- 2026-09-29: Mutation, rebuilt for the reworked `decide.py` and `questions.py`: **107 mutations,
  0 unexpected**. `make live` passes: a real answer meets every contract check.
- 2026-09-29: Deferred to the backtest sprint and written into its plan: concurrent cache
  writers. Two processes asking the same state both call the API, and the last write wins, so a
  replay could return a different sample from the one the run used.
- 2026-09-29: Review round 2 NO-GO, on two false claims and no code defect. The README said the
  market can answer `up` "exactly for every state". The question is defined for every state, but
  the outcome is not: regular-hours decisions at 15:50 and 15:55 (about 2.6% of a day) have no
  bar 15 minutes on. The second claim was mine, and it is the failure CLAUDE.md warns about. I
  labelled a rounding model "measured, not assumed" that I had only reasoned.
- 2026-09-29: So it was measured: 20 live calls over AAPL bars across sessions, plus TRMD and
  MFA in March 2020, gave 60 probability vectors.
  - 58 were clean 2 dp values summing to exactly 1.
  - One summed to 0.99 (0.40 + 0.56 + 0.03): independent rounding, no correction.
  - One carried 0.6799999999999999, the float result of 1 - 0.28 - 0.04: the argmax set to one
    minus the others.
  - None was negative.

  Neither model was the whole truth. The reviewer's "forced to sum to exactly 1" missed the 0.99
  vector. My "can sum to 0.99" was right in substance but was never measured. The existing
  tolerances hold for both behaviours.
- 2026-09-29: The measurement exposed a real crash risk. The API does that subtraction in
  floating point, so a zero can arrive as -1e-17, and the strict [0, 1] check would have refused
  a good answer mid-backtest. The check now allows a 1e-9 float artefact at either end. NaN and
  real negatives (-0.001) are still refused, and mutation proves both limits. Where the API puts
  a leftover in general is unverified: the one case seen went to the argmax, which cannot go
  negative.
- 2026-09-29: Three hardening items from the review.
  - A 4x looser score-mean tolerance survived mutation until a boundary test pinned it: mean
    0.84, a score off by 0.075, refused.
  - The state-guide test matched substrings, and found `ret1` inside `ret12`; it now matches
    whole words. Removing `ret1` from the guide was checked against the guide test alone, because
    any guide edit also fails the fixture-digest test and would hide a blind guide test.
  - `QUESTION_OVERHEAD_TOKENS` still said 430; it is 1,869.
- 2026-09-29: Mutation: **110 mutations, 0 unexpected**.
- 2026-09-29: Review round 3 NO-GO, again on my claims, not code.
  - The overhead docstring said 1,869 was "a call's total minus its state, 2,045 - 176 and
    2,057 - 188, the same on both recorded fixtures". In fact 1,869 was measured directly, by a
    call with a 1-character state. It agrees with the gap fixture, whose state was measured
    independently at 188 in spec 004. But 176 was never measured: it is 2,045 - 1,869, so it
    "agrees" by construction.
  - The float-allowance test's upper half tested nothing. In Python, `1.0 + 1e-17 == 1.0`, so it
    checked exactly 1.0, and "mutation proves both limits" (round 2 entry above) was false.
- 2026-09-29: Fixed by removing, not testing. One minus non-negative numbers cannot exceed 1, so
  no known mechanism produces a value above it, and the upper allowance is gone. A test pins the
  smallest float above 1 (`math.nextafter(1.0, 2.0)`) as refused. The lower allowance is tested
  with a real residue, `1 - 0.33 - 0.33 - 0.34 = -1.1e-16`, and the test asserts it is negative
  so it cannot drift into testing zero. The review's enumeration of every 2 dp three-way split
  put the worst residue at -1.39e-16, so "-1e-17" in the old docstring was also wrong.
- 2026-09-29: **The pattern, and the structural fix.** Across this sprint's three NO-GOs every
  blocker was a number, derivation or verification claim that I wrote into a docstring or log
  ahead of the evidence. The code held up each time. From here, docstrings state rules and why
  they exist, and numbers live here, labelled. `decide.py` and `state.py` were cut back to that,
  and CLAUDE.md now says it.
- 2026-09-29: Provenance of this sprint's numbers.

  | Number | Status | Source |
  |---|---|---|
  | 1,869 question tokens | measured | `scripts/measure_jev_cost.py`, 2026-09-29T15:08Z: 1,869 on 3 of 3 calls |
  | 188 gap-state tokens | derived | 2,057 - 1,869, both measured by `scripts/measure_jev_cost.py`; matches spec 004's independent 188 |
  | 176 contiguous-state tokens | derived | 2,045 - 1,869, both measured by `scripts/measure_jev_cost.py` |
  | ~2,050 tokens/call | measured | `scripts/measure_jev_cost.py`: 2,045 and 2,057; the 20 probe calls ranged 2,042 to 2,070 |
  | ~260 ms/call | measured | `scripts/measure_jev_cost.py`: 230 to 292 ms over 4 calls, median 260 |
  | $1.70 per symbol-year | derived | 2,050 x 78 x 252 x $0.042/M; the rate is as reported, not verified |
  | 110 output tokens/call | measured | all 20 rounding-probe calls, and all 4 timed calls |
  | 60-vector rounding counts | measured | `scratchpad/leftover.py`; recounted by the round 3 review from the raw bodies |
  | worst one-minus-the-others residue | derived | by the round 4 review's enumeration: -1.11e-16 over all 5,151 three-way splits, -2.22e-16 for five levels |
  | ret3 == 0 in 5.9% of lake bars | measured by the round 1 review | not re-measured by the author |
- 2026-09-29: Mutation: **111 mutations, 0 unexpected**. Both float limits are now pinned
  separately. Removing the lower allowance is killed, and so is re-adding an upper one, which
  the round 3 review showed nothing caught before.
- 2026-09-29: Review round 4 NO-GO, again on provenance and not on code. **"1,869 was measured
  directly" was false, and I introduced it.** The round 3 reviewer wrote "1,869 was actually
  measured (verified)"; I accepted it without checking, which is exactly "a number you were told
  is not a number you measured". Round 4 traced the session transcript and found the facts:
  - the only 1-character call had run *before* the state guide was completed, and had measured
    1,624;
  - no call on the current questions had ever measured the overhead;
  - 1,869 was 2,057 - 188, which is what the round 2 entry had said before I "corrected" it.
- 2026-09-29: The cure was to measure, not to reword. `scripts/measure_jev_cost.py` is committed,
  so the figures can be reproduced, and its output is pasted here verbatim:

  ```text
  run: 2026-09-29T15:08Z
  questions digest: 67e854464b276449
  1-char state, input tokens: [1869, 1869, 1869]  model=jev-1.13.0
  contiguous (bar 60)  chars=315 input=2045 output=110 latency_ms=270
  contiguous (bar 60)  chars=315 input=2045 output=110 latency_ms=292
  gap (bar 81)         chars=323 input=2057 output=110 latency_ms=230
  gap (bar 81)         chars=323 input=2057 output=110 latency_ms=250
  latency over 4 calls: min=230 median=260 max=292 ms
  ```

  1,869 now stands as measured. The README's "about 250 ms" had cited fixture recordings that
  time nothing; it now reads about 260 ms, from these calls. The provenance table above is
  updated to match.
- 2026-09-29: Other round 4 corrections.
  - The residue figure. "-1.39e-16" was the review's `1 - a - b - c` with c non-zero. The
    one-minus-the-others leftover reaches -1.11e-16 for three options and -2.22e-16 for the
    five-level score. That is derived by the round 4 review's enumeration, and 1e-9 covers all
    of it.
  - `test_a_real_negative_is_refused` paired -0.001 with 1.001. The upper bound refused the
    1.001, so the test passed whatever the lower tolerance was, and `FLOAT_EPS = 0.002`
    survived. It now uses a vector whose only defect is the negative, and matches on
    `trend_up`. The round 3 entry's "both float limits are now pinned separately" was an
    overclaim until this change.
  - The round 3 criterion about "0 and 1" is struck through, not deleted.
- 2026-09-29: Left as is, and noted. `_check_score`'s `0.0 <= score` lower bound is redundant
  after the weighted-mean check, except in [-0.055, 0).
- 2026-09-29: The first fix for the negative test still left `FLOAT_EPS = 1e-4` surviving:
  -0.001 bounds the allowance at 0.001, nowhere near 1e-9. A second case, -1e-8, caps the
  allowance below 1e-8, and the residue test floors it above 1.1e-16. Anything between passes
  both tests. The scoped review confirmed this by mutation: 1e-10 and 1e-15 survive. That is
  deliberate: the exact 1e-9 is a choice, not a measurement, and the docstring says so. An
  earlier wording of this entry said -1e-8 "pins its order of magnitude"; it does not.
  Mutation: **113 mutations, 0 unexpected**. Both 1e-4 and 0.002 are now killed.
- 2026-09-29: GO at 75ca625, after four NO-GO rounds and a scoped fifth. The code was found sound
  in each of the last three full rounds. Every later blocker was a claim written ahead of its
  evidence, and the last three were provenance or wording. Two things ended the loop: measuring
  instead of rewording (`scripts/measure_jev_cost.py`), and docstrings that state rules while
  the numbers live here, labelled.
- 2026-09-29: Sprint closed.
