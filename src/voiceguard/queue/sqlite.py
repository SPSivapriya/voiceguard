"""Durable, bounded SQLite WAL queue for validated calls."""

import hashlib
import json
import math
import sqlite3
import uuid
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path

from pydantic import ValidationError

from voiceguard.domain.models import CallRecord
from voiceguard.orchestration.pipeline import evaluation_fingerprint, payload_digest
from voiceguard.queue.contracts import (
    ActiveWorkerLease,
    ClaimedJob,
    EnqueueResult,
    JobStatus,
    QueueJobSummary,
    QueueLatencySummary,
    QueueMetrics,
    QueueSubmission,
    QueueSubmissionMetrics,
)

METRICS_SAMPLE_LIMIT = 10_000


def _json(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _time(value: datetime | None = None) -> str:
    timestamp = value or datetime.now(UTC)
    if timestamp.tzinfo is None or timestamp.utcoffset() is None:
        raise ValueError("queue timestamps must include a timezone")
    return timestamp.astimezone(UTC).isoformat(timespec="microseconds")


def _parse_time(value: str) -> datetime:
    return datetime.fromisoformat(value)


class QueueConflict(Exception):
    """A client idempotency key or call identity conflicts with persisted content."""


class SQLiteCallQueue:
    """Bounded queue with atomic claims, leases, retries, and privacy-limited payload life."""

    def __init__(
        self,
        database_path: str | Path,
        *,
        configuration_hash: str,
        capacity: int = 1_000,
        max_attempts: int = 3,
        lease_seconds: float = 300.0,
        retry_base_seconds: float = 1.0,
        retry_max_seconds: float = 60.0,
        metrics_retention_days: int = 30,
    ) -> None:
        if capacity < 1:
            raise ValueError("queue capacity must be positive")
        if max_attempts < 1:
            raise ValueError("max_attempts must be positive")
        if not math.isfinite(lease_seconds) or lease_seconds <= 0:
            raise ValueError("lease_seconds must be finite and positive")
        if not math.isfinite(retry_base_seconds) or retry_base_seconds <= 0:
            raise ValueError("retry_base_seconds must be finite and positive")
        if not math.isfinite(retry_max_seconds) or retry_max_seconds < retry_base_seconds:
            raise ValueError("retry_max_seconds must be finite and at least retry_base_seconds")
        if metrics_retention_days < 1:
            raise ValueError("metrics_retention_days must be positive")
        self.database_path = str(database_path)
        self.configuration_hash = configuration_hash
        self.capacity = capacity
        self.max_attempts = max_attempts
        self.lease_seconds = lease_seconds
        self.retry_base_seconds = retry_base_seconds
        self.retry_max_seconds = retry_max_seconds
        self.metrics_retention_days = metrics_retention_days
        if self.database_path != ":memory:":
            Path(self.database_path).parent.mkdir(parents=True, exist_ok=True)
        with self._connection() as connection:
            connection.execute("PRAGMA journal_mode=WAL")
            connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS queue_call_bindings (
                    call_id TEXT PRIMARY KEY,
                    payload_sha256 TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS queue_jobs (
                    job_id TEXT PRIMARY KEY,
                    call_id TEXT NOT NULL,
                    idempotency_key TEXT NOT NULL UNIQUE,
                    client_scope_sha256 TEXT NOT NULL,
                    configuration_sha256 TEXT NOT NULL,
                    request_fingerprint TEXT NOT NULL,
                    payload_sha256 TEXT NOT NULL,
                    payload_json TEXT,
                    status TEXT NOT NULL CHECK (
                        status IN ('pending', 'processing', 'completed', 'failed')
                    ),
                    attempt INTEGER NOT NULL DEFAULT 0 CHECK (attempt >= 0),
                    max_attempts INTEGER NOT NULL CHECK (max_attempts > 0),
                    available_at TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    first_claimed_at TEXT,
                    claimed_at TEXT,
                    lease_owner TEXT,
                    lease_expires_at TEXT,
                    completed_at TEXT,
                    failure_code TEXT,
                    api_ingestion_latency_ms REAL,
                    queue_wait_ms REAL,
                    processing_duration_ms REAL NOT NULL DEFAULT 0
                );
                CREATE TABLE IF NOT EXISTS queue_client_submissions (
                    client_scope_sha256 TEXT NOT NULL,
                    configuration_sha256 TEXT NOT NULL,
                    request_fingerprint TEXT NOT NULL,
                    job_id TEXT NOT NULL REFERENCES queue_jobs(job_id),
                    PRIMARY KEY (client_scope_sha256, configuration_sha256)
                );
                CREATE INDEX IF NOT EXISTS queue_jobs_ready
                    ON queue_jobs (status, available_at, created_at);
                CREATE INDEX IF NOT EXISTS queue_jobs_call
                    ON queue_jobs (call_id, created_at);
                CREATE INDEX IF NOT EXISTS queue_jobs_completed
                    ON queue_jobs (completed_at DESC);
                CREATE INDEX IF NOT EXISTS queue_jobs_processing_lease
                    ON queue_jobs (status, lease_expires_at) WHERE status = 'processing';
                CREATE TABLE IF NOT EXISTS queue_job_events (
                    event_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    job_id TEXT NOT NULL,
                    event_sequence INTEGER NOT NULL,
                    event_type TEXT NOT NULL,
                    details_json TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    UNIQUE (job_id, event_sequence)
                );
                CREATE TABLE IF NOT EXISTS queue_rejections (
                    rejection_id TEXT PRIMARY KEY,
                    client_scope_sha256 TEXT NOT NULL,
                    call_reference_sha256 TEXT NOT NULL,
                    payload_sha256 TEXT NOT NULL,
                    reason_code TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS queue_api_metrics (
                    request_id TEXT PRIMARY KEY,
                    latency_ms REAL NOT NULL CHECK (latency_ms >= 0),
                    accepted_count INTEGER NOT NULL CHECK (accepted_count >= 0),
                    rejected_count INTEGER NOT NULL CHECK (rejected_count >= 0),
                    created_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS queue_api_metrics_created
                    ON queue_api_metrics (created_at);
                CREATE TRIGGER IF NOT EXISTS queue_events_no_update
                BEFORE UPDATE ON queue_job_events
                BEGIN
                    SELECT RAISE(ABORT, 'queue job events are append-only');
                END;
                CREATE TRIGGER IF NOT EXISTS queue_events_no_delete
                BEFORE DELETE ON queue_job_events
                BEGIN
                    SELECT RAISE(ABORT, 'queue job events are append-only');
                END;
                CREATE TRIGGER IF NOT EXISTS queue_rejections_no_update
                BEFORE UPDATE ON queue_rejections
                BEGIN
                    SELECT RAISE(ABORT, 'queue rejection records are immutable');
                END;
                CREATE TRIGGER IF NOT EXISTS queue_rejections_no_delete
                BEFORE DELETE ON queue_rejections
                BEGIN
                    SELECT RAISE(ABORT, 'queue rejection records are immutable');
                END;
                CREATE TRIGGER IF NOT EXISTS queue_call_bindings_no_update
                BEFORE UPDATE ON queue_call_bindings
                BEGIN
                    SELECT RAISE(ABORT, 'queue call bindings are immutable');
                END;
                CREATE TRIGGER IF NOT EXISTS queue_call_bindings_no_delete
                BEFORE DELETE ON queue_call_bindings
                BEGIN
                    SELECT RAISE(ABORT, 'queue call bindings are immutable');
                END;
                """
            )

    @contextmanager
    def _connection(self) -> Iterator[sqlite3.Connection]:
        connection = sqlite3.connect(self.database_path, timeout=30)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys=ON")
        connection.execute("PRAGMA busy_timeout=30000")
        try:
            with connection:
                yield connection
        finally:
            connection.close()

    def enqueue_many(self, submissions: tuple[QueueSubmission, ...]) -> EnqueueResult:
        """Atomically enqueue a batch or record capacity rejections without dropping it."""
        if not submissions:
            raise ValueError("at least one queue submission is required")
        call_ids = [submission.call.call_id for submission in submissions]
        if len(call_ids) != len(set(call_ids)):
            raise ValueError("call IDs must be unique within one queue batch")

        prepared: list[dict[str, object]] = []
        client_scopes: dict[str, str] = {}
        for submission in submissions:
            if not submission.idempotency_key.strip():
                raise ValueError("idempotency keys must not be blank")
            call = submission.call
            digest = payload_digest(call)
            fingerprint = evaluation_fingerprint(call, self.configuration_hash)
            client_scope = hashlib.sha256(submission.idempotency_key.encode("utf-8")).hexdigest()
            scope_config = f"{client_scope}:{self.configuration_hash}"
            prior_fingerprint = client_scopes.get(scope_config)
            if prior_fingerprint is not None and prior_fingerprint != fingerprint:
                raise QueueConflict("One idempotency key cannot refer to multiple batch payloads.")
            client_scopes[scope_config] = fingerprint
            prepared.append(
                {
                    "submission": submission,
                    "payload_json": _json(call.model_dump(mode="json")),
                    "payload_sha256": digest,
                    "fingerprint": fingerprint,
                    "client_scope": client_scope,
                    "job_row": None,
                    "mapping_exists": False,
                    "is_duplicate": False,
                }
            )

        now = _time()
        new_entries: list[dict[str, object]] = []
        with self._connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            for entry in prepared:
                submission = entry["submission"]
                call = submission.call
                binding = connection.execute(
                    "SELECT payload_sha256 FROM queue_call_bindings WHERE call_id = ?",
                    (call.call_id,),
                ).fetchone()
                if binding is not None and binding["payload_sha256"] != entry["payload_sha256"]:
                    raise QueueConflict(
                        "Call identity was previously bound to a different validated payload."
                    )

                client_row = connection.execute(
                    """
                    SELECT request_fingerprint, job_id FROM queue_client_submissions
                    WHERE client_scope_sha256 = ? AND configuration_sha256 = ?
                    """,
                    (entry["client_scope"], self.configuration_hash),
                ).fetchone()
                if client_row is not None:
                    if client_row["request_fingerprint"] != entry["fingerprint"]:
                        raise QueueConflict(
                            "Idempotency key was reused with a different call payload."
                        )
                    job = connection.execute(
                        "SELECT * FROM queue_jobs WHERE job_id = ?", (client_row["job_id"],)
                    ).fetchone()
                    if job is None:
                        raise RuntimeError("Queue idempotency mapping has no job.")
                    entry["job_row"] = job
                    entry["mapping_exists"] = True
                    entry["is_duplicate"] = True
                    continue

                duplicate = connection.execute(
                    "SELECT * FROM queue_jobs WHERE idempotency_key = ?",
                    (entry["fingerprint"],),
                ).fetchone()
                if duplicate is not None:
                    entry["job_row"] = duplicate
                    entry["is_duplicate"] = True
                    continue

                new_entries.append(entry)

            active_count = int(
                connection.execute(
                    "SELECT COUNT(*) FROM queue_jobs WHERE status IN ('pending', 'processing')"
                ).fetchone()[0]
            )
            if active_count + len(new_entries) > self.capacity:
                rejected_call_ids = tuple(entry["submission"].call.call_id for entry in new_entries)
                for entry in new_entries:
                    self._record_rejection(connection, entry, now, "queue_capacity_exceeded")
                summaries = tuple(
                    self._summary(entry["job_row"], duplicate=True)
                    for entry in prepared
                    if entry["job_row"] is not None
                )
                return EnqueueResult(
                    accepted=False,
                    jobs=summaries,
                    rejected_call_ids=rejected_call_ids,
                )

            for entry in new_entries:
                call = entry["submission"].call
                connection.execute(
                    """
                    INSERT OR IGNORE INTO queue_call_bindings
                        (call_id, payload_sha256, created_at)
                    VALUES (?, ?, ?)
                    """,
                    (call.call_id, entry["payload_sha256"], now),
                )
                job_id = uuid.uuid4().hex
                connection.execute(
                    """
                    INSERT INTO queue_jobs (
                        job_id, call_id, idempotency_key, client_scope_sha256,
                        configuration_sha256, request_fingerprint, payload_sha256,
                        payload_json, status, attempt, max_attempts, available_at, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'pending', 0, ?, ?, ?)
                    """,
                    (
                        job_id,
                        call.call_id,
                        entry["fingerprint"],
                        entry["client_scope"],
                        self.configuration_hash,
                        entry["fingerprint"],
                        entry["payload_sha256"],
                        entry["payload_json"],
                        self.max_attempts,
                        now,
                        now,
                    ),
                )
                connection.execute(
                    """
                    INSERT INTO queue_job_events
                        (job_id, event_sequence, event_type, details_json, created_at)
                    VALUES (?, 1, 'enqueued', ?, ?)
                    """,
                    (
                        job_id,
                        _json(
                            {
                                "call_reference_sha256": hashlib.sha256(
                                    call.call_id.encode("utf-8")
                                ).hexdigest(),
                                "payload_sha256": entry["payload_sha256"],
                            }
                        ),
                        now,
                    ),
                )
                entry["job_row"] = connection.execute(
                    "SELECT * FROM queue_jobs WHERE job_id = ?", (job_id,)
                ).fetchone()

            output = []
            for entry in prepared:
                row = entry["job_row"]
                if row is None:
                    row = connection.execute(
                        "SELECT * FROM queue_jobs WHERE idempotency_key = ?",
                        (entry["fingerprint"],),
                    ).fetchone()
                if not entry["mapping_exists"]:
                    connection.execute(
                        """
                        INSERT INTO queue_client_submissions (
                            client_scope_sha256, configuration_sha256,
                            request_fingerprint, job_id
                        ) VALUES (?, ?, ?, ?)
                        """,
                        (
                            entry["client_scope"],
                            self.configuration_hash,
                            entry["fingerprint"],
                            row["job_id"],
                        ),
                    )
                output.append(self._summary(row, duplicate=entry["is_duplicate"]))
            return EnqueueResult(accepted=True, jobs=tuple(output))

    def _record_rejection(
        self,
        connection: sqlite3.Connection,
        entry: dict[str, object],
        created_at: str,
        reason_code: str,
    ) -> None:
        call = entry["submission"].call
        connection.execute(
            """
            INSERT INTO queue_rejections (
                rejection_id, client_scope_sha256, call_reference_sha256,
                payload_sha256, reason_code, created_at
            ) VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                uuid.uuid4().hex,
                entry["client_scope"],
                hashlib.sha256(call.call_id.encode("utf-8")).hexdigest(),
                entry["payload_sha256"],
                reason_code,
                created_at,
            ),
        )

    def claim_next(self, worker_id: str) -> ClaimedJob | None:
        """Claim one available job in a write transaction and return its lease owner."""
        if not worker_id.strip():
            raise ValueError("worker_id must not be blank")
        now = datetime.now(UTC)
        now_text = _time(now)
        with self._connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            self._recover_expired_leases(connection, now)
            row = connection.execute(
                """
                SELECT * FROM queue_jobs
                WHERE status = 'pending' AND available_at <= ?
                ORDER BY created_at, job_id LIMIT 1
                """,
                (now_text,),
            ).fetchone()
            if row is None:
                return None
            lease_until = _time(now + timedelta(seconds=self.lease_seconds))
            attempt = row["attempt"] + 1
            queue_wait_ms = max(
                0.0,
                (now - _parse_time(row["created_at"])).total_seconds() * 1_000,
            )
            connection.execute(
                """
                UPDATE queue_jobs
                SET status = 'processing', attempt = ?, first_claimed_at =
                    COALESCE(first_claimed_at, ?), claimed_at = ?, lease_owner = ?,
                    lease_expires_at = ?, queue_wait_ms = COALESCE(queue_wait_ms, ?)
                WHERE job_id = ? AND status = 'pending'
                """,
                (
                    attempt,
                    now_text,
                    now_text,
                    worker_id,
                    lease_until,
                    queue_wait_ms,
                    row["job_id"],
                ),
            )
            claimed_row = connection.execute(
                "SELECT * FROM queue_jobs WHERE job_id = ?", (row["job_id"],)
            ).fetchone()
            try:
                call = CallRecord.model_validate_json(claimed_row["payload_json"])
            except ValidationError:
                self._terminal_failure(
                    connection,
                    claimed_row,
                    now_text,
                    "persisted_call_payload_invalid",
                )
                return None
            self._append_job_event(
                connection,
                row["job_id"],
                "claimed",
                {"worker_id": worker_id, "attempt": attempt, "lease_expires_at": lease_until},
                now_text,
            )
            return ClaimedJob(
                job_id=row["job_id"],
                call=call,
                evaluation_idempotency_key=row["idempotency_key"],
                worker_id=worker_id,
                attempt=attempt,
            )

    def _recover_expired_leases(self, connection: sqlite3.Connection, now: datetime) -> None:
        now_text = _time(now)
        rows = connection.execute(
            """
            SELECT * FROM queue_jobs
            WHERE status = 'processing' AND lease_expires_at <= ?
            ORDER BY created_at, job_id
            """,
            (now_text,),
        ).fetchall()
        for row in rows:
            if row["attempt"] >= row["max_attempts"]:
                self._terminal_failure(connection, row, now_text, "worker_lease_expired")
                continue
            available_at = _time(now + timedelta(seconds=self._backoff_seconds(row["attempt"])))
            connection.execute(
                """
                UPDATE queue_jobs
                SET status = 'pending', available_at = ?, lease_owner = NULL,
                    lease_expires_at = NULL, failure_code = 'worker_lease_expired'
                WHERE job_id = ?
                """,
                (available_at, row["job_id"]),
            )
            self._append_job_event(
                connection,
                row["job_id"],
                "lease_expired_retry_scheduled",
                {"attempt": row["attempt"], "next_attempt_at": available_at},
                now_text,
            )

    def _terminal_failure(
        self,
        connection: sqlite3.Connection,
        row: sqlite3.Row,
        now: str,
        reason_code: str,
    ) -> None:
        connection.execute(
            """
            UPDATE queue_jobs
            SET status = 'failed', payload_json = NULL, completed_at = ?,
                failure_code = ?, lease_owner = NULL, lease_expires_at = NULL
            WHERE job_id = ?
            """,
            (now, reason_code, row["job_id"]),
        )
        self._append_job_event(
            connection,
            row["job_id"],
            "failed",
            {"reason_code": reason_code, "attempt": row["attempt"]},
            now,
        )

    def complete_job(self, job: ClaimedJob) -> None:
        now = datetime.now(UTC)
        now_text = _time(now)
        with self._connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            row = self._owned_processing_job(connection, job)
            duration_ms = self._processing_duration(row, now)
            connection.execute(
                """
                UPDATE queue_jobs
                SET status = 'completed', payload_json = NULL, completed_at = ?,
                    lease_owner = NULL, lease_expires_at = NULL, failure_code = NULL,
                    processing_duration_ms = processing_duration_ms + ?
                WHERE job_id = ?
                """,
                (now_text, duration_ms, job.job_id),
            )
            self._append_job_event(
                connection,
                job.job_id,
                "completed",
                {"attempt": job.attempt, "processing_ms": duration_ms},
                now_text,
            )

    def fail_job(
        self,
        job: ClaimedJob,
        *,
        failure_code: str,
        retryable: bool,
    ) -> None:
        if not failure_code.strip():
            raise ValueError("failure_code must not be blank")
        now = datetime.now(UTC)
        now_text = _time(now)
        with self._connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            row = self._owned_processing_job(connection, job)
            duration_ms = self._processing_duration(row, now)
            retry = retryable and row["attempt"] < row["max_attempts"]
            if retry:
                next_attempt = _time(now + timedelta(seconds=self._backoff_seconds(row["attempt"])))
                connection.execute(
                    """
                    UPDATE queue_jobs
                    SET status = 'pending', available_at = ?, failure_code = ?,
                        lease_owner = NULL, lease_expires_at = NULL,
                        processing_duration_ms = processing_duration_ms + ?
                    WHERE job_id = ?
                    """,
                    (next_attempt, failure_code, duration_ms, job.job_id),
                )
                event_type = "retry_scheduled"
                details = {
                    "failure_code": failure_code,
                    "attempt": row["attempt"],
                    "next_attempt_at": next_attempt,
                    "processing_ms": duration_ms,
                }
            else:
                connection.execute(
                    """
                    UPDATE queue_jobs
                    SET status = 'failed', payload_json = NULL, completed_at = ?,
                        failure_code = ?, lease_owner = NULL, lease_expires_at = NULL,
                        processing_duration_ms = processing_duration_ms + ?
                    WHERE job_id = ?
                    """,
                    (now_text, failure_code, duration_ms, job.job_id),
                )
                event_type = "failed"
                details = {
                    "failure_code": failure_code,
                    "attempt": row["attempt"],
                    "retryable": retryable,
                    "processing_ms": duration_ms,
                }
            self._append_job_event(connection, job.job_id, event_type, details, now_text)

    def _owned_processing_job(self, connection: sqlite3.Connection, job: ClaimedJob) -> sqlite3.Row:
        row = connection.execute(
            "SELECT * FROM queue_jobs WHERE job_id = ?", (job.job_id,)
        ).fetchone()
        if (
            row is None
            or row["status"] != "processing"
            or row["lease_owner"] != job.worker_id
            or row["attempt"] != job.attempt
        ):
            raise RuntimeError("Worker no longer owns the processing lease.")
        return row

    @staticmethod
    def _processing_duration(row: sqlite3.Row, now: datetime) -> float:
        if row["claimed_at"] is None:
            return 0.0
        return max(0.0, (now - _parse_time(row["claimed_at"])).total_seconds() * 1_000)

    def _backoff_seconds(self, attempt: int) -> float:
        return min(
            self.retry_max_seconds,
            self.retry_base_seconds * (2 ** max(0, attempt - 1)),
        )

    def _append_job_event(
        self,
        connection: sqlite3.Connection,
        job_id: str,
        event_type: str,
        details: dict[str, object],
        created_at: str,
    ) -> None:
        sequence = int(
            connection.execute(
                "SELECT COALESCE(MAX(event_sequence), 0) + 1 "
                "FROM queue_job_events WHERE job_id = ?",
                (job_id,),
            ).fetchone()[0]
        )
        connection.execute(
            """
            INSERT INTO queue_job_events
                (job_id, event_sequence, event_type, details_json, created_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (job_id, sequence, event_type, _json(details), created_at),
        )

    def get_latest_job(self, call_id: str) -> dict[str, object] | None:
        with self._connection() as connection:
            row = connection.execute(
                "SELECT * FROM queue_jobs WHERE call_id = ? ORDER BY created_at DESC LIMIT 1",
                (call_id,),
            ).fetchone()
        if row is None:
            return None
        return {
            "job_id": row["job_id"],
            "call_id": row["call_id"],
            "status": row["status"],
            "attempt": row["attempt"],
            "max_attempts": row["max_attempts"],
            "created_at": row["created_at"],
            "available_at": row["available_at"],
            "claimed_at": row["claimed_at"],
            "completed_at": row["completed_at"],
            "failure_code": row["failure_code"],
            "queue_wait_ms": row["queue_wait_ms"],
            "processing_duration_ms": row["processing_duration_ms"],
        }

    def get_metrics(self) -> QueueMetrics:
        now = _time()
        with self._connection() as connection:
            counts = connection.execute(
                """
                SELECT
                    SUM(CASE WHEN status IN ('pending', 'processing') THEN 1 ELSE 0 END) AS depth,
                    SUM(CASE WHEN status = 'pending' AND available_at > ? THEN 1 ELSE 0 END)
                        AS delayed,
                    SUM(CASE WHEN status = 'processing' THEN 1 ELSE 0 END) AS processing,
                    SUM(CASE WHEN status = 'completed' THEN 1 ELSE 0 END) AS completed,
                    SUM(CASE WHEN status = 'failed' THEN 1 ELSE 0 END) AS failed
                FROM queue_jobs
                """,
                (now,),
            ).fetchone()
            rejected_count = int(
                connection.execute("SELECT COUNT(*) FROM queue_rejections").fetchone()[0]
            )
            cutoff = _time(datetime.now(UTC) - timedelta(days=self.metrics_retention_days))
            api_latencies = [
                row[0]
                for row in connection.execute(
                    """
                    SELECT latency_ms FROM queue_api_metrics
                    WHERE created_at >= ? ORDER BY created_at DESC LIMIT ?
                    """,
                    (cutoff, METRICS_SAMPLE_LIMIT),
                )
            ]
            completed = connection.execute(
                """
                SELECT queue_wait_ms, processing_duration_ms, created_at, completed_at
                FROM queue_jobs
                WHERE status = 'completed' AND completed_at >= ?
                ORDER BY completed_at DESC LIMIT ?
                """,
                (cutoff, METRICS_SAMPLE_LIMIT),
            ).fetchall()
            queue_wait = [row["queue_wait_ms"] or 0.0 for row in completed]
            processing = [row["processing_duration_ms"] or 0.0 for row in completed]
            end_to_end = [
                max(
                    0.0,
                    (
                        _parse_time(row["completed_at"]) - _parse_time(row["created_at"])
                    ).total_seconds()
                    * 1_000,
                )
                for row in completed
            ]
        return QueueMetrics(
            queue_capacity=self.capacity,
            queue_depth=int(counts["depth"] or 0),
            delayed_jobs=int(counts["delayed"] or 0),
            processing_jobs=int(counts["processing"] or 0),
            rejected_total=rejected_count,
            completed_total=int(counts["completed"] or 0),
            failed_total=int(counts["failed"] or 0),
            api_ingestion_latency_ms=self._latency_summary(api_latencies),
            queue_wait_time_ms=self._latency_summary(queue_wait),
            audit_processing_time_ms=self._latency_summary(processing),
            end_to_end_time_ms=self._latency_summary(end_to_end),
        )

    def get_submission_metrics(self) -> QueueSubmissionMetrics:
        """Return accepted/rejected item counts still within configured metrics retention."""
        with self._connection() as connection:
            row = connection.execute(
                """
                SELECT COALESCE(SUM(accepted_count), 0) AS accepted,
                       COALESCE(SUM(rejected_count), 0) AS rejected,
                       COUNT(*) AS requests
                FROM queue_api_metrics
                """
            ).fetchone()
        return QueueSubmissionMetrics(
            accepted_items=int(row["accepted"]),
            rejected_items=int(row["rejected"]),
            request_count=int(row["requests"]),
        )

    def get_active_worker_leases(self) -> tuple[ActiveWorkerLease, ...]:
        """Observe active leases only; idle worker processes have no durable heartbeat."""
        now = _time()
        with self._connection() as connection:
            rows = connection.execute(
                """
                SELECT lease_owner, COUNT(*) AS active_jobs, MIN(lease_expires_at) AS earliest
                FROM queue_jobs
                WHERE status = 'processing' AND lease_owner IS NOT NULL
                    AND lease_expires_at > ?
                GROUP BY lease_owner
                ORDER BY lease_owner
                """,
                (now,),
            ).fetchall()
        return tuple(
            ActiveWorkerLease(
                worker_id=row["lease_owner"],
                active_jobs=int(row["active_jobs"]),
                earliest_lease_expiry=_parse_time(row["earliest"]),
            )
            for row in rows
        )

    @staticmethod
    def _latency_summary(values: Sequence[float]) -> QueueLatencySummary:
        if not values:
            return QueueLatencySummary(count=0, mean_ms=0.0, p50_ms=0.0, p95_ms=0.0)
        ordered = sorted(float(value) for value in values)
        p50_index = max(0, math.ceil(0.50 * len(ordered)) - 1)
        p95_index = max(0, math.ceil(0.95 * len(ordered)) - 1)
        return QueueLatencySummary(
            count=len(ordered),
            mean_ms=float(sum(ordered) / len(ordered)),
            p50_ms=ordered[p50_index],
            p95_ms=ordered[p95_index],
        )

    def health_check(self) -> None:
        with self._connection() as connection:
            connection.execute("SELECT 1").fetchone()

    def record_api_ingestion(
        self,
        *,
        latency_ms: float,
        accepted: int,
        rejected: int,
    ) -> None:
        if not math.isfinite(latency_ms) or latency_ms < 0:
            raise ValueError("API latency must be finite and non-negative")
        now = _time()
        with self._connection() as connection:
            connection.execute(
                """
                INSERT INTO queue_api_metrics
                    (request_id, latency_ms, accepted_count, rejected_count, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (uuid.uuid4().hex, latency_ms, accepted, rejected, now),
            )
            self._purge_metrics(connection, now)

    def retention_cleanup(self, *, now: datetime | None = None) -> int:
        now_text = _time(now)
        with self._connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            return self._purge_metrics(connection, now_text)

    def _purge_metrics(self, connection: sqlite3.Connection, now: str) -> int:
        cutoff = _time(_parse_time(now) - timedelta(days=self.metrics_retention_days))
        metrics_deleted = connection.execute(
            "DELETE FROM queue_api_metrics WHERE created_at < ?", (cutoff,)
        ).rowcount
        return metrics_deleted

    @staticmethod
    def _summary(row: sqlite3.Row, *, duplicate: bool) -> QueueJobSummary:
        return QueueJobSummary(
            job_id=row["job_id"],
            call_id=row["call_id"],
            status=JobStatus(row["status"]),
            attempt=row["attempt"],
            max_attempts=row["max_attempts"],
            created_at=_parse_time(row["created_at"]),
            available_at=_parse_time(row["available_at"]),
            claimed_at=_parse_time(row["claimed_at"]) if row["claimed_at"] else None,
            completed_at=_parse_time(row["completed_at"]) if row["completed_at"] else None,
            failure_code=row["failure_code"],
            duplicate=duplicate,
        )


__all__ = ["QueueConflict", "SQLiteCallQueue"]
