"""SQLite tracker. Your status for a job survives every later search."""
from __future__ import annotations

import json
import sqlite3
from dataclasses import asdict
from datetime import date
from pathlib import Path

from .match import Match
from .sources import Job

STATUSES = ("new", "drafted", "applied", "interview", "offer", "rejected", "skipped")


class Store:
    def __init__(self, path: Path | str):
        if path != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(path)
        self.db.row_factory = sqlite3.Row
        self.db.execute("""CREATE TABLE IF NOT EXISTS jobs (
            id TEXT PRIMARY KEY, source TEXT, score INTEGER, job TEXT, match TEXT,
            status TEXT DEFAULT 'new', open INTEGER DEFAULT 1, first_seen TEXT, updated TEXT)""")

    def save(self, job: Job, match: Match) -> bool:
        """Insert or refresh a job. Returns True when it has not been seen before."""
        today = date.today().isoformat()
        is_new = self.db.execute("SELECT 1 FROM jobs WHERE id=?", (job.id,)).fetchone() is None
        self.db.execute(
            """INSERT INTO jobs (id, source, score, job, match, first_seen, updated) VALUES (?,?,?,?,?,?,?)
               ON CONFLICT(id) DO UPDATE SET source=excluded.source, score=excluded.score,
               job=excluded.job, match=excluded.match, open=1""",
            (job.id, job.source, match.score, json.dumps(asdict(job)), json.dumps(asdict(match)), today, today))
        self.db.commit()
        return is_new

    def close_missing(self, sources: set[str], seen: set[str]) -> None:
        """Hide jobs that a successfully checked source no longer offers."""
        for row in self.db.execute("SELECT id, source FROM jobs WHERE open=1").fetchall():
            if row["source"] in sources and row["id"] not in seen:
                self.db.execute("UPDATE jobs SET open=0 WHERE id=?", (row["id"],))
        self.db.commit()

    def rows(self, status: str | None = None) -> list[dict]:
        where, args = ("status=?", (status,)) if status else ("(open=1 OR status NOT IN ('new','drafted'))", ())
        query = f"SELECT * FROM jobs WHERE {where} ORDER BY score DESC, id"
        rows = [self._load(r) for r in self.db.execute(query, args)]
        return sorted(rows, key=lambda row: not row["match"].home)  # stable: score order is kept in each group

    def get(self, job_id: str) -> dict:
        row = self.db.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()
        if row is None:
            raise KeyError(f"No job with ID {job_id}")
        return self._load(row)

    def set_status(self, job_id: str, status: str) -> None:
        if status not in STATUSES:
            raise ValueError(f"Unknown status: {status}")
        self.get(job_id)
        self.db.execute("UPDATE jobs SET status=?, updated=? WHERE id=?", (status, date.today().isoformat(), job_id))
        self.db.commit()

    @staticmethod
    def _load(row: sqlite3.Row) -> dict:
        return {**dict(row), "job": Job(**json.loads(row["job"])), "match": Match(**json.loads(row["match"]))}
