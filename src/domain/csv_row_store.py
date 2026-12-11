"""File-backed CSV row sequence with sparse logical-record seek cookies.

The source CSV remains authoritative. No database, sidecar, or temporary file is
created. Cookies are opaque TextIOWrapper positions and are only reused with a
new stream opened with the same encoding and newline policy.
"""
from __future__ import annotations

import csv
import threading
from collections import OrderedDict
from collections.abc import Iterator, Sequence
from pathlib import Path
from typing import TextIO, overload

CHECKPOINT_INTERVAL = 256
CACHE_MAX_ROWS = 512
CACHE_MAX_BYTES = 8 * 1024 * 1024


class _ReadlineIterator:
    """Preserve TextIOWrapper.tell() while csv.reader consumes physical lines."""

    def __init__(self, stream: TextIO) -> None:
        self._stream = stream

    def __iter__(self) -> _ReadlineIterator:
        return self

    def __next__(self) -> str:
        line = self._stream.readline()
        if line == "":
            raise StopIteration
        return line


def _row_size(row: tuple[str, ...]) -> int:
    return sum(len(value.encode("utf-8", errors="replace")) for value in row) + 64


class CsvRowStore(Sequence[list[str]]):
    """Read-only, seekable logical CSV rows with bounded LRU caching."""

    def __init__(
        self,
        path: str | Path,
        *,
        encoding: str,
        dialect: type[csv.Dialect],
        column_count: int,
    ) -> None:
        self.path = Path(path)
        self.encoding = encoding
        self.dialect = dialect
        self.column_count = column_count
        self._lock = threading.RLock()
        self._checkpoints: list[tuple[int, int]] = []
        self._cache: OrderedDict[int, tuple[str, ...]] = OrderedDict()
        self._cache_bytes = 0
        self._closed = False
        self._fingerprint = self._stat_fingerprint()
        self._length = self._build_index()

    def _stat_fingerprint(self) -> tuple[int, int, int, int]:
        stat = self.path.stat()
        return (stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns)

    def _ensure_valid(self) -> None:
        if self._closed:
            raise ValueError("CSV row store is closed")
        if self._stat_fingerprint() != self._fingerprint:
            raise RuntimeError("CSVファイルが読み込み後に変更されました。再読込してください。")

    def _open(self) -> TextIO:
        return self.path.open("r", encoding=self.encoding, errors="strict", newline="")

    def _normalize(self, row: list[str]) -> tuple[str, ...] | None:
        values = [value.strip() for value in row[: self.column_count]]
        if len(values) < self.column_count:
            values.extend([""] * (self.column_count - len(values)))
        if not any(values):
            return None
        return tuple(values)

    def _build_index(self) -> int:
        """Scan once, retaining only one opaque cookie per checkpoint interval."""
        count = 0
        with self._open() as stream:
            reader = csv.reader(_ReadlineIterator(stream), self.dialect)
            next(reader, None)  # The first logical record is the header.
            while True:
                cookie = stream.tell()
                row = next(reader, None)
                if row is None:
                    break
                normalized = self._normalize(row)
                if normalized is None:
                    continue
                if count % CHECKPOINT_INTERVAL == 0:
                    self._checkpoints.append((count, cookie))
                count += 1
        self._ensure_valid()
        return count

    def __eq__(self, other: object) -> bool:
        """Keep legacy list-style equality for callers and existing tests."""
        if isinstance(other, Sequence) and not isinstance(other, (str, bytes)):
            return list(self) == list(other)
        return False

    def __len__(self) -> int:
        with self._lock:
            self._ensure_valid()
            return self._length

    def _remember(self, index: int, row: tuple[str, ...]) -> None:
        previous = self._cache.pop(index, None)
        if previous is not None:
            self._cache_bytes -= _row_size(previous)
        self._cache[index] = row
        self._cache_bytes += _row_size(row)
        while self._cache and (
            len(self._cache) > CACHE_MAX_ROWS or self._cache_bytes > CACHE_MAX_BYTES
        ):
            _, old = self._cache.popitem(last=False)
            self._cache_bytes -= _row_size(old)

    def _read_at(self, index: int) -> tuple[str, ...]:
        cached = self._cache.pop(index, None)
        if cached is not None:
            self._cache[index] = cached
            return cached

        checkpoint_number = index // CHECKPOINT_INTERVAL
        start_index, cookie = self._checkpoints[checkpoint_number]
        with self._open() as stream:
            stream.seek(cookie)
            reader = csv.reader(_ReadlineIterator(stream), self.dialect)
            current = start_index
            while current <= index:
                raw = next(reader, None)
                if raw is None:
                    raise RuntimeError("CSV index is inconsistent with the source file")
                normalized = self._normalize(raw)
                if normalized is None:
                    continue
                if current == index:
                    self._remember(index, normalized)
                    return normalized
                current += 1
        raise IndexError(index)

    @overload
    def __getitem__(self, index: int) -> list[str]: ...

    @overload
    def __getitem__(self, index: slice) -> list[list[str]]: ...

    def __getitem__(self, index: int | slice) -> list[str] | list[list[str]]:
        with self._lock:
            self._ensure_valid()
            if isinstance(index, slice):
                start, stop, step = index.indices(self._length)
                result = [list(self._read_at(i)) for i in range(start, stop, step)]
                self._ensure_valid()
                return result
            normalized_index = index
            if normalized_index < 0:
                normalized_index += self._length
            if normalized_index < 0 or normalized_index >= self._length:
                raise IndexError(index)
            row_values = [value for value in self._read_at(normalized_index)]
            self._ensure_valid()
            return row_values

    def __iter__(self) -> Iterator[list[str]]:
        with self._lock:
            self._ensure_valid()
        # A dedicated stream avoids sharing a mutable cursor with random access.
        with self._open() as stream:
            reader = csv.reader(_ReadlineIterator(stream), self.dialect)
            next(reader, None)  # Skip the header, matching ExcelData.rows.
            yielded = 0
            for raw in reader:
                normalized = self._normalize(raw)
                if normalized is None:
                    continue
                with self._lock:
                    if self._closed:
                        raise ValueError("CSV row store is closed")
                    self._remember(yielded, normalized)
                yielded += 1
                yield list(normalized)
        with self._lock:
            self._ensure_valid()

    @property
    def cached_row_count(self) -> int:
        return len(self._cache)

    @property
    def checkpoint_count(self) -> int:
        return len(self._checkpoints)

    def close(self) -> None:
        with self._lock:
            self._closed = True
            self._cache.clear()
            self._cache_bytes = 0
            self._checkpoints.clear()
