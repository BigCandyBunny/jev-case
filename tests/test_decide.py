"""The Jev client: one call, typed answers to every question, validated or refused.

Offline tests run the real SDK against recorded live responses
(tests/fixtures/jev_response_*.json, from scripts/record_jev_fixtures.py). Each
fixture stores the response body exactly as received, after transport
decompression, and the mock server returns those bytes unaltered through the
SDK's `transport=` hook. The SDK therefore parses what the API actually sent,
and these tests check its real behaviour rather than an assumption about it.
"""

from __future__ import annotations

import copy
import dataclasses
import json
import math
from pathlib import Path
from typing import Any

import httpx2
import hypothesis.strategies as st
import pytest
from hypothesis import example, given, settings
from typesafe_sdk import RetryPolicy, Score, TypeSafeClient, TypeSafeError

from jevcase.bars import load_bars
from jevcase.decide import (
    CacheCorruptError,
    Decision,
    DecisionModel,
    HeuristicModel,
    JevModel,
    MalformedResponseError,
    ResponseCache,
)
from jevcase.questions import QUESTIONS, STATE_GUIDE, question_set_digest
from jevcase.state import (
    WORST_CASE,
    Position,
    StateFeatures,
    compute_features,
    render_state,
)

FIXTURES = Path(__file__).parent / "fixtures"
BARS = FIXTURES / "AAPL_min5_sample.parquet"
CONTIGUOUS, GAP = "jev_response_contiguous.json", "jev_response_gap.json"
VOL_CRITERIA = [str(c) for c in QUESTIONS["vol_stress"].criteria]  # type: ignore[union-attr]


def fixture(name: str = CONTIGUOUS) -> dict[str, Any]:
    return json.loads((FIXTURES / name).read_text())


def response(name: str = CONTIGUOUS) -> dict[str, Any]:
    """The recorded response body, parsed — for reading expected values."""
    return json.loads(fixture(name)["response_body"])


def features_at(i: int) -> StateFeatures:
    """The features behind the recorded state: the same bar the recorder used."""
    bars = load_bars(BARS)
    return compute_features(bars, bars["timestamp"].iloc[i], Position(), symbol="AAPL")


class Server:
    """A mock Jev endpoint. By default it serves the recorded body byte for byte;
    given a dict it serves that instead. It records every request it receives."""

    def __init__(self, body: dict[str, Any] | None = None, status: int = 200) -> None:
        self.content = (
            fixture()["response_body"].encode()
            if body is None
            else json.dumps(body).encode()
        )
        self.status = status
        self.requests: list[dict[str, Any]] = []

    def __call__(self, request: httpx2.Request) -> httpx2.Response:
        self.requests.append(json.loads(request.content))
        return httpx2.Response(
            self.status,
            content=self.content,
            headers={"content-type": "application/json"},
        )

    def client(self) -> TypeSafeClient:
        return TypeSafeClient(
            api_key="test-key",
            transport=httpx2.MockTransport(self),
            retry=RetryPolicy(max_retries=0),
        )


def answers_with(**changes: Any) -> dict[str, Any]:
    """The recorded response with some answers replaced (None removes one)."""
    body = copy.deepcopy(response())
    for name, value in changes.items():
        if value is None:
            del body["answers"][name]
        else:
            body["answers"][name] = value
    return body


def decide_with(**changes: Any) -> Decision:
    return JevModel(Server(answers_with(**changes)).client()).decide(features_at(60))


# --------------------------------------------------------------------------- #
# The fixtures, and the questions they were recorded against
# --------------------------------------------------------------------------- #


def test_fixtures_were_recorded_against_the_current_questions() -> None:
    """Change a question and the fixtures answer an old one. Re-record."""
    for name in (CONTIGUOUS, GAP):
        assert fixture(name)["_question_set_digest"] == question_set_digest(QUESTIONS)


def test_the_recorded_state_is_what_the_renderer_still_produces() -> None:
    """Change the state layout and the fixtures describe no real call. Re-record."""
    for name, i in [(CONTIGUOUS, 60), (GAP, 81)]:
        assert fixture(name)["state"] == render_state(features_at(i))


def test_the_server_returns_the_recorded_bytes_unaltered() -> None:
    server = Server()
    raw = server(httpx2.Request("POST", "https://x", content=b"{}")).content
    assert raw == fixture()["response_body"].encode()


# --------------------------------------------------------------------------- #
# The questions
# --------------------------------------------------------------------------- #


def _asked(name: str) -> str:
    """The question-specific instruction: what follows the shared guide."""
    instructions = QUESTIONS[name].instructions
    assert isinstance(instructions, list) and instructions[0] == STATE_GUIDE
    return str(instructions[-1])


def test_up_is_defined_for_every_state() -> None:
    """`continuation` asked whether the move in ret3's direction continues. ret3
    is exactly zero in 5.9% of lake bars, where that has no answer. `up` asks
    whether the close 15 minutes on is strictly higher: defined everywhere, a
    tie is no, and it depends on no state field's sign."""
    assert "continuation" not in QUESTIONS
    asked = _asked("up")
    assert "15 minutes" in asked and "ret3" not in asked
    criteria = json.dumps(QUESTIONS["up"].model_dump(mode="json")["criteria"])
    assert "strictly higher" in criteria and "equal to or lower" in criteria


def test_the_big_move_wording_states_the_outcomes_threshold() -> None:
    """The threshold Jev is told must be the one `big_move_outcome` scores. The
    wording is built from BIG_MOVE_K, and this holds it there."""
    from jevcase.outcomes import BIG_MOVE_K

    asked = _asked("big_move")
    assert f"more than {BIG_MOVE_K:g} times rvol20" in asked
    assert "15 minutes" in asked and "up or down" in asked
    criteria = QUESTIONS["big_move"].model_dump(mode="json")["criteria"]
    assert f"{BIG_MOVE_K:g} times rvol20" in criteria["true"]
    assert f"{BIG_MOVE_K:g} times rvol20 or less" in criteria["false"]


def test_up_and_big_move_compare_the_same_two_closes() -> None:
    """Both outcomes compare the close 15 minutes on with the newest close;
    both questions must say so in the same words."""
    anchor = "the close of the bar ending 15 minutes after the decision"
    for name in ("up", "big_move"):
        assert anchor in _asked(name).replace("Compare the close", "the close"), name


def test_every_question_carries_the_state_guide() -> None:
    """Jev answers in parallel, so no question can lean on another's guide."""
    for name in QUESTIONS:
        _asked(name)


def test_the_state_guide_explains_every_rendered_field() -> None:
    """Every `name=` or `name[...]=` in the widest render must be explained. A
    new field added to the state without a guide entry fails here."""
    import re

    fields = set(re.findall(r"([a-z_0-9]+)(?:\[[^\]]*\])?=", render_state(WORST_CASE)))
    # Whole words: a substring test found `ret1` inside `ret12`, so removing
    # ret1 from the guide still passed.
    missing = sorted(f for f in fields if not re.search(rf"\b{f}\b", STATE_GUIDE))
    assert not missing, f"STATE_GUIDE does not explain: {missing}"


def test_the_digest_sees_option_order_but_not_question_order() -> None:
    """Choice options go on the wire in order, so reordering them is a different
    question. Building the same questions in another order is not."""
    regime = QUESTIONS["regime"]
    reordered = regime.model_copy(
        update={"criteria": dict(reversed(list(regime.criteria.items())))}  # type: ignore[union-attr]
    )
    assert question_set_digest(
        {**QUESTIONS, "regime": reordered}
    ) != question_set_digest(QUESTIONS)
    shuffled = dict(reversed(list(QUESTIONS.items())))
    assert question_set_digest(shuffled) == question_set_digest(QUESTIONS)


# --------------------------------------------------------------------------- #
# The happy path, against a real recorded response
# --------------------------------------------------------------------------- #


def test_a_recorded_response_becomes_a_decision() -> None:
    """Expected values come from the fixture. Jev is not deterministic, so a
    re-recording is a new sample and nothing here may hardcode one."""
    raw = response()
    a = raw["answers"]
    d = JevModel(Server().client()).decide(features_at(60))
    assert d.regime.choice == a["regime"]["choice"]
    assert dict(d.regime.probabilities) == a["regime"]["probabilities"]
    assert d.regime.confidence == a["regime"]["confidence"]
    assert d.direction.choice == a["direction"]["choice"]
    assert dict(d.direction.probabilities) == a["direction"]["probabilities"]
    assert d.up == a["up"]["noul"]
    assert d.big_move == a["big_move"]["noul"]
    assert d.model == raw["model"] == "jev-1.13.0"
    assert d.input_tokens == raw["usage"]["input_tokens"]
    assert d.cached is False
    assert d.latency_ms is not None and d.latency_ms >= 0


def test_the_score_stays_continuous_against_its_zero_indexed_legend() -> None:
    """The recorded score sits between two levels. Indexing the legend with it,
    or rounding it, would report a level the model did not give."""
    raw = response()["answers"]["vol_stress"]
    d = JevModel(Server().client()).decide(features_at(60))
    assert d.vol_stress.score == raw["score"]
    assert d.vol_stress.score != round(d.vol_stress.score)
    assert list(d.vol_stress.legend) == VOL_CRITERIA
    assert d.vol_stress.probabilities == tuple(
        raw["probabilities"][str(i)] for i in range(5)
    )


def test_all_five_questions_go_in_one_call_with_the_rendered_state() -> None:
    server = Server()
    features = features_at(60)
    JevModel(server.client()).decide(features)
    assert len(server.requests) == 1
    sent = server.requests[0]
    assert sent["model"] == "jev-latest"
    assert sent["state"] == render_state(features)
    assert {k: v["type"] for k, v in sent["questions"].items()} == {
        "regime": "choice",
        "direction": "choice",
        "up": "noul",
        "big_move": "noul",
        "vol_stress": "score",
    }


# --------------------------------------------------------------------------- #
# A response is a Decision or an error — never partially one
# --------------------------------------------------------------------------- #


def test_a_missing_big_move_answer_is_refused() -> None:
    with pytest.raises(MalformedResponseError, match="big_move"):
        decide_with(big_move=None)


@pytest.mark.parametrize("noul", [-0.01, 1.01])
def test_a_big_move_outside_zero_one_is_refused(noul: float) -> None:
    with pytest.raises(MalformedResponseError, match="big_move"):
        decide_with(big_move={"type": "noul", "noul": noul})


def test_a_missing_answer_is_refused() -> None:
    """The SDK itself accepts this: questions asked, one not answered."""
    with pytest.raises(MalformedResponseError, match="up"):
        decide_with(up=None)


def test_an_empty_answer_set_is_refused() -> None:
    body = copy.deepcopy(response())
    body["answers"] = {}
    with pytest.raises(MalformedResponseError, match="no answer"):
        JevModel(Server(body).client()).decide(features_at(60))


def test_an_answer_to_a_question_not_asked_is_refused() -> None:
    """An extra answer means the response is not to this request."""
    with pytest.raises(MalformedResponseError, match="not asked"):
        decide_with(surprise={"type": "noul", "noul": 0.5})


def test_an_answer_of_the_wrong_type_is_refused() -> None:
    with pytest.raises(MalformedResponseError, match="regime"):
        decide_with(regime={"type": "noul", "noul": 0.5})


def _choice(
    choice: str, probs: dict[str, float], confidence: float = 0.5
) -> dict[str, Any]:
    return {
        "type": "choice",
        "choice": choice,
        "confidence": confidence,
        "probabilities": probs,
    }


@pytest.mark.parametrize(
    ("answer", "why"),
    [
        (
            _choice("sideways", {"trend_up": 0.3, "trend_down": 0.3, "chop": 0.4}),
            "choice",
        ),
        (_choice("chop", {"trend_up": 0.5, "chop": 0.5}), "probabilities"),
        (
            _choice(
                "chop", {"trend_up": 0.3, "trend_down": 0.3, "chop": 0.4, "x": 0.0}
            ),
            "probabilities",
        ),
        (
            _choice("chop", {"trend_up": -0.1, "trend_down": 0.5, "chop": 0.6}),
            "probabilit",
        ),
        (_choice("chop", {"trend_up": 0.1, "trend_down": 0.1, "chop": 0.1}), "sum"),
        (
            _choice("chop", {"trend_up": 0.3, "trend_down": 0.3, "chop": 0.4}, 1.2),
            "confidence",
        ),
    ],
)
def test_a_malformed_choice_is_refused(answer: dict[str, Any], why: str) -> None:
    with pytest.raises(MalformedResponseError, match=why):
        decide_with(regime=answer)


def test_a_choice_that_is_not_the_most_likely_option_is_refused() -> None:
    """The API's schema defines `choice` as the highest-probability option. A
    pick with p=0.0 while another has 0.76 is a contradiction, not an answer."""
    answer = _choice("trend_up", {"trend_up": 0.0, "trend_down": 0.76, "chop": 0.24})
    with pytest.raises(MalformedResponseError, match="most likely"):
        decide_with(regime=answer)


def test_a_tie_at_the_top_within_rounding_is_accepted() -> None:
    """A one-step gap can hide a tie. The API sometimes sets the argmax to one
    minus the others (seen live: 0.6799999999999999 = 1 - 0.28 - 0.04), which can
    move it by a step. Two steps it cannot, which the next test pins."""
    answer = _choice("chop", {"trend_up": 0.0, "trend_down": 0.51, "chop": 0.50})
    assert decide_with(regime=answer).regime.choice == "chop"


def test_a_gap_of_two_steps_is_not_a_tie() -> None:
    """Reported 0.49 and 0.51 are at most 0.495 and at least 0.505 before
    rounding, so they cannot be equal. Picking the lower one is refused."""
    answer = _choice("chop", {"trend_up": 0.0, "trend_down": 0.51, "chop": 0.49})
    with pytest.raises(MalformedResponseError, match="most likely"):
        decide_with(regime=answer)


def test_a_float_residue_just_below_zero_is_tolerated() -> None:
    """The API computes some probabilities as one minus the others in floating
    point (seen live: 0.6799999999999999 = 1 - 0.28 - 0.04). Where zero was
    meant, that leftover can land just below it: down to -1.11e-16 for three
    options and -2.22e-16 for five (derived by enumeration, spec 005 log).
    Refusing it would crash a backtest on a good answer."""
    residue = 1.0 - 0.33 - 0.33 - 0.34
    assert residue < 0  # the case this test exists for, not a hypothetical
    answer = _choice("chop", {"trend_up": residue, "trend_down": 0.33, "chop": 0.67})
    assert decide_with(regime=answer).regime.choice == "chop"


@pytest.mark.parametrize("negative", [-0.001, -1e-8])
def test_a_real_negative_is_refused(negative: float) -> None:
    """The negative is the vector's only defect: it sums within rounding and its
    choice is the argmax. An earlier version paired it with 1.001, which the
    upper bound refused, so the test passed whatever the lower tolerance was.

    -1e-8 caps the allowance below 1e-8; the residue test floors it above
    1.1e-16. Anything in between passes both, and that is deliberate: the exact
    1e-9 is a choice, not a measurement."""
    answer = _choice("chop", {"trend_up": negative, "trend_down": 0.0, "chop": 1.0})
    with pytest.raises(MalformedResponseError, match="trend_up"):
        decide_with(regime=answer)


def test_nothing_above_one_is_tolerated() -> None:
    """One minus non-negative numbers cannot exceed 1, so no known mechanism
    produces a value above it, and none is allowed. 1.0000000000000002 is the
    smallest float above 1: an earlier version of this test used 1.0 + 1e-17,
    which Python rounds to exactly 1.0, so it tested nothing."""
    above = math.nextafter(1.0, 2.0)
    assert above > 1.0
    with pytest.raises(MalformedResponseError, match="up"):
        decide_with(up={"type": "noul", "noul": above})


def test_a_float_residue_on_the_sum_boundary_is_tolerated() -> None:
    """A constructed input that pins the snap's contract. The residue seen live
    puts a total at 1 plus or minus one ulp, far from the boundary. But if a
    value carries float noise within 1e-9 of 2 dp, it is read as that 2 dp
    value, so a total exactly on the boundary stays exactly on it."""
    from jevcase.decide import _sums_to_one

    _sums_to_one("x", {"a": 0.26, "b": 0.26, "c": 0.25, "d": 0.25000000000000006})


def test_a_value_just_outside_the_snap_radius_is_not_snapped() -> None:
    """Pins the radius. 2e-9 past a 2 dp value is not float noise at 1e-9, so
    the total stays past the boundary and is refused. A snap widened to 0.004
    passed the whole suite until this test."""
    from jevcase.decide import _sums_to_one

    with pytest.raises(MalformedResponseError, match="sum"):
        _sums_to_one("x", {"a": 0.26, "b": 0.26, "c": 0.25, "d": 0.250000002})


def test_rounding_in_the_probabilities_is_tolerated() -> None:
    """Probabilities arrive rounded to 2 dp: three options can sum to 1.01."""
    answer = _choice("chop", {"trend_up": 0.33, "trend_down": 0.33, "chop": 0.35})
    assert decide_with(regime=answer).regime.choice == "chop"


def test_a_sum_just_past_rounding_is_refused() -> None:
    """Three options rounded to 2 dp can be off by 0.015 in total, no more."""
    answer = _choice("chop", {"trend_up": 0.34, "trend_down": 0.34, "chop": 0.34})
    with pytest.raises(MalformedResponseError, match="sum"):
        decide_with(regime=answer)


@pytest.mark.parametrize("noul", [-0.01, 1.01])
def test_a_noul_outside_zero_one_is_refused(noul: float) -> None:
    with pytest.raises(MalformedResponseError, match="up"):
        decide_with(up={"type": "noul", "noul": noul})


def _score(
    score: float,
    probs: list[float] | None = None,
    *,
    legend: list[str] | None = None,
    confidence: float = 0.5,
) -> dict[str, Any]:
    """A Score answer carrying the real legend unless one is given, so each test
    reaches the check it is aimed at instead of failing on the legend."""
    legend = VOL_CRITERIA if legend is None else legend
    probs = [1.0 / len(legend)] * len(legend) if probs is None else probs
    return {
        "type": "score",
        "score": score,
        "confidence": confidence,
        "legend": {str(i): text for i, text in enumerate(legend)},
        "probabilities": {str(i): p for i, p in enumerate(probs)},
    }


@pytest.mark.parametrize(
    ("answer", "why"),
    [
        (_score(4.2, [0, 0, 0, 0, 1.0]), "score"),
        (_score(-0.1, [1.0, 0, 0, 0, 0]), "score"),
        (_score(2.0, confidence=1.5), "confidence"),
        (_score(2.4, [-0.1, 0.1, 0.8, 0.1, 0.1]), "probability for level 0"),
        (_score(4.0, [0.4, 0.4, 0.4, 0.4, 0.4]), "sum"),
    ],
)
def test_a_malformed_score_is_refused(answer: dict[str, Any], why: str) -> None:
    with pytest.raises(MalformedResponseError, match=why):
        decide_with(vol_stress=answer)


def test_a_score_with_the_wrong_number_of_levels_is_refused() -> None:
    """Over HTTP the legend-equals-criteria check catches this first, so the
    level count is what guards a hand-built or heuristic Decision."""
    good = JevModel(Server().client()).decide(features_at(60))
    four = dataclasses.replace(
        good.vol_stress,
        score=1.5,  # the true mean, so only the level count can object
        probabilities=(0.25, 0.25, 0.25, 0.25),
        legend=good.vol_stress.legend[:4],
    )
    with pytest.raises(MalformedResponseError, match="question defines"):
        dataclasses.replace(good, vol_stress=four)


def test_a_score_off_its_own_distribution_is_refused() -> None:
    """The API defines `score` as the probability-weighted average of the
    levels. 3.9 against a distribution whose mean is 0.84 is not a score."""
    answer = _score(3.9, [0.30, 0.58, 0.10, 0.02, 0.0])
    with pytest.raises(MalformedResponseError, match="weighted"):
        decide_with(vol_stress=answer)


def test_a_score_within_rounding_of_its_distribution_is_accepted() -> None:
    """Each probability is rounded to 2 dp: the mean can drift by up to 0.055."""
    answer = _score(0.89, [0.30, 0.58, 0.10, 0.02, 0.0])  # mean 0.84
    assert decide_with(vol_stress=answer).vol_stress.score == 0.89


def test_a_score_just_past_rounding_of_its_mean_is_refused() -> None:
    """The tolerance is 0.055 for five levels. Without this boundary a tolerance
    four times looser survived mutation."""
    answer = _score(0.915, [0.30, 0.58, 0.10, 0.02, 0.0])  # mean 0.84, off by 0.075
    with pytest.raises(MalformedResponseError, match="weighted"):
        decide_with(vol_stress=answer)


def test_a_legend_that_is_not_the_asked_criteria_is_refused() -> None:
    """A reversed legend passed before: level 0 read "extreme", which silently
    inverts what the score means to anything that reads the criteria."""
    answer = _score(0.9, [0.30, 0.58, 0.10, 0.02, 0.0], legend=VOL_CRITERIA[::-1])
    with pytest.raises(MalformedResponseError, match="legend"):
        decide_with(vol_stress=answer)


def test_the_legend_is_checked_against_the_questions_actually_asked() -> None:
    vol = QUESTIONS["vol_stress"]
    assert isinstance(vol, Score)
    reworded = vol.model_copy(update={"criteria": ["a", "b", "c", "d", "e"]})
    questions = {**QUESTIONS, "vol_stress": reworded}
    with pytest.raises(MalformedResponseError, match="legend"):
        JevModel(Server().client(), questions=questions).decide(features_at(60))


@pytest.mark.parametrize(
    ("legend_keys", "prob_keys"),
    [
        (range(5), range(4)),  # a probability missing for level 4
        (range(1, 6), range(1, 6)),  # one-indexed: the score would be read off by one
    ],
)
def test_legend_and_probability_levels_must_be_the_same_zero_based_range(
    legend_keys: range, prob_keys: range
) -> None:
    """Without this, a missing level crashes with a bare KeyError, and a
    one-indexed legend is silently read as zero-indexed."""
    answer = {
        "type": "score",
        "score": 2.0,
        "confidence": 0.5,
        "legend": {str(i): f"level {i}" for i in legend_keys},
        "probabilities": {str(i): 1.0 / len(prob_keys) for i in prob_keys},
    }
    with pytest.raises(MalformedResponseError, match="levels"):
        decide_with(vol_stress=answer)


def test_nan_is_refused_where_it_could_arrive() -> None:
    """JSON cannot carry NaN, so a live response cannot either. A hand-built or
    heuristic Decision can, and the same checks refuse it."""
    good = JevModel(Server().client()).decide(features_at(60))
    nan = float("nan")
    with pytest.raises(MalformedResponseError, match="up"):
        dataclasses.replace(good, up=nan)
    probs = {**good.regime.probabilities, "chop": nan}
    with pytest.raises(MalformedResponseError, match="regime"):
        dataclasses.replace(
            good, regime=dataclasses.replace(good.regime, probabilities=probs)
        )
    with pytest.raises(MalformedResponseError, match="vol_stress"):
        dataclasses.replace(
            good, vol_stress=dataclasses.replace(good.vol_stress, score=nan)
        )


def test_a_bool_is_not_a_probability_or_a_score() -> None:
    """True == 1 in Python. The SDK's strict parsing refuses a bool over HTTP,
    so this can only arrive in a hand-built or heuristic Decision."""
    good = JevModel(Server().client()).decide(features_at(60))
    with pytest.raises(MalformedResponseError, match="up"):
        dataclasses.replace(good, up=True)  # type: ignore[arg-type]
    one_hot = (0.0, 1.0, 0.0, 0.0, 0.0)
    with pytest.raises(MalformedResponseError, match="score"):
        dataclasses.replace(
            good,
            vol_stress=dataclasses.replace(
                good.vol_stress,
                score=True,
                probabilities=one_hot,  # type: ignore[arg-type]
            ),
        )


def test_missing_token_usage_stays_missing() -> None:
    """`usage.input_tokens` is `int | None` in the SDK. None is not zero."""
    body = copy.deepcopy(response())
    body["usage"] = {}
    assert JevModel(Server(body).client()).decide(features_at(60)).input_tokens is None


@pytest.mark.parametrize("status", [429, 500, 401])
def test_an_api_error_propagates(status: int) -> None:
    """The backtest decides what an error means. Here it must not become a
    neutral Decision that reads like an answer."""
    server = Server({"error": {"message": "nope"}}, status=status)
    with pytest.raises(TypeSafeError):
        JevModel(server.client()).decide(features_at(60))


def test_a_transport_failure_propagates() -> None:
    def boom(request: httpx2.Request) -> httpx2.Response:
        raise httpx2.ConnectError("unreachable")

    client = TypeSafeClient(
        api_key="k",
        transport=httpx2.MockTransport(boom),
        retry=RetryPolicy(max_retries=0),
    )
    with pytest.raises(TypeSafeError):
        JevModel(client).decide(features_at(60))


# --------------------------------------------------------------------------- #
# The cache
# --------------------------------------------------------------------------- #


def test_a_second_decision_is_served_from_the_cache(tmp_path: Path) -> None:
    server = Server()
    model = JevModel(server.client(), cache=ResponseCache(tmp_path))
    first = model.decide(features_at(60))
    second = model.decide(features_at(60))
    assert len(server.requests) == 1
    assert first.cached is False and second.cached is True
    assert second.regime == first.regime and second.up == first.up
    assert second.model == first.model


def test_a_cached_answer_costs_no_tokens_and_has_no_latency(tmp_path: Path) -> None:
    """Both describe this call. A cached answer made no call, so both are None:
    carrying the original 2,000 tokens would overstate any summed cost."""
    model = JevModel(Server().client(), cache=ResponseCache(tmp_path))
    assert model.decide(features_at(60)).input_tokens is not None
    hit = model.decide(features_at(60))
    assert hit.latency_ms is None and hit.input_tokens is None


def test_a_different_state_is_a_cache_miss(tmp_path: Path) -> None:
    server = Server()
    model = JevModel(server.client(), cache=ResponseCache(tmp_path))
    model.decide(features_at(60))
    model.decide(features_at(61))
    assert len(server.requests) == 2


def test_changed_question_wording_is_a_cache_miss(tmp_path: Path) -> None:
    """A cache that ignored the questions would answer a question nobody asks."""
    server = Server()
    cache = ResponseCache(tmp_path)
    JevModel(server.client(), cache=cache).decide(features_at(60))
    reworded = {
        **QUESTIONS,
        "up": QUESTIONS["up"].model_copy(
            update={"instructions": [STATE_GUIDE, "Reworded."]}
        ),
    }
    JevModel(server.client(), cache=cache, questions=reworded).decide(features_at(60))
    assert len(server.requests) == 2


def test_a_different_model_route_is_a_cache_miss(tmp_path: Path) -> None:
    server = Server()
    cache = ResponseCache(tmp_path)
    JevModel(server.client(), cache=cache).decide(features_at(60))
    JevModel(server.client(), cache=cache, route="jev-1.13.0").decide(features_at(60))
    assert len(server.requests) == 2


@pytest.mark.parametrize(
    "content",
    [
        '{"response": {"model": "jev-1.13.0", "answ',  # truncated
        '{"not_response": {}}',  # no response key
        "[]",  # wrong shape
        "",  # empty
    ],
)
def test_a_corrupt_cache_file_raises_instead_of_reading_as_a_miss(
    tmp_path: Path, content: str
) -> None:
    """A silent miss would re-bill; worse, it hides that the cache is broken."""
    model = JevModel(Server().client(), cache=ResponseCache(tmp_path))
    model.decide(features_at(60))
    (entry,) = tmp_path.glob("*.json")
    entry.write_text(content)
    with pytest.raises(CacheCorruptError):
        model.decide(features_at(60))


def test_a_cached_response_is_revalidated_on_read(tmp_path: Path) -> None:
    model = JevModel(Server().client(), cache=ResponseCache(tmp_path))
    model.decide(features_at(60))
    (entry,) = tmp_path.glob("*.json")
    stored = json.loads(entry.read_text())
    del stored["response"]["answers"]["direction"]
    entry.write_text(json.dumps(stored))
    with pytest.raises(MalformedResponseError, match="direction"):
        model.decide(features_at(60))


def test_a_cache_write_leaves_no_partial_file(tmp_path: Path) -> None:
    JevModel(Server().client(), cache=ResponseCache(tmp_path)).decide(features_at(60))
    files = sorted(p.name for p in tmp_path.iterdir())
    assert len(files) == 1 and files[0].endswith(".json")
    json.loads((tmp_path / files[0]).read_text())


def test_a_failed_cache_write_leaves_nothing_behind(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The write goes to a temporary file and is renamed into place. If the
    rename fails, neither a partial entry nor the temporary file may remain."""
    import os

    def fail(src: str, dst: object) -> None:
        raise OSError("disk full")

    monkeypatch.setattr(os, "replace", fail)
    with pytest.raises(OSError, match="disk full"):
        JevModel(Server().client(), cache=ResponseCache(tmp_path)).decide(
            features_at(60)
        )
    assert not list(tmp_path.iterdir())


def test_a_malformed_response_is_not_cached(tmp_path: Path) -> None:
    """Otherwise every replay would fail the same way, forever."""
    cache = ResponseCache(tmp_path)
    with pytest.raises(MalformedResponseError):
        JevModel(Server(answers_with(regime=None)).client(), cache=cache).decide(
            features_at(60)
        )
    assert not list(tmp_path.iterdir())


# --------------------------------------------------------------------------- #
# The heuristic stand-in
# --------------------------------------------------------------------------- #


def test_both_models_satisfy_the_protocol() -> None:
    assert isinstance(HeuristicModel(), DecisionModel)
    assert isinstance(JevModel(Server().client()), DecisionModel)


def test_the_heuristic_is_deterministic() -> None:
    f = features_at(60)
    assert HeuristicModel().decide(f) == HeuristicModel().decide(f)


def test_the_heuristic_marks_itself_and_measures_nothing() -> None:
    d = HeuristicModel().decide(features_at(60))
    assert d.model.startswith("heuristic")
    assert d.input_tokens is None and d.latency_ms is None and d.cached is False


def _momentum(ret3: float, rvol: float = 0.001) -> StateFeatures:
    return dataclasses.replace(features_at(60), ret3=ret3, ret12=ret3 * 2, rvol=rvol)


def test_the_heuristic_follows_momentum() -> None:
    """A baseline, not a strategy: a strong recent move predicts more of it.
    `up` is signed: after a fall it is below 0.5, not above."""
    up, down, still = (
        HeuristicModel().decide(_momentum(r)) for r in (0.01, -0.01, 0.0)
    )
    assert (
        up.direction.choice == "long" and up.regime.choice == "trend_up" and up.up > 0.5
    )
    assert (
        down.direction.choice == "short"
        and down.regime.choice == "trend_down"
        and down.up < 0.5
    )
    assert still.direction.choice == "flat" and still.regime.choice == "chop"
    assert still.up == 0.5


@pytest.mark.parametrize(
    ("rvol_bps", "level"),
    [(0.0, 0), (4.99, 0), (5.0, 1), (10.0, 2), (20.0, 3), (40.0, 4), (9999.0, 4)],
)
def test_the_heuristic_vol_levels_sit_on_their_thresholds(
    rvol_bps: float, level: int
) -> None:
    d = HeuristicModel().decide(_momentum(0.0, rvol=rvol_bps / 1e4))
    assert d.vol_stress.score == level


def test_the_heuristic_big_move_follows_what_the_signal_check_found() -> None:
    """Big moves were likelier in the last hour and on high volume z (spec 006
    signal check). The heuristic leans the same way; it is not fitted."""
    base = features_at(60)
    quiet = dataclasses.replace(base, volz=-1.0, session_min=150)
    loud = dataclasses.replace(base, volz=3.0, session_min=150)
    late = dataclasses.replace(base, volz=-1.0, session_min=360)
    h = HeuristicModel()
    assert h.decide(loud).big_move > h.decide(quiet).big_move
    assert h.decide(late).big_move > h.decide(quiet).big_move
    for f in (quiet, loud, late):
        assert 0.0 < h.decide(f).big_move < 1.0


def test_the_heuristic_answers_every_real_state_validly() -> None:
    """Every decision over the fixture passes the same checks a Jev answer does."""
    bars = load_bars(BARS)
    for i in range(21, len(bars)):
        d = HeuristicModel().decide(features_at(i))
        assert isinstance(d, Decision)
        assert 0.3 <= d.up <= 0.7 and not math.isnan(d.up)
        assert 0.0 < d.big_move < 1.0


# --------------------------------------------------------------------------- #
# Live
# --------------------------------------------------------------------------- #


@pytest.mark.live
def test_live_jev_answers_within_the_contract() -> None:
    """One real call. It proves the live API still answers inside every check
    `Decision` enforces: every answer present, choices at the argmax, scores on
    their distributions, legends equal to the asked criteria. It does not
    compare against the fixtures: Jev is not deterministic. Run with `make live`.
    """
    import os

    if not os.environ.get("TYPESAFE_API_KEY"):
        env = Path(__file__).resolve().parent.parent / ".env"
        for line in env.read_text().splitlines() if env.exists() else []:
            if line.startswith("TYPESAFE_API_KEY="):
                os.environ["TYPESAFE_API_KEY"] = line.split("=", 1)[1].strip()
    assert os.environ.get("TYPESAFE_API_KEY"), "TYPESAFE_API_KEY is not set"
    with TypeSafeClient() as client:
        d = JevModel(client).decide(features_at(81))
    assert d.model.startswith("jev-")
    assert d.input_tokens is not None and d.input_tokens > 0
    assert list(d.vol_stress.legend) == VOL_CRITERIA


# --------------------------------------------------------------------------- #
# Exact decimal checks (Hypothesis)
# --------------------------------------------------------------------------- #


@settings(max_examples=400, deadline=None)
@given(cents=st.lists(st.integers(min_value=0, max_value=100), min_size=3, max_size=5))
# The boundaries, stated explicitly: a random draw almost never lands exactly on
# one, and exactly on the boundary is where float accumulation decides wrongly
# (in float, 0.26 + 0.26 + 0.25 + 0.25 - 1 is 0.020000000000000018, past 0.02).
@example(cents=[26, 26, 25, 25])  # four options summing to 1.02: exactly on it
@example(cents=[24, 25, 25, 24])  # four options summing to 0.98: exactly on it
@example(cents=[26, 26, 26, 25])  # 1.03: just past it
@example(cents=[34, 34, 33])  # three options, 1.01: inside
@example(cents=[34, 34, 34])  # 1.02: past 0.015
@example(cents=[21, 21, 21, 20, 20])  # five options, 1.03: past 0.025
@example(cents=[21, 21, 20, 20, 20])  # 1.02: inside
def test_the_sum_rule_is_exact_on_two_decimal_values(cents: list[int]) -> None:
    """Values at 2 dp, as the API sends them: accepted exactly when the total is
    within 0.005 per option of 1, with no float slack at the boundary."""
    from decimal import Decimal

    from jevcase.decide import _sums_to_one

    probs = {f"o{i}": c / 100 for i, c in enumerate(cents)}
    exact_gap = abs(sum(Decimal(c) / 100 for c in cents) - 1)
    allowed = Decimal("0.005") * len(cents)
    if exact_gap <= allowed:
        _sums_to_one("x", probs)
    else:
        with pytest.raises(MalformedResponseError, match="sum"):
            _sums_to_one("x", probs)
