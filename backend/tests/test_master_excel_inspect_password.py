import asyncio
from io import BytesIO
from unittest.mock import patch

from fastapi import UploadFile

from app.routers.master import inspect_master_excel


def test_inspect_master_excel_passes_optional_password_to_workbook_inspector():
    workbook_info = {
        "available_sheets": [],
        "default_sheet": "",
        "sheet_columns": {},
        "sheet_samples": {},
        "sheet_row_counts": {},
    }

    for password in (None, "workbook-secret"):
        with patch(
            "app.routers.master.inspect_excel_workbook",
            return_value=workbook_info,
        ) as inspect_workbook:
            result = asyncio.run(
                inspect_master_excel(
                    tipe_data="OS Cedant",
                    cedant=None,
                    cedant_code=None,
                    excel_password=password,
                    file=UploadFile(
                        filename="claims.xlsx",
                        file=BytesIO(b"workbook"),
                    ),
                    db=None,
                    session_id="test-session",
                )
            )

        inspect_workbook.assert_called_once_with(b"workbook", password=password)
        assert result["status"] == "success"
