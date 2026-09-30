"""`jev-case report`: one symbol, one period, both arms, one HTML page.

    uv run jev-case report --snapshot data/snapshot/AAPL_min5_....parquet \\
        --symbol AAPL [--start 2026-08-03] [--end 2026-08-04] [--limit 78]

The Jev arm goes through the response cache in `data/cache/`, so a re-run of
the same window costs nothing and returns the same draw. `--cache-dir` points
a second draw at its own cache, leaving the first untouched. `--limit N` caps the
run at N bars from `--start`, which bounds the bill. Bars before `--start` are
history only. The page goes to `docs/reports/`, and its absolute path is
printed.
"""

from __future__ import annotations

import datetime as dt
import os
import shlex
import sys
from pathlib import Path
from typing import Annotated

import pandas as pd
import typer

from jevcase.backtest import run_backtest
from jevcase.bars import load_bars, utc_bounds
from jevcase.decide import DecisionModel, HeuristicModel
from jevcase.report import Arm, ReportInput, render
from jevcase.scoring import score_pair

BAR = pd.Timedelta(minutes=5)
REPO = Path(__file__).resolve().parents[2]

app = typer.Typer(add_completion=False, no_args_is_help=True)


def resolve_window(
    bars: pd.DataFrame,
    start: pd.Timestamp | None,
    end: pd.Timestamp | None,
    limit: int | None,
) -> tuple[pd.Timestamp, pd.Timestamp]:
    """The run's [start, end): the whole snapshot by default, then capped at
    `limit` bars from start.

    Raises:
        ValueError: a limit below 1, or a window holding no bars.

    Author: Leif Naess
    """
    if limit is not None and limit < 1:
        raise ValueError(f"limit={limit} must be at least 1")
    stamps = list(pd.to_datetime(bars["timestamp"], utc=True))
    lo: pd.Timestamp = stamps[0] if start is None else start
    hi: pd.Timestamp = stamps[-1] + BAR if end is None else end
    inside = [t for t in stamps if lo <= t < hi]
    if not inside:
        raise ValueError(f"no bars in [{lo}, {hi})")
    if limit is not None and limit < len(inside):
        hi = inside[limit]
    return lo, hi


def report_path(
    out_dir: Path, symbol: str, start: pd.Timestamp, end: pd.Timestamp
) -> Path:
    """`<out_dir>/<SYMBOL>-<start>-<end>.html`, stamps in UTC.

    Author: Leif Naess
    """
    fmt = "%Y%m%dT%H%MZ"
    utc_start, utc_end = start.tz_convert("UTC"), end.tz_convert("UTC")
    return out_dir / f"{symbol}-{utc_start:{fmt}}-{utc_end:{fmt}}.html"


def make_report(
    bars: pd.DataFrame,
    *,
    symbol: str,
    start: pd.Timestamp,
    end: pd.Timestamp,
    jev: DecisionModel,
    heuristic: DecisionModel,
    snapshot: str,
    command: str,
    run_date: str,
    out_dir: Path,
) -> Path:
    """Run both arms over [start, end), score them, write the page.

    Author: Leif Naess
    """
    runs = {
        label: run_backtest(bars, model, symbol=symbol, start=start, end=end)
        for label, model in (("Jev", jev), ("Heuristic", heuristic))
    }
    scored_jev, scored_heur = score_pair(runs["Jev"], runs["Heuristic"], bars)
    data = ReportInput(
        symbol=symbol,
        start=start,
        end=end,
        snapshot=snapshot,
        command=command,
        run_date=run_date,
        jev=Arm("Jev", runs["Jev"], scored_jev),
        heuristic=Arm("Heuristic", runs["Heuristic"], scored_heur),
    )
    page = render(data)
    path = report_path(out_dir, symbol, start, end).resolve()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(page, encoding="utf-8")
    return path


def _load_key() -> None:
    """Take TYPESAFE_API_KEY from the repo's .env when the environment lacks it.
    The value is never printed."""
    if os.environ.get("TYPESAFE_API_KEY"):
        return
    env = REPO / ".env"
    if env.exists():
        for line in env.read_text().splitlines():
            if line.startswith("TYPESAFE_API_KEY="):
                os.environ["TYPESAFE_API_KEY"] = line.split("=", 1)[1].strip()


@app.command()
def report(
    snapshot: Annotated[Path, typer.Option(exists=True, dir_okay=False)],
    symbol: Annotated[str, typer.Option()],
    start: Annotated[
        str | None, typer.Option(help="UTC unless an offset is given")
    ] = None,
    end: Annotated[
        str | None, typer.Option(help="exclusive; UTC unless an offset is given")
    ] = None,
    limit: Annotated[
        int | None, typer.Option(help="at most this many bars from start")
    ] = None,
    out_dir: Annotated[Path, typer.Option()] = REPO / "docs" / "reports",
    cache_dir: Annotated[
        Path, typer.Option(help="a second draw of a window needs its own cache")
    ] = REPO / "data" / "cache",
) -> None:
    """Jev beside the heuristic on one symbol and period, as one HTML page."""
    from typesafe_sdk import TypeSafeClient

    from jevcase.decide import JevModel, ResponseCache

    bars = load_bars(snapshot)
    window = resolve_window(bars, *utc_bounds(start, end), limit)
    _load_key()
    with TypeSafeClient() as client:
        path = make_report(
            bars,
            symbol=symbol,
            start=window[0],
            end=window[1],
            jev=JevModel(client, cache=ResponseCache(cache_dir)),
            heuristic=HeuristicModel(),
            snapshot=snapshot.name,
            command="jev-case " + shlex.join(sys.argv[1:]),
            run_date=dt.date.today().isoformat(),
            out_dir=out_dir,
        )
    typer.echo(str(path))


@app.callback()
def main() -> None:
    """jev-case: Jev as a calibrated decision gate on 5-minute bars."""
