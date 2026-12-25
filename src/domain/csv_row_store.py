"""File-backed CSV row sequence with sparse logical-record seek cookies.

The source CSV remains authoritative. No database, sidecar, or temporary file is
created. Cookies are opaque TextIOWrapper positions and are only reused with a
new stream opened with the same encoding and newline policy.
"""
from __future__ import annotations

import csv
import hashlib
import os
import sys
import threading
import time
from contextlib import contextmanager
from collections import OrderedDict
from collections.abc import Iterator, Sequence
from pathlib import Path
from typing import TextIO, overload

MAX_CSV_FILE_BYTES = 512 * 1024 * 1024
MAX_CSV_FIELD_CHARS = 8 * 1024 * 1024
MAX_CSV_COLUMNS = 16_384
MAX_CSV_ROWS = 10_000_000
_CSV_PARSE_LOCK = threading.RLock()


@contextmanager
def _bounded_csv_field_size():
    """csv.field_size_limit はプロセス全体なので、変更中のparseを直列化する。"""
    with _CSV_PARSE_LOCK:
        previous = csv.field_size_limit()
        csv.field_size_limit(MAX_CSV_FIELD_CHARS)
        try:
            yield
        finally:
            csv.field_size_limit(previous)


CHECKPOINT_INTERVAL = 256
CACHE_MAX_ROWS = 512
# 覚えている行を返すとき、この秒数以内の確認結果は使い回す（_ensure_valid 参照）。
VALIDATION_REUSE_SECONDS = 0.5
CACHE_MAX_BYTES = 8 * 1024 * 1024
_VALIDATION_INTERVAL = 256
_SAMPLE_BYTES = 4096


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
    """Count actual shallow Python object sizes without encoding/copying fields."""
    return sys.getsizeof(row) + sum(sys.getsizeof(value) for value in row)


class CsvRowStore(Sequence[list[str]]):
    """Read-only, seekable logical CSV rows with bounded LRU caching."""

    def __init__(
        self,
        path: str | Path,
        *,
        encoding: str,
        dialect: type[csv.Dialect],
        column_count: int,
        expected_headers: Sequence[str] | None = None,
    ) -> None:
        self.path = Path(path)
        self.encoding = encoding
        self.dialect = dialect
        self.column_count = column_count
        self._expected_headers = tuple(expected_headers) if expected_headers is not None else None
        if column_count < 1 or column_count > MAX_CSV_COLUMNS:
            raise ValueError(f"CSVの列数が上限を超えています（最大 {MAX_CSV_COLUMNS:,} 列）")
        try:
            if self.path.stat().st_size > MAX_CSV_FILE_BYTES:
                raise ValueError(f"CSVファイルが大き過ぎます（最大 {MAX_CSV_FILE_BYTES // (1024 * 1024)} MiB）")
        except OSError as exc:
            raise RuntimeError("CSVファイルを確認できません。再読込してください。") from exc
        self._lock = threading.RLock()
        self._checkpoints: list[tuple[int, int]] = []
        self._cache: OrderedDict[int, tuple[str, ...]] = OrderedDict()
        self._cache_bytes = 0
        self._closed = False
        self._fingerprint = self._stat_fingerprint()
        self._validated_at = time.monotonic()
        self._length = self._build_index()

    def _sample_fingerprint(self) -> bytes:
        """Detect common same-size/same-mtime edits without hashing the whole file."""
        digest = hashlib.blake2b(digest_size=16)
        with self.path.open("rb") as stream:
            size = os.fstat(stream.fileno()).st_size
            offsets = (0, max(0, size // 2 - _SAMPLE_BYTES // 2), max(0, size - _SAMPLE_BYTES))
            for offset in offsets:
                stream.seek(offset)
                digest.update(stream.read(_SAMPLE_BYTES))
        return digest.digest()

    def _stat_fingerprint(self) -> tuple[int, int, int, int, int, bytes]:
        try:
            stat = self.path.stat()
            sample = self._sample_fingerprint()
            # Re-stat after sampling to avoid combining metadata from opposite
            # sides of a concurrent replace/write.
            after = self.path.stat()
        except OSError as exc:
            raise RuntimeError("CSVファイルが削除または置換されました。再読込してください。") from exc
        before_key = (stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns)
        after_key = (after.st_dev, after.st_ino, after.st_size, after.st_mtime_ns, after.st_ctime_ns)
        if before_key != after_key:
            raise RuntimeError("CSVファイルの状態が確認中に変更されました。再読込してください。")
        return (*after_key, sample)

    def _ensure_valid(self, *, force: bool = False) -> None:
        """読み込んだ後にファイルが変わっていないか確かめる。

        確認は stat 2 回と標本の読み取り 3 回で、共有フォルダではそのたびに通信が要る。
        画面を 1 回更新するだけで何十回も呼ばれるので、覚えている行を返すだけのとき
        （force=False）は、直前 VALIDATION_REUSE_SECONDS 秒以内の確認結果を使い回す。
        覚えている行は確認済みの内容なので、古い内容と新しい内容が混ざることはない。
        ファイルから実際に読むとき（_open）は、毎回 force=True で確かめる。
        """
        if self._closed:
            raise ValueError("CSV row store is closed")
        now = time.monotonic()
        if not force and now - self._validated_at < VALIDATION_REUSE_SECONDS:
            return
        if self._stat_fingerprint() != self._fingerprint:
            raise RuntimeError("CSVファイルが読み込み後に変更されました。再読込してください。")
        self._validated_at = now

    def _open(self) -> TextIO:
        self._ensure_valid(force=True)
        stream = self.path.open("r", encoding=self.encoding, errors="strict", newline="")
        try:
            stat = os.fstat(stream.fileno())
            path_stat = self.path.stat()
            # Windows may report different inode/ctime metadata for a path
            # lookup and an already-open handle. Compare stable content metadata
            # here; the path fingerprint below additionally checks identity and
            # sampled contents to detect replacement without rejecting valid files.
            opened = (stat.st_size, stat.st_mtime_ns)
            current = (path_stat.st_size, path_stat.st_mtime_ns)
            if opened != current or self._stat_fingerprint() != self._fingerprint:
                raise RuntimeError("CSVファイルが読み込み後に変更されました。再読込してください。")
            return stream
        except Exception:
            stream.close()
            raise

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
        with _bounded_csv_field_size(), self._open() as stream:
            reader = csv.reader(_ReadlineIterator(stream), self.dialect)
            header = next(reader, None)
            if self._expected_headers is not None and tuple(
                cell.strip() for cell in (header or [])
            ) != self._expected_headers:
                raise RuntimeError("CSVヘッダーが読み込み中に変更されました。再読込してください。")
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
                    # 裏スレッドで読むとき、画面スレッドに順番を譲る（GIL を手放す）。
                    time.sleep(0)
                count += 1
                if count > MAX_CSV_ROWS:
                    raise ValueError(f"CSVの行数が上限を超えています（最大 {MAX_CSV_ROWS:,} 行）")
        self._ensure_valid(force=True)
        return count

    def __eq__(self, other: object) -> bool:
        """Keep legacy list-style equality for callers and existing tests."""
        if isinstance(other, Sequence) and not isinstance(other, (str, bytes)):
            return list(self) == list(other)
        return False

    def validate(self) -> None:
        """Validate the source even when a caller can satisfy a read from cache.

        覚えている値を返す前の確認なので、直前の確認結果を使い回せる（_ensure_valid 参照）。
        """
        with self._lock:
            self._ensure_valid()

    def __len__(self) -> int:
        with self._lock:
            self._ensure_valid()
            return self._length

    def _remember(self, index: int, row: tuple[str, ...]) -> None:
        size = _row_size(row)
        previous = self._cache.pop(index, None)
        if previous is not None:
            self._cache_bytes -= _row_size(previous)
        # An individually oversized row is returned to the caller but never
        # retained. This avoids evicting the entire useful working set.
        if size > CACHE_MAX_BYTES:
            return
        self._cache[index] = row
        self._cache_bytes += size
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
        with _bounded_csv_field_size(), self._open() as stream:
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
            row_values = list(self._read_at(normalized_index))
            self._ensure_valid()
            return row_values

    def __iter__(self) -> Iterator[list[str]]:
        with self._lock:
            self._ensure_valid()
        # A dedicated stream avoids sharing a mutable cursor with random access.
        # csv.field_size_limit is process-global. Hold its guard only while
        # parsing one logical record, never across a generator yield: callers
        # may pause an iterator while another thread performs random access.
        with self._open() as stream:
            reader = csv.reader(_ReadlineIterator(stream), self.dialect)
            with _bounded_csv_field_size():
                header = next(reader, None)
            if self._expected_headers is not None and tuple(
                cell.strip() for cell in (header or [])
            ) != self._expected_headers:
                raise RuntimeError("CSVヘッダーが読み込み後に変更されました。再読込してください。")
            yielded = 0
            while True:
                with _bounded_csv_field_size():
                    try:
                        raw = next(reader)
                    except StopIteration:
                        break
                normalized = self._normalize(raw)
                if normalized is None:
                    continue
                if yielded % _VALIDATION_INTERVAL == 0:
                    # ファイルから読んでいる最中なので、確認結果は使い回さない。
                    with self._lock:
                        self._ensure_valid(force=True)
                with self._lock:
                    if self._closed:
                        raise ValueError("CSV row store is closed")
                    self._remember(yielded, normalized)
                yielded += 1
                yield list(normalized)
        with self._lock:
            self._ensure_valid(force=True)

    @property
    def cached_row_count(self) -> int:
        with self._lock:
            return len(self._cache)

    @property
    def cached_bytes(self) -> int:
        """Shallow Python object-size estimate for the row cache."""
        with self._lock:
            return self._cache_bytes

    @property
    def checkpoint_count(self) -> int:
        with self._lock:
            return len(self._checkpoints)

    def close(self) -> None:
        with self._lock:
            if self._closed:
                return
            self._closed = True
            self._cache.clear()
            self._cache_bytes = 0
            self._checkpoints.clear()
