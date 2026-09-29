"""Shared fixtures: synthetic parquet files shaped exactly like the trade-flow lake."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

# The lake's own layout, read off /mnt/data/lake/min5/AAPL.parquet on 2026-09-29:
# a tz-aware UTC `datetime` index, seven bar columns, three pre-baked features,
# and `price_basis` in the parquet footer's key-value metadata.
LAKE_FEATURE_COLUMNS = ("fracdiff_close", "realized_vol_20", "vwap_dev_20")


def _frame(n: int, start: str = "2026-09-28T13:30:00Z") -> pd.DataFrame:
    idx = pd.date_range(start, periods=n, freq="5min", tz="UTC", name="datetime")
    close = [100.0 + i * 0.25 for i in range(n)]
    return pd.DataFrame(
        {
            "open": [c - 0.10 for c in close],
            "high": [c + 0.20 for c in close],
            "low": [c - 0.20 for c in close],
            "close": close,
            "volume": [1000.0 + 10 * i for i in range(n)],
            "wap": close,
            "trade_count": list(range(10, 10 + n)),
            "fracdiff_close": [0.01 * i for i in range(n)],
            "realized_vol_20": [0.011] * n,
            "vwap_dev_20": [0.002] * n,
        },
        index=idx,
    )


@pytest.fixture
def make_parquet(tmp_path: Path) -> Callable[..., Path]:
    """Write a lake-shaped parquet. `price_basis=None` omits the footer stamp."""

    def _write(
        name: str = "SYNTH.parquet",
        rows: int = 12,
        price_basis: str | None = "adjusted",
        frame: pd.DataFrame | None = None,
    ) -> Path:
        df = _frame(rows) if frame is None else frame
        table = pa.Table.from_pandas(df, preserve_index=True)
        if price_basis is not None:
            meta = {
                **(table.schema.metadata or {}),
                b"price_basis": price_basis.encode(),
            }
            table = table.replace_schema_metadata(meta)
        path = tmp_path / name
        pq.write_table(table, path)
        return path

    return _write


@pytest.fixture
def bars_frame() -> Callable[..., pd.DataFrame]:
    return _frame
