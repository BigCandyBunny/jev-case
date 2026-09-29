"""Turning a state into a Decision: one Jev call, or a deterministic stand-in.

A `Decision` is either fully valid or never exists. `Decision.__post_init__`
checks every answer against the question set, so a Jev response, a cached one
and a heuristic one all pass the same gate.

The rules, and why each exists. The measurements behind them are in
`specs/005-jev-client/spec.md`, each labelled as measured or derived:

- **Every asked question needs an answer, and nothing else may be answered.**
  The SDK accepts a response that omits answers.
- **The API's own invariants are checked,** because the SDK checks none of them:
  `choice` is the most likely option, a Score's `score` is the probability-
  weighted mean of its levels, and its `legend` is the criteria that were
  asked. A reordered legend would silently invert what a score means.
- **Probabilities may be off by 2 dp rounding and no more.** The API reports
  2 dp values, sometimes rounded independently and sometimes with one value
  set to one minus the others.
- **A float residue just below zero is not an error.** That subtraction is done
  in floating point, and can leave about -1e-16 where zero was meant.
- **The cache freezes one sample.** Jev is not deterministic, so a replay
  returns the answer that was cached, not a fresh draw.
- **Errors propagate.** Turning one into a neutral Decision would be the
  silent-success shape: a failure that reads like an answer. What an error
  means for a run is the backtest's decision, not this module's.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import tempfile
import time
from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import Any, Protocol, runtime_checkable

from typesafe_sdk import (
    Choice,
    ChoiceAnswer,
    Noul,
    NoulAnswer,
    Score,
    ScoreAnswer,
    SystemOneResponse,
    TypeSafeClient,
)

from jevcase.questions import (
    CHOICE_OPTIONS,
    QUESTIONS,
    SCORE_LEVELS,
    question_set_digest,
)
from jevcase.state import StateFeatures, render_state

DEFAULT_ROUTE = "jev-latest"
HEURISTIC_NAME = "heuristic-v1"


class MalformedResponseError(ValueError):
    """A response that is not a complete, valid set of answers."""


class CacheCorruptError(ValueError):
    """A cache entry that cannot be read. Not a miss: a broken cache."""


FLOAT_EPS = 1e-9
"""Float residue tolerated: just below zero in a range check, and as the snap
radius in `_exact`, where a value this close to 2 dp is read as that 2 dp value.

One minus other probabilities, done in floating point, can land at about -1e-16
where zero was meant. It cannot exceed 1, so nothing above 1 is tolerated. The
value 1e-9 is a choice, not a measurement: anything well above the residue and
well below a meaningful probability would do.
"""


def _unit(name: str, value: object) -> float:
    """A probability-like value in [0, 1], allowing a float residue just below 0.

    Bools are refused (True is not 1.0), and so is NaN, because the comparison
    is False for it.
    """
    if (
        isinstance(value, bool)
        or not isinstance(value, float | int)
        or not -FLOAT_EPS <= value <= 1.0
    ):
        raise MalformedResponseError(f"{name}={value!r} is not a probability in [0, 1]")
    return float(value)


def _sums_to_one(name: str, probabilities: Mapping[Any, float]) -> None:
    # Each value can be rounded to 2 dp independently, so each is off by at most
    # ROUNDING. Done in exact decimal arithmetic: a total exactly on the
    # tolerance (four options summing to 1.02) is accepted without float slack.
    tolerance = ROUNDING_EXACT * len(probabilities)
    total = sum((_exact(p) for p in probabilities.values()), Decimal(0))
    if abs(total - 1) > tolerance:
        raise MalformedResponseError(
            f"{name} probabilities sum to {total:.4f}, beyond rounding of 1"
        )


ROUNDING = 0.005
"""Half of one 2 dp step: the most rounding can move any single reported value."""

ROUNDING_EXACT = Decimal("0.005")
"""ROUNDING as an exact decimal, for the checks done in decimal arithmetic."""


TWO_DP = Decimal("0.01")


def _exact(value: float) -> Decimal:
    """The 2 dp decimal the API meant, as an exact Decimal.

    JSON floats arrive as Python floats, and repr() gives the shortest decimal
    that round-trips. The API reports 2 dp values, but sometimes with its own
    float residue, e.g. 0.6799999999999999, which is 1 - 0.28 - 0.04 in floating
    point. A value within FLOAT_EPS of a 2 dp value is snapped to it. The residue
    is allowed where it arises, per value, so a total's tolerance stays exact.
    """
    d = Decimal(repr(float(value)))
    snapped = d.quantize(TWO_DP)
    return snapped if abs(d - snapped) <= Decimal(repr(FLOAT_EPS)) else d


@dataclass(frozen=True)
class ChoiceResult:
    """One Choice answer: the pick, the full distribution, the confidence."""

    choice: str
    probabilities: Mapping[str, float]
    confidence: float


@dataclass(frozen=True)
class ScoreResult:
    """One Score answer, kept continuous.

    `score` is a position on the zero-indexed `legend`: 0.87 sits between level
    0 and level 1. Never index `legend` with it, because rounding or truncating
    reports a level the model did not give.
    """

    score: float
    probabilities: tuple[float, ...]
    confidence: float
    legend: tuple[str, ...]


@dataclass(frozen=True)
class Decision:
    """Four validated answers about one state, and where they came from.

    `input_tokens` and `latency_ms` are None when not measured: a cached answer
    has no latency, and a heuristic uses no tokens. Neither is ever zero for
    that reason.
    """

    regime: ChoiceResult
    direction: ChoiceResult
    up: float
    big_move: float
    vol_stress: ScoreResult
    model: str
    input_tokens: int | None
    latency_ms: float | None
    cached: bool

    def __post_init__(self) -> None:
        for name in sorted(CHOICE_OPTIONS):
            _check_choice(name, getattr(self, name))
        _unit("up", self.up)
        _unit("big_move", self.big_move)
        _check_score("vol_stress", self.vol_stress)


def _check_choice(name: str, r: ChoiceResult) -> None:
    options = CHOICE_OPTIONS[name]
    if r.choice not in options:
        raise MalformedResponseError(
            f"{name} choice {r.choice!r} is not one of {sorted(options)}"
        )
    if set(r.probabilities) != options:
        raise MalformedResponseError(
            f"{name} probabilities cover {sorted(r.probabilities)}, "
            f"not the options {sorted(options)}"
        )
    for option, p in r.probabilities.items():
        _unit(f"{name} probability for {option}", p)
    _sums_to_one(name, r.probabilities)
    # Two options within one rounding step of each other are a tie at 2 dp.
    best = max(r.probabilities.values())
    if r.probabilities[r.choice] < best - 2 * ROUNDING - 1e-9:
        raise MalformedResponseError(
            f"{name} choice {r.choice!r} has p={r.probabilities[r.choice]}, but the "
            f"most likely option has p={best}; the API defines choice as the argmax"
        )
    _unit(f"{name} confidence", r.confidence)


def _check_score(name: str, r: ScoreResult) -> None:
    levels = SCORE_LEVELS[name]
    if len(r.legend) != levels or len(r.probabilities) != levels:
        raise MalformedResponseError(
            f"{name} has {len(r.legend)} legend levels and {len(r.probabilities)} "
            f"probabilities, but the question defines {levels} levels"
        )
    if isinstance(r.score, bool) or not (
        isinstance(r.score, float | int) and 0.0 <= r.score <= levels - 1
    ):
        raise MalformedResponseError(
            f"{name} score {r.score!r} is outside its legend, 0..{levels - 1}"
        )
    for i, p in enumerate(r.probabilities):
        _unit(f"{name} probability for level {i}", p)
    _sums_to_one(name, dict(enumerate(r.probabilities)))
    # Level i's probability can be off by ROUNDING, moving the mean by i times
    # that; the score itself is rounded too.
    mean = sum((i * _exact(p) for i, p in enumerate(r.probabilities)), Decimal(0))
    tolerance = ROUNDING_EXACT * sum(range(levels)) + ROUNDING_EXACT
    if abs(_exact(r.score) - mean) > tolerance:
        raise MalformedResponseError(
            f"{name} score {r.score} is not the probability-weighted mean of its "
            f"levels ({mean:.3f}, tolerance {tolerance:.3f})"
        )
    _unit(f"{name} confidence", r.confidence)


def _answer(response: SystemOneResponse, name: str, kind: type) -> Any:
    answers = response.answers or {}
    if name not in answers:
        raise MalformedResponseError(f"the response has no answer for {name}")
    answer = answers[name]
    if not isinstance(answer, kind):
        raise MalformedResponseError(
            f"{name} was answered as {type(answer).__name__}, not {kind.__name__}"
        )
    return answer


def parse_response(
    response: SystemOneResponse,
    *,
    questions: Mapping[str, Choice | Noul | Score] = QUESTIONS,
    latency_ms: float | None,
    input_tokens: int | None,
    cached: bool,
) -> Decision:
    """Map a Jev response to a `Decision`, refusing anything incomplete.

    `questions` is what was asked. Answers to anything else are refused, and the
    Score legend must be the criteria that were actually sent.

    Raises:
        MalformedResponseError: an answer is missing, unasked, of the wrong
            type, carries a legend that is not the asked criteria, or fails any
            check in `Decision`.

    Author: Leif Naess
    """
    unasked = sorted(set(response.answers or {}) - set(questions))
    if unasked:
        raise MalformedResponseError(
            f"the response answers questions not asked: {unasked}"
        )
    regime: ChoiceAnswer = _answer(response, "regime", ChoiceAnswer)
    direction: ChoiceAnswer = _answer(response, "direction", ChoiceAnswer)
    noul: NoulAnswer = _answer(response, "up", NoulAnswer)
    big: NoulAnswer = _answer(response, "big_move", NoulAnswer)
    score: ScoreAnswer = _answer(response, "vol_stress", ScoreAnswer)

    levels = sorted(score.legend)
    if levels != sorted(score.probabilities) or levels != list(range(len(levels))):
        raise MalformedResponseError(
            f"vol_stress legend levels {levels} and probability levels "
            f"{sorted(score.probabilities)} are not the same 0..n-1 range"
        )
    asked = questions["vol_stress"]
    if isinstance(asked, Score):
        criteria = [str(c) for c in asked.criteria]
        legend = [str(score.legend[i]) for i in levels]
        if legend != criteria:
            raise MalformedResponseError(
                f"vol_stress legend {legend} is not the criteria that were asked, "
                f"{criteria}; a reordered legend inverts what the score means"
            )

    return Decision(
        regime=ChoiceResult(
            regime.choice, dict(regime.probabilities), regime.confidence
        ),
        direction=ChoiceResult(
            direction.choice, dict(direction.probabilities), direction.confidence
        ),
        up=noul.noul,
        big_move=big.noul,
        vol_stress=ScoreResult(
            score=score.score,
            probabilities=tuple(score.probabilities[i] for i in levels),
            confidence=score.confidence,
            legend=tuple(str(score.legend[i]) for i in levels),
        ),
        model=response.model,
        input_tokens=input_tokens,
        latency_ms=latency_ms,
        cached=cached,
    )


@runtime_checkable
class DecisionModel(Protocol):
    """Anything that turns a state into a `Decision`."""

    def decide(self, features: StateFeatures) -> Decision: ...


class ResponseCache:
    """Raw Jev responses on disk, keyed by exactly what was asked.

    The key covers the rendered state, the exact question definitions and the
    model route, so changing any of them is a miss, and a cached answer can
    never answer a different question. The stored response is re-validated on
    every read, so an entry written under older checks is held to the current
    ones.
    """

    def __init__(self, directory: Path) -> None:
        self.directory = directory

    @staticmethod
    def key(
        state: str, questions: Mapping[str, Choice | Noul | Score], route: str
    ) -> str:
        """Author: Leif Naess"""
        material = json.dumps(
            {
                "state": state,
                "questions": question_set_digest(questions),
                "route": route,
            },
            sort_keys=True,
        )
        return hashlib.sha256(material.encode()).hexdigest()

    def get(self, key: str) -> SystemOneResponse | None:
        """The stored response, or None when there is no entry.

        Raises:
            CacheCorruptError: an entry exists but cannot be read.

        Author: Leif Naess
        """
        path = self.directory / f"{key}.json"
        if not path.exists():
            return None  # silent-ok: no entry is exactly what a cache miss means
        try:
            stored = json.loads(path.read_text())
            # JSON-mode validation, as the SDK parses HTTP: JSON object keys are
            # strings, and the Score legend's int keys only survive that way.
            return SystemOneResponse.model_validate_json(json.dumps(stored["response"]))
        except (ValueError, KeyError, TypeError) as exc:
            raise CacheCorruptError(f"cache entry {path} is unreadable: {exc}") from exc

    def put(self, key: str, response: SystemOneResponse) -> None:
        """Write atomically, so a crash mid-write leaves no half-written entry.

        Author: Leif Naess
        """
        self.directory.mkdir(parents=True, exist_ok=True)
        body = json.dumps({"response": response.model_dump(mode="json")}, indent=1)
        fd, tmp = tempfile.mkstemp(dir=self.directory, prefix=".tmp-", suffix=".part")
        try:
            with os.fdopen(fd, "w") as fh:
                fh.write(body)
            os.replace(tmp, self.directory / f"{key}.json")
        except BaseException:
            Path(tmp).unlink(missing_ok=True)
            raise


class JevModel:
    """Asks Jev every question about a state in one `system_one` call."""

    def __init__(
        self,
        client: TypeSafeClient,
        *,
        cache: ResponseCache | None = None,
        questions: Mapping[str, Choice | Noul | Score] = QUESTIONS,
        route: str = DEFAULT_ROUTE,
    ) -> None:
        self.client = client
        self.cache = cache
        self.questions = questions
        self.route = route

    def decide(self, features: StateFeatures) -> Decision:
        """Author: Leif Naess"""
        state = render_state(features)
        key = ResponseCache.key(state, self.questions, self.route)

        if self.cache is not None:
            hit = self.cache.get(key)
            if hit is not None:
                # No call was made, so nothing was spent and nothing was timed.
                return parse_response(
                    hit,
                    questions=self.questions,
                    latency_ms=None,
                    input_tokens=None,
                    cached=True,
                )

        started = time.perf_counter()
        response = self.client.system_one(
            model=self.route, state=state, questions=dict(self.questions)
        )
        latency_ms = (time.perf_counter() - started) * 1000.0

        # Validate before caching: a malformed response, once stored, would fail
        # every replay the same way, forever.
        decision = parse_response(
            response,
            questions=self.questions,
            latency_ms=latency_ms,
            input_tokens=response.usage.input_tokens,
            cached=False,
        )
        if self.cache is not None:
            self.cache.put(key, response)
        return decision


def _one_hot(options: frozenset[str], pick: str) -> dict[str, float]:
    return {o: 1.0 if o == pick else 0.0 for o in sorted(options)}


class HeuristicModel:
    """A deterministic momentum baseline and offline stand-in. Not a strategy.

    `up` and `big_move` are meant for the calibration comparison; `big_move`
    leans the way the spec 006 signal check found (more likely in the last hour
    and on high volume z), unfitted. It reads the last three
    bars' move in volatility units and assumes some persistence,
    `0.5 + 0.2 * tanh(z3)`: a strong rise predicts a higher close, a strong fall
    a lower one, and no move predicts nothing. The Choice answers are one-hot and
    the Score is an rvol threshold. They exist so the Decision is complete.
    """

    VOL_LEVELS_BPS = (5.0, 10.0, 20.0, 40.0)
    """rvol20 thresholds, in basis points, for vol_stress levels 1 to 4."""

    LAST_HOUR_MIN = 330
    """session_min from which a decision is in the last hour of the session."""

    def decide(self, features: StateFeatures) -> Decision:
        """Author: Leif Naess"""
        f = features
        z3 = f.ret3 / (f.rvol * math.sqrt(3)) if f.rvol > 0 else 0.0
        z12 = f.ret12 / (f.rvol * math.sqrt(12)) if f.rvol > 0 else 0.0

        regime = "trend_up" if z12 > 1 else "trend_down" if z12 < -1 else "chop"
        direction = "long" if z3 > 1 else "short" if z3 < -1 else "flat"
        level = sum(f.rvol * 1e4 >= t for t in self.VOL_LEVELS_BPS)
        vol_question = QUESTIONS["vol_stress"]
        assert isinstance(vol_question, Score)
        legend = tuple(str(c) for c in vol_question.criteria)

        return Decision(
            regime=ChoiceResult(
                regime, _one_hot(CHOICE_OPTIONS["regime"], regime), 1.0
            ),
            direction=ChoiceResult(
                direction, _one_hot(CHOICE_OPTIONS["direction"], direction), 1.0
            ),
            up=0.5 + 0.2 * math.tanh(z3),
            big_move=0.30
            + 0.08 * math.tanh(f.volz / 2)
            + (0.08 if f.session_min >= self.LAST_HOUR_MIN else 0.0),
            vol_stress=ScoreResult(
                score=float(level),
                probabilities=tuple(
                    1.0 if i == level else 0.0 for i in range(len(legend))
                ),
                confidence=1.0,
                legend=legend,
            ),
            model=HEURISTIC_NAME,
            input_tokens=None,
            latency_ms=None,
            cached=False,
        )
