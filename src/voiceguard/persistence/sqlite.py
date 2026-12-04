"""SQLite WAL storage for idempotent Phase 1 audit records."""

import json
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from voiceguard.domain.audit import IngestionAuditRecord


class IdempotencyConflict(Exception):
    """An idempotency key was reused for a different request payload."""


class SQLiteAuditStore:
    """Persist redacted transcripts and immutable Phase 1 audit results."""

    def __init__(self, database_path: str | Path) -> None:
        self.database_path = str(database_path)
        if self.database_path != ":memory:":
            Path(self.database_path).parent.mkdir(parents=True, exist_ok=True)
        with self._managed_connection() as connection:
            connection.execute("PRAGMA journal_mode=WAL")
            connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS calls (
                    call_id TEXT PRIMARY KEY,
                    transcript_sha256 TEXT NOT NULL,
                    redacted_transcript_json TEXT NOT NULL,
                    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
                );
                CREATE TABLE IF NOT EXISTS audits (
                    audit_id TEXT PRIMARY KEY,
                    call_id TEXT NOT NULL UNIQUE REFERENCES calls(call_id),
                    idempotency_key TEXT NOT NULL UNIQUE,
                    transcript_sha256 TEXT NOT NULL,
                    structural_validation TEXT NOT NULL CHECK (structural_validation = 'PASS'),
                    status TEXT NOT NULL CHECK (status IN ('PASS', 'FAIL', 'REVIEW')),
                    reason TEXT NOT NULL,
                    policy_version TEXT,
                    risk_score REAL,
                    check_results_json TEXT NOT NULL,
                    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
                );
                CREATE TABLE IF NOT EXISTS audit_events (
                    event_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    audit_id TEXT NOT NULL REFERENCES audits(audit_id),
                    event_type TEXT NOT NULL,
                    details_json TEXT NOT NULL,
                    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
                );
                CREATE TABLE IF NOT EXISTS idempotency_records (
                    idempotency_key TEXT PRIMARY KEY,
                    request_fingerprint TEXT NOT NULL,
                    audit_id TEXT NOT NULL UNIQUE REFERENCES audits(audit_id)
                );
                CREATE TRIGGER IF NOT EXISTS calls_no_update
                BEFORE UPDATE ON calls
                BEGIN
                    SELECT RAISE(ABORT, 'call records are immutable');
                END;
                CREATE TRIGGER IF NOT EXISTS calls_no_delete
                BEFORE DELETE ON calls
                BEGIN
                    SELECT RAISE(ABORT, 'call records are immutable');
                END;
                CREATE TRIGGER IF NOT EXISTS audits_no_update
                BEFORE UPDATE ON audits
                BEGIN
                    SELECT RAISE(ABORT, 'audit records are immutable');
                END;
                CREATE TRIGGER IF NOT EXISTS audits_no_delete
                BEFORE DELETE ON audits
                BEGIN
                    SELECT RAISE(ABORT, 'audit records are immutable');
                END;
                CREATE TRIGGER IF NOT EXISTS audit_events_no_update
                BEFORE UPDATE ON audit_events
                BEGIN
                    SELECT RAISE(ABORT, 'audit events are append-only');
                END;
                CREATE TRIGGER IF NOT EXISTS audit_events_no_delete
                BEFORE DELETE ON audit_events
                BEGIN
                    SELECT RAISE(ABORT, 'audit events are append-only');
                END;
                """
            )

    @contextmanager
    def _managed_connection(self) -> Iterator[sqlite3.Connection]:
        connection = self._connect()
        try:
            with connection:
                yield connection
        finally:
            connection.close()

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.database_path, timeout=30)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys=ON")
        connection.execute("PRAGMA busy_timeout=30000")
        return connection

    def record_audit(
        self,
        idempotency_key: str,
        request_fingerprint: str,
        redacted_transcript_json: str,
        record: IngestionAuditRecord,
    ) -> IngestionAuditRecord:
        """Atomically persist one audit or return its identical prior result."""
        with self._managed_connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            existing = connection.execute(
                """
                SELECT i.request_fingerprint, a.audit_id, a.call_id, a.transcript_sha256,
                       a.structural_validation, a.status, a.reason, a.policy_version,
                       a.risk_score, a.check_results_json
                FROM idempotency_records AS i
                JOIN audits AS a ON a.audit_id = i.audit_id
                WHERE i.idempotency_key = ?
                """,
                (idempotency_key,),
            ).fetchone()
            if existing is not None:
                if existing["request_fingerprint"] != request_fingerprint:
                    raise IdempotencyConflict(
                        "Idempotency-Key was already used with a different payload."
                    )
                return self._record_from_row(existing)

            try:
                connection.execute(
                    """
                    INSERT INTO calls (call_id, transcript_sha256, redacted_transcript_json)
                    VALUES (?, ?, ?)
                    """,
                    (record.call_id, record.transcript_sha256, redacted_transcript_json),
                )
                connection.execute(
                    """
                    INSERT INTO audits (
                        audit_id, call_id, idempotency_key, transcript_sha256,
                        structural_validation, status, reason, policy_version, risk_score,
                        check_results_json
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        record.audit_id,
                        record.call_id,
                        idempotency_key,
                        record.transcript_sha256,
                        record.structural_validation,
                        record.status,
                        record.reason,
                        record.policy_version,
                        record.risk_score,
                        json.dumps(
                            [result.model_dump(mode="json") for result in record.check_results],
                            sort_keys=True,
                            separators=(",", ":"),
                        ),
                    ),
                )
                connection.execute(
                    """
                    INSERT INTO idempotency_records
                        (idempotency_key, request_fingerprint, audit_id)
                    VALUES (?, ?, ?)
                    """,
                    (idempotency_key, request_fingerprint, record.audit_id),
                )
                connection.execute(
                    """
                    INSERT INTO audit_events (audit_id, event_type, details_json)
                    VALUES (?, 'phase1_recorded', ?)
                    """,
                    (
                        record.audit_id,
                        json.dumps(
                            {"status": record.status, "reason": record.reason},
                            sort_keys=True,
                            separators=(",", ":"),
                        ),
                    ),
                )
            except sqlite3.IntegrityError as exc:
                raise IdempotencyConflict(
                    "Call or idempotency key conflicts with an existing audit."
                ) from exc
            return record

    @staticmethod
    def _record_from_row(row: sqlite3.Row) -> IngestionAuditRecord:
        return IngestionAuditRecord(
            audit_id=row["audit_id"],
            call_id=row["call_id"],
            transcript_sha256=row["transcript_sha256"],
            structural_validation=row["structural_validation"],
            status=row["status"],
            reason=row["reason"],
            policy_version=row["policy_version"],
            risk_score=row["risk_score"],
            check_results=json.loads(row["check_results_json"]),
        )
