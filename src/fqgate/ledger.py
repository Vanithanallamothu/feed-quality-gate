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
        # WAL keeps readers cheap; NORMAL sync is safe with WAL for this
        # workload (a redelivered feed is caught by file hash even if the
        # last ledger write is lost in a power cut).
        self.con.execute("PRAGMA journal_mode=WAL")
        self.con.execute("PRAGMA synchronous=NORMAL")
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

    # -- Staged fingerprints: bounded-memory duplicate detection ---------
    # The duplicate check stages (fingerprint, txn_id) rows per chunk into
    # a staging table instead of holding millions of hashes in Python
    # sets. SQLite does the set arithmetic; peak memory stays at chunk
    # size regardless of feed size (measured in benchmark/results/).

    def begin_staging(self) -> None:
        self.con.execute("DROP TABLE IF EXISTS staging")
        self.con.execute(
            "CREATE TABLE staging (fingerprint TEXT NOT NULL, txn_id TEXT)"
        )

    def stage_fingerprints(self, rows: list[tuple[str, str]]) -> None:
        self.con.executemany("INSERT INTO staging VALUES (?, ?)", rows)

    def staged_within_duplicates(self) -> tuple[int, list[dict]]:
        total, distinct = self.con.execute(
            "SELECT COUNT(*), COUNT(DISTINCT fingerprint) FROM staging"
        ).fetchone()
        dupes = int(total - distinct)
        samples = [
            {"txn_id": r[0], "occurrences": r[1]}
            for r in self.con.execute(
                "SELECT MIN(txn_id), COUNT(*) FROM staging "
                "GROUP BY fingerprint HAVING COUNT(*) > 1 LIMIT 10"
            ).fetchall()
        ]
        return dupes, samples

    def staged_cross_duplicates(self) -> tuple[int, list[dict]]:
        n = self.con.execute(
            "SELECT COUNT(*) FROM staging s "
            "WHERE EXISTS (SELECT 1 FROM row_fingerprints r "
            "WHERE r.fingerprint = s.fingerprint)"
        ).fetchone()[0]
        samples = [
            {"txn_id": r[0], "first_seen_in": r[1]}
            for r in self.con.execute(
                "SELECT s.txn_id, r.file_hash FROM staging s "
                "JOIN row_fingerprints r ON r.fingerprint = s.fingerprint LIMIT 10"
            ).fetchall()
        ]
        return int(n), samples

    def commit_staged(self, file_hash: str) -> None:
        self.con.execute(
            "INSERT OR IGNORE INTO row_fingerprints "
            "SELECT DISTINCT fingerprint, ? FROM staging", (file_hash,)
        )
        self.con.execute("DROP TABLE IF EXISTS staging")
        self.con.commit()

    def discard_staged(self) -> None:
        self.con.execute("DROP TABLE IF EXISTS staging")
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
