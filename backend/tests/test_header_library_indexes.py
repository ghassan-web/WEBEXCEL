import unittest

from app.routers.master import (
    _build_header_library_insert_rows,
    _header_library_insert_rows,
)
from migrate_header_library_indexes import migrate


class HeaderLibraryIndexTests(unittest.TestCase):
    def test_reuses_cedant_header_indexes_and_keeps_source_positions(self):
        first_upload = [
            {"original_header": "DocNo", "column_index": 1},
            {"original_header": "Outstanding", "column_index": 2},
            {"original_header": "DateOfLoss", "column_index": 3},
            {"original_header": "RefNo", "column_index": 4},
            {"original_header": "ClaimNo", "column_index": 5},
            {"original_header": "PLANo", "column_index": 6},
            {"original_header": "Insured", "column_index": 7},
        ]

        rows = _build_header_library_insert_rows(
            ["RefNo", "DocNo", "Nett", "DOL"],
            first_upload,
        )

        self.assertEqual(
            [(row["column_index"], row["source_column_index"]) for row in rows],
            [(4, 1), (1, 2), (8, 3), (9, 4)],
        )
        self.assertEqual(
            [row["original_header"] for row in rows],
            ["RefNo", "DocNo", "Nett", "DOL"],
        )

    def test_repeated_headers_reuse_indexes_and_unnamed_columns_do_not(self):
        rows = _build_header_library_insert_rows(
            ["ClaimNo", "ClaimNo", "Unnamed: 2"],
            [{"original_header": "ClaimNo", "column_index": 1}],
        )

        self.assertEqual(
            [(row["column_index"], row["source_column_index"]) for row in rows],
            [(1, 1), (1, 2), (2, 3)],
        )

    def test_new_cedant_starts_canonical_indexes_at_one(self):
        rows = _build_header_library_insert_rows(["DocNo", "RefNo"], [])

        self.assertEqual(
            [(row["column_index"], row["source_column_index"]) for row in rows],
            [(1, 1), (2, 2)],
        )

    def test_existing_indexes_are_scoped_to_cedant_and_dataset(self):
        class FakeResult:
            def mappings(self):
                return self

            def all(self):
                return []

        class FakeDatabase:
            def __init__(self):
                self.queries = []

            def execute(self, query, parameters):
                self.query = str(query)
                self.queries.append(self.query)
                self.parameters = parameters
                return FakeResult()

        database = FakeDatabase()
        rows = _header_library_insert_rows(
            database,
            "ACA",
            "Infopack",
            ["DocNo"],
        )

        self.assertEqual(rows[0]["column_index"], 1)
        self.assertEqual(database.parameters["cedant_code"], "ACA")
        self.assertEqual(database.parameters["dataset_type"], "INFOPACK")
        self.assertIn("hl.dataset_type", database.query)
        self.assertIn("ub.uploaded_at ASC NULLS LAST", database.query)
        self.assertTrue(
            any("pg_advisory_xact_lock" in str(query) for query in database.queries)
        )

    def test_migration_preserves_existing_source_indexes_and_rebuilds_canonical(self):
        class FakeResult:
            def __init__(self, rows=(), value=True):
                self.rows = rows
                self.value = value

            def scalar_one(self):
                return self.value

            def mappings(self):
                return self

            def all(self):
                return self.rows

        class FakePreparer:
            @staticmethod
            def quote(identifier):
                return f'"{identifier}"'

        class FakeDialect:
            identifier_preparer = FakePreparer()

        class FakeConnection:
            dialect = FakeDialect()

            def __init__(self):
                self.statements = []

            def execute(self, statement, parameters=None):
                query = str(statement)
                self.statements.append(query)
                if "FROM pg_constraint c" in query:
                    return FakeResult(
                        [{"constraint_name": "uq_header_table_column", "columns": ["table_id", "column_index"]}]
                    )
                if "information_schema.columns" in query:
                    return FakeResult(value=True)
                if "SELECT COUNT(*)" in query:
                    return FakeResult(value=0)
                return FakeResult()

        connection = FakeConnection()
        migrate(connection)

        self.assertFalse(
            any("SET source_column_index = column_index" in query for query in connection.statements)
        )
        self.assertTrue(
            any(
                "ROW_NUMBER() OVER" in query
                and "PARTITION BY cedant_code, dataset_type" in query
                and "ORDER BY uploaded_at, table_id, source_column_index, header_id" in query
                and "DISTINCT ON (cedant_code, dataset_type, header_key)" in query
                and "header_key" in query
                for query in connection.statements
            )
        )
        self.assertTrue(
            any(
                'DROP CONSTRAINT "uq_header_table_column"' in query
                for query in connection.statements
            )
        )
        drop_constraint_position = next(
            index
            for index, query in enumerate(connection.statements)
            if "DROP CONSTRAINT" in query
        )
        canonical_update_position = next(
            index
            for index, query in enumerate(connection.statements)
            if query.lstrip().startswith("WITH header_rows AS")
        )
        self.assertLess(drop_constraint_position, canonical_update_position)
        self.assertTrue(
            any(
                "UNIQUE (table_id, source_column_index)" in query
                for query in connection.statements
            )
        )

    def test_migration_backfills_null_source_indexes_from_legacy_per_sheet_indexes(self):
        class FakeResult:
            def __init__(self, rows=(), value=True):
                self.rows = rows
                self.value = value

            def scalar_one(self):
                return self.value

            def mappings(self):
                return self

            def all(self):
                return self.rows

        class FakePreparer:
            @staticmethod
            def quote(identifier):
                return f'"{identifier}"'

        class FakeDialect:
            identifier_preparer = FakePreparer()

        class FakeConnection:
            dialect = FakeDialect()

            def __init__(self):
                self.statements = []

            def execute(self, statement, parameters=None):
                query = str(statement)
                self.statements.append(query)
                if "FROM pg_constraint c" in query:
                    return FakeResult(
                        [{"constraint_name": "uq_header_table_column", "columns": ["table_id", "column_index"]}]
                    )
                if "information_schema.columns" in query:
                    return FakeResult(value=True)
                if "source_column_index IS NULL AND column_index IS NULL" in query:
                    return FakeResult(value=0)
                if "source_column_index IS NULL" in query:
                    return FakeResult(value=2)
                if "SELECT COUNT(*)" in query:
                    return FakeResult(value=0)
                return FakeResult()

        connection = FakeConnection()
        migrate(connection)

        backfill_position = next(
            index
            for index, query in enumerate(connection.statements)
            if "SET source_column_index = column_index" in query
        )
        canonical_update_position = next(
            index
            for index, query in enumerate(connection.statements)
            if query.lstrip().startswith("WITH header_rows AS")
        )
        self.assertLess(backfill_position, canonical_update_position)


if __name__ == "__main__":
    unittest.main()
