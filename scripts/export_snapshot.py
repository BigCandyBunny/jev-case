"""Export one symbol's 5-minute bars from the trade-flow lake into a local snapshot.

This is the *only* code in jev-case that knows the lake exists. Everything after
it runs from `data/snapshot/`, so the showcase is reproducible on a machine that
has never seen /mnt/data.

    uv run python scripts/export_snapshot.py AAPL --start 2026-08-01 --end 2026-09-01

The `price_basis` footer stamp is carried across verbatim. Re-stamping it from a
default would be the same lie `load_bars` refuses to tell.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Annotated

import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
import typer

from jevcase.bars import read_price_basis, utc_bounds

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
) -> None:
    """Write data/snapshot/<SYMBOL>_<resolution>_<start>_<end>.parquet."""
    source = lake_root / resolution / f"{symbol.upper()}.parquet"
    if not source.exists():
        raise typer.BadParameter(f"no such lake file: {source}")

    lo, hi = utc_bounds(start, end)
    price_basis = read_price_basis(source)

    frame = pd.read_parquet(source).sort_index()
    if lo is not None:
        frame = frame.loc[frame.index >= lo]
    if hi is not None:
        frame = frame.loc[frame.index < hi]

    if frame.empty:
        raise typer.BadParameter(
            f"{symbol}: no bars in [{lo}, {hi}). Refusing to write an empty "
            "snapshot that would later read as a symbol with no activity."
        )

    SNAPSHOT_DIR.mkdir(parents=True, exist_ok=True)
    stem = f"{symbol.upper()}_{resolution}_{lo:%Y%m%d}_{hi:%Y%m%d}.parquet"
    target = SNAPSHOT_DIR / stem

    table = pa.Table.from_pandas(frame, preserve_index=True)
    table = table.replace_schema_metadata(
        {**(table.schema.metadata or {}), b"price_basis": price_basis.encode()}
    )
    pq.write_table(table, target)

    typer.echo(
        f"{target}\n"
        f"  rows={len(frame)} price_basis={price_basis} "
        f"span={frame.index[0]} .. {frame.index[-1]}"
    )


if __name__ == "__main__":
    app()
