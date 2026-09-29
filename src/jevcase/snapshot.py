"""Exporting one symbol's bars from the trade-flow lake into a local snapshot.

This is the only code in jev-case that reads the lake, and it only reads it
(house/data.md: trade-flow owns the lake). Everything downstream runs from the
snapshot, so the showcase reproduces on a machine that has never seen /mnt/data.

The logic lived inline in `scripts/export_snapshot.py` until Sprint 003 and had
no test. It is here so it can be tested; the script is now argument parsing.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq

from jevcase.bars import read_price_basis, utc_bounds


@dataclass(frozen=True)
class SnapshotInfo:
    """What was written, for the caller to report."""

    path: Path
    rows: int
    price_basis: str
    first: pd.Timestamp
    last: pd.Timestamp


def write_snapshot(
    source: Path,
    target_dir: Path,
    start: pd.Timestamp | str,
    end: pd.Timestamp | str,
    *,
    resolution: str = "min5",
    overwrite: bool = False,
) -> SnapshotInfo:
    """Write `<SYMBOL>_<resolution>_<start>_<end>.parquet` for a half-open window.

    Args:
        source: A lake parquet: tz-aware `datetime` index, `price_basis` stamp.
        target_dir: Created if absent.
        start: Inclusive lower bound; naive values are read as UTC.
        end: Exclusive upper bound; naive values are read as UTC.
        resolution: Carried into the filename.
        overwrite: Replace an existing snapshot of the same window. Off by
            default: a silent replace loses the file a past result came from.

    Returns:
        The written path, row count, carried price basis and time span.

    Raises:
        FileNotFoundError: `source` does not exist.
        FileExistsError: the target exists and `overwrite` is False.
        MissingPriceBasisError: `source` carries no `price_basis` stamp.
        ValueError: the window is reversed, or holds no bars. An empty file is
            refused because it would later read as a symbol with no activity.

    Author: Leif Naess
    """
    if not source.exists():
        raise FileNotFoundError(source)

    lo, hi = utc_bounds(start, end)
    if lo is None or hi is None:
        raise ValueError("a snapshot needs both a start and an end bound")

    # Carried verbatim. Re-stamping from a default would be the lie load_bars
    # refuses to tell.
    price_basis = read_price_basis(source)

    # Sort before masking, as in load_bars.
    frame = pd.read_parquet(source).sort_index()
    frame = frame.loc[(frame.index >= lo) & (frame.index < hi)]
    if frame.empty:
        raise ValueError(f"{source.name}: no bars in [{lo}, {hi})")

    target_dir.mkdir(parents=True, exist_ok=True)
    symbol = source.stem.upper()
    # Full UTC time in the name: a date-only name made two windows that differ
    # only in time of day write the same file.
    target = (
        target_dir
        / f"{symbol}_{resolution}_{lo:%Y%m%dT%H%M}Z_{hi:%Y%m%dT%H%M}Z.parquet"
    )
    if target.exists() and not overwrite:
        raise FileExistsError(f"{target} exists; pass overwrite=True to replace it")

    table = pa.Table.from_pandas(frame, preserve_index=True)
    table = table.replace_schema_metadata(
        {**(table.schema.metadata or {}), b"price_basis": price_basis.encode()}
    )
    pq.write_table(table, target)

    first, last = frame.index[0], frame.index[-1]
    # The index is a tz-aware DatetimeIndex and the frame is non-empty, so these
    # are Timestamps; the check narrows NaT away for the type checker.
    assert isinstance(first, pd.Timestamp) and isinstance(last, pd.Timestamp)
    return SnapshotInfo(
        path=target,
        rows=len(frame),
        price_basis=price_basis,
        first=first,
        last=last,
    )
