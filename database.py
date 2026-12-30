"""Small shared persistence layer for Pennant's two runtime stores."""

import sqlite3
from contextlib import closing, contextmanager


class Row(tuple):
    """Retain the positional and named lookups used by sqlite3.Row."""

    @staticmethod
    def factory(cursor):
        if not cursor.description:
            return tuple
        names = tuple(col.name for col in cursor.description)
        positions = {name: i for i, name in enumerate(names)}

        def make(values):
            item = Row(values)
            item.names = names
            item.positions = positions
            return item

        return make

    def keys(self):
        return self.names

    def __getitem__(self, key):
        return super().__getitem__(self.positions[key] if isinstance(key, str) else key)


class PgConnection:
    """Parameter mapping for internal, fixed SQL statements only."""

    def __init__(self, conn):
        self.conn = conn

    def execute(self, sql, params=()):
        return self.conn.execute(sql.replace("?", "%s"), params)

    def executemany(self, sql, rows):
        with self.conn.cursor() as cursor:
            cursor.executemany(sql.replace("?", "%s"), rows)

    def executescript(self, ddl):
        lock(self, "schema")
        ddl = (
            ddl.replace("id INTEGER PRIMARY KEY,", "id BIGSERIAL PRIMARY KEY,")
            .replace(" INTEGER", " BIGINT")
            .replace(" BLOB", " BYTEA")
            .replace(" REAL", " DOUBLE PRECISION")
        )
        for sql in ddl.split(";"):
            if sql.strip():
                self.execute(sql)


class Database:
    def __init__(self, dsn=None, pool_size=8):
        self.pool = None
        if dsn:
            from psycopg_pool import ConnectionPool

            self.pool = ConnectionPool(
                dsn,
                min_size=1,
                max_size=pool_size,
                timeout=8,
                open=False,
                kwargs=dict(
                    row_factory=Row.factory,
                    connect_timeout=5,
                    application_name="pennant",
                    options="-c statement_timeout=20000 -c lock_timeout=7000",
                ),
            )
            self.pool.open(wait=True, timeout=15)

    @property
    def engine(self):
        return "PostgreSQL" if self.pool else "SQLite"

    @contextmanager
    def connect(self, path):
        if self.pool:
            with self.pool.connection() as conn:
                yield PgConnection(conn)
        else:
            with closing(sqlite3.connect(path, timeout=8)) as conn, conn:
                conn.row_factory = sqlite3.Row
                yield conn

    def close(self):
        if self.pool:
            self.pool.close()


def lock(con, resource, wait=True):
    """Serialize a business key until the surrounding transaction ends."""
    if isinstance(con, PgConnection):
        fn = "pg_advisory_xact_lock" if wait else "pg_try_advisory_xact_lock"
        value = con.execute(f"SELECT {fn}(hashtextextended(?,0))", (resource,)).fetchone()[0]
        return wait or value
    if not con.in_transaction:
        con.execute("BEGIN IMMEDIATE")
    return True


def healthy(con):
    if isinstance(con, PgConnection):
        return con.execute(
            "SELECT NOT pg_is_in_recovery() AND current_setting('transaction_read_only')='off'"
        ).fetchone()[0]
    return con.execute("PRAGMA quick_check(1)").fetchone()[0] == "ok"


def unit(con):
    return con.conn.transaction() if isinstance(con, PgConnection) else con
