"""Migration contracts, state recovery and PostgreSQL adapter tests.

The SQLite double checks transfer logic. scale_checks.py runs the PostgreSQL integration.
"""
import os
import sqlite3
import unittest
from contextlib import closing, contextmanager
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import database
import delivery
import migrate
import mlops
import state_admin
import stream
from test_build_paths import Sandbox, cli


class TransferTarget:
    """SQLite destination with the three PostgreSQL-specific migration operations."""
    pool = True

    def __init__(self, connection):
        self.conn = connection
        self.batches = []
        self.sequences = []

    @property
    def in_transaction(self):
        return self.conn.in_transaction

    @contextmanager
    def connect(self, path):
        with self.conn:
            yield self

    def execute(self, sql):
        if "pg_catalog.pg_tables" in sql:
            sql = "SELECT 1 FROM sqlite_master WHERE type='table' LIMIT 1"
        if "pg_get_serial_sequence" in sql:
            self.sequences.append(sql)
            return None
        result = self.conn.execute(sql)
        if sql.endswith(" LIMIT 0"):
            return SimpleNamespace(description=[SimpleNamespace(name=r[0]) for r in result.description])
        return result

    def executescript(self, ddl):
        for stmt in ddl.split(";"):
            if stmt.strip():
                self.conn.execute(stmt)

    def executemany(self, sql, rows):
        self.batches.append(len(rows))
        self.conn.executemany(sql, rows)


class Migration(Sandbox):
    def setUp(self):
        super().setUp()
        self.connection = sqlite3.connect(":memory:")
        self.addCleanup(self.connection.close)
        self.dest = TransferTarget(self.connection)
        self.ops = self.root / "operations.sqlite"
        self.store = self.root / "delivery.sqlite"
        with closing(sqlite3.connect(self.ops)) as con:
            con.executescript(mlops.SCHEMA)
        with closing(sqlite3.connect(self.store)) as con, con:
            con.executescript(delivery.SCHEMA)
            con.execute("INSERT INTO sessions(token) VALUES ('local-only')")
            con.executemany("INSERT INTO activity(id) VALUES (?)", [(k,) for k in range(501)])

    def test_migration_batches_cli_and_session_isolation(self):
        with (patch.dict(os.environ, {"PENNANT_DATABASE_FILE": "", "PENNANT_DATABASE_URL": "fixture"}),
              patch.object(database, "Database", return_value=self.dest) as factory,
              patch.object(self.dest, "close", create=True) as close):
            result = cli("migrate", self.root)
            self.assertIn("'activity': 501", result)
            factory.assert_called_once_with("fixture")
            close.assert_called_once()
        self.assertEqual(self.dest.batches, [500, 1])
        self.assertIn("'activity'", self.dest.sequences[0])
        self.assertEqual(self.connection.execute("SELECT count(*) FROM sessions").fetchone()[0], 0)
        self.assertEqual(self.connection.execute("SELECT max(id) FROM activity").fetchone()[0], 500)

    def test_refuse_nonempty_schema_even_when_predictions_table_is_missing(self):
        with self.assertRaisesRegex(ValueError, "PostgreSQL"):
            migrate.migrate(self.root, database.Database())
        self.connection.execute("CREATE TABLE existing(value TEXT)")
        with self.assertRaisesRegex(ValueError, "empty database"):
            migrate.migrate(self.root, self.dest)
        self.assertEqual(self.connection.execute("SELECT name FROM sqlite_master").fetchall(), [("existing",)])

    def test_partial_source_rolls_back(self):
        with closing(sqlite3.connect(self.store)) as con:
            con.execute("CREATE TABLE live_state(id TEXT)")
        with self.assertRaisesRegex(ValueError, "Incomplete"):
            migrate.migrate(self.root, self.dest)
        self.assertIsNone(self.connection.execute("SELECT name FROM sqlite_master").fetchone())

    def test_incompatible_source_columns(self):
        with closing(sqlite3.connect(self.ops)) as con:
            con.execute("ALTER TABLE fits ADD COLUMN stale TEXT")
        with self.assertRaisesRegex(ValueError, "Incompatible"):
            migrate.migrate(self.root, self.dest)

    def test_short_batch_rolls_back(self):
        with patch.object(self.dest, "executemany"), self.assertRaisesRegex(ValueError, "Row count"):
            migrate.migrate(self.root, self.dest)
        self.assertIsNone(self.connection.execute("SELECT name FROM sqlite_master").fetchone())

    def test_orphaned_prediction_rejected(self):
        with closing(sqlite3.connect(self.store)) as con, con:
            con.executescript(stream.SCHEMA)
            con.execute("INSERT INTO live_scores(id,subject,features) VALUES ('lost','one','{}')")
        with self.assertRaisesRegex(ValueError, "Unlinked"):
            migrate.migrate(self.root, self.dest)

    def test_backup_restore_cli_preserves_source_sessions_only(self):
        archive, restored = self.root / "backup", self.root / "restore"
        with self.assertRaises(FileNotFoundError):
            state_admin.transfer(self.root / "absent", archive)
        cli("state_admin", "backup", self.root, archive)
        cli("state_admin", "restore", archive, restored)
        for path, count in [(self.root, 1), (archive, 0), (restored, 0)]:
            with closing(sqlite3.connect(path / "delivery.sqlite")) as con:
                self.assertEqual(con.execute("SELECT count(*) FROM sessions").fetchone()[0], count)
                self.assertEqual(con.execute("SELECT count(*) FROM activity").fetchone()[0], 501)
        with self.assertRaises(FileExistsError):
            state_admin.transfer(self.root, archive)

    def test_source_integrity_failure(self):
        with patch.object(migrate.sqlite3, "connect") as connect:
            connect.return_value.execute.return_value.fetchall.return_value = [("damaged",)]
            with self.assertRaisesRegex(ValueError, "source integrity"):
                migrate.migrate(self.root, self.dest)
            with self.assertRaisesRegex(ValueError, "Integrity check"):
                state_admin.transfer(self.root, self.root / "damaged")
        self.assertFalse((self.root / "damaged").exists())
        state_admin.transfer(self.root, self.root / "damaged")
        self.assertTrue((self.root / "damaged/checksums.json").is_file())


class Adapter(unittest.TestCase):
    def test_named_and_positional_access(self):
        cursor = MagicMock(description=None)
        self.assertIs(database.Row.factory(cursor), tuple)
        cursor.description = [SimpleNamespace(name="id"), SimpleNamespace(name="name")]
        row = database.Row.factory(cursor)((1, "first"))
        self.assertEqual(row[1], row["name"])
        self.assertEqual(dict(row), {"id": 1, "name": "first"})

    @patch("psycopg_pool.ConnectionPool")
    def test_postgres_mapping_and_transactions(self, factory):
        backend = database.Database("fixture", 3)
        self.addCleanup(backend.close)
        self.assertEqual(backend.engine, "PostgreSQL")
        pool = factory.return_value
        pool.open.assert_called_once_with(wait=True, timeout=15)
        raw = pool.connection.return_value.__enter__.return_value
        raw.execute.return_value.fetchone.return_value = (False,)
        with backend.connect(None) as con:
            self.assertFalse(database.healthy(con))
            self.assertFalse(database.lock(con, "busy", wait=False))
            self.assertIn("pg_try_advisory", raw.execute.call_args.args[0])
            con.executescript("CREATE TABLE rows(id INTEGER PRIMARY KEY, value REAL, data BLOB, ts INTEGER);")
            ddl = raw.execute.call_args.args[0]
            for expected in ["BIGSERIAL", "DOUBLE PRECISION", "BYTEA", "BIGINT"]:
                self.assertIn(expected, ddl)
            with database.unit(con):
                con.executemany("INSERT INTO rows(ts) VALUES(?)", [(3,)])
            raw.cursor.return_value.__enter__.return_value.executemany.assert_called_with(
                "INSERT INTO rows(ts) VALUES(%s)", [(3,)])
            raw.transaction.assert_called_once()
