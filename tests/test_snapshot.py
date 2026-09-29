"""The snapshot export: the only code in jev-case that reads the lake.

Shipped in Sprint 001 as a script with its logic inline and no test, against
house/python.md ("scripts are code"). The logic now lives in
`jevcase.snapshot`; the script is argument parsing and a print.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pandas as pd
import pytest

from jevcase.bars import load_bars
from jevcase.snapshot import write_snapshot


def test_the_output_round_trips_through_the_loader(
    make_parquet: Callable[..., Path], tmp_path: Path
) -> None:
    """The one contract that matters: what we write, load_bars accepts."""
    source = make_parquet(name="AAPL.parquet", rows=12)
    info = write_snapshot(
        source, tmp_path / "out", "2026-09-28T13:30Z", "2026-09-28T14:00Z"
    )
    df = load_bars(info.path)
    assert len(df) == info.rows == 6


def test_the_price_basis_stamp_is_carried_verbatim(
    make_parquet: Callable[..., Path], tmp_path: Path
) -> None:
    """Re-stamping from a default would be the lie load_bars refuses to tell."""
    source = make_parquet(name="AAPL.parquet", rows=12, price_basis="raw")
    info = write_snapshot(
        source, tmp_path / "out", "2026-09-28T13:30Z", "2026-09-28T14:00Z"
    )
    assert info.price_basis == "raw"
    assert load_bars(info.path).attrs["price_basis"] == "raw"


def test_the_window_is_half_open(
    make_parquet: Callable[..., Path], tmp_path: Path
) -> None:
    source = make_parquet(name="AAPL.parquet", rows=12)  # 13:30 .. 14:25
    info = write_snapshot(
        source, tmp_path / "out", "2026-09-28T13:35Z", "2026-09-28T13:50Z"
    )
    stamps = [t.strftime("%H:%M") for t in load_bars(info.path)["timestamp"]]
    assert stamps == ["13:35", "13:40", "13:45"]


def test_the_filename_encodes_symbol_and_window(
    make_parquet: Callable[..., Path], tmp_path: Path
) -> None:
    source = make_parquet(name="aapl.parquet", rows=12)
    info = write_snapshot(
        source, tmp_path / "out", "2026-09-28T13:30Z", "2026-09-29T00:00Z"
    )
    assert info.path.name == "AAPL_min5_20260928T1330Z_20260929T0000Z.parquet"


def test_an_empty_window_raises_rather_than_writing_an_empty_snapshot(
    make_parquet: Callable[..., Path], tmp_path: Path
) -> None:
    """An empty file would later read as a symbol with no activity."""
    source = make_parquet(name="AAPL.parquet", rows=12)
    out = tmp_path / "out"
    with pytest.raises(ValueError, match="no bars"):
        write_snapshot(source, out, "2030-01-01", "2030-02-01")
    assert not out.exists() or not any(out.iterdir())


def test_an_unstamped_source_raises(
    make_parquet: Callable[..., Path], tmp_path: Path
) -> None:
    from jevcase.bars import MissingPriceBasisError

    source = make_parquet(name="AAPL.parquet", rows=12, price_basis=None)
    with pytest.raises(MissingPriceBasisError):
        write_snapshot(source, tmp_path / "out", "2026-09-28", "2026-09-29")


def test_a_missing_source_raises(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        write_snapshot(tmp_path / "NOPE.parquet", tmp_path, "2026-09-28", "2026-09-29")


# Round 3 of the review.


def test_an_unsorted_source_is_sorted_before_the_window_is_applied(
    make_parquet: Callable[..., Path],
    bars_frame: Callable[..., pd.DataFrame],
    tmp_path: Path,
) -> None:
    """The file ON DISK is time-ordered, not just what load_bars returns.

    Reading back through load_bars cannot see this — it sorts again — so an
    earlier version of this test passed with the sort removed. Anything other
    than load_bars that reads a snapshot gets the file as written.
    """
    shuffled = bars_frame(12).iloc[[5, 0, 11, 3, 8, 1, 10, 2, 7, 4, 9, 6]]
    source = make_parquet(name="AAPL.parquet", frame=shuffled)
    info = write_snapshot(
        source, tmp_path / "out", "2026-09-28T13:35Z", "2026-09-28T13:50Z"
    )
    on_disk = pd.read_parquet(info.path).index
    assert [t.strftime("%H:%M") for t in on_disk] == ["13:35", "13:40", "13:45"]


def test_windows_that_differ_only_in_time_of_day_get_different_files(
    make_parquet: Callable[..., Path], tmp_path: Path
) -> None:
    """The name carried the date only, so these two collided."""
    source = make_parquet(name="AAPL.parquet", rows=12)
    a = write_snapshot(source, tmp_path, "2026-09-28T13:30Z", "2026-09-29")
    b = write_snapshot(source, tmp_path, "2026-09-28T13:45Z", "2026-09-29")
    assert a.path != b.path


def test_an_existing_snapshot_is_not_silently_overwritten(
    make_parquet: Callable[..., Path], tmp_path: Path
) -> None:
    source = make_parquet(name="AAPL.parquet", rows=12)
    write_snapshot(source, tmp_path, "2026-09-28", "2026-09-29")
    with pytest.raises(FileExistsError):
        write_snapshot(source, tmp_path, "2026-09-28", "2026-09-29")
    assert write_snapshot(source, tmp_path, "2026-09-28", "2026-09-29", overwrite=True)
