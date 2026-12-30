"""Validate the Pennant source CSVs and publish a clean SQLite database."""

import csv
import os
import sqlite3
import tempfile
from collections import Counter
from contextlib import closing
from datetime import date
from pathlib import Path


ROOT = Path(__file__).resolve().parent
RAW = ROOT / "data" / "raw"
DATABASE = ROOT / "data" / "clean.sqlite"
COVERAGE_START = date(2026, 4, 1)
COVERAGE_END = date(2026, 10, 31)
FIELDS = {
    "subscribers": ("subscriber_id", "signup_date", "plan", "channel", "region", "cancelled_on"),
    "workouts": ("subscriber_id", "week_start", "workouts"),
}


def normalize(field, value):
    value = value.strip()
    if not value:
        if field == "cancelled_on":
            return None
        raise ValueError(f"missing required field {field}")
    if field in {"signup_date", "cancelled_on", "week_start"}:
        return date.fromisoformat(value).isoformat()
    if field in {"subscriber_id", "workouts"}:
        if not value.isascii() or not value.isdecimal():
            raise ValueError(f"{field} must be a non-negative integer")
        number = int(value)
        if number > (2**53 - 1 if field == "subscriber_id" else 2**63 - 1):
            raise ValueError(f"{field} exceeds the supported integer range")
        return number
    return value


def read_table(raw_dir, table):
    fields = FIELDS[table]
    path = raw_dir / f"{table}.csv"
    unique = {}
    counts = Counter(input_rows=0, duplicate_rows_removed=0, normalized_rows=0)
    missing = Counter(dict.fromkeys(fields, 0))
    with path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream, strict=True)
        if sorted(reader.fieldnames or []) != sorted(fields):
            raise ValueError(f"{path.name}: expected columns {', '.join(fields)}")
        for row in reader:
            counts["input_rows"] += 1
            try:
                if None in row or any(value is None for value in row.values()):
                    raise ValueError("row width differs from header")
                for field in fields:
                    missing[field] += int(not row[field].strip())
                record = tuple(normalize(field, row[field]) for field in fields)
                counts["normalized_rows"] += int(any(
                    row[field] != ("" if value is None else str(value))
                    for field, value in zip(fields, record)
                ))
                key = record[:1] if table == "subscribers" else record[:2]
                if key in unique:
                    if unique[key] != record:
                        raise ValueError(f"conflicting records for key {key}")
                    counts["duplicate_rows_removed"] += 1
                else:
                    unique[key] = record
            except ValueError as error:
                raise ValueError(f"{path.name}, line {reader.line_num}: {error}") from error
    if not unique:
        raise ValueError(f"{path.name}: no data rows. Check the source export.")
    return [unique[key] for key in sorted(unique)], counts, missing


def build_database(raw_dir=RAW, destination=DATABASE):
    subscribers, sub_counts, sub_missing = read_table(raw_dir, "subscribers")
    workouts, workout_counts, workout_missing = read_table(raw_dir, "workouts")
    membership = {}
    for subscriber, signup, _, _, _, cancelled in subscribers:
        if (not COVERAGE_START.isoformat() <= signup <= COVERAGE_END.isoformat() or
                (cancelled and not signup <= cancelled <= COVERAGE_END.isoformat())):
            raise ValueError(f"Invalid subscription dates for subscriber {subscriber}")
        membership[subscriber] = (signup, cancelled)

    clean_workouts, excluded = [], []
    for subscriber, week, sessions in workouts:
        if subscriber not in membership:
            raise ValueError(f"Workout for unknown subscriber {subscriber}, week {week}")
        signup, cancelled = membership[subscriber]
        if week < signup or week > COVERAGE_END.isoformat():
            raise ValueError(f"Workout week outside signup or data coverage for {subscriber}: {week}")
        if cancelled and week > cancelled:
            excluded.append((subscriber, week, sessions, cancelled, "week_started_after_cancellation"))
        else:
            clean_workouts.append((subscriber, week, sessions))

    sub_counts.update(clean_rows=len(subscribers), excluded_rows=0)
    workout_counts.update(clean_rows=len(clean_workouts), excluded_rows=len(excluded),
                          workouts_after_deduplication=sum(r[2] for r in workouts),
                          clean_workouts=sum(r[2] for r in clean_workouts),
                          excluded_workouts=sum(r[2] for r in excluded))
    audit = []
    for table, counts, missing in [
        ("subscribers", sub_counts, sub_missing), ("workouts", workout_counts, workout_missing)
    ]:
        audit.extend((table, metric, n) for metric, n in sorted(counts.items()))
        audit.extend((table, f"blank_{field}", n) for field, n in sorted(missing.items()))

    # Publish the entire batch together. A failed build leaves the previous database available.
    with tempfile.TemporaryDirectory(dir=destination.parent) as staging:
        path = Path(staging) / "clean.sqlite"
        with closing(sqlite3.connect(path)) as db:
            db.executescript("""
                CREATE TABLE subscribers (subscriber_id INTEGER PRIMARY KEY, signup_date TEXT NOT NULL,
                    plan TEXT NOT NULL, channel TEXT NOT NULL, region TEXT NOT NULL, cancelled_on TEXT);
                CREATE TABLE workouts (subscriber_id INTEGER NOT NULL, week_start TEXT NOT NULL,
                    workouts INTEGER NOT NULL, PRIMARY KEY (subscriber_id, week_start));
                CREATE TABLE excluded_workouts (subscriber_id INTEGER, week_start TEXT, workouts INTEGER,
                    cancelled_on TEXT, reason TEXT, PRIMARY KEY (subscriber_id, week_start));
                CREATE TABLE quality_audit (source_table TEXT, metric TEXT, value INTEGER NOT NULL,
                    PRIMARY KEY (source_table, metric));
            """)
            db.executemany("INSERT INTO subscribers VALUES (?, ?, ?, ?, ?, ?)", subscribers)
            db.executemany("INSERT INTO workouts VALUES (?, ?, ?)", clean_workouts)
            db.executemany("INSERT INTO excluded_workouts VALUES (?, ?, ?, ?, ?)", excluded)
            db.executemany("INSERT INTO quality_audit VALUES (?, ?, ?)", audit)
            db.commit()
        os.replace(path, destination)
    return audit


if __name__ == "__main__":
    for table, metric, value in build_database():
        print(f"{table}.{metric} = {value}")
