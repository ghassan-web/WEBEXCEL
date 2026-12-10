"""Sheet selection must limit parsing before any upload/archive writes."""
from io import BytesIO
import unittest
from unittest.mock import patch

from openpyxl import Workbook
from app.services import excel_service


class InfopackSheetSelectionTests(unittest.TestCase):
    def setUp(self):
        wb = Workbook()
        wb.active.title = "Summary"
        wb.active.append(["Year", "Premium", "Total"])
        wb.active.append([2025, 100, 200])
        sheet = wb.create_sheet("List of big loss")
        sheet.append(["Loss Ref", "Insured", "DOL", "Gross", "Currency"])
        sheet.append(["00123", "PT Contoh", "12 Oktober 2023", 500, "IDR"])
        buffer = BytesIO()
        wb.save(buffer)
        self.raw = buffer.getvalue()
        wb.close()

    def test_list_only_does_not_read_sheet_contents(self):
        with patch.object(excel_service, "_read_excel_with_header_row", side_effect=AssertionError("Sheet contents must not be parsed")):
            info = excel_service.inspect_excel_workbook(self.raw, infopack_headers=True, list_only=True)
        self.assertEqual(info["available_sheets"], ["Summary", "List of big loss"])
        self.assertEqual(info["sheet_columns"], {})
        self.assertEqual(info["scanned_sheets"], [])
        self.assertTrue(info["list_only"])

    def test_only_selected_sheet_is_read(self):
        with patch.object(excel_service, "read_infopack_sheet", wraps=excel_service.read_infopack_sheet) as read:
            info = excel_service.inspect_excel_workbook(self.raw, infopack_headers=True, sheet_names=["List of big loss"])
        self.assertEqual([call.args[1] for call in read.call_args_list], ["List of big loss"])
        self.assertEqual(list(info["sheet_columns"]), ["List of big loss"])
        self.assertEqual(info["default_sheet"], "List of big loss")
        self.assertEqual(info["available_sheets"], ["Summary", "List of big loss"])

    def test_default_all_sheets_is_unchanged(self):
        with patch.object(excel_service, "_read_excel_with_header_row", wraps=excel_service._read_excel_with_header_row) as read:
            info = excel_service.inspect_excel_workbook(self.raw)
        self.assertEqual([call.args[1] for call in read.call_args_list], ["Summary", "List of big loss"])
        self.assertEqual(info["scanned_sheets"], info["available_sheets"])

    def test_multiple_selected_sheets_use_workbook_order_without_duplicates(self):
        self.assertEqual(excel_service.select_workbook_sheets(["A", "B", "C"], ["C", "A", "C"]), ["A", "C"])

    def test_invalid_selection_is_rejected_instead_of_falling_back_to_all(self):
        for selected in ([], ["missing"], [""], ["A", "missing"]):
            with self.subTest(selected=selected), self.assertRaises(ValueError):
                excel_service.select_workbook_sheets(["A", "B"], selected)

    def test_encrypted_list_only_uses_password_and_still_skips_content_scan(self):
        with patch.object(excel_service, "is_excel_encrypted", return_value=True), patch.object(
            excel_service, "read_excel_with_password", return_value=BytesIO(self.raw)
        ) as decrypt, patch.object(excel_service, "_read_excel_with_header_row", side_effect=AssertionError("No content scan")):
            info = excel_service.inspect_excel_workbook(b"encrypted", password="test-password", list_only=True)
        decrypt.assert_called_once_with(b"encrypted", password="test-password")
        self.assertEqual(len(info["available_sheets"]), 2)


if __name__ == "__main__":
    unittest.main()
