"""Benchmark adversarial merge-origin lookup without opening workbook files."""
from __future__ import annotations

import argparse
import json
import statistics
import sys
import time
from pathlib import Path

# Running a script by path puts scripts/, not the repository root, on sys.path.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.services.data_reader import _MergeOriginIndex


def percentile(values: list[float], fraction: float) -> float:
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, int((len(ordered) - 1) * fraction))]


def old_prefix_lookup(
    ranges: list[tuple[int, int, int, int, tuple[int, int]]],
    prefix_max_rows: list[int],
    coordinate: tuple[int, int],
) -> tuple[int, int] | None:
    row, column = coordinate
    index = len(ranges) - 1
    while index >= 0 and prefix_max_rows[index] >= row:
        min_row, min_col, max_row, max_col, origin = ranges[index]
        if min_row <= row <= max_row and min_col <= column <= max_col:
            return origin
        index -= 1
    return None


def run(range_count: int, repeats: int) -> dict[str, float | int]:
    # One full-height rectangle in the last column, plus many short, disjoint
    # rectangles in column A. A miss below all short rectangles is the
    # pathological case for a cumulative prefix maximum.
    ranges = [(1, 16_384, 1_048_576, 16_384, (1, 16_384))]
    ranges.extend(
        (row, 1, row + 1, 1, (row, 1))
        for row in range(1, range_count * 2, 2)
    )
    ranges.sort(key=lambda item: (item[0], item[1]))
    index = _MergeOriginIndex(ranges)
    prefix: list[int] = []
    maximum = 0
    for item in ranges:
        maximum = max(maximum, item[2])
        prefix.append(maximum)

    miss = (range_count * 2 + 100, 1)
    hit = (range_count * 2 - 1, 1)
    if index.get(miss) is not None or index.get(hit) != (hit[0], 1):
        raise AssertionError("merge index returned an incorrect result")
    if old_prefix_lookup(ranges, prefix, miss) is not None:
        raise AssertionError("baseline returned an incorrect result")

    new_miss: list[float] = []
    old_miss: list[float] = []
    new_hit: list[float] = []
    for _ in range(repeats):
        start = time.perf_counter()
        index.get(miss)
        new_miss.append(time.perf_counter() - start)

        start = time.perf_counter()
        old_prefix_lookup(ranges, prefix, miss)
        old_miss.append(time.perf_counter() - start)

        start = time.perf_counter()
        index.get(hit)
        new_hit.append(time.perf_counter() - start)

    return {
        "ranges": len(ranges),
        "repeats": repeats,
        "new_miss_p50_ms": statistics.median(new_miss) * 1000,
        "new_miss_p95_ms": percentile(new_miss, 0.95) * 1000,
        "old_prefix_miss_p50_ms": statistics.median(old_miss) * 1000,
        "old_prefix_miss_p95_ms": percentile(old_miss, 0.95) * 1000,
        "new_hit_p50_ms": statistics.median(new_hit) * 1000,
        "new_hit_p95_ms": percentile(new_hit, 0.95) * 1000,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--ranges", nargs="+", type=int, default=[10_000, 100_000])
    parser.add_argument("--repeats", type=int, default=100)
    args = parser.parse_args()
    if args.repeats < 1 or any(value < 1 for value in args.ranges):
        parser.error("ranges and repeats must be positive")
    print(json.dumps(
        [run(count, args.repeats) for count in args.ranges],
        ensure_ascii=False,
        indent=2,
    ))


if __name__ == "__main__":
    main()
