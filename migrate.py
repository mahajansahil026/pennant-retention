"""Offline SQLite to empty PostgreSQL migration. All inserts commit together."""

import argparse
import os
import sqlite3
from contextlib import closing
from pathlib import Path

import automation
import database
import delivery
import intelligence
import mlops
import orchestration
import stream


def migrate(source, backend):
    if not backend.pool:
        raise ValueError("An explicit PostgreSQL destination is required.")
    sources = {
        "operations.sqlite": ["fits", "events", "reviews"],
        "delivery.sqlite": [
            "activity",
            "traffic",
            "predictions",
            "live_state",
            "receipts",
            "live_scores",
            "candidates",
            "membership",
            "incidents",
            "decisions",
            "business_reports",
            "business_reviews",
            "policy_log",
            "policy_queue",
            "campaigns",
            "campaign_events",
        ],
    }
    counts = {}
    with backend.connect(None) as dest:
        database.lock(dest, "schema")
        if dest.execute("SELECT 1 FROM pg_catalog.pg_tables WHERE schemaname = current_schema() LIMIT 1").fetchone():
            raise ValueError("Use a new empty database. Never migrate over an existing service.")
        dest.executescript(
            mlops.SCHEMA
            + delivery.SCHEMA
            + stream.SCHEMA
            + intelligence.SCHEMA
            + automation.SCHEMA
            + orchestration.SCHEMA
        )
        for filename, tables in sources.items():
            uri = (Path(source) / filename).resolve().as_uri() + "?mode=ro"
            with closing(sqlite3.connect(uri, uri=True)) as src:
                src.execute("BEGIN")
                if src.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
                    raise ValueError("Failed source integrity check.")
                names = {row[0] for row in src.execute("SELECT name FROM sqlite_master WHERE type='table'")}
                if not set(tables[:3]) <= names or any(
                    names & set(group) and not set(group) <= names
                    for group in (tables[3:10], tables[10:12], tables[12:14], tables[14:])
                ):
                    raise ValueError("Incomplete source schema.")
                for table in tables:
                    if table not in names:
                        continue
                    rows = src.execute(f"SELECT * FROM {table}")
                    columns = [col[0] for col in rows.description]
                    if columns != [
                        c.name for c in dest.execute(f"SELECT * FROM {table} LIMIT 0").description
                    ]:
                        raise ValueError("Incompatible schema for " + table)
                    marks = ",".join(["?"] * len(columns))
                    counts[table] = 0
                    while batch := rows.fetchmany(500):
                        dest.executemany(f"INSERT INTO {table} VALUES({marks})", batch)
                        counts[table] += len(batch)
                    if dest.execute(f"SELECT count(*) FROM {table}").fetchone()[0] != counts[table]:
                        raise ValueError("Row count mismatch for " + table)
                    if table in ("events", "activity", "decisions", "incidents") and counts[table]:
                        dest.execute(
                            f"SELECT setval(pg_get_serial_sequence('{table}','id'),max(id)) FROM {table}"
                        )
        if dest.execute("SELECT id FROM live_scores EXCEPT SELECT id FROM predictions").fetchone():
            raise ValueError("Unlinked score.")
    return counts


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    dsn = (
        Path(os.environ["PENNANT_DATABASE_FILE"]).read_text().strip()
        if os.getenv("PENNANT_DATABASE_FILE")
        else os.environ["PENNANT_DATABASE_URL"]
    )
    db = database.Database(dsn)
    try:
        print(migrate(parser.parse_args().source, db))
    finally:
        db.close()
