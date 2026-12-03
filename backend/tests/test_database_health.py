import asyncio
import json
import unittest
from unittest.mock import MagicMock, patch

from sqlalchemy.exc import OperationalError, SQLAlchemyError
from starlette.responses import Response

from app.main import database_connection_error_handler, health
from app.routers.master import _optional_table_exists


class DatabaseHealthTests(unittest.TestCase):
    def test_reports_healthy_only_after_database_query_succeeds(self):
        connection = MagicMock()
        connection.__enter__.return_value.execute.return_value.scalar_one.return_value = 1
        response = Response()

        with (
            patch("app.main.engine.connect", return_value=connection),
            patch("app.main.fsi_engine", None),
        ):
            result = health(response)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            result,
            {
                "status": "healthy",
                "database": "connected",
                "fsi_database": "not_configured",
                "fsi_source": "clickhouse.oscln",
            },
        )

    def test_reports_service_unhealthy_when_database_connection_fails(self):
        response = Response()

        with (
            patch("app.main.engine.connect", side_effect=SQLAlchemyError("offline")),
            patch("app.main.logger.exception"),
            patch("app.main.fsi_engine", None),
        ):
            result = health(response)

        self.assertEqual(response.status_code, 503)
        self.assertEqual(
            result,
            {
                "status": "unhealthy",
                "database": "disconnected",
                "fsi_database": "not_configured",
            },
        )

    def test_database_connection_errors_return_service_unavailable(self):
        error = OperationalError("SELECT 1", {}, TimeoutError("timeout"))

        with patch("app.main.logger.error"):
            result = asyncio.run(database_connection_error_handler(None, error))

        self.assertEqual(result.status_code, 503)
        self.assertEqual(
            json.loads(result.body),
            {
                "detail": (
                    "Database unavailable. Check PostgreSQL connectivity and configuration."
                )
            },
        )

    def test_optional_table_check_propagates_database_connection_errors(self):
        db = MagicMock()
        error = OperationalError("SELECT 1", {}, TimeoutError("timeout"))
        db.execute.side_effect = error

        with self.assertRaises(OperationalError) as raised:
            _optional_table_exists(db, "upload_jobs")

        self.assertIs(raised.exception, error)


if __name__ == "__main__":
    unittest.main()
