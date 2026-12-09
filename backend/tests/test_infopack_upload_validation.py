import json
import unittest
from datetime import date
from decimal import Decimal
from io import BytesIO
from unittest.mock import patch

from fastapi import HTTPException
from openpyxl import Workbook
from openpyxl.styles import PatternFill

from app.services import excel_service
from app.routers.master import (
    _auto_mapping_for_catalog,
    _auto_match_headers_for_sheet,
    _build_workflow_infopack_row,
    _match_infopack_mapping_header,
    _find_identical_mapping_version,
    _extract_infopack_row,
    _infer_headerless_loss_ref,
    _is_infopack_summary_row,
    _infopack_rule_mapping,
    _missing_infopack_mapping_rule_fields,
    _normalize_requested_mapping,
    _raw_value,
    _select_legacy_mapping_version,
    _suggest_existing_mapping,
    _table_headers,
    _target_schema_for_catalog,
    _validate_required_mapping_catalog,
    _validate_infopack_headers,
    _validate_infopack_mapping_rules,
    _validate_infopack_rows,
    _workflow_mapping_status,
    get_upload_table_mapping,
)
from app.models.database import WEBOS_TABLES
from app.models.models import MasterOsCedant, MasterOsInfopack, ScannedSchema
from app.services.excel_service import ingest_excel_raw


class InfopackUploadValidationTests(unittest.TestCase):
    def test_master_and_upload_archive_models_use_rekonsiliasi_schema(self):
        for model in (MasterOsCedant, MasterOsInfopack, ScannedSchema):
            with self.subTest(model=model.__name__):
                self.assertEqual(model.__table__.schema, "public")
        self.assertEqual(WEBOS_TABLES["raw_rows"], "webos_raw_rows")

    def setUp(self):
        self.headers = [
            "Loss Ref", "Date of Loss", "COB", "Gross", "TSI",
            "Surplus Outstanding", "Insured Name",
        ]
        self.mapping = _auto_match_headers_for_sheet(self.headers, True, {})

    def test_extracts_required_fields_using_existing_db_names(self):
        row = _extract_infopack_row(
            {
                "data": {
                    "Loss Ref": "CLM-001",
                    "Date of Loss": "2025-03-14",
                    "COB": "Property",
                    "Gross": "1,234.56",
                    "TSI": "2,500.00",
                    "Surplus Outstanding": "750.00",
                    "Insured Name": "Example insured",
                }
            },
            "C001",
            "3",
            "2025",
            "infopack.xlsx",
            "Sheet1",
            0,
            self.mapping,
        )

        self.assertEqual(row["dol"], date(2025, 3, 14))
        self.assertEqual(row["cob"], "Property")
        self.assertEqual(row["gross"], Decimal("1234.56"))
        self.assertEqual(row["tsi"], Decimal("2500.00"))
        self.assertEqual(row["loss_ref"], "CLM-001")
        self.assertEqual(row["surplus_outstanding"], "750.00")

    def test_extracts_and_accepts_blank_values_when_headers_exist(self):
        row = _extract_infopack_row(
            {
                "data": {
                    "Loss Ref": "CLM-001",
                    "Date of Loss": None,
                    "COB": "Property",
                    "Gross": None,
                    "TSI": None,
                    "Surplus Outstanding": None,
                    "Insured Name": "Example insured",
                }
            },
            "C001",
            "3",
            "2025",
            "infopack.xlsx",
            "Sheet1",
            0,
            self.mapping,
        )

        self.assertIsNone(row["dol"])
        self.assertIsNone(row["gross"])
        self.assertIsNone(row["surplus_outstanding"])
        _validate_infopack_rows({0: row})

    def test_infopack_headers_require_loss_ref_and_dol_but_not_optional_fields(self):
        headers = ["Gross", "Policy Number"]
        mapping = _auto_match_headers_for_sheet(headers, True, {})

        with self.assertRaises(HTTPException) as raised:
            _validate_infopack_headers(headers, mapping)
        self.assertIn("Loss Ref", raised.exception.detail)
        self.assertIn("DOL", raised.exception.detail)

        headers.extend(["Claim No", "Date of Loss"])
        mapping = _auto_match_headers_for_sheet(headers, True, {})
        _validate_infopack_headers(headers, mapping)

    def test_infopack_headers_ignore_unavailable_optional_source(self):
        _validate_infopack_headers(
            ["Claim No", "Date of Loss", "Gross"],
            {
                "loss_ref": "Claim No",
                "dol": "Date of Loss",
                "gross": "Claim Amount",
            },
        )

    def test_infopack_headers_allow_missing_optional_fields(self):
        headers = ["Loss Ref", "DOL", "COB"]
        mapping = _auto_match_headers_for_sheet(headers, True, {})

        _validate_infopack_headers(headers, mapping)

    def test_rejects_rows_with_invalid_dol_but_ignores_optional_amounts(self):
        row = _extract_infopack_row(
            {
                "data": {
                    "Loss Ref": "CLM-001",
                    "Date of Loss": "not-a-date",
                    "COB": "Property",
                    "Gross": "not-a-number",
                    "TSI": "2,500.00",
                    "Surplus Outstanding": "750.00",
                }
            },
            "C001",
            "3",
            "2025",
            "infopack.xlsx",
            "Sheet1",
            0,
            self.mapping,
        )

        with self.assertRaises(HTTPException) as raised:
            _validate_infopack_rows({0: row})

        self.assertEqual(raised.exception.status_code, 422)
        self.assertIn("DOL", raised.exception.detail)
        self.assertIn("not-a-date", raised.exception.detail)
        self.assertNotIn("Gross", raised.exception.detail)

    def test_workflow_validation_allows_blank_mapped_values(self):
        row = {
            "loss_ref": "CLM-001",
            "dol": None,
            "cob": "Property",
            "gross": None,
            "surplus_outstanding": None,
            "qs_outstanding": None,
        }

        _validate_infopack_rows({8: row}, row_numbers_are_excel=True)

    def test_workflow_validation_reports_invalid_values_with_actual_excel_row(self):
        row = {
            "loss_ref": "CLM-001",
            "dol": None,
            "_raw_dol": "not-a-date",
            "gross": None,
            "_raw_gross": "not-a-number",
            "surplus_outstanding": Decimal("25.00"),
        }
        with self.assertRaises(HTTPException) as raised:
            _validate_infopack_rows({8: row}, row_numbers_are_excel=True)

        self.assertIn("baris Excel: 8", raised.exception.detail)
        self.assertIn("DOL", raised.exception.detail)
        self.assertIn("not-a-date", raised.exception.detail)
        self.assertNotIn("Gross", raised.exception.detail)

    def test_workflow_accepts_infopack_mapping_with_core_fields(self):
        complete, missing = _workflow_mapping_status(
            {
                "loss_ref": "Claim Ref",
                "dol": "Date of Loss",
                "cob": "COB",
            },
            "INFOPACK",
        )

        self.assertTrue(complete)
        self.assertEqual(missing, [])

    def test_workflow_does_not_require_optional_amount_mappings(self):
        complete, missing = _workflow_mapping_status(
            {
                "loss_ref": "Claim Ref",
                "dol": "Date of Loss",
                "class_code": "COB",
            },
            "INFOPACK",
        )

        self.assertTrue(complete)
        self.assertEqual(missing, [])

    def test_infopack_requires_loss_ref_and_dol_only(self):
        mapping = {
            "gross": "Gross",
            "policy_number": "Policy Number",
        }

        self.assertEqual(
            _workflow_mapping_status(mapping, "INFOPACK"),
            (False, ["loss_ref", "dol"]),
        )
        self.assertEqual(
            _workflow_mapping_status(
                {
                    **mapping,
                    "loss_ref": "Claim No",
                    "dol": "Date of Loss",
                },
                "INFOPACK",
            ),
            (True, []),
        )
        self.assertEqual(
            _workflow_mapping_status(
                {},
                "INFOPACK",
                required_mapping_fields={
                    "loss_ref", "class_code", "dol", "gross",
                    "surplus_outstanding", "qs_outstanding",
                },
            ),
            (False, ["loss_ref", "dol"]),
        )

    def test_infopack_row_validation_allows_missing_class_code(self):
        _validate_infopack_rows(
            {
                2: {
                    "loss_ref": "CLM-001",
                    "dol": date(2025, 3, 14),
                    "gross": Decimal("100.00"),
                    "surplus_outstanding": Decimal("25.00"),
                }
            },
        )

    def test_skips_total_rows_without_a_claim_reference(self):
        mapping = {
            "loss_ref": "Claim No",
            "dol": "DOL",
            "policy_expiry_date": "Exp_Date",
        }

        self.assertTrue(
            _is_infopack_summary_row(
                {
                    "Claim No": "",
                    "DOL": "TOTAL 2020",
                    "Exp_Date": "",
                },
                mapping,
            )
        )
        self.assertTrue(
            _is_infopack_summary_row(
                {
                    "Claim No": "",
                    "DOL": "",
                    "Exp_Date": "GRAND TOTAL",
                },
                mapping,
            )
        )
        self.assertFalse(
            _is_infopack_summary_row(
                {
                    "Claim No": "CLM-001",
                    "DOL": "TOTAL 2020",
                    "Exp_Date": "",
                },
                mapping,
            )
        )

    def test_skips_repeated_header_rows_even_when_claim_ref_header_is_populated(self):
        data = {
            "CLAIM NO": "CLAIM NO",
            "DOL": "DOL",
            "ARTARINDO SHARE": "ARTARINDO SHARE",
            "SURPLUS": "SURPLUS",
            "QUOTA SHARE": "QUOTA SHARE",
        }
        mapping = {
            "loss_ref": "CLAIM NO",
            "dol": "DOL",
            "gross": "ARTARINDO SHARE",
            "surplus_outstanding": "SURPLUS",
            "qs_outstanding": "QUOTA SHARE",
        }

        self.assertTrue(_is_infopack_summary_row(data, mapping))

    def test_workflow_accepts_qs_value_when_surplus_is_empty(self):
        _validate_infopack_rows(
            {
                2: {
                    "loss_ref": "CLM-001",
                    "dol": date(2025, 3, 14),
                    "cob": "Property",
                    "gross": Decimal("100.00"),
                    "surplus_outstanding": None,
                    "qs_outstanding": "25.00",
                }
            }
        )

    def test_workflow_rejects_non_numeric_outstanding_amounts(self):
        with self.assertRaises(HTTPException) as raised:
            _validate_infopack_rows(
                {
                    2: {
                        "loss_ref": "CLM-001",
                        "dol": date(2025, 3, 14),
                        "cob": "Property",
                        "gross": Decimal("100.00"),
                        "surplus_outstanding": "not a number",
                        "qs_outstanding": None,
                    }
                }
            )

        self.assertIn("Surplus Outstanding", raised.exception.detail)
        self.assertIn("nilai tidak valid", raised.exception.detail)

    def test_infopack_schema_uses_class_code_column_field(self):
        catalog = [
            {"field_id": 1, "field_name": "loss_ref", "data_type": "text", "default_source": "column"},
            {"field_id": 2, "field_name": "class_code", "data_type": "text", "default_source": "column"},
            {"field_id": 3, "field_name": "dol", "data_type": "date", "default_source": "column"},
            {"field_id": 4, "field_name": "gross", "data_type": "numeric", "default_source": "column"},
        ]

        schema = _target_schema_for_catalog("INFOPACK", catalog)

        self.assertEqual(
            [field["dbField"] for field in schema],
            ["loss_ref", "class_code", "dol", "gross"],
        )
        required_fields = {
            field["dbField"] for field in schema if field["required"]
        }
        self.assertEqual(required_fields, {"loss_ref", "dol"})
        self.assertFalse(
            next(field for field in schema if field["dbField"] == "gross")["required"]
        )

    def test_legacy_cob_mapping_is_normalized_to_class_code(self):
        catalog = [
            {"field_name": "class_code", "default_source": "column"},
        ]

        self.assertEqual(
            _normalize_requested_mapping(
                {"cob": "Class Code"},
                ["Class Code", "Class of Business"],
                catalog,
                "INFOPACK",
            ),
            {"class_code": "Class Code"},
        )
        with self.assertRaises(HTTPException) as raised:
            _normalize_requested_mapping(
                {
                    "class_code": "Class Code",
                    "cob": "Class of Business",
                },
                ["Class Code", "Class of Business"],
                catalog,
                "INFOPACK",
            )

        self.assertIn("hanya dapat dipetakan ke satu kolom", raised.exception.detail)

    def test_review_mapping_exposes_cob_as_optional(self):
        context = {
            "dataset_type": "INFOPACK",
            "cedant_code": "LB003",
            "file_name": "Claims.xlsx",
            "sheet_name": "Claims",
            "reporting_month": "3",
            "reporting_year": "2025",
            "table_id": 1,
            "batch_id": 1,
            "sheet_index": 0,
            "table_status": "needs_review",
            "mapping_version": None,
        }
        catalog = [
            {"field_name": "class_code", "default_source": "column"},
            {"field_name": "cob", "default_source": "column"},
        ]

        for rule_fields in (set(), {"class_code"}):
            with self.subTest(rule_fields=rule_fields):
                with (
                    patch(
                        "app.routers.master._upload_table_context",
                        return_value=context,
                    ),
                    patch(
                        "app.routers.master._table_headers",
                        return_value=["Class Code", "Class of Business"],
                    ),
                    patch(
                        "app.routers.master._read_workflow_raw_rows",
                        return_value=[
                            (
                                {
                                    "Class Code": "FORM",
                                    "Class of Business": "Fire",
                                },
                                {"excel_row": 2},
                            )
                        ],
                    ),
                    patch(
                        "app.routers.master._load_field_catalog",
                        return_value=catalog,
                    ),
                    patch(
                        "app.routers.master._suggest_existing_mapping",
                        return_value=(1, {}, rule_fields),
                    ),
                ):
                    response = get_upload_table_mapping(1, None, "session")

                fields = response["field_catalog"]
                self.assertEqual(
                    [field["field_name"] for field in fields],
                    ["class_code"],
                )
                self.assertFalse(fields[0]["required"])
                self.assertIsNone(fields[0]["required_any_group"])

    def test_missing_cob_header_does_not_block_upload(self):
        class FakeResult:
            def mappings(self):
                return self

            def __iter__(self):
                return iter(
                    [
                        {
                            "mapping_version": 1,
                            "field_name": "class_code",
                            "header_name": "Class Code",
                            "argument": {
                                "source_tables": [
                                    {
                                        "file_name": "Claims.xlsx",
                                        "sheet_name": "Claims",
                                    }
                                ]
                            },
                        }
                    ]
                )

        class FakeDatabase:
            def execute(self, query, parameters=None):
                return FakeResult()

        _, mapping, mapping_rule_fields = _suggest_existing_mapping(
            FakeDatabase(),
            "LB003",
            "INFOPACK",
            "Claims",
            ["Claim No", "Date of Loss", "Gross", "QS OS"],
            [
                {"field_name": "class_code", "default_source": "column"},
            ],
            "Claims.xlsx",
        )

        self.assertEqual(mapping, {})
        self.assertNotIn("class_code", mapping_rule_fields)
        self.assertEqual(
            _workflow_mapping_status(
                {
                    "loss_ref": "Claim No",
                    "dol": "Date of Loss",
                    "gross": "Gross",
                    "qs_outstanding": "QS OS",
                },
                "INFOPACK",
                required_mapping_fields=mapping_rule_fields,
            ),
            (True, []),
        )

    def test_class_code_rule_applies_globally_when_header_exists(self):
        class FakeResult:
            def mappings(self):
                return self

            def __iter__(self):
                return iter(
                    [
                        {
                            "mapping_version": 1,
                            "field_name": "class_code",
                            "header_name": "Class Code",
                            "argument": {
                                "source_tables": [
                                    {
                                        "file_name": "Claims.xlsx",
                                        "sheet_name": "Other Sheet",
                                    }
                                ]
                            },
                        }
                    ]
                )

        class FakeDatabase:
            def execute(self, query, parameters=None):
                return FakeResult()

        _, _, mapping_rule_fields = _suggest_existing_mapping(
            FakeDatabase(),
            "LB003",
            "INFOPACK",
            "Claims",
            ["Claim No", "Class Code", "Date of Loss", "Gross", "QS OS"],
            [{"field_name": "class_code", "default_source": "column"}],
            "Claims.xlsx",
        )

        self.assertIn("class_code", mapping_rule_fields)

    def test_infopack_mapping_rules_normalize_legacy_aliases_for_multiple_headers(self):
        column_fields = (
            "loss_ref", "insured", "gross", "dol", "currency", "policy_number",
            "policy_comm_date", "policy_expiry_date", "surplus_outstanding",
            "qs_outstanding",
        )
        catalog = [
            {"field_name": field, "default_source": "column"}
            for field in column_fields
        ] + [{"field_name": "class_code", "default_source": "column"}]
        profile_cases = [
            (
                [
                    "CLAIM NO.", "CLASS CODE", "INSURED NAME", "LOSS DATE", "COB",
                    "GROSS CLAIM", "SURPLUS", "QUOTA SHARE",
                ],
                {
                    "doc_no": "CLAIM NO.",
                    "class_code": "CLASS CODE",
                    "title": "INSURED NAME",
                    "dol": "LOSS DATE",
                    "gross": "GROSS CLAIM",
                    "surplus_outstanding": "SURPLUS",
                    "qs_outstanding": "QUOTA SHARE",
                },
            ),
            (
                [
                    "Claim Reference No", "Tertanggung", "Date of Loss",
                    "Class of Business", "Bruto Claim", "SUR PLUS", "QS",
                ],
                {
                    "doc_no": "Claim Reference No",
                    "title": "Tertanggung",
                    "dol": "Date of Loss",
                    "gross": "Bruto Claim",
                    "surplus_outstanding": "SUR PLUS",
                    "qs_outstanding": "QS",
                },
            ),
        ]

        for headers, existing_mapping in profile_cases:
            with self.subTest(headers=headers):
                mapping = _auto_mapping_for_catalog(
                    headers,
                    "INFOPACK",
                    catalog,
                    existing_mapping,
                )
                self.assertEqual(mapping["loss_ref"], existing_mapping["doc_no"])
                if existing_mapping.get("class_code"):
                    self.assertEqual(
                        mapping["class_code"],
                        existing_mapping["class_code"],
                    )
                self.assertEqual(mapping["insured"], existing_mapping["title"])
                self.assertEqual(mapping["dol"], existing_mapping["dol"])
                self.assertEqual(mapping["gross"], existing_mapping["gross"])
                self.assertEqual(
                    mapping["surplus_outstanding"],
                    existing_mapping["surplus_outstanding"],
                )
                self.assertEqual(
                    mapping["qs_outstanding"],
                    existing_mapping["qs_outstanding"],
                )

        fallback_headers = [
            "Claim Reference No", "Class Code", "Insured Name", "Date of Loss",
            "Class of Business", "Gross Claim Amount",
            "Surplus Outstanding", "Quota Share",
        ]
        fallback_mapping = _auto_mapping_for_catalog(
            fallback_headers,
            "INFOPACK",
            catalog,
        )
        self.assertEqual(fallback_mapping["loss_ref"], "Claim Reference No")
        self.assertEqual(fallback_mapping["class_code"], "Class Code")
        self.assertEqual(fallback_mapping["dol"], "Date of Loss")
        self.assertEqual(fallback_mapping["gross"], "Gross Claim Amount")
        self.assertNotIn("cob", fallback_mapping)
        self.assertEqual(fallback_mapping["surplus_outstanding"], "Surplus Outstanding")
        self.assertEqual(fallback_mapping["qs_outstanding"], "Quota Share")

        stale_rule_fallback = _auto_mapping_for_catalog(
            fallback_headers,
            "INFOPACK",
            catalog,
            {
                "doc_no": "Old Claim Header",
                "title": "Old Insured Header",
                "dol": "Old Loss Date",
                "gross": "Old Gross Header",
                "surplus_outstanding": "Old Surplus Header",
                "qs_outstanding": "Old QS Header",
            },
            allow_fallback_when_rule_misses=True,
        )
        self.assertEqual(stale_rule_fallback["loss_ref"], "Claim Reference No")
        self.assertEqual(stale_rule_fallback["dol"], "Date of Loss")
        self.assertEqual(stale_rule_fallback["gross"], "Gross Claim Amount")
        self.assertNotIn("cob", stale_rule_fallback)
        self.assertEqual(
            stale_rule_fallback["surplus_outstanding"],
            "Surplus Outstanding",
        )
        self.assertEqual(stale_rule_fallback["qs_outstanding"], "Quota Share")
        complete, missing = _workflow_mapping_status(
            stale_rule_fallback,
            "INFOPACK",
        )
        self.assertTrue(complete)
        self.assertEqual(missing, [])

    def test_workflow_class_code_comes_from_mapped_column(self):
        context = {
            "cedant_code": "C001",
            "reporting_month": "3",
            "reporting_year": "2025",
            "file_name": "infopack.xlsx",
            "sheet_name": "Sheet1",
        }
        data = {
            "Claim Reference": "CLM-123",
            "Class Code": "FORM-CODE",
            "COB": "Property",
            "Date of Loss": "2025-03-14",
            "Gross": "100",
            "Surplus Outstanding": "60",
            "Quota Share Outstanding": "40",
        }
        mapping = {
            "loss_ref": "Claim Reference",
            "class_code": "Class Code",
            "dol": "Date of Loss",
            "gross": "Gross",
            "surplus_outstanding": "Surplus Outstanding",
            "qs_outstanding": "Quota Share Outstanding",
        }
        with patch(
            "app.routers.master._normalize_cob",
            return_value=("FORM-CODE", "Form class"),
        ):
            row = _build_workflow_infopack_row(
                None,
                data,
                mapping,
                context,
                2,
            )

        self.assertEqual(row["class_code"], "FORM-CODE")
        self.assertEqual(row["cob"], "Form class")
        self.assertEqual(row["loss_ref"], "CLM-123")
        self.assertEqual(row["surplus_outstanding"], Decimal("60"))
        self.assertEqual(row["qs_outstanding"], Decimal("40"))

    def test_sheet_level_cob_completes_mapping_and_builds_rows(self):
        context = {
            "cedant_code": "C001",
            "reporting_month": "3",
            "reporting_year": "2025",
            "file_name": "infopack.xlsx",
            "sheet_name": "List of big loss",
            "__cob": "ALL BUSINESS",
        }
        mapping = {
            "loss_ref": "PLA",
            "dol": "D.O.L",
            "gross": "GROSS CLAIM",
            "surplus_outstanding": "SURPLUS",
        }
        self.assertEqual(_match_infopack_mapping_header("PLA No.", ["PLA"]), "PLA")
        self.assertEqual(
            _workflow_mapping_status(mapping, "INFOPACK", context),
            (True, []),
        )

        with patch(
            "app.routers.master._normalize_cob",
            return_value=("ALL-BUSINESS", "ALL BUSINESS"),
        ):
            row = _build_workflow_infopack_row(
                None,
                {
                    "PLA": "PL-123",
                    "D.O.L": "2025-03-14",
                    "GROSS CLAIM": "1000",
                    "SURPLUS": "600",
                },
                mapping,
                context,
                16,
            )

        self.assertEqual(row["class_code"], "ALL-BUSINESS")
        self.assertEqual(row["cob"], "ALL BUSINESS")

    def test_infopack_mapping_rule_aliases_legacy_loss_ref_and_pla_header(self):
        class FakeResult:
            def mappings(self):
                return self

            def __iter__(self):
                return iter(
                    [
                        {
                            "mapping_version": 1,
                            "is_active": False,
                            "field_name": "doc_no",
                            "header_name": "PLA No.",
                            "argument": {},
                        }
                    ]
                )

        class FakeDatabase:
            def execute(self, query, parameters=None):
                self.query = str(query)
                return FakeResult()

        database = FakeDatabase()
        version, mapping, configured_fields = _suggest_existing_mapping(
            database,
            "LB003",
            "INFOPACK",
            "List of big loss",
            ["PLA"],
            [
                {"field_name": "loss_ref", "default_source": "column"},
                {"field_name": "dol", "default_source": "column"},
                {"field_name": "gross", "default_source": "column"},
            ],
        )

        self.assertEqual(version, 1)
        self.assertEqual(mapping, {"loss_ref": "PLA"})
        self.assertEqual(configured_fields, {"loss_ref"})
        self.assertNotIn("m.is_active = TRUE", database.query)

    def test_infopack_auto_mapping_matches_saved_header_punctuation(self):
        catalog = [
            {"field_name": "loss_ref", "default_source": "column"},
        ]

        mapping = _auto_mapping_for_catalog(
            ["CLAIM NO"],
            "INFOPACK",
            catalog,
            {"loss_ref": "Claim No."},
            allow_fallback_when_rule_misses=True,
        )

        self.assertEqual(mapping, {"loss_ref": "CLAIM NO"})

    def test_infopack_rule_mapping_falls_back_to_unambiguous_equivalent_headers(self):
        catalog = [
            {"field_name": field, "default_source": "column"}
            for field in (
                "loss_ref",
                "dol",
                "gross",
                "cob",
                "surplus_outstanding",
                "qs_outstanding",
                "insured",
            )
        ]
        headers = [
            "Claim Reference No",
            "Insured Name",
            "Date of Loss",
            "Class of Business",
            "Gross Claim Amount",
            "Surplus Outstanding",
        ]

        mapping = _infopack_rule_mapping(
            headers,
            catalog,
            {
                "loss_ref": "Claim Reference No",
                "dol": "Date of Loss",
                "gross": "Old Gross Header",
            },
        )

        self.assertEqual(
            mapping,
            {
                "loss_ref": "Claim Reference No",
                "dol": "Date of Loss",
                "insured": "Insured Name",
                "gross": "Gross Claim Amount",
                "surplus_outstanding": "Surplus Outstanding",
            },
        )

    def test_infopack_rule_mapping_does_not_guess_between_duplicate_semantic_headers(self):
        catalog = [{"field_name": "gross", "default_source": "column"}]
        mapping = _infopack_rule_mapping(
            ["CLAIM AMOUNT 2024", "CLAIM AMOUNT 2025"],
            catalog,
            {"gross": "Gross"},
        )

        self.assertEqual(mapping, {})

    def test_infopack_rule_mapping_accepts_duplicate_column_family(self):
        catalog = [{"field_name": "gross", "default_source": "column"}]
        mapping = _infopack_rule_mapping(
            ["CLAIM AMOUNT", "CLAIM AMOUNT.1"],
            catalog,
            {"gross": "Gross"},
        )

        self.assertEqual(mapping, {"gross": "CLAIM AMOUNT"})

    def test_raw_value_coalesces_duplicate_columns_per_row(self):
        mapping = {
            "gross": "CLAIM AMOUNT",
            "surplus_outstanding": "SURPLUS",
        }

        self.assertEqual(
            _raw_value(
                {
                    "CLAIM AMOUNT": "125",
                    "CLAIM AMOUNT.1": None,
                    "SURPLUS": "",
                    "SURPLUS.1": "0",
                },
                mapping,
                "gross",
            ),
            "125",
        )
        self.assertEqual(
            _raw_value(
                {
                    "CLAIM AMOUNT": "125",
                    "CLAIM AMOUNT.1": "300",
                    "SURPLUS": "15",
                    "SURPLUS.1": "0",
                },
                mapping,
                "gross",
            ),
            "300",
        )
        self.assertEqual(
            _raw_value(
                {
                    "SURPLUS": "",
                    "SURPLUS.1": "0",
                },
                mapping,
                "surplus_outstanding",
            ),
            "0",
        )

    def test_infopack_saved_rules_resolve_equivalent_source_headers(self):
        rows = [
            {
                "mapping_version": 1,
                "field_name": "gross",
                "header_name": "Gross (100% Claim)",
                "argument": {"sheet_names": ["Exhibit 3.2"]},
            },
            {
                "mapping_version": 1,
                "field_name": "surplus_outstanding",
                "header_name": "Surplus Outstanding",
                "argument": {"sheet_names": ["Exhibit 3.2"]},
            },
            {
                "mapping_version": 1,
                "field_name": "policy_comm_date",
                "header_name": "Policy Commencement Date",
                "argument": {"sheet_names": ["Exhibit 3.2"]},
            },
            {
                "mapping_version": 1,
                "field_name": "policy_expiry_date",
                "header_name": "Policy Expiry Date",
                "argument": {"sheet_names": ["Exhibit 3.2"]},
            },
        ]

        class FakeResult:
            def mappings(self):
                return self

            def __iter__(self):
                return iter(rows)

        class FakeDatabase:
            def execute(self, *_args, **_kwargs):
                return FakeResult()

        version, mapping, rule_fields = _suggest_existing_mapping(
            FakeDatabase(),
            "ART001",
            "INFOPACK",
            "Exhibit 3.2",
            ["CLAIM AMOUNT", "SURPLUS"],
            [
                {"field_name": "gross", "default_source": "column"},
                {"field_name": "surplus_outstanding", "default_source": "column"},
                {"field_name": "policy_comm_date", "default_source": "column"},
                {"field_name": "policy_expiry_date", "default_source": "column"},
            ],
            "schedule.xlsx",
        )

        self.assertEqual(version, 1)
        self.assertEqual(
            mapping,
            {"gross": "CLAIM AMOUNT", "surplus_outstanding": "SURPLUS"},
        )
        self.assertEqual(rule_fields, {"gross", "surplus_outstanding"})
        complete, missing = _workflow_mapping_status(
            {
                "loss_ref": "Claim No",
                "class_code": "COB",
                "dol": "Date of Loss",
                "gross": "CLAIM AMOUNT",
                "surplus_outstanding": "SURPLUS",
            },
            "INFOPACK",
            required_mapping_fields=rule_fields,
        )
        self.assertTrue(complete)
        self.assertEqual(missing, [])

    def test_infopack_mapping_rule_fields_respect_outstanding_alternatives(self):
        missing = _missing_infopack_mapping_rule_fields(
            {"qs_outstanding": "Quota Share"},
            {"surplus_outstanding", "qs_outstanding"},
        )

        self.assertEqual(missing, set())

    def test_unmapped_optional_infopack_rule_fields_do_not_block_upload(self):
        self.assertEqual(
            _missing_infopack_mapping_rule_fields(
                {},
                {"gross", "surplus_outstanding", "policy_number"},
            ),
            set(),
        )
        _validate_infopack_mapping_rules(
            {
                "loss_ref": "Claim No",
                "class_code": "COB",
                "dol": "Date of Loss",
            },
            {"gross": "Gross Amount"},
            {"gross"},
        )

    def test_new_infopack_source_mapping_is_reported_for_versioning(self):
        self.assertEqual(
            _validate_infopack_mapping_rules(
                {"loss_ref": "CLAIM NO"},
                {"loss_ref": "Claim No"},
                {"loss_ref"},
            ),
            set(),
        )
        self.assertEqual(
            _validate_infopack_mapping_rules(
                {"loss_ref": "Unnamed: 3"},
                {"loss_ref": "POLICY NO"},
                {"loss_ref"},
            ),
            {"loss_ref"},
        )
        self.assertEqual(_validate_infopack_mapping_rules({}, {}, set()), set())

    def test_infopack_upload_accepts_equivalent_headers_for_all_mapping_fields(self):
        equivalent_headers = (
            ("loss_ref", "Claim Reference No", "CLAIM NO."),
            ("class_code", "Class Code", "COB"),
            ("insured", "Insured Name", "Tertanggung"),
            ("dol", "Date of Loss", "Loss Date"),
            ("gross", "Gross (100% Claim)", "CLAIM AMOUNT.1"),
            ("surplus_outstanding", "Surplus Outstanding", "SURPLUS.1"),
            ("qs_outstanding", "QS Outstanding", "Quota Share"),
            ("surplus_outstanding", "Surplus Outstanding", "SPL"),
            ("qs_outstanding", "QS Outstanding", "Q/S"),
            ("currency", "Currency", "CCY"),
            ("policy_number", "Policy Number", "Policy No."),
            ("policy_comm_date", "Policy Commencement Date", "Inception"),
            ("policy_expiry_date", "Policy Expiry Date", "Expiry"),
            ("tsi", "Total Sum Insured", "TSI"),
        )
        for field, configured, selected in equivalent_headers:
            with self.subTest(field=field):
                _validate_infopack_mapping_rules(
                    {field: selected},
                    {field: configured},
                    {field},
                )

    def test_infopack_upload_accepts_field_equivalents_when_rule_header_is_unresolved(self):
        _validate_infopack_mapping_rules(
            {
                "gross": "CLAIM AMOUNT",
                "surplus_outstanding": "SURPLUS",
                "policy_comm_date": "INCEPTION",
                "policy_expiry_date": "EXPIRY",
            },
            {},
            {
                "gross",
                "surplus_outstanding",
                "policy_comm_date",
                "policy_expiry_date",
            },
        )

        self.assertEqual(
            _validate_infopack_mapping_rules(
                {"gross": "Premium"},
                {},
                {"gross"},
            ),
            {"gross"},
        )

    def test_infopack_upload_does_not_treat_premium_or_quota_share_as_equivalent(self):
        for selected, configured in (
            ("CLAIM AMOUNT", "Gross Premium"),
            ("Quota Share", "Surplus Outstanding"),
        ):
            with self.subTest(selected=selected, configured=configured):
                self.assertEqual(
                    _validate_infopack_mapping_rules(
                        {"gross": selected},
                        {"gross": configured},
                        {"gross"},
                    ),
                    {"gross"},
                )

    def test_infopack_upload_uses_latest_mapping_version_as_a_snapshot(self):
        class FakeResult:
            def mappings(self):
                return self

            def __iter__(self):
                return iter(
                    [
                        {
                            "mapping_version": 1,
                            "field_name": "loss_ref",
                            "header_name": "Claim No.",
                            "argument": {},
                        },
                        {
                            "mapping_version": 1,
                            "field_name": "dol",
                            "header_name": "D.O.L",
                            "argument": {},
                        },
                        {
                            "mapping_version": 1,
                            "field_name": "gross",
                            "header_name": "Gross Claim",
                            "argument": {},
                        },
                        {
                            "mapping_version": 1,
                            "field_name": "insured",
                            "header_name": "Insured",
                            "argument": {},
                        },
                        {
                            "mapping_version": 3,
                            "field_name": "loss_ref",
                            "header_name": "PLA No.",
                            "argument": {},
                        },
                        {
                            "mapping_version": 3,
                            "field_name": "dol",
                            "header_name": "Date of / Loss",
                            "argument": {},
                        },
                        {
                            "mapping_version": 3,
                            "field_name": "gross",
                            "header_name": "Gross / Incurred",
                            "argument": {},
                        },
                    ]
                )

        class FakeDatabase:
            def execute(self, query, parameters=None):
                return FakeResult()

        catalog = [
            {"field_name": field, "default_source": "column"}
            for field in ("loss_ref", "dol", "gross", "insured")
        ]
        headers = ["PLA No.", "Date of / Loss", "Gross / Incurred", "Insured"]

        version, mapping, configured_fields = _suggest_existing_mapping(
            FakeDatabase(),
            "LB003",
            "INFOPACK",
            "Claims",
            headers,
            catalog,
        )

        self.assertEqual(version, 3)
        self.assertEqual(
            mapping,
            {
                "loss_ref": "PLA No.",
                "dol": "Date of / Loss",
                "gross": "Gross / Incurred",
            },
        )
        self.assertEqual(configured_fields, {"loss_ref", "dol", "gross"})

    def test_infopack_mapping_uses_latest_global_rule_even_for_renamed_file(self):
        rows = [
            {
                "mapping_version": 1,
                "field_name": "loss_ref",
                "header_name": "Old Claim",
                "argument": {
                    "source_tables": [
                        {
                            "file_name": "InfoPack_Proportional.xlsx",
                            "sheet_name": "LIST BIG LOSS",
                        }
                    ]
                },
            },
            {
                "mapping_version": 2,
                "field_name": "loss_ref",
                "header_name": "XOL Claim",
                "argument": {
                    "source_tables": [
                        {
                            "file_name": "InfoPack_XOL_2024.xlsx",
                            "sheet_name": "LIST BIG LOSS",
                        }
                    ]
                },
            },
        ]

        class FakeResult:
            def mappings(self):
                return self

            def __iter__(self):
                return iter(rows)

        class FakeDatabase:
            def execute(self, query, parameters=None):
                return FakeResult()

        version, mapping, configured_fields = _suggest_existing_mapping(
            FakeDatabase(),
            "LB003",
            "INFOPACK",
            "LIST BIG LOSS",
            ["Old Claim", "XOL Claim"],
            [{"field_name": "loss_ref", "default_source": "column"}],
            "Renamed_InfoPack.xlsx",
        )

        self.assertEqual(version, 2)
        self.assertEqual(mapping, {"loss_ref": "XOL Claim"})
        self.assertEqual(configured_fields, {"loss_ref"})

    def test_headerless_claim_reference_overrides_stale_policy_mapping(self):
        headers = ["POLICY NO", "Unnamed: 1", "NAME INSURED", "OWN RETENTION"]
        row = {
            "POLICY NO": "POL-001",
            "Unnamed: 1": "0102032100001",
            "NAME INSURED": "Example Insured",
            "OWN RETENTION": "1000",
        }

        mapping = _infopack_rule_mapping(
            headers,
            [
                {"field_name": "loss_ref", "default_source": "column"},
                {"field_name": "insured", "default_source": "column"},
                {"field_name": "gross", "default_source": "column"},
            ],
            {"loss_ref": "POLICY NO"},
            [{"data": row}],
        )

        self.assertEqual(_infer_headerless_loss_ref(headers, [row]), "Unnamed: 1")
        self.assertEqual(mapping["loss_ref"], "Unnamed: 1")
        normalized = _build_workflow_infopack_row(
            None,
            row,
            {"loss_ref": "Unnamed: 1"},
            {
                "cedant_code": "ART001",
                "reporting_month": 8,
                "reporting_year": 2026,
                "file_name": "claims.xlsx",
                "sheet_name": "Exhibit 3.4",
            },
            13,
        )
        self.assertEqual(normalized["loss_ref"], "0102032100001")

    def test_headerless_inference_requires_policy_and_insured_neighbors(self):
        headers = ["POLICY NO", "Unnamed: 1", "AMOUNT"]
        rows = [{"POLICY NO": "POL-001", "Unnamed: 1": "0102032100001", "AMOUNT": "100"}]

        self.assertIsNone(_infer_headerless_loss_ref(headers, rows))

    def test_partial_infopack_mapping_applies_globally(self):
        row = {
            "mapping_version": 4,
            "field_name": "loss_ref",
            "header_name": "POLICY NO",
            "column_index": 3,
            "argument": {
                "source_tables": [
                    {
                        "file_name": "old-2025.xlsx",
                        "sheet_name": "Exhibit 3.4",
                    }
                ]
            },
        }

        class FakeResult:
            def mappings(self):
                return self

            def __iter__(self):
                return iter([row])

        class FakeDatabase:
            def execute(self, *_args, **_kwargs):
                return FakeResult()

        version, mapping, rule_fields = _suggest_existing_mapping(
            FakeDatabase(),
            "ART001",
            "INFOPACK",
            "Exhibit 3.4",
            ["POLICY NO", "Unnamed: 1", "NAME INSURED"],
            [{"field_name": "loss_ref", "default_source": "column"}],
            "new-2026.xlsx",
        )

        self.assertEqual(version, 4)
        self.assertEqual(mapping, {"loss_ref": "POLICY NO"})
        self.assertEqual(rule_fields, {"loss_ref"})

    def test_saved_null_header_mapping_uses_its_column_index(self):
        row = {
            "mapping_version": 5,
            "field_name": "loss_ref",
            "header_name": None,
            "column_index": 2,
            "argument": {"sheet_names": ["Exhibit 3.4"]},
        }

        class FakeResult:
            def mappings(self):
                return self

            def __iter__(self):
                return iter([row])

        class FakeDatabase:
            def execute(self, *_args, **_kwargs):
                return FakeResult()

        version, mapping, rule_fields = _suggest_existing_mapping(
            FakeDatabase(),
            "ART001",
            "INFOPACK",
            "Exhibit 3.4",
            ["POLICY NO", "Unnamed: 1", "NAME INSURED"],
            [{"field_name": "loss_ref", "default_source": "column"}],
            "new-2026.xlsx",
        )

        self.assertEqual(version, 5)
        self.assertEqual(mapping, {"loss_ref": "Unnamed: 1"})
        self.assertEqual(rule_fields, {"loss_ref"})

    def test_table_headers_reconstruct_null_header_using_source_column_index(self):
        class FakeResult:
            def all(self):
                return [("POLICY NO", 1), (None, 4), ("NAME INSURED", 5)]

        class FakeDatabase:
            def execute(self, query, *_args, **_kwargs):
                self.query = str(query)
                return FakeResult()

        database = FakeDatabase()
        self.assertEqual(
            _table_headers(database, 123),
            ["POLICY NO", "Unnamed: 3", "NAME INSURED"],
        )
        self.assertIn("source_column_index", database.query)
        self.assertIn("ORDER BY source_column_index", database.query)

    def test_headerless_loss_ref_mapping_persists_null_header_and_column_index(self):
        class FakeResult:
            def __init__(self, rows=(), scalar=None):
                self.rows = rows
                self.scalar_value = scalar

            def mappings(self):
                return self

            def __iter__(self):
                return iter(self.rows)

            def all(self):
                return self.rows

            def scalar(self):
                return self.scalar_value

        class FakeDatabase:
            def __init__(self):
                self.mapping_inserts = None
                self.mapping_sql = ""

            def execute(self, query, parameters=None):
                query_text = str(query)
                if "SELECT original_header, source_column_index" in query_text:
                    return FakeResult([("POLICY NO", 1), (None, 4)])
                if "INSERT INTO public.webos_master_mapping_column_infopack" in query_text:
                    self.mapping_inserts = parameters
                    self.mapping_sql = query_text
                return FakeResult()

        database = FakeDatabase()
        context = {
            "dataset_type": "INFOPACK",
            "cedant_code": "ART001",
            "file_name": "Artarindo.xlsx",
            "sheet_name": "Exhibit 3.4",
            "uploaded_by": "tester",
        }
        with (
            patch(
                "app.routers.master._mapping_field_ids",
                return_value={"loss_ref": 99},
            ),
            patch("app.routers.master._synchronize_mapping_table_identity"),
        ):
            version, created = _select_legacy_mapping_version(
                database,
                context,
                123,
                {"loss_ref": "Unnamed: 3"},
                [{"field_name": "loss_ref", "default_source": "column"}],
            )

        self.assertEqual((version, created), (1, True))
        self.assertEqual(database.mapping_inserts[0]["column_index"], 4)
        self.assertIsNone(database.mapping_inserts[0]["header_name"])
        self.assertNotIn("argument", database.mapping_inserts[0])
        self.assertNotIn("argument", database.mapping_sql)

    def test_infopack_mapping_uses_latest_global_version(self):
        rows = [
            {
                "mapping_version": 1,
                "field_name": "loss_ref",
                "header_name": "Claim No",
                "argument": {
                    "source_tables": [
                        {
                            "file_name": "OONA Info Pack.xlsx",
                            "sheet_name": "6.1 Loss Info - Fire",
                        }
                    ]
                },
            },
            {
                "mapping_version": 2,
                "field_name": "loss_ref",
                "header_name": "XOL Claim",
                "argument": {
                    "source_tables": [
                        {
                            "file_name": "OONA XOL Info Pack.xlsx",
                            "sheet_name": "6.1 Loss Info - Fire",
                        }
                    ]
                },
            },
        ]

        class FakeResult:
            def mappings(self):
                return self

            def __iter__(self):
                return iter(rows)

        class FakeDatabase:
            def execute(self, query, parameters=None):
                return FakeResult()

        version, mapping, configured_fields = _suggest_existing_mapping(
            FakeDatabase(),
            "LB003",
            "INFOPACK",
            "6.1 Loss Info - Fire",
            ["Claim No", "XOL Claim"],
            [{"field_name": "loss_ref", "default_source": "column"}],
            "OONA Info Pack (1).xlsx",
        )

        self.assertEqual(version, 2)
        self.assertEqual(mapping, {"loss_ref": "XOL Claim"})
        self.assertEqual(configured_fields, {"loss_ref"})

    def test_os_required_fields_must_exist_as_column_catalog_fields(self):
        catalog = [
            {"field_name": field, "default_source": "column"}
            for field in ("loss_ref", "outstanding", "dol", "currency")
        ]

        _validate_required_mapping_catalog("OS CEDANT", catalog)

        with self.assertRaises(HTTPException) as raised:
            _validate_required_mapping_catalog(
                "OS CEDANT",
                [field for field in catalog if field["field_name"] != "outstanding"],
            )
        self.assertEqual(raised.exception.status_code, 500)
        self.assertIn("outstanding", raised.exception.detail)

    def test_mapping_version_reuse_compares_complete_cedant_column_rules(self):
        catalog = [
            {"field_name": field, "default_source": "column"}
            for field in ("loss_ref", "outstanding", "dol", "currency")
        ] + [{"field_name": "file_name", "default_source": "file_metadata"}]
        current = {
            "loss_ref": "Claim No",
            "outstanding": "Net OS",
            "dol": "Date of Loss",
            "currency": "Currency",
            "file_name": "Source File",
        }

        self.assertEqual(
            _find_identical_mapping_version(
                current,
                [
                    (
                        3,
                        {
                            "dol": " date  of loss ",
                            "loss_ref": "Claim No",
                            "outstanding": "Net OS",
                            "currency": "Currency",
                            "file_name": "Different file metadata",
                        },
                    )
                ],
                catalog,
            ),
            3,
        )
        self.assertIsNone(
            _find_identical_mapping_version(
                current,
                [
                    (
                        3,
                        {
                            "loss_ref": "Claim No",
                            "outstanding": "Net OS",
                            "dol": "Date of Loss",
                        },
                    )
                ],
                catalog,
            )
        )

    def test_raw_ingestion_opens_workbook_once_and_preserves_excel_row_numbers(self):
        workbook = Workbook()
        worksheet = workbook.active
        worksheet.title = "Claims"
        worksheet.append(["DOL", "Gross"])
        worksheet.append(["2025-01-02", "100"])
        worksheet.append([None, None])
        worksheet.append(["2025-01-02", "100"])
        data = BytesIO()
        workbook.save(data)

        original_loader = excel_service.openpyxl.load_workbook
        with patch.object(
            excel_service.openpyxl,
            "load_workbook",
            wraps=original_loader,
        ) as workbook_loader:
            result = ingest_excel_raw(data.getvalue(), "Claims")

        self.assertEqual(workbook_loader.call_count, 1)
        self.assertEqual(result["total_rows"], 2)
        self.assertEqual(
            [row["excel_row"] for row in result["rows"]],
            [2, 4],
        )
        self.assertEqual(
            result["rows"][0]["data"],
            result["rows"][1]["data"],
        )

    def test_raw_ingestion_ignores_trailing_formatted_empty_columns(self):
        workbook = Workbook()
        worksheet = workbook.active
        worksheet.title = "Claims"
        worksheet.append(["Claim No", "Outstanding"])
        worksheet.append(["C-1", 125])
        worksheet.cell(row=1, column=500).fill = PatternFill(
            fill_type="solid",
            fgColor="FFFFFF",
        )
        data = BytesIO()
        workbook.save(data)
        inflated_workbook = excel_service.openpyxl.load_workbook(
            BytesIO(data.getvalue()),
            read_only=True,
            data_only=True,
        )
        self.assertEqual(inflated_workbook["Claims"].max_column, 500)
        inflated_workbook.close()

        result = ingest_excel_raw(data.getvalue(), "Claims")

        self.assertEqual(result["columns"], ["Claim No", "Outstanding"])
        self.assertEqual(result["total_rows"], 1)
        self.assertEqual(result["rows"][0]["data"], {"Claim No": "C-1", "Outstanding": "125"})

        inspection = excel_service.inspect_excel_workbook(data.getvalue())

        self.assertEqual(inspection["sheet_columns"]["Claims"], ["Claim No", "Outstanding"])
        self.assertEqual(inspection["sheet_row_counts"]["Claims"], 1)
        comparison = excel_service.compare_excel(
            data.getvalue(),
            data.getvalue(),
            "Claim No",
            "Claims",
            "Claims",
        )
        self.assertEqual(comparison["summary"]["matched"], 1)

    def test_inspection_retains_populated_blank_header_column(self):
        workbook = Workbook()
        worksheet = workbook.active
        worksheet.title = "Claims"
        worksheet.append(
            ["POLICY NO", None, "NAME INSURED", "DOL", "GROSS", "STATUS", "COB"]
        )
        for index in range(10):
            worksheet.append(
                [
                    f"POL-{index + 1}",
                    f"010203210000{index + 1}",
                    f"Example Insured {index + 1}",
                    "2025-01-01",
                    "100",
                    "Open",
                    "Property",
                ]
            )
        data = BytesIO()
        workbook.save(data)

        inspection = excel_service.inspect_excel_workbook(data.getvalue())

        self.assertEqual(
            inspection["sheet_columns"]["Claims"],
            [
                "POLICY NO",
                "Unnamed: 1",
                "NAME INSURED",
                "DOL",
                "GROSS",
                "STATUS",
                "COB",
            ],
        )
        self.assertEqual(
            inspection["sheet_samples"]["Claims"]["Unnamed: 1"],
            "0102032100001",
        )

    def test_raw_ingestion_reuses_workbook_for_multiple_sheets(self):
        workbook = Workbook()
        first = workbook.active
        first.title = "Claims A"
        first.append(["Claim No", "Amount"])
        first.append(["A-1", 100])
        second = workbook.create_sheet("Claims B")
        second.append(["Claim No", "Amount"])
        second.append(["B-1", 200])
        data = BytesIO()
        workbook.save(data)

        original_loader = excel_service.openpyxl.load_workbook
        with patch.object(
            excel_service.openpyxl,
            "load_workbook",
            wraps=original_loader,
        ) as workbook_loader:
            results = list(
                excel_service.iter_ingest_excel_raw_sheets(
                    data.getvalue(),
                    ["Claims A", "Claims B"],
                )
            )

        self.assertEqual(workbook_loader.call_count, 1)
        self.assertEqual([result["sheet"] for _, result in results], ["Claims A", "Claims B"])
        self.assertEqual([result["total_rows"] for _, result in results], [1, 1])

    def test_raw_ingestion_extracts_sheet_level_class_of_business(self):
        workbook = Workbook()
        sheet = workbook.active
        sheet.title = "List of big loss"
        sheet["B2"] = "CLASS OF BUSNIESS :"
        sheet["C2"] = "ALL BUSINESS"
        for column, header in enumerate(
            ["NO", "PLA", "D.O.L", "GROSS CLAIM", "SURPLUS"],
            start=1,
        ):
            sheet.cell(row=5, column=column, value=header)
        for column, value in enumerate(
            [1, "PL-123", "2025-03-14", 1000, 600],
            start=1,
        ):
            sheet.cell(row=6, column=column, value=value)
        data = BytesIO()
        workbook.save(data)

        parsed = ingest_excel_raw(data.getvalue(), sheet.title)

        self.assertEqual(parsed["sheet_metadata"], {"cob": "ALL BUSINESS"})
        self.assertEqual(parsed["columns"], ["NO", "PLA", "D.O.L", "GROSS CLAIM", "SURPLUS"])

    def test_raw_ingestion_uses_leaf_headers_from_merged_header_groups(self):
        workbook = Workbook()
        worksheet = workbook.active
        worksheet.title = "Claims"
        worksheet.merge_cells("A1:A3")
        worksheet.merge_cells("B1:B3")
        worksheet.merge_cells("C1:C3")
        worksheet.merge_cells("D1:F1")
        worksheet.merge_cells("D2:E2")
        worksheet["A1"] = "Claim No"
        worksheet["B1"] = "DOL"
        worksheet["C1"] = "Gross"
        worksheet["D1"] = "Distribution of Loss(es)"
        worksheet["D2"] = "Treaty"
        worksheet["D3"] = "Q/S"
        worksheet["E3"] = "SPL"
        worksheet["F3"] = "FAC"
        worksheet.append(["CLM-001", "2025-01-02", 1000, 600, "-", "-"])
        data = BytesIO()
        workbook.save(data)

        parsed = ingest_excel_raw(data.getvalue(), "Claims")
        inspected = excel_service.inspect_excel_workbook(data.getvalue())

        expected_headers = ["Claim No", "DOL", "Gross", "Q/S", "SPL", "FAC"]
        self.assertEqual(parsed["columns"], expected_headers)
        self.assertEqual(parsed["rows"][0]["excel_row"], 4)
        self.assertEqual(parsed["rows"][0]["data"]["Q/S"], "600")
        self.assertEqual(inspected["sheet_columns"]["Claims"], expected_headers)

    def test_quota_share_and_surplus_acronyms_auto_map_from_leaf_headers(self):
        headers = ["Q/S", "SPL"]

        mapping = _auto_match_headers_for_sheet(headers, True, {})

        self.assertEqual(mapping["qs_outstanding"], "Q/S")
        self.assertEqual(mapping["surplus_outstanding"], "SPL")

    def test_raw_ingestion_preserves_values_beyond_preview_rows(self):
        workbook = Workbook()
        worksheet = workbook.active
        worksheet.title = "Claims"
        worksheet.append(["Claim No", "Amount"])
        worksheet.append(["C-1", 125])
        worksheet.cell(row=41, column=500, value="late value")
        data = BytesIO()
        workbook.save(data)

        result = ingest_excel_raw(data.getvalue(), "Claims")

        self.assertEqual(len(result["columns"]), 500)
        self.assertEqual(result["total_rows"], 2)
        self.assertEqual(result["rows"][-1]["excel_row"], 41)
        self.assertEqual(result["rows"][-1]["data"]["Unnamed: 499"], "late value")

    def test_empty_sheet_returns_no_columns_instead_of_indexing_missing_header(self):
        workbook = unittest.mock.Mock()
        workbook.sheet_names = ["Empty"]

        with patch.object(
            excel_service.pd,
            "read_excel",
            return_value=excel_service.pd.DataFrame(),
        ):
            result, sheet_name, header_row = excel_service._read_excel_with_header_row(
                b"", "Empty", workbook
            )

        self.assertTrue(result.empty)
        self.assertEqual(list(result.columns), [])
        self.assertEqual(sheet_name, "Empty")
        self.assertEqual(header_row, 0)


if __name__ == "__main__":
    unittest.main()
