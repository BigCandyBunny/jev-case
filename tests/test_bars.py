"""The bar-loading contract: shape, window, ordering, and a refusal to guess."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pandas as pd
import pytest

from jevcase.bars import BAR_COLUMNS, MissingPriceBasisError, load_bars


def ts(value: str) -> pd.Timestamp:
    """pd.Timestamp narrowed away from NaT, so the tests type-check."""
    out = pd.Timestamp(value)
    assert isinstance(out, pd.Timestamp)
    return out


def test_returns_the_bar_columns_in_order_with_timestamp_as_a_column(
    make_parquet: Callable[..., Path],
) -> None:
    """`timestamp` is a COLUMN, not the index — trade-flow's BAR_COLUMNS contract.

    The lake stores it as a tz-aware index; every consumer here expects a column.
    Getting this wrong silently changes what `df.iloc[i]` means.
    """
    df = load_bars(make_parquet(rows=5))
    assert list(df.columns) == list(BAR_COLUMNS)


def test_drops_the_lakes_pre_baked_feature_columns(
    make_parquet: Callable[..., Path],
) -> None:
    """fracdiff/realized_vol/vwap_dev reflect export-time specs, not ours."""
    df = load_bars(make_parquet(rows=5))
    assert not {"fracdiff_close", "realized_vol_20", "vwap_dev_20"} & set(df.columns)


def test_timestamps_are_tz_aware_utc(make_parquet: Callable[..., Path]) -> None:
    df = load_bars(make_parquet(rows=5))
    assert str(df["timestamp"].dt.tz) == "UTC"


def test_an_unstamped_parquet_raises_rather_than_assuming_a_basis(
    make_parquet: Callable[..., Path],
) -> None:
    """Silently defaulting to 'adjusted' would make raw and adjusted prices
    indistinguishable, and every downstream return would be quietly wrong."""
    with pytest.raises(MissingPriceBasisError, match="price_basis"):
        load_bars(make_parquet(price_basis=None))


def test_price_basis_is_reported_not_just_validated(
    make_parquet: Callable[..., Path],
) -> None:
    df = load_bars(make_parquet(price_basis="raw"))
    assert df.attrs["price_basis"] == "raw"


def test_the_window_is_half_open_at_both_ends(
    make_parquet: Callable[..., Path],
) -> None:
    """[start, end): start included, end excluded. Bars are 13:30, 13:35, 13:40, 13:45."""
    path = make_parquet(rows=4)  # 13:30 .. 13:45
    df = load_bars(
        path,
        start=ts("2026-09-28T13:35:00Z"),
        end=ts("2026-09-28T13:45:00Z"),
    )
    got = [t.isoformat() for t in df["timestamp"]]
    assert got == ["2026-09-28T13:35:00+00:00", "2026-09-28T13:40:00+00:00"]


def test_naive_window_bounds_are_interpreted_as_utc_not_local(
    make_parquet: Callable[..., Path],
) -> None:
    """A bare date string must not be read in Europe/Oslo. Two hours of bars
    would silently vanish or appear, depending on the season."""
    path = make_parquet(rows=4)
    aware = load_bars(path, start=ts("2026-09-28T13:35:00Z"))
    naive = load_bars(path, start="2026-09-28 13:35")
    assert list(naive["timestamp"]) == list(aware["timestamp"])


def test_out_of_order_input_is_sorted_before_the_window_is_applied(
    make_parquet: Callable[..., Path], bars_frame: Callable[..., pd.DataFrame]
) -> None:
    """Masking a positionally-misaligned frame drops the wrong rows — the bug
    trade-flow's bar_source.py:396 comment exists to prevent."""
    shuffled = bars_frame(6).iloc[[3, 0, 5, 1, 4, 2]]
    df = load_bars(make_parquet(frame=shuffled))
    assert df["timestamp"].is_monotonic_increasing
    assert len(df) == 6


def test_an_empty_window_returns_the_contract_not_an_empty_frame(
    make_parquet: Callable[..., Path],
) -> None:
    """Zero rows is a legitimate answer; zero COLUMNS is a broken contract that
    only shows up two functions later."""
    df = load_bars(make_parquet(rows=4), start="2030-01-01")
    assert len(df) == 0
    assert list(df.columns) == list(BAR_COLUMNS)


def test_a_reversed_window_raises_rather_than_returning_nothing(
    make_parquet: Callable[..., Path],
) -> None:
    """end <= start yields an empty frame that looks exactly like 'no data here'."""
    with pytest.raises(ValueError, match="start"):
        load_bars(
            make_parquet(rows=4), start="2026-09-28T13:45Z", end="2026-09-28T13:30Z"
        )


# --------------------------------------------------------------------------- #
# Against real lake output. The synthetic fixtures above test the contract; this
# tests that the contract matches what trade-flow actually writes.
# --------------------------------------------------------------------------- #

FIXTURE = Path(__file__).parent / "fixtures" / "AAPL_min5_sample.parquet"


def test_a_real_lake_export_satisfies_the_contract() -> None:
    df = load_bars(FIXTURE)
    assert list(df.columns) == list(BAR_COLUMNS)
    assert df.attrs["price_basis"] == "adjusted"
    assert len(df) == 120
    assert df["timestamp"].is_monotonic_increasing
    assert df["timestamp"].diff().dropna().min() == pd.Timedelta("5min")


def test_real_bars_are_internally_consistent() -> None:
    """high >= max(open, close) >= min(open, close) >= low, on every bar.

    If the column mapping were ever transposed, every downstream return would
    still compute — to the wrong number. This is the cheapest check that the
    columns mean what their names say.
    """
    df = load_bars(FIXTURE)
    assert (df["high"] >= df[["open", "close"]].max(axis=1)).all()
    assert (df["low"] <= df[["open", "close"]].min(axis=1)).all()
    assert (df["volume"] >= 0).all()
