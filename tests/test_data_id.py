"""データ ID 解決のテスト。"""

import unittest

from src.domain.models import ExcelData
from src.domain.scope import header_name_to_data_id, resolve_data_value


class TestDataId(unittest.TestCase):
    """列付番・値解決。"""

    def test_column_count(self) -> None:
        excel = ExcelData(headers=["a", "b", ""], rows=[["1", "2", "3"]])
        self.assertEqual(excel.column_count, 3)

    def test_resolve_by_id(self) -> None:
        excel = ExcelData(headers=["Name", "Age"], rows=[["Taro", "20"]])
        self.assertEqual(resolve_data_value(excel, 0, 1), "Taro")
        self.assertEqual(resolve_data_value(excel, 0, 2), "20")

    def test_header_name_to_data_id(self) -> None:
        headers = ["Name", "Age"]
        self.assertEqual(header_name_to_data_id(headers, "Age"), 2)
        self.assertIsNone(header_name_to_data_id(headers, "Missing"))


if __name__ == "__main__":
    unittest.main()
