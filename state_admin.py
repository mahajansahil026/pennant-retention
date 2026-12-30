"""Back up a stopped service to a new directory, or restore into a fresh one."""

import argparse
import hashlib
import json
import sqlite3
import tempfile
from contextlib import closing
from pathlib import Path

FILES = ("operations.sqlite", "delivery.sqlite")


def checksum(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def transfer(source, target, *, restore=False):
    source, target = Path(source), Path(target)
    if restore:
        manifest = json.loads((source / "checksums.json").read_text())
        if manifest != {name: checksum(source / name) for name in FILES}:
            raise ValueError("Backup checksum mismatch. Restore stopped.")
    for name in FILES:
        if not (source / name).is_file():
            raise FileNotFoundError(name)
    if target.exists():
        raise FileExistsError(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    # Publish only after both files pass integrity checks and sessions are cleared.
    with tempfile.TemporaryDirectory(dir=target.parent) as folder:
        staged = Path(folder) / "state"
        staged.mkdir(mode=0o700)
        _copy(source, staged, restore)
        staged.rename(target)
    print("Verified two SQLite databases. Sessions cleared.")


def _copy(source, target, restore):
    for name in FILES:
        with (closing(sqlite3.connect((source / name).resolve().as_uri()+"?mode=ro", uri=True)) as src,
              closing(sqlite3.connect(target / name)) as dst):
            src.backup(dst)
            if dst.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
                raise ValueError("Integrity check failed for " + name)
            if name == "delivery.sqlite":
                with dst:
                    dst.execute("PRAGMA secure_delete=ON")
                    dst.execute("DELETE FROM sessions")
    if not restore:
        (target / "checksums.json").write_text(json.dumps({name: checksum(target / name) for name in FILES}))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=["backup", "restore"])
    parser.add_argument("source", type=Path)
    parser.add_argument("target", type=Path)
    args = parser.parse_args()
    transfer(args.source, args.target, restore=args.operation == "restore")
