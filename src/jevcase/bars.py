"""Reading 5-minute bars out of a trade-flow lake snapshot.

The column contract, the half-open UTC window, and the sort-before-mask ordering
are taken from `trade-flow/src/research/bar_source.py` (`BAR_COLUMNS` at :44,
`utc_bounds` at :95, `make_lake_fetcher` at :321). They are *copied* rather than
imported: jev-case is a standalone showcase and must not grow a dependency on
the trading system it borrows data from.

Two refusals are deliberate. An unstamped `price_basis` raises instead of
defaulting, because raw and dividend-adjusted prices are indistinguishable once
loaded and every return computed downstream would be quietly wrong. A reversed
window raises instead of returning nothing, because an empty frame reads exactly
like "no bars in this period".
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd
import pyarrow.parquet as pq

BAR_COLUMNS: tuple[str, ...] = (
    "timestamp",
    "open",
    "high",
    "low",
    "close",
    "volume",
    "wap",
    "trade_count",
)

_DTYPES = {
    "open": "float64",
    "high": "float64",
    "low": "float64",
    "close": "float64",
    "volume": "float64",
    "wap": "float64",
    "trade_count": "int64",
}

_PRICE_BASIS_KEY = b"price_basis"


class MissingPriceBasisError(Exception):
    """The parquet footer carries no `price_basis` stamp.

    Raised rather than defaulted: see the module docstring.
    """


def read_price_basis(path: Path | str) -> str:
    """Return the `price_basis` stamped in the parquet footer.

    Raises:
        MissingPriceBasisError: when the footer has no such key.
    """
    metadata = pq.ParquetFile(path).schema_arrow.metadata or {}
    if _PRICE_BASIS_KEY not in metadata:
        raise MissingPriceBasisError(
            f"{path}: no price_basis in the parquet footer. Raw and adjusted "
            "prices are indistinguishable once loaded, so this is not guessed."
        )
    return metadata[_PRICE_BASIS_KEY].decode()


def utc_bounds(
    start: pd.Timestamp | str | None, end: pd.Timestamp | str | None
) -> tuple[pd.Timestamp | None, pd.Timestamp | None]:
    """Normalise window bounds to tz-aware UTC.

    A naive bound is *localised* to UTC, never converted from the session's local
    zone. Without this, `"2026-09-28"` means 02:00Z in Europe/Oslo summer time and
    two hours of bars appear or vanish depending on the season.

    Raises:
        ValueError: when `end` is not strictly after `start`.
    """

    def _one(value: pd.Timestamp | str | None) -> pd.Timestamp | None:
        if value is None:
            return None
        ts = pd.Timestamp(value)
        if not isinstance(ts, pd.Timestamp):  # NaT
            raise ValueError(
                f"{value!r} is not a usable bound; NaT would silently widen the "
                "window to unbounded rather than fail."
            )
        return ts.tz_localize("UTC") if ts.tzinfo is None else ts.tz_convert("UTC")

    lo, hi = _one(start), _one(end)
    if lo is not None and hi is not None and hi <= lo:
        raise ValueError(
            f"end ({hi}) must be strictly after start ({lo}); a reversed window "
            "returns an empty frame that is indistinguishable from 'no data'."
        )
    return lo, hi


def load_bars(
    path: Path | str,
    *,
    start: pd.Timestamp | str | None = None,
    end: pd.Timestamp | str | None = None,
) -> pd.DataFrame:
    """Load 5-minute bars from a lake-shaped parquet over a half-open window.

    Args:
        path: Parquet file with a tz-aware `datetime` index and a `price_basis`
            footer stamp.
        start: Inclusive lower bound. Naive values are read as UTC.
        end: Exclusive upper bound. Naive values are read as UTC.

    Returns:
        A frame with exactly `BAR_COLUMNS`, `timestamp` as a tz-aware UTC column,
        sorted ascending. `df.attrs["price_basis"]` carries the footer stamp.
        Zero rows is a legitimate result; the columns are present regardless.

    Raises:
        MissingPriceBasisError: the footer has no `price_basis`.
        ValueError: the window is reversed, or a bar column is absent.
    """
    lo, hi = utc_bounds(start, end)
    price_basis = read_price_basis(path)

    frame = pd.read_parquet(path)
    frame = frame.reset_index().rename(columns={"datetime": "timestamp"})

    missing = [c for c in BAR_COLUMNS if c not in frame.columns]
    if missing:
        raise ValueError(f"{path}: missing bar columns {missing}")

    timestamps = pd.to_datetime(frame["timestamp"], utc=True)
    frame = frame.assign(timestamp=timestamps)

    # Sort BEFORE masking. A boolean mask built from a differently-ordered index
    # aligns positionally and silently drops the wrong rows — the failure
    # bar_source.py:396 documents.
    frame = frame.sort_values("timestamp", kind="stable").reset_index(drop=True)

    if lo is not None:
        frame = frame.loc[frame["timestamp"] >= lo]
    if hi is not None:
        frame = frame.loc[frame["timestamp"] < hi]

    frame = frame.loc[:, list(BAR_COLUMNS)].astype(_DTYPES).reset_index(drop=True)
    frame.attrs["price_basis"] = price_basis
    return frame
