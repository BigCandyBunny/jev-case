"""Record live Jev responses as test fixtures. Costs two API calls.

    uv run python scripts/record_jev_fixtures.py

Writes `tests/fixtures/jev_response_{contiguous,gap}.json`. Each fixture holds the
state that was sent and the response body **exactly as received**, after the HTTP
layer's transport decompression: the text is stored verbatim, never parsed and
re-serialised. The offline tests serve those bytes back through the SDK's
`transport=` hook, so the SDK parses exactly what the API sent.

Re-record whenever the question wording or the state layout changes:
`test_the_recorded_state_is_what_the_renderer_still_produces` and
`test_fixtures_were_recorded_against_the_current_questions` fail until you do. Jev
is not deterministic, so a re-recording is a new sample, and tests read their
expected values from the fixture rather than hardcoding one.

Thin network glue with no logic worth a unit test (house TDD exemption: network).

Author: Leif Naess
"""

from __future__ import annotations

import datetime as dt
import json
import os
from pathlib import Path

import httpx2
from typesafe_sdk import TypeSafeClient

from jevcase.bars import load_bars
from jevcase.questions import QUESTIONS, question_set_digest
from jevcase.state import Position, compact_state

ROOT = Path(__file__).resolve().parent.parent
FIXTURES = ROOT / "tests" / "fixtures"
SOURCE = FIXTURES / "AAPL_min5_sample.parquet"

# Fixture bar 60 has a contiguous window; bar 81 has the overnight gap three
# returns back. Tests rebuild the same features from the same bars.
CASES = {"jev_response_contiguous.json": 60, "jev_response_gap.json": 81}


class _Recording(httpx2.BaseTransport):
    """Passes requests to the network and keeps the last response body."""

    def __init__(self) -> None:
        self._inner = httpx2.HTTPTransport()
        self.body: str | None = None

    def handle_request(self, request: httpx2.Request) -> httpx2.Response:
        response = self._inner.handle_request(request)
        content = response.read()  # decompressed by the HTTP layer
        self.body = content.decode()
        # Hand the SDK the decompressed body without the encoding headers, or it
        # would try to decompress it a second time.
        headers = {
            k: v
            for k, v in response.headers.items()
            if k.lower()
            not in ("content-encoding", "content-length", "transfer-encoding")
        }
        return httpx2.Response(response.status_code, headers=headers, content=content)


def _load_key() -> None:
    if os.environ.get("TYPESAFE_API_KEY"):
        return
    env = ROOT / ".env"
    for line in env.read_text().splitlines() if env.exists() else []:
        if line.startswith("TYPESAFE_API_KEY="):
            os.environ["TYPESAFE_API_KEY"] = line.split("=", 1)[1].strip()
    if not os.environ.get("TYPESAFE_API_KEY"):
        raise SystemExit("TYPESAFE_API_KEY is not set and .env does not provide it")


def main() -> None:
    """Author: Leif Naess"""
    _load_key()
    bars = load_bars(SOURCE)
    recorder = _Recording()
    stamp = dt.datetime.now(dt.UTC).strftime("%Y-%m-%dT%H:%MZ")
    with TypeSafeClient(transport=recorder) as client:
        for name, i in CASES.items():
            state = compact_state(
                bars, bars["timestamp"].iloc[i], Position(), symbol="AAPL"
            )
            client.system_one(
                model="jev-latest", state=state, questions=dict(QUESTIONS)
            )
            if recorder.body is None:
                raise SystemExit(f"{name}: no response body was captured")
            fixture = {
                "_recorded": f"{stamp} live, route jev-latest, scripts/record_jev_fixtures.py",
                "_question_set_digest": question_set_digest(QUESTIONS),
                "state": state,
                "response_body": recorder.body,
            }
            (FIXTURES / name).write_text(json.dumps(fixture, indent=2) + "\n")
            parsed = json.loads(recorder.body)
            print(
                f"{name}: model={parsed['model']} "
                f"input_tokens={parsed['usage']['input_tokens']}"
            )


if __name__ == "__main__":
    main()
