"""The report command: the window it resolves, the file it writes."""

from __future__ import annotations

from pathlib import Path
from typing import cast

import pandas as pd
import pytest
from test_report import FakeJev, session

from jevcase.cli import make_report, report_path, resolve_window
from jevcase.decide import HeuristicModel

BAR = pd.Timedelta(minutes=5)


def two_days() -> pd.DataFrame:
    frame = pd.concat(
        [session(78, "2026-07-15"), session(78, "2026-07-16")], ignore_index=True
    )
    frame.attrs["price_basis"] = "adjusted"
    return frame


def stamp(frame: pd.DataFrame, i: int) -> pd.Timestamp:
    return frame["timestamp"].iloc[i]


def test_the_default_window_is_the_whole_snapshot() -> None:
    frame = two_days()
    assert resolve_window(frame, None, None, None) == (
        stamp(frame, 0),
        stamp(frame, -1) + BAR,
    )


def test_limit_caps_the_bars_in_the_run() -> None:
    """--limit bounds a Jev bill: exactly N bars from start are decided on."""
    frame = two_days()
    start, end = resolve_window(frame, stamp(frame, 70), None, 10)
    assert (start, end) == (stamp(frame, 70), stamp(frame, 80))
    stamps = frame["timestamp"]
    assert int(((stamps >= start) & (stamps < end)).sum()) == 10


def test_a_limit_past_the_data_stops_at_the_data() -> None:
    frame = two_days()
    assert (
        resolve_window(frame, stamp(frame, 150), None, 50)[1] == stamp(frame, -1) + BAR
    )


def test_limit_and_end_together_take_the_earlier() -> None:
    frame = two_days()
    assert resolve_window(frame, stamp(frame, 10), stamp(frame, 15), 10)[1] == stamp(
        frame, 15
    )


@pytest.mark.parametrize("limit", [0, -3])
def test_a_nonpositive_limit_is_refused(limit: int) -> None:
    with pytest.raises(ValueError, match="limit"):
        resolve_window(two_days(), None, None, limit)


def test_an_empty_window_is_refused() -> None:
    frame = two_days()
    with pytest.raises(ValueError, match="no bars"):
        resolve_window(frame, stamp(frame, 20), stamp(frame, 20), None)
    with pytest.raises(ValueError, match="no bars"):
        resolve_window(frame, cast(pd.Timestamp, stamp(frame, -1) + BAR), None, None)


STAMPS = pd.DataFrame(
    {"timestamp": pd.to_datetime(["2026-08-01T00:00Z", "2026-09-01T00:00Z"], utc=True)}
)


def test_the_file_name_carries_symbol_and_window() -> None:
    start, end = stamp(STAMPS, 0), stamp(STAMPS, 1)
    path = report_path(Path("docs/reports"), "AAPL", start, end)
    assert path == Path("docs/reports/AAPL-20260801T0000Z-20260901T0000Z.html")


def test_make_report_writes_the_page_and_returns_its_absolute_path(
    tmp_path: Path,
) -> None:
    frame = two_days()
    start, end = stamp(frame, 60), stamp(frame, 100)
    out = make_report(
        frame,
        symbol="SYN",
        start=start,
        end=end,
        jev=FakeJev(),
        heuristic=HeuristicModel(),
        snapshot="SYN_fixture.parquet",
        command="jev-case report --snapshot SYN_fixture.parquet --symbol SYN",
        run_date="2026-09-29",
        out_dir=tmp_path / "reports",
    )
    assert out.is_absolute()
    assert (
        out == (tmp_path / "reports" / report_path(Path(), "SYN", start, end)).resolve()
    )
    page = out.read_text()
    assert "SYN_fixture.parquet" in page and 'id="big_move"' in page
    assert "jev-test beside heuristic-v1" in page  # each model under its own label
    # FakeJev is rate-limited on every seventh call; the pair drops those bars
    # from both arms rather than comparing different decisions.
    assert 'data-k="heur-big_move-excluded">' in page and "other_arm" in page
    # History before start is used, but only the window is decided on.
    assert "2026-07-15 14:30" in page  # bar 60 in New York time, the first decision


@pytest.mark.live
def test_live_report_over_one_trading_day(tmp_path: Path) -> None:
    """AAPL 2026-08-03 from bar 21 to the close, through the real API: 57 calls."""
    import os

    from typesafe_sdk import TypeSafeClient

    from jevcase.bars import load_bars
    from jevcase.decide import JevModel, ResponseCache

    if not os.environ.get("TYPESAFE_API_KEY"):
        env = Path(__file__).resolve().parent.parent / ".env"
        for line in env.read_text().splitlines() if env.exists() else []:
            if line.startswith("TYPESAFE_API_KEY="):
                os.environ["TYPESAFE_API_KEY"] = line.split("=", 1)[1].strip()
    bars = load_bars(Path(__file__).parent / "fixtures" / "AAPL_min5_sample.parquet")
    start, end = stamp(bars, 21), stamp(bars, 78)
    with TypeSafeClient() as client:
        out = make_report(
            bars,
            symbol="AAPL",
            start=start,
            end=end,
            jev=JevModel(client, cache=ResponseCache(tmp_path / "cache")),
            heuristic=HeuristicModel(),
            snapshot="AAPL_min5_sample.parquet",
            command="live test",
            run_date="live",
            out_dir=tmp_path,
        )
    page = out.read_text()
    assert "jev-" in page and 'id="usage"' in page
    assert "Fresh calls / from cache</td><td>57 / 0" in page


class _NoClient:
    """Stands in for TypeSafeClient: the command must not reach the network here."""

    def __init__(self, **_: object) -> None: ...

    def __enter__(self) -> _NoClient:
        return self

    def __exit__(self, *_: object) -> None: ...


def _invoke(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, *extra: str
) -> Path | None:
    """Run `jev-case report` on a fixture snapshot and return the cache directory
    the Jev arm was given."""
    import typesafe_sdk
    from typer.testing import CliRunner

    from jevcase import cli

    seen: dict[str, object] = {}

    def capture(bars: object, **kw: object) -> Path:
        seen["jev"] = kw["jev"]
        return tmp_path / "page.html"

    monkeypatch.setattr(typesafe_sdk, "TypeSafeClient", _NoClient)
    monkeypatch.setattr(cli, "make_report", capture)
    monkeypatch.setenv("TYPESAFE_API_KEY", "test-only")
    snapshot = Path(__file__).parent / "fixtures" / "AAPL_min5_sample.parquet"
    run = CliRunner().invoke(
        cli.app, ["report", "--snapshot", str(snapshot), "--symbol", "AAPL", *extra]
    )
    assert run.exit_code == 0, run.output
    cache = getattr(seen["jev"], "cache", None)
    return getattr(cache, "directory", None)


def test_the_cache_defaults_to_data_cache(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from jevcase.cli import REPO

    assert _invoke(monkeypatch, tmp_path) == REPO / "data" / "cache"


def test_a_second_draw_gets_its_own_cache(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A second draw of a window must not read, or overwrite, the first draw's answers."""
    other = tmp_path / "draw2"
    assert _invoke(monkeypatch, tmp_path, "--cache-dir", str(other)) == other
