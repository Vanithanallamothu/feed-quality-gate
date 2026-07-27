"""Processed-file ledger: idempotency and cross-file duplicate memory.

SQLite, two tables:
- files: one row per processed feed (file hash, verdict, timestamps),
  which makes reprocessing idempotent: an identical file redelivered is
  recognized before any check runs.
- row_fingerprints: fingerprints of rows from ACCEPTED files only, used
  by the cross-file duplicate check. Quarantined files do not poison the
  ledger; if they are fixed and redelivered, their rows are new.
"""

from __future__ import annotations

import hashlib
import sqlite3
import time
from pathlib import Path


class Ledger:
    def __init__(self, path: str | Path):
        self.con = sqlite3.connect(str(path))
        self.con.execute(
            """
            CREATE TABLE IF NOT EXISTS files (
                file_hash TEXT PRIMARY KEY,
                file_name TEXT NOT NULL,
                verdict TEXT NOT NULL,
                processed_at TEXT NOT NULL
            )
            """
        )
        self.con.execute(
            """
            CREATE TABLE IF NOT EXISTS row_fingerprints (
                fingerprint TEXT PRIMARY KEY,
                file_hash TEXT NOT NULL
            )
            """
        )
        self.con.commit()

    @staticmethod
    def hash_file(path: Path, chunk_bytes: int = 1 << 20) -> str:
        h = hashlib.sha256()
        with path.open("rb") as fh:
            while True:
                block = fh.read(chunk_bytes)
                if not block:
                    break
                h.update(block)
        return h.hexdigest()

    def seen_file(self, file_hash: str) -> str | None:
        row = self.con.execute(
            "SELECT verdict FROM files WHERE file_hash = ?", (file_hash,)
        ).fetchone()
        return row[0] if row else None

    def record_file(self, file_hash: str, file_name: str, verdict: str) -> None:
        self.con.execute(
            "INSERT OR REPLACE INTO files VALUES (?, ?, ?, ?)",
            (file_hash, file_name, verdict,
             time.strftime("%Y-%m-%dT%H:%M:%S%z")),
        )
        self.con.commit()

    def known_fingerprints(self, fingerprints: list[str]) -> set[str]:
        if not fingerprints:
            return set()
        out: set[str] = set()
        CHUNK = 500  # SQLite parameter limit safety
        for i in range(0, len(fingerprints), CHUNK):
            batch = fingerprints[i:i + CHUNK]
            marks = ",".join("?" for _ in batch)
            rows = self.con.execute(
                f"SELECT fingerprint FROM row_fingerprints WHERE fingerprint IN ({marks})",
                batch,
            ).fetchall()
            out.update(r[0] for r in rows)
        return out

    def record_fingerprints(self, fingerprints: list[str], file_hash: str) -> None:
        self.con.executemany(
            "INSERT OR IGNORE INTO row_fingerprints VALUES (?, ?)",
            ((fp, file_hash) for fp in fingerprints),
        )
        self.con.commit()

    def close(self) -> None:
        self.con.close()
