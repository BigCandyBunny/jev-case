"""Measure what a Jev call costs on the current questions. Makes seven live calls.

    uv run python scripts/measure_jev_cost.py

- Three calls with a 1-character state. Their input tokens are the question
  overhead, because the state adds almost nothing.
- Two timed calls each on the two recorded fixture states. These give the total
  input tokens and output tokens per call, and the wall-clock latency.

The output is meant to be pasted verbatim into a spec log, so every number
quoted as "measured" has a command that reproduces it. Latency includes the
network round trip from this machine.

Thin network glue with no logic worth a unit test (house TDD exemption: network).

Author: Leif Naess
"""

from __future__ import annotations

import datetime as dt
import os
import statistics
import time
from pathlib import Path

from typesafe_sdk import TypeSafeClient

from jevcase.bars import load_bars
from jevcase.questions import QUESTIONS, question_set_digest
from jevcase.state import Position, compact_state

ROOT = Path(__file__).resolve().parent.parent
BARS = ROOT / "tests" / "fixtures" / "AAPL_min5_sample.parquet"
FIXTURE_BARS = {"contiguous (bar 60)": 60, "gap (bar 81)": 81}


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
    bars = load_bars(BARS)
    questions = dict(QUESTIONS)
    print(f"run: {dt.datetime.now(dt.UTC):%Y-%m-%dT%H:%MZ}")
    print(f"questions digest: {question_set_digest(QUESTIONS)[:16]}")
    with TypeSafeClient() as client:
        overhead = []
        for _ in range(3):
            r = client.system_one(model="jev-latest", state="x", questions=questions)
            overhead.append(r.usage.input_tokens)
        print(f"1-char state, input tokens: {overhead}  model={r.model}")

        latencies: list[float] = []
        for label, i in FIXTURE_BARS.items():
            state = compact_state(
                bars, bars["timestamp"].iloc[i], Position(), symbol="AAPL"
            )
            for _ in range(2):
                started = time.perf_counter()
                r = client.system_one(
                    model="jev-latest", state=state, questions=questions
                )
                ms = (time.perf_counter() - started) * 1000
                latencies.append(ms)
                print(
                    f"{label:20} chars={len(state)} input={r.usage.input_tokens} "
                    f"output={r.usage.output_tokens} latency_ms={ms:.0f}"
                )
    print(
        f"latency over {len(latencies)} calls: min={min(latencies):.0f} "
        f"median={statistics.median(latencies):.0f} max={max(latencies):.0f} ms"
    )


if __name__ == "__main__":
    main()
