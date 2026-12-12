"""実行中に作るファイル（証跡の画面・結果の CSV）の置き場所と書き方。

出力フォルダは設定「出力フォルダ」。空ならデータフォルダ（config.json と同じ場所）の output。
- [Screenshot] → <出力フォルダ>/screenshots/<名前>.png
- [WriteBack]  → <出力フォルダ>/結果_<シナリオ名>.csv（UTF-8 BOM 付き。追記）
"""

from __future__ import annotations

import csv
import io
import os
import re
import threading
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

RESULT_HEADER = ("日時", "シナリオ", "データファイル", "行", "キー", "項目", "値")
SCREENSHOT_SUBDIR = "screenshots"
_BAD_NAME_CHARS = re.compile(r'[\\/:*?"<>|\x00-\x1f]')
_WINDOWS_RESERVED_STEM = re.compile(r"^(?:CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(?:\..*)?$", re.IGNORECASE)
_write_lock = threading.Lock()


@dataclass(frozen=True)
class RowInfo:
    """書き出しに添える、いまの行の情報。"""

    row_number: int  # データの行番号（1 始まり。データが無ければ 0）
    flow_order: int
    key: str = ""  # いまの行の 1 列目の値


def safe_file_stem(text: str, fallback: str = "Scenario") -> str:
    """ファイル名に使えない文字を _ にする。"""
    stem = _BAD_NAME_CHARS.sub("_", text).strip(" .")
    if not stem:
        return fallback
    # Screenshot名は拡張子を付けても Windows の予約デバイス名になる場合がある。
    return f"_{stem}" if _WINDOWS_RESERVED_STEM.fullmatch(stem) else stem


def expand_screenshot_name(template: str, info: RowInfo, when: datetime | None = None) -> str:
    """{行} {日付} {時刻} {フロー}（英字の {row} {date} {time} {flow} も可）を置き換える。"""
    moment = when or datetime.now()
    name = template or "{日付}_{時刻}_行{行}"
    values = {
        "行": str(info.row_number),
        "row": str(info.row_number),
        "日付": moment.strftime("%Y%m%d"),
        "date": moment.strftime("%Y%m%d"),
        "時刻": moment.strftime("%H%M%S"),
        "time": moment.strftime("%H%M%S"),
        "フロー": str(info.flow_order),
        "flow": str(info.flow_order),
    }
    for key, value in values.items():
        name = name.replace("{" + key + "}", value)
    return safe_file_stem(name, fallback=moment.strftime("%Y%m%d_%H%M%S"))


def unique_path(folder: Path, stem: str, suffix: str) -> Path:
    """同じ名前があれば _2, _3 … を付ける（上書きしない）。"""
    path = folder / f"{stem}{suffix}"
    number = 2
    while path.exists():
        path = folder / f"{stem}_{number}{suffix}"
        number += 1
    return path


def result_file_path(output_dir: str, scenario_name: str) -> Path:
    return Path(output_dir) / f"結果_{safe_file_stem(scenario_name)}.csv"


def append_result(
    output_dir: str,
    scenario_name: str,
    data_file: str,
    info: RowInfo,
    item: str,
    value: str,
    when: datetime | None = None,
) -> Path:
    """結果の CSV に 1 行追記する。初めて作るときは見出しを書く。"""
    path = result_file_path(output_dir, scenario_name)
    moment = when or datetime.now()
    row = (
        moment.strftime("%Y/%m/%d %H:%M:%S"),
        scenario_name,
        os.path.basename(data_file),
        str(info.row_number) if info.row_number else "",
        info.key,
        item,
        value,
    )
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\r\n")
    with _write_lock:
        path.parent.mkdir(parents=True, exist_ok=True)
        new_file = not path.exists() or path.stat().st_size == 0
        if not new_file:
            # 既存ファイルが別用途・別形式なら追記せず、利用者のデータを壊さない。
            try:
                with path.open("r", encoding="utf-8-sig", newline="") as existing:
                    existing_header = next(csv.reader(existing), [])
            except (OSError, UnicodeError, csv.Error) as exc:
                raise ValueError(f"結果ファイル「{path.name}」の形式を確認できません") from exc
            if tuple(existing_header) != RESULT_HEADER:
                raise ValueError(
                    f"結果ファイル「{path.name}」の見出しが想定と異なります。"
                    "既存ファイルを別名で保存するか、正しい結果ファイルを指定してください"
                )
        if new_file:
            writer.writerow(RESULT_HEADER)
        writer.writerow(row)
        encoding = "utf-8-sig" if new_file else "utf-8"
        try:
            with open(path, "a", encoding=encoding, newline="") as handle:
                handle.write(buffer.getvalue())
        except PermissionError as exc:
            raise ValueError(
                f"結果ファイル「{path.name}」に書き込めません。Excel などで開いていたら閉じてください"
            ) from exc
    return path
