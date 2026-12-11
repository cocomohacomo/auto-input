"""Generate and benchmark a deterministic large CSV against the production reader.

Run on Linux:
    python scripts/benchmark_csv_memory.py --rows 100000

The CSV is generated in a temporary directory and removed automatically.
"""
from __future__ import annotations

import argparse
import csv
import json
import random
import resource
import tempfile
import time
from pathlib import Path
import sys

# Running a script by path puts scripts/ (not the repository root) on sys.path.
# Add the project root so the benchmark imports the same production package as CI tests.
PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.domain.csv_row_store import CsvRowStore
from src.services.data_reader import read_csv


def peak_rss_kib() -> int:
    """Return process high-water RSS in KiB (Linux runner)."""
    return int(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rows", type=int, default=100_000)
    args = parser.parse_args()
    if args.rows < 1:
        parser.error("--rows must be positive")

    with tempfile.TemporaryDirectory(prefix="auto-input-csv-bench-") as temp_dir:
        csv_path = Path(temp_dir) / f"synthetic-{args.rows}.csv"
        with csv_path.open("w", encoding="utf-8", newline="") as stream:
            writer = csv.writer(stream, lineterminator="\n")
            writer.writerow(["id", "name", "department", "note"])
            for index in range(args.rows):
                writer.writerow([
                    index,
                    f"利用者{index:06d}",
                    f"部署{index % 40:02d}",
                    f"テストデータ行{index:06d}・CSVメモリ測定用",
                ])

        file_bytes = csv_path.stat().st_size
        rss_before = peak_rss_kib()
        started = time.perf_counter()
        data = read_csv(csv_path)
        read_seconds = time.perf_counter() - started

        assert len(data.rows) == args.rows
        assert data.raw_rows == []
        assert isinstance(data.rows, CsvRowStore)

        # Measure bounded random access independently from the initial index scan.
        sample_count = min(args.rows, 1_000)
        rng = random.Random(0)
        sample_indices = [rng.randrange(args.rows) for _ in range(sample_count)]
        random_started = time.perf_counter()
        random_values = [data.rows[index][0] for index in sample_indices]
        random_access_seconds = time.perf_counter() - random_started
        assert len(random_values) == sample_count
        assert data.workbook is not None
        last_value = data.workbook.resolve(
            csv_path.stem,
            f"D{args.rows + 1}",
        )
        grid = data.workbook.load_grid(csv_path.stem)
        assert last_value == f"テストデータ行{args.rows - 1:06d}・CSVメモリ測定用"
        assert grid is not None and grid.truncated

        result = {
            "rows": args.rows,
            "columns": len(data.headers),
            "file_bytes": file_bytes,
            "read_seconds": round(read_seconds, 4),
            "random_access_count": sample_count,
            "random_access_seconds": round(random_access_seconds, 4),
            "row_cache_entries": data.rows.cached_row_count,
            "row_checkpoint_count": data.rows.checkpoint_count,
            "row_cache_estimated_bytes": data.rows.cached_bytes,
            "peak_rss_kib_before_read": rss_before,
            "peak_rss_kib_after_read_and_view": peak_rss_kib(),
            "peak_rss_delta_kib": max(0, peak_rss_kib() - rss_before),
            "raw_rows_count": len(data.raw_rows),
            "cached_cell_count": data.workbook.cached_cell_count,
            "sheet_view_rows": grid.row_count,
            "sheet_view_columns": grid.column_count,
            "last_cell_lookup": last_value,
        }
        print(json.dumps(result, ensure_ascii=False, indent=2))
        data.workbook.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
