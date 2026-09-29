#!/usr/bin/env bash
# The sprint 009 runs after draw 1 of the month, in order. Each run's page and log land
# in its own directory under docs/findings/. Draw 1 ran as:
#   uv run jev-case report --snapshot $SNAP --symbol AAPL --start 2026-08-01 --end 2026-09-01
set -euo pipefail
cd "$(dirname "$0")/../.."
SNAP=data/snapshot/AAPL_min5_20250101T0000Z_20260902T0000Z.parquet

run() {  # name, cache dir, start, end
    mkdir -p "docs/findings/$1"
    { time uv run --frozen jev-case report --snapshot "$SNAP" --symbol AAPL \
        --start "$3" --end "$4" --cache-dir "$2" --out-dir "docs/findings/$1"; } \
        > "docs/findings/$1/run.log" 2>&1
    echo "$1 done: $(ls "$2" | wc -l) cache entries"
}

run aapl-2026-08-draw2 data/cache-draw2 2026-08-01 2026-09-01
run aapl-2026-08-draw3 data/cache-draw3 2026-08-01 2026-09-01
run aapl-year          data/cache       2025-09-02 2026-09-02
