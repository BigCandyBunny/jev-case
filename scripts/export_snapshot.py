"""Export one symbol's 5-minute bars from the trade-flow lake into data/snapshot/.

    uv run python scripts/export_snapshot.py AAPL --start 2026-08-01 --end 2026-09-01

Argument parsing and a print only; the logic, and its tests, are in
`jevcase.snapshot`.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Annotated

import typer

from jevcase.snapshot import write_snapshot

DEFAULT_LAKE_ROOT = Path(os.environ.get("LAKE_ROOT", "/mnt/data/lake"))
SNAPSHOT_DIR = Path(__file__).resolve().parent.parent / "data" / "snapshot"

app = typer.Typer(add_completion=False)


@app.command()
def main(
    symbol: Annotated[str, typer.Argument(help="Ticker, e.g. AAPL")],
    start: Annotated[str, typer.Option(help="Inclusive UTC lower bound")],
    end: Annotated[str, typer.Option(help="Exclusive UTC upper bound")],
    lake_root: Annotated[Path, typer.Option()] = DEFAULT_LAKE_ROOT,
    resolution: Annotated[str, typer.Option()] = "min5",
    overwrite: Annotated[
        bool, typer.Option(help="Replace an existing snapshot")
    ] = False,
) -> None:
    """Write data/snapshot/<SYMBOL>_<resolution>_<start>_<end>.parquet.

    Author: Leif Naess
    """
    source = lake_root / resolution / f"{symbol.upper()}.parquet"
    info = write_snapshot(
        source, SNAPSHOT_DIR, start, end, resolution=resolution, overwrite=overwrite
    )
    typer.echo(
        f"{info.path}\n  rows={info.rows} price_basis={info.price_basis} "
        f"span={info.first} .. {info.last}"
    )


if __name__ == "__main__":
    app()
