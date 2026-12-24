"""動作速度・メモリの改善が、結果を変えずに効いていることを確かめる。"""

from __future__ import annotations

import datetime
import io
import os
import subprocess
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path
from unittest.mock import patch

from openpyxl import Workbook
from openpyxl.styles import Font

from src.domain.nav_parse import notify_image_labels_changed, validate_nav_line
from src.domain.nav_parse.providers import reset_nav_label_providers, set_nav_label_providers
from src.domain.nav_parse.command import to_command
from src.services import data_reader
from src.services.data_reader import read_excel

ROOT = Path(__file__).resolve().parents[1]


class TestStartupDoesNotLoadHeavyLibraries(unittest.TestCase):
    def test_gui_import_leaves_openpyxl_and_numpy_unloaded(self) -> None:
        """openpyxl（numpy も連れてくる）はデータを開くとき、numpy は画像を探すときまで読まない。"""
        code = (
            "import sys; sys.path.insert(0, 'tests'); import _win_stub; import src.gui.app; "
            "print(','.join(m for m in ('openpyxl', 'numpy') if m in sys.modules))"
        )
        result = subprocess.run(
            [sys.executable, "-c", code],
            cwd=ROOT,
            capture_output=True,
            text=True,
            timeout=120,
            env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"},
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), "", "起動時に読み込まれている")


class TestXlsxReader(unittest.TestCase):
    def setUp(self) -> None:
        self.dir = tempfile.TemporaryDirectory()
        self.root = Path(self.dir.name)

    def tearDown(self) -> None:
        self.dir.cleanup()

    def _save(self, book: Workbook, name: str = "book.xlsx") -> Path:
        path = self.root / name
        book.save(path)
        return path

    def test_table_is_read_without_loading_the_whole_workbook(self) -> None:
        book = Workbook()
        sheet = book.active
        sheet.append(["名前", "日付"])
        sheet.append(["山田", datetime.date(2026, 4, 1)])
        path = self._save(book)
        import openpyxl

        real = openpyxl.load_workbook
        modes: list[bool] = []

        def spy(*args, **kwargs):  # noqa: ANN002, ANN003 - openpyxl と同じ引数
            modes.append(bool(kwargs.get("read_only")))
            return real(*args, **kwargs)

        with patch("openpyxl.load_workbook", side_effect=spy):
            data = read_excel(path)
            try:
                self.assertEqual(modes, [True], "表は読み取り専用モードで 1 回だけ読む")
                self.assertEqual(data.rows[0], ["山田", "2026/04/01"])
                assert data.workbook is not None
                self.assertEqual(data.workbook.resolve(sheet.title, "A2"), "山田")
                data.workbook.resolve(sheet.title, "B2")
                self.assertEqual(modes, [True, False], "セル参照で初めてブック全体を 1 回読む")
            finally:
                if data.workbook is not None:
                    data.workbook.close()

    def test_width_counts_formatted_empty_cells_and_pads_like_full_mode(self) -> None:
        book = Workbook()
        sheet = book.active
        sheet.append(["a", "b"])
        sheet.append([1, 2])
        sheet["F10"].font = Font(bold=True)  # 値の無い書式だけのセルも使用範囲に入る
        sheet["H3"] = "はみ出し"
        data = read_excel(self._save(book))
        try:
            self.assertEqual(data.headers, ["a", "b", "", "", "", "", "", ""])
            self.assertEqual(data.rows[0], ["1", "2", "", "", "", "", "", ""])
            self.assertEqual(data.rows[1][-1], "はみ出し")
            self.assertEqual(data.raw_rows[0][5].number_format, "General")
            self.assertIsNone(data.raw_rows[0][5].value)
        finally:
            if data.workbook is not None:
                data.workbook.close()

    def test_wrong_dimension_in_file_is_not_trusted(self) -> None:
        """ファイル内の範囲情報が実際より小さくても、表を切り詰めない。"""
        book = Workbook()
        sheet = book.active
        for index in range(5):
            sheet.append([f"r{index}", index])
        path = self._save(book)
        broken = self.root / "broken.xlsx"
        with zipfile.ZipFile(path) as source, zipfile.ZipFile(broken, "w") as target:
            for item in source.infolist():
                payload = source.read(item)
                if item.filename == "xl/worksheets/sheet1.xml":
                    payload = payload.replace(b'ref="A1:B5"', b'ref="A1:A1"')
                    self.assertIn(b'ref="A1:A1"', payload)
                target.writestr(item, payload)
        data = read_excel(broken)
        try:
            self.assertEqual(data.headers, ["r0", "0"])
            self.assertEqual(len(data.rows), 4)
        finally:
            if data.workbook is not None:
                data.workbook.close()

    def test_change_after_load_is_reported_before_cell_lookup(self) -> None:
        book = Workbook()
        book.active.append(["a"])
        book.active.append(["1"])
        path = self._save(book)
        data = read_excel(path)
        try:
            book.active["A2"] = "changed-and-longer"
            book.save(path)
            stat = path.stat()
            os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns + 5_000_000))
            assert data.workbook is not None
            with self.assertRaises(RuntimeError):
                data.workbook.resolve(book.active.title, "A2")
        finally:
            if data.workbook is not None:
                data.workbook.close()

    def test_cell_count_scan_matches_xml_parse_across_chunk_borders(self) -> None:
        book = Workbook()
        sheet = book.active
        for row in range(60):
            sheet.append([f"v{row}-{col}" if col % 2 else row * col for col in range(9)])
        path = self._save(book)
        with zipfile.ZipFile(path) as archive:
            payload = archive.read("xl/worksheets/sheet1.xml")
        expected = sum(
            1
            for _event, element in ET.iterparse(io.BytesIO(payload), events=("end",))
            if element.tag.rsplit("}", 1)[-1] == "c"
        )
        for chunk in (5, 37, 256, 4096, 1 << 20):
            with self.subTest(chunk=chunk), patch.object(data_reader, "_XLSX_SCAN_CHUNK", chunk):
                self.assertEqual(data_reader._scan_xlsx_sheet(io.BytesIO(payload), 0), expected)


class TestParseCaches(unittest.TestCase):
    def tearDown(self) -> None:
        reset_nav_label_providers()

    def test_to_command_is_reused_for_the_same_token(self) -> None:
        self.assertIs(to_command("[Tab]"), to_command("[Tab]"))

    def test_image_line_check_follows_label_changes(self) -> None:
        """画像コマンドの検査結果は覚えるが、画像のラベルが変われば調べ直す。"""
        labels = {"1": "ボタン"}
        set_nav_label_providers(image_label=lambda template_id: labels.get(template_id))
        self.assertFalse(validate_nav_line("[Image:1,rigth]").ok)
        self.assertFalse(validate_nav_line("[Image:1,rigth]").ok)
        labels["1"] = "rigth"  # 登録済みのラベルと同じ字面なら書き間違いではない
        notify_image_labels_changed()
        self.assertTrue(validate_nav_line("[Image:1,rigth]").ok)


if __name__ == "__main__":
    unittest.main()
