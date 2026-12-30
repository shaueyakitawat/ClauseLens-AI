"""Lightweight SQLite-backed SessionStore using Python's built-in sqlite3.

Persists documents, completed reviews, human decisions, traces, previews, and
playbook snapshots across backend restarts. Never stores API credentials.
"""

from datetime import datetime, timedelta, timezone
from pathlib import Path
import sqlite3
from threading import RLock
from typing import Optional

from app.models.contract import ContractDocument
from app.models.review import ReviewResult
from app.services.session_store import SessionStore


class SQLiteSessionStore(SessionStore):
    """Thread-safe SQLite session store with configurable retention pruning."""

    def __init__(self, db_path: Path, retention_days: int = 7) -> None:
        self._db_path = Path(db_path)
        self._db_path.parent.mkdir(parents=True, exist_ok=True)
        self._retention_days = max(1, retention_days)
        self._lock = RLock()
        self._init_schema()
        self.prune_expired()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self._db_path), timeout=10.0)
        conn.execute("PRAGMA journal_mode=WAL;")
        return conn

    def _init_schema(self) -> None:
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS documents (
                    id TEXT PRIMARY KEY,
                    payload_json TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS reviews (
                    review_id TEXT PRIMARY KEY,
                    document_id TEXT NOT NULL,
                    status TEXT NOT NULL,
                    payload_json TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """
            )
            conn.commit()

    def prune_expired(self) -> int:
        cutoff = (
            datetime.now(timezone.utc) - timedelta(days=self._retention_days)
        ).isoformat()
        with self._lock, self._connect() as conn:
            cur1 = conn.execute("DELETE FROM reviews WHERE updated_at < ?", (cutoff,))
            cur2 = conn.execute("DELETE FROM documents WHERE updated_at < ?", (cutoff,))
            conn.commit()
            return (cur1.rowcount or 0) + (cur2.rowcount or 0)

    def save_document(self, document: ContractDocument) -> None:
        now = datetime.now(timezone.utc).isoformat()
        payload = document.model_dump_json()
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT INTO documents (id, payload_json, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    payload_json = excluded.payload_json,
                    updated_at = excluded.updated_at
                """,
                (document.id, payload, now),
            )
            conn.commit()

    def get_document(self, document_id: str) -> Optional[ContractDocument]:
        with self._lock, self._connect() as conn:
            row = conn.execute(
                "SELECT payload_json FROM documents WHERE id = ?",
                (document_id,),
            ).fetchone()
        if row is None:
            return None
        return ContractDocument.model_validate_json(row[0])

    def save_review(self, review: ReviewResult) -> None:
        now = datetime.now(timezone.utc).isoformat()
        payload = review.model_dump_json()
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT INTO reviews (review_id, document_id, status, payload_json, updated_at)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(review_id) DO UPDATE SET
                    document_id = excluded.document_id,
                    status = excluded.status,
                    payload_json = excluded.payload_json,
                    updated_at = excluded.updated_at
                """,
                (review.review_id, review.document_id, review.status.value, payload, now),
            )
            conn.commit()

    def get_review(self, review_id: str) -> Optional[ReviewResult]:
        with self._lock, self._connect() as conn:
            row = conn.execute(
                "SELECT payload_json FROM reviews WHERE review_id = ?",
                (review_id,),
            ).fetchone()
        if row is None:
            return None
        return ReviewResult.model_validate_json(row[0])

    def delete_review(self, review_id: str) -> bool:
        with self._lock, self._connect() as conn:
            cur = conn.execute("DELETE FROM reviews WHERE review_id = ?", (review_id,))
            conn.commit()
            return (cur.rowcount or 0) > 0
