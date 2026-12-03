import unittest

from sqlalchemy.dialects import postgresql

from app.services.cedant_result_schema import (
    RESULT_METADATA_TYPES,
    ensure_result_table,
    infopack_result_table_name,
    load_header_library_columns,
    resolve_library_result_columns,
    resolve_result_columns,
    result_column_name,
    result_table_name,
)


class FirstMappingResultColumnTests(unittest.TestCase):
    def test_later_source_headers_use_the_first_mapping_header(self):
        first_headers = {"dol": "DOL", "loss_ref": "Claim Code"}
        self.assertEqual(
            result_column_name("dol", "Trans Desc/DOL", first_headers),
            "DOL",
        )
        self.assertEqual(
            result_column_name("loss_ref", "Policy Claim No", first_headers),
            "Claim Code",
        )

    def test_uses_source_header_when_no_first_mapping_exists(self):
        self.assertEqual(result_column_name("dol", "Date of Loss"), "Date of Loss")


class InfopackResultTableNameTests(unittest.TestCase):
    def test_builds_an_infopack_result_table_from_cedant_short_name(self):
        self.assertEqual(
            infopack_result_table_name("AON B INA"),
            "webos_claim_infopack_aon_b_ina",
        )


class InfopackResultSchemaTests(unittest.TestCase):
    def test_reuses_first_result_column_when_infopack_source_header_changes(self):
        self.assertEqual(
            result_table_name("AON B INA", "INFOPACK"),
            "webos_claim_infopack_aon_b_ina",
        )

        class FakeResult:
            def __init__(self, value=None, rows=()):
                self.value = value
                self.rows = rows

            def scalar_one(self):
                return self.value

            def mappings(self):
                return self

            def __iter__(self):
                return iter(self.rows)

        class FakeDatabase:
            def __init__(self):
                self.queries = []

            def execute(self, query, parameters=None):
                query_text = str(query)
                self.queries.append(query_text)
                if "SELECT EXISTS" in query_text:
                    return FakeResult(value=True)
                if "information_schema.columns" in query_text:
                    return FakeResult(
                        rows=[
                            {
                                "column_name": "First Claim Ref",
                                "udt_name": "text",
                                "is_nullable": "YES",
                                "is_identity": "NO",
                                "column_default": None,
                            }
                        ]
                    )
                return FakeResult(
                    rows=[
                        {
                            "field_name": "loss_ref",
                            "header_name": "First Claim Ref",
                        }
                    ]
                )

        database = FakeDatabase()
        resolved = resolve_result_columns(
            database,
            table_name="os_claim_infopack_aca",
            cedant_code="C001",
            mapping={
                "loss_ref": "Current Claim Ref",
                "class_code": "Class Code",
                "cob": "COB",
            },
            catalog=[
                {
                    "field_name": "loss_ref",
                    "default_source": "column",
                }
            ],
            dataset_type="INFOPACK",
        )

        self.assertEqual(
            resolved,
            {"loss_ref": "First Claim Ref"},
        )
        self.assertTrue(
            any("master_mapping_column_infopack" in query for query in database.queries)
        )
        self.assertNotIn(
            "FROM rekonsiliasi.master_mapping_column m",
            "\n".join(database.queries),
        )

    def test_reuses_first_header_for_every_existing_field_and_adds_new_fields(self):
        class FakeResult:
            def __init__(self, value=None, rows=()):
                self.value = value
                self.rows = rows

            def scalar_one(self):
                return self.value

            def mappings(self):
                return self

            def __iter__(self):
                return iter(self.rows)

        class FakeDatabase:
            def execute(self, query, parameters=None):
                query_text = str(query)
                if "SELECT EXISTS" in query_text:
                    return FakeResult(value=True)
                if "information_schema.columns" in query_text:
                    return FakeResult(
                        rows=[
                            {
                                "column_name": header,
                                "udt_name": "text",
                                "is_nullable": "YES",
                                "is_identity": "NO",
                                "column_default": None,
                            }
                            for header in ("CLAIM NO", "INSURED", "CLAIMS", "DOL")
                        ]
                    )
                return FakeResult(
                    rows=[
                        {"field_name": "loss_ref", "header_name": "CLAIM NO"},
                        {"field_name": "insured", "header_name": "INSURED"},
                        {"field_name": "gross", "header_name": "CLAIMS"},
                        {"field_name": "dol", "header_name": "DOL"},
                    ]
                )

        resolved = resolve_result_columns(
            FakeDatabase(),
            table_name="os_claim_infopack_aca",
            cedant_code="C001",
            mapping={
                "loss_ref": "Claim Ref",
                "insured": "Insured Name",
                "gross": "Outstanding",
                "dol": "Date of Loss",
                "policy_number": "Policy No",
            },
            catalog=[
                {"field_name": field, "default_source": "column", "data_type": "text"}
                for field in (
                    "loss_ref",
                    "insured",
                    "gross",
                    "dol",
                    "policy_number",
                )
            ],
            dataset_type="INFOPACK",
        )

        self.assertEqual(
            resolved,
            {
                "loss_ref": "CLAIM NO",
                "insured": "INSURED",
                "gross": "CLAIMS",
                "dol": "DOL",
                "policy_number": "Policy No",
            },
        )

    def test_first_result_headers_are_scoped_to_each_cedant(self):
        class FakeResult:
            def __init__(self, value=None, rows=()):
                self.value = value
                self.rows = rows

            def scalar_one(self):
                return self.value

            def mappings(self):
                return self

            def __iter__(self):
                return iter(self.rows)

        class FakeDatabase:
            headers_by_cedant = {
                "C001": [
                    {"field_name": "dol", "header_name": "DOL"},
                    {"field_name": "loss_ref", "header_name": "Claim No"},
                ],
                "C002": [
                    {"field_name": "dol", "header_name": "Date of Loss"},
                    {"field_name": "loss_ref", "header_name": "Claim Ref"},
                ],
            }

            def execute(self, query, parameters=None):
                query_text = str(query)
                if "SELECT EXISTS" in query_text:
                    return FakeResult(value=True)
                if "information_schema.columns" in query_text:
                    return FakeResult(
                        rows=[
                            {
                                "column_name": header,
                                "udt_name": "text",
                                "is_nullable": "YES",
                                "is_identity": "NO",
                                "column_default": None,
                            }
                            for header in (
                                "DOL",
                                "Claim No",
                                "Date of Loss",
                                "Claim Ref",
                            )
                        ]
                    )
                return FakeResult(
                    rows=self.headers_by_cedant[parameters["cedant_code"]]
                )

        catalog = [
            {"field_name": field, "default_source": "column", "data_type": "text"}
            for field in ("dol", "loss_ref")
        ]
        mapping = {"dol": "LossDate", "loss_ref": "Claim Number"}
        database = FakeDatabase()

        first_cedant = resolve_result_columns(
            database,
            table_name="os_claim_infopack_first",
            cedant_code="C001",
            mapping=mapping,
            catalog=catalog,
            dataset_type="INFOPACK",
        )
        second_cedant = resolve_result_columns(
            database,
            table_name="os_claim_infopack_second",
            cedant_code="C002",
            mapping=mapping,
            catalog=catalog,
            dataset_type="INFOPACK",
        )

        self.assertEqual(
            first_cedant,
            {"dol": "DOL", "loss_ref": "Claim No"},
        )
        self.assertEqual(
            second_cedant,
            {"dol": "Date of Loss", "loss_ref": "Claim Ref"},
        )


class HeaderLibraryResultSchemaTests(unittest.TestCase):
    def test_resolves_header_library_columns_with_safe_names(self):
        all_cols, current_cols = resolve_library_result_columns(
            library_entries=[
                {"table_id": 10, "column_index": 1, "original_header": "No"},
                {"table_id": 10, "column_index": 2, "original_header": "Claim Ref"},
                {"table_id": 10, "column_index": 3, "original_header": "id"},
                {"table_id": 10, "column_index": 4, "original_header": "A" * 70},
                {"table_id": 11, "column_index": 1, "original_header": "No"},
                {"table_id": 11, "column_index": 2, "original_header": "Broker"},
                {"table_id": 11, "column_index": 3, "original_header": "Class Code"},
            ],
            table_id=11,
            mapped_result_columns={"Claim Ref"},
            existing_columns=None,
            has_class_code_mapping=True,
        )

        self.assertIn("No", all_cols)
        self.assertIn("id_src", all_cols)
        self.assertIn("A" * 63, all_cols)
        self.assertIn("Broker", all_cols)
        self.assertNotIn("Claim Ref", all_cols)
        self.assertNotIn("Class Code", all_cols)
        self.assertEqual(current_cols, {"No": "No", "Broker": "Broker"})

    def test_ensure_result_table_creates_mapped_and_header_library_columns_in_order(self):
        class FakeBind:
            dialect = postgresql.dialect()

        class FakeResult:
            def __init__(self, value=None, rows=()):
                self.value = value
                self.rows = rows

            def scalar_one(self):
                return self.value

            def mappings(self):
                return self

            def __iter__(self):
                return iter(self.rows)

        class FakeDatabase:
            def __init__(self):
                self.executed = []
                self.table_created = False

            def get_bind(self):
                return FakeBind()

            def execute(self, query, parameters=None):
                q = str(query)
                self.executed.append(q)
                if "information_schema.schemata" in q:
                    return FakeResult(value=True)
                if "information_schema.tables" in q:
                    return FakeResult(value=self.table_created)
                if q.startswith("CREATE TABLE"):
                    self.table_created = True
                    return FakeResult()
                if "information_schema.columns" in q:
                    cols = [
                        {"column_name": name, "udt_name": udt, "is_nullable": "YES" if name == "class_code" else "NO", "is_identity": "YES" if name == "id" else "NO", "column_default": "now()" if name == "created_at" else None}
                        for name, udt in RESULT_METADATA_TYPES.items()
                    ] + [
                        {"column_name": col, "udt_name": udt, "is_nullable": "YES", "is_identity": "NO", "column_default": None}
                        for col, udt in (("No", "text"), ("Claim Ref", "text"), ("DOL", "date"), ("Broker", "text"))
                    ]
                    return FakeResult(rows=cols)
                if "information_schema.table_constraints" in q:
                    return FakeResult(
                        rows=[
                            {"constraint_name": "uq_test", "column_name": "upload_table_id"},
                            {"constraint_name": "uq_test", "column_name": "excel_row_number"},
                        ]
                    )
                if "pg_constraint" in q:
                    return FakeResult(
                        rows=[
                            ("cedant_code", "public", "webos_master_oscedant_code", "cedant_code"),
                            ("upload_table_id", "public", "webos_upload_table", "table_id"),
                        ]
                    )
                return FakeResult()

        db = FakeDatabase()
        ensure_result_table(
            db,
            table_name="webos_claim_cedant_aca",
            mapping={"loss_ref": "Claim Ref", "dol": "DOL"},
            catalog=[
                {"field_name": "loss_ref", "default_source": "column", "data_type": "text"},
                {"field_name": "dol", "default_source": "column", "data_type": "date"},
            ],
            dataset_type="OS CEDANT",
            library_columns={"No": "No", "Broker": "Broker"},
            column_order=["No", "Claim Ref", "DOL", "Broker"],
        )

        create_sql = next(q for q in db.executed if q.startswith("CREATE TABLE"))
        self.assertIn('"No" TEXT', create_sql)
        self.assertIn('"Claim Ref" TEXT', create_sql)
        self.assertIn('"DOL" DATE', create_sql)
        self.assertIn('"Broker" TEXT', create_sql)
        self.assertLess(create_sql.index('"No"'), create_sql.index('"Claim Ref"'))
        self.assertLess(create_sql.index('"DOL"'), create_sql.index('"Broker"'))

    def test_load_header_library_columns_reads_from_header_library_table(self):
        class FakeResult:
            def all(self):
                return [
                    (22, 1, 1, "No"),
                    (22, 2, 4, "Claim Ref"),
                    (22, 3, 5, None),
                ]

        class FakeDatabase:
            def __init__(self):
                self.queries = []

            def execute(self, query, parameters=None):
                self.queries.append((str(query), parameters))
                return FakeResult()

        db = FakeDatabase()
        entries = load_header_library_columns(
            db,
            cedant_code="9A011",
            table_id=22,
            dataset_type="OS CEDANT",
        )
        self.assertEqual(
            entries,
            [
                {
                    "table_id": 22,
                    "column_index": 1,
                    "source_column_index": 1,
                    "original_header": "No",
                },
                {
                    "table_id": 22,
                    "column_index": 2,
                    "source_column_index": 4,
                    "original_header": "Claim Ref",
                },
            ],
        )
        self.assertIn("public.webos_header_library", db.queries[0][0])
        self.assertIn("hl.source_column_index", db.queries[0][0])


if __name__ == "__main__":
    unittest.main()
