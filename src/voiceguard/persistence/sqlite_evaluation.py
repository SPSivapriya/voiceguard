"""SQLite WAL repository for immutable Phase 6 evaluation records."""

import hashlib
import json
import math
import sqlite3
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from weakref import ref as _weakref

from voiceguard.domain.models import CallRecord, PolicyBundle, ProcessingFailure
from voiceguard.evaluators.hybrid import HybridEvaluation
from voiceguard.orchestration.aggregation import (
    transcript_digest,
    trusted_context_digest,
)
from voiceguard.persistence.repository import EvaluationClaim
from voiceguard.persistence.sqlite import IdempotencyConflict
from voiceguard.policies.registry import policy_bundle_digest

_GENESIS_HASH = "0" * 64
_POLICY_SERIALIZATION_CACHE: dict[int, tuple[_weakref[PolicyBundle], tuple[str, str]]] = {}


def _serialized_policy(policy_bundle: PolicyBundle) -> tuple[str, str]:
    policy_key = id(policy_bundle)
    cached_entry = _POLICY_SERIALIZATION_CACHE.get(policy_key)
    if cached_entry is not None and cached_entry[0]() is policy_bundle:
        return cached_entry[1]
    bundle_hash = policy_bundle_digest(policy_bundle)
    policy_json = _canonical_json(policy_bundle.model_dump(mode="json"))
    pair = (bundle_hash, policy_json)
    try:
        _POLICY_SERIALIZATION_CACHE[policy_key] = (
            _weakref(
                policy_bundle,
                lambda _ref, k=policy_key: _POLICY_SERIALIZATION_CACHE.pop(k, None),
            ),
            pair,
        )
    except TypeError:
        pass
    return pair


def _canonical_json(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _utc_iso(value: datetime | None = None) -> str:
    timestamp = value or datetime.now(UTC)
    if timestamp.tzinfo is None or timestamp.utcoffset() is None:
        raise ValueError("timestamps must include a timezone")
    return timestamp.astimezone(UTC).isoformat(timespec="microseconds")


class SQLiteEvaluationRepository:
    """Persist hashes, findings, and immutable audits without storing transcripts.

    Processing-job rows can have a configurable retention period. Audit records,
    policy versions, findings, and hash-linked events are retained independently.
    """

    def __init__(
        self,
        database_path: str | Path,
        *,
        processing_job_retention_days: int | None = 30,
        stale_job_seconds: float = 900.0,
    ) -> None:
        if processing_job_retention_days is not None and processing_job_retention_days < 1:
            raise ValueError("processing_job_retention_days must be positive or None")
        if not math.isfinite(stale_job_seconds) or stale_job_seconds <= 0:
            raise ValueError("stale_job_seconds must be finite and positive")
        self.database_path = str(database_path)
        self.processing_job_retention_days = processing_job_retention_days
        self.stale_job_seconds = stale_job_seconds
        if self.database_path != ":memory:":
            Path(self.database_path).parent.mkdir(parents=True, exist_ok=True)
        with self._managed_connection() as connection:
            connection.execute("PRAGMA journal_mode=WAL")
            connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS phase6_calls (
                    call_id TEXT PRIMARY KEY,
                    payload_sha256 TEXT NOT NULL,
                    transcript_sha256 TEXT NOT NULL,
                    trusted_context_sha256 TEXT NOT NULL,
                    call_reference_sha256 TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS phase6_policy_versions (
                    bundle_id TEXT NOT NULL,
                    version TEXT NOT NULL,
                    bundle_sha256 TEXT NOT NULL UNIQUE,
                    policy_json TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    PRIMARY KEY (bundle_id, version)
                );
                CREATE TABLE IF NOT EXISTS phase6_evaluation_runs (
                    evaluation_id TEXT PRIMARY KEY,
                    call_id TEXT NOT NULL REFERENCES phase6_calls(call_id),
                    idempotency_key TEXT NOT NULL UNIQUE,
                    payload_sha256 TEXT NOT NULL,
                    configuration_sha256 TEXT NOT NULL,
                    bundle_id TEXT NOT NULL,
                    policy_version TEXT NOT NULL,
                    bundle_sha256 TEXT NOT NULL REFERENCES phase6_policy_versions(bundle_sha256),
                    transcript_sha256 TEXT NOT NULL,
                    trusted_context_sha256 TEXT NOT NULL,
                    final_status TEXT NOT NULL CHECK (final_status IN ('PASS', 'FAIL', 'REVIEW')),
                    risk_score INTEGER NOT NULL CHECK (risk_score BETWEEN 0 AND 100),
                    risk_priority TEXT NOT NULL,
                    evaluation_complete INTEGER NOT NULL CHECK (evaluation_complete IN (0, 1)),
                    configuration_json TEXT NOT NULL,
                    audit_json TEXT NOT NULL,
                    report_json TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS phase6_runs_call_policy
                    ON phase6_evaluation_runs (call_id, policy_version);
                CREATE TABLE IF NOT EXISTS phase6_invariant_results (
                    evaluation_id TEXT NOT NULL REFERENCES phase6_evaluation_runs(evaluation_id),
                    result_index INTEGER NOT NULL,
                    invariant_id TEXT NOT NULL,
                    status TEXT NOT NULL,
                    evaluator_source TEXT NOT NULL,
                    result_json TEXT NOT NULL,
                    PRIMARY KEY (evaluation_id, result_index)
                );
                CREATE TABLE IF NOT EXISTS phase6_violations (
                    evaluation_id TEXT NOT NULL REFERENCES phase6_evaluation_runs(evaluation_id),
                    violation_index INTEGER NOT NULL,
                    invariant_id TEXT NOT NULL,
                    severity TEXT NOT NULL,
                    details_json TEXT NOT NULL,
                    PRIMARY KEY (evaluation_id, violation_index)
                );
                CREATE TABLE IF NOT EXISTS phase6_risk_findings (
                    evaluation_id TEXT NOT NULL REFERENCES phase6_evaluation_runs(evaluation_id),
                    invariant_id TEXT NOT NULL,
                    score_contribution INTEGER NOT NULL
                        CHECK (score_contribution BETWEEN 0 AND 100),
                    priority TEXT NOT NULL,
                    details_json TEXT NOT NULL,
                    PRIMARY KEY (evaluation_id, invariant_id)
                );
                CREATE TABLE IF NOT EXISTS phase6_idempotency (
                    idempotency_key TEXT PRIMARY KEY,
                    request_fingerprint TEXT NOT NULL,
                    configuration_sha256 TEXT NOT NULL,
                    state TEXT NOT NULL CHECK (state IN ('RUNNING', 'COMPLETE', 'FAILED')),
                    evaluation_id TEXT NOT NULL,
                    latest_job_id TEXT,
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS phase6_client_submissions (
                    client_scope_sha256 TEXT NOT NULL,
                    configuration_sha256 TEXT NOT NULL,
                    request_fingerprint TEXT NOT NULL,
                    idempotency_key TEXT NOT NULL REFERENCES phase6_idempotency(idempotency_key),
                    PRIMARY KEY (client_scope_sha256, configuration_sha256)
                );
                CREATE TABLE IF NOT EXISTS phase6_processing_jobs (
                    job_id TEXT PRIMARY KEY,
                    idempotency_key TEXT NOT NULL,
                    evaluation_id TEXT NOT NULL,
                    attempt INTEGER NOT NULL CHECK (attempt > 0),
                    state TEXT NOT NULL CHECK (state IN ('RUNNING', 'COMPLETE', 'FAILED')),
                    failure_json TEXT,
                    started_at TEXT NOT NULL,
                    completed_at TEXT,
                    expires_at TEXT
                );
                CREATE INDEX IF NOT EXISTS phase6_jobs_expiry
                    ON phase6_processing_jobs (expires_at, state);
                CREATE TABLE IF NOT EXISTS phase6_audit_events (
                    event_id INTEGER PRIMARY KEY,
                    evaluation_id TEXT NOT NULL,
                    event_type TEXT NOT NULL,
                    details_json TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    previous_hash TEXT NOT NULL,
                    event_hash TEXT NOT NULL UNIQUE
                );
                CREATE TABLE IF NOT EXISTS phase6_call_metadata (
                    call_id TEXT PRIMARY KEY REFERENCES phase6_calls(call_id),
                    agent_id TEXT NOT NULL,
                    call_timestamp TEXT NOT NULL,
                    message_count INTEGER NOT NULL,
                    metadata_json TEXT NOT NULL,
                    conversation_json TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                CREATE TRIGGER IF NOT EXISTS phase6_calls_no_update
                BEFORE UPDATE ON phase6_calls
                BEGIN
                    SELECT RAISE(ABORT, 'phase6 call references are immutable');
                END;
                CREATE TRIGGER IF NOT EXISTS phase6_calls_no_delete
                BEFORE DELETE ON phase6_calls
                BEGIN
                    SELECT RAISE(ABORT, 'phase6 call references are immutable');
                END;
                CREATE TRIGGER IF NOT EXISTS phase6_policies_no_update
                BEFORE UPDATE ON phase6_policy_versions
                BEGIN
                    SELECT RAISE(ABORT, 'phase6 policy versions are immutable');
                END;
                CREATE TRIGGER IF NOT EXISTS phase6_policies_no_delete
                BEFORE DELETE ON phase6_policy_versions
                BEGIN
                    SELECT RAISE(ABORT, 'phase6 policy versions are immutable');
                END;
                CREATE TRIGGER IF NOT EXISTS phase6_runs_no_update
                BEFORE UPDATE ON phase6_evaluation_runs
                BEGIN
                    SELECT RAISE(ABORT, 'phase6 evaluation runs are immutable');
                END;
                CREATE TRIGGER IF NOT EXISTS phase6_runs_no_delete
                BEFORE DELETE ON phase6_evaluation_runs
                BEGIN
                    SELECT RAISE(ABORT, 'phase6 evaluation runs are immutable');
                END;
                CREATE TRIGGER IF NOT EXISTS phase6_results_no_update
                BEFORE UPDATE ON phase6_invariant_results
                BEGIN
                    SELECT RAISE(ABORT, 'phase6 invariant results are immutable');
                END;
                CREATE TRIGGER IF NOT EXISTS phase6_results_no_delete
                BEFORE DELETE ON phase6_invariant_results
                BEGIN
                    SELECT RAISE(ABORT, 'phase6 invariant results are immutable');
                END;
                CREATE TRIGGER IF NOT EXISTS phase6_violations_no_update
                BEFORE UPDATE ON phase6_violations
                BEGIN
                    SELECT RAISE(ABORT, 'phase6 violations are immutable');
                END;
                CREATE TRIGGER IF NOT EXISTS phase6_violations_no_delete
                BEFORE DELETE ON phase6_violations
                BEGIN
                    SELECT RAISE(ABORT, 'phase6 violations are immutable');
                END;
                CREATE TRIGGER IF NOT EXISTS phase6_risk_no_update
                BEFORE UPDATE ON phase6_risk_findings
                BEGIN
                    SELECT RAISE(ABORT, 'phase6 risk findings are immutable');
                END;
                CREATE TRIGGER IF NOT EXISTS phase6_risk_no_delete
                BEFORE DELETE ON phase6_risk_findings
                BEGIN
                    SELECT RAISE(ABORT, 'phase6 risk findings are immutable');
                END;
                CREATE TRIGGER IF NOT EXISTS phase6_events_no_update
                BEFORE UPDATE ON phase6_audit_events
                BEGIN
                    SELECT RAISE(ABORT, 'phase6 audit events are append-only');
                END;
                CREATE TRIGGER IF NOT EXISTS phase6_events_no_delete
                BEFORE DELETE ON phase6_audit_events
                BEGIN
                    SELECT RAISE(ABORT, 'phase6 audit events are append-only');
                END;
                """
            )

    @contextmanager
    def _managed_connection(self) -> Iterator[sqlite3.Connection]:
        connection = sqlite3.connect(self.database_path, timeout=30)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys=ON")
        connection.execute("PRAGMA busy_timeout=30000")
        try:
            with connection:
                yield connection
        finally:
            connection.close()

    def claim_submission(
        self,
        *,
        client_scope_key: str,
        configuration_hash: str,
        request_fingerprint: str,
        idempotency_key: str,
        evaluation_id: str,
        call_id: str,
        payload_digest: str,
        transcript_hash: str,
        trusted_context_hash: str,
    ) -> EvaluationClaim:
        """Atomically bind a client key and claim a unique immutable evaluation."""
        now = _utc_iso()
        call_reference = hashlib.sha256(call_id.encode("utf-8")).hexdigest()
        with self._managed_connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            existing_call = connection.execute(
                "SELECT payload_sha256, transcript_sha256, trusted_context_sha256 "
                "FROM phase6_calls WHERE call_id = ?",
                (call_id,),
            ).fetchone()
            if existing_call is not None and (
                existing_call["payload_sha256"] != payload_digest
                or existing_call["transcript_sha256"] != transcript_hash
                or existing_call["trusted_context_sha256"] != trusted_context_hash
            ):
                raise IdempotencyConflict(
                    "Call identity was previously bound to a different validated payload."
                )
            if existing_call is None:
                connection.execute(
                    """
                    INSERT INTO phase6_calls (
                        call_id, payload_sha256, transcript_sha256,
                        trusted_context_sha256, call_reference_sha256, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (
                        call_id,
                        payload_digest,
                        transcript_hash,
                        trusted_context_hash,
                        call_reference,
                        now,
                    ),
                )

            client_submission = connection.execute(
                """
                SELECT request_fingerprint, idempotency_key
                FROM phase6_client_submissions
                WHERE client_scope_sha256 = ? AND configuration_sha256 = ?
                """,
                (client_scope_key, configuration_hash),
            ).fetchone()
            if (
                client_submission is not None
                and client_submission["request_fingerprint"] != request_fingerprint
            ):
                raise IdempotencyConflict(
                    "Idempotency key was reused with a different call payload."
                )
            if client_submission is not None:
                idempotency_key = client_submission["idempotency_key"]

            submission = connection.execute(
                """
                SELECT request_fingerprint, state, evaluation_id, latest_job_id
                FROM phase6_idempotency WHERE idempotency_key = ?
                """,
                (idempotency_key,),
            ).fetchone()
            if submission is not None and (
                submission["request_fingerprint"] != request_fingerprint
            ):
                raise IdempotencyConflict("Idempotency fingerprint collision.")
            if submission is not None and submission["state"] == "COMPLETE":
                report_row = connection.execute(
                    "SELECT report_json FROM phase6_evaluation_runs WHERE evaluation_id = ?",
                    (submission["evaluation_id"],),
                ).fetchone()
                if report_row is None:
                    raise RuntimeError("Completed idempotency record has no evaluation report.")
                return EvaluationClaim(
                    status="complete",
                    evaluation=HybridEvaluation.model_validate_json(report_row["report_json"]),
                )
            if submission is not None and submission["state"] == "RUNNING":
                running_job = connection.execute(
                    """
                    SELECT job_id, evaluation_id, started_at
                    FROM phase6_processing_jobs WHERE job_id = ?
                    """,
                    (submission["latest_job_id"],),
                ).fetchone()
                stale = (
                    running_job is None
                    or (
                        datetime.fromisoformat(now)
                        - datetime.fromisoformat(running_job["started_at"])
                    ).total_seconds()
                    >= self.stale_job_seconds
                )
                if not stale:
                    return EvaluationClaim(status="in_progress")
                if running_job is not None:
                    connection.execute(
                        """
                        UPDATE phase6_processing_jobs
                        SET state = 'FAILED', failure_json = ?, completed_at = ?, expires_at = ?
                        WHERE job_id = ?
                        """,
                        (
                            _canonical_json(
                                {
                                    "reason_code": "processing_lease_expired",
                                    "retryable": True,
                                }
                            ),
                            now,
                            self._job_expiry(now),
                            running_job["job_id"],
                        ),
                    )
                    self._append_event(
                        connection,
                        evaluation_id=running_job["evaluation_id"],
                        event_type="processing_lease_expired",
                        details={"reason_code": "processing_lease_expired"},
                        created_at=now,
                    )
                connection.execute(
                    """
                    UPDATE phase6_idempotency SET state = 'FAILED'
                    WHERE idempotency_key = ?
                    """,
                    (idempotency_key,),
                )

            attempt = (
                int(
                    connection.execute(
                        "SELECT COUNT(*) FROM phase6_processing_jobs WHERE idempotency_key = ?",
                        (idempotency_key,),
                    ).fetchone()[0]
                )
                + 1
            )
            job_id = uuid.uuid4().hex
            connection.execute(
                """
                INSERT INTO phase6_processing_jobs (
                    job_id, idempotency_key, evaluation_id, attempt, state, started_at
                ) VALUES (?, ?, ?, ?, 'RUNNING', ?)
                """,
                (job_id, idempotency_key, evaluation_id, attempt, now),
            )
            if submission is None:
                connection.execute(
                    """
                    INSERT INTO phase6_idempotency (
                        idempotency_key, request_fingerprint, configuration_sha256,
                        state, evaluation_id, latest_job_id, created_at
                    ) VALUES (?, ?, ?, 'RUNNING', ?, ?, ?)
                    """,
                    (
                        idempotency_key,
                        request_fingerprint,
                        configuration_hash,
                        evaluation_id,
                        job_id,
                        now,
                    ),
                )
            else:
                connection.execute(
                    """
                    UPDATE phase6_idempotency
                    SET state = 'RUNNING', evaluation_id = ?, latest_job_id = ?
                    WHERE idempotency_key = ?
                    """,
                    (evaluation_id, job_id, idempotency_key),
                )
            if client_submission is None:
                connection.execute(
                    """
                    INSERT INTO phase6_client_submissions (
                        client_scope_sha256, configuration_sha256,
                        request_fingerprint, idempotency_key
                    ) VALUES (?, ?, ?, ?)
                    """,
                    (
                        client_scope_key,
                        configuration_hash,
                        request_fingerprint,
                        idempotency_key,
                    ),
                )
            self._append_event(
                connection,
                evaluation_id=evaluation_id,
                event_type="evaluation_claimed",
                details={
                    "call_reference_sha256": call_reference,
                    "payload_sha256": payload_digest,
                    "configuration_sha256": configuration_hash,
                    "attempt": attempt,
                },
                created_at=now,
            )
            return EvaluationClaim(status="claimed", job_id=job_id, attempt=attempt)

    def complete_submission(
        self,
        *,
        job_id: str,
        call: CallRecord,
        evaluation: HybridEvaluation,
        policy_bundle: PolicyBundle,
        configuration_manifest: dict[str, object],
    ) -> None:
        """Atomically persist the evaluation, findings, policy, and completion event."""
        audit = evaluation.audit
        if audit.call_id != call.call_id:
            raise ValueError("audit call identity does not match the submitted call")
        if audit.transcript_hash != transcript_digest(call):
            raise ValueError("audit transcript digest does not match the submitted call")
        if audit.trusted_context_hash != trusted_context_digest(call):
            raise ValueError("audit trusted-context digest does not match the submitted call")
        if audit.policy_bundle_version != policy_bundle.version:
            raise ValueError("audit policy version does not match the submitted policy")
        bundle_hash, policy_json = _serialized_policy(policy_bundle)
        if audit.policy_bundle_hash != bundle_hash:
            raise ValueError("audit policy digest does not match the submitted policy")

        now = _utc_iso()
        expiry = self._job_expiry(now)
        manifest_json = _canonical_json(configuration_manifest)
        audit_json = _canonical_json(audit.model_dump(mode="json"))
        report_json = _canonical_json(evaluation.model_dump(mode="json"))
        with self._managed_connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            job = connection.execute(
                """
                SELECT idempotency_key, evaluation_id, state
                FROM phase6_processing_jobs WHERE job_id = ?
                """,
                (job_id,),
            ).fetchone()
            if job is None or job["state"] != "RUNNING":
                raise RuntimeError("Evaluation job is missing or is no longer running.")
            if job["evaluation_id"] != audit.evaluation_id:
                raise ValueError("audit evaluation ID does not match the claimed job")
            idempotency = connection.execute(
                """
                SELECT request_fingerprint, configuration_sha256
                FROM phase6_idempotency WHERE idempotency_key = ?
                """,
                (job["idempotency_key"],),
            ).fetchone()
            if idempotency is None:
                raise RuntimeError("Claimed job has no idempotency record.")
            if audit.evaluation_id != evaluation.audit.evaluation_id:
                raise ValueError("hybrid report and audit evaluation IDs disagree")
            if audit.policy_bundle_hash != bundle_hash:
                raise ValueError("selected policy bundle changed during evaluation")

            historical_policy = connection.execute(
                """
                SELECT bundle_sha256 FROM phase6_policy_versions
                WHERE bundle_id = ? AND version = ?
                """,
                (policy_bundle.bundle_id, policy_bundle.version),
            ).fetchone()
            if historical_policy is not None and historical_policy["bundle_sha256"] != bundle_hash:
                raise IdempotencyConflict(
                    "Policy content changed without creating a new immutable version."
                )
            if historical_policy is None:
                connection.execute(
                    """
                    INSERT INTO phase6_policy_versions
                        (bundle_id, version, bundle_sha256, policy_json, created_at)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (policy_bundle.bundle_id, policy_bundle.version, bundle_hash, policy_json, now),
                )

            call_row = connection.execute(
                "SELECT payload_sha256 FROM phase6_calls WHERE call_id = ?",
                (call.call_id,),
            ).fetchone()
            if call_row is None:
                raise RuntimeError("Claimed call reference disappeared before persistence.")
            connection.execute(
                """
                INSERT OR IGNORE INTO phase6_call_metadata (
                    call_id, agent_id, call_timestamp, message_count,
                    metadata_json, conversation_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    call.call_id,
                    call.agent_id,
                    _utc_iso(call.timestamp),
                    len(call.conversation),
                    _canonical_json(call.metadata),
                    _canonical_json(
                        [message.model_dump(mode="json") for message in call.conversation]
                    ),
                    now,
                ),
            )
            connection.execute(
                """
                INSERT INTO phase6_evaluation_runs (
                    evaluation_id, call_id, idempotency_key, payload_sha256,
                    configuration_sha256, bundle_id, policy_version, bundle_sha256,
                    transcript_sha256, trusted_context_sha256, final_status, risk_score,
                    risk_priority, evaluation_complete, configuration_json,
                    audit_json, report_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    audit.evaluation_id,
                    call.call_id,
                    job["idempotency_key"],
                    call_row["payload_sha256"],
                    idempotency["configuration_sha256"],
                    policy_bundle.bundle_id,
                    policy_bundle.version,
                    bundle_hash,
                    audit.transcript_hash,
                    audit.trusted_context_hash,
                    audit.final_status.value,
                    audit.risk_score,
                    audit.risk_priority.value,
                    int(audit.evaluation_complete),
                    manifest_json,
                    audit_json,
                    report_json,
                    now,
                ),
            )
            if audit.results:
                connection.executemany(
                    """
                    INSERT INTO phase6_invariant_results (
                        evaluation_id, result_index, invariant_id, status,
                        evaluator_source, result_json
                    ) VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    [
                        (
                            audit.evaluation_id,
                            index,
                            result.invariant_id,
                            result.status.value,
                            result.evaluator_source.value,
                            _canonical_json(result.model_dump(mode="json")),
                        )
                        for index, result in enumerate(audit.results)
                    ],
                )
            if audit.violations:
                connection.executemany(
                    """
                    INSERT INTO phase6_violations (
                        evaluation_id, violation_index, invariant_id,
                        severity, details_json
                    ) VALUES (?, ?, ?, ?, ?)
                    """,
                    [
                        (
                            audit.evaluation_id,
                            index,
                            violation.invariant_id,
                            violation.severity.value,
                            _canonical_json(violation.model_dump(mode="json")),
                        )
                        for index, violation in enumerate(audit.violations)
                    ],
                )
            if audit.risk_findings:
                connection.executemany(
                    """
                    INSERT INTO phase6_risk_findings (
                        evaluation_id, invariant_id, score_contribution,
                        priority, details_json
                    ) VALUES (?, ?, ?, ?, ?)
                    """,
                    [
                        (
                            audit.evaluation_id,
                            finding.invariant_id,
                            finding.score_contribution,
                            finding.priority.value,
                            _canonical_json(finding.model_dump(mode="json")),
                        )
                        for finding in audit.risk_findings
                    ],
                )
            connection.execute(
                """
                UPDATE phase6_processing_jobs
                SET state = 'COMPLETE', completed_at = ?, expires_at = ?
                WHERE job_id = ?
                """,
                (now, expiry, job_id),
            )
            connection.execute(
                """
                UPDATE phase6_idempotency
                SET state = 'COMPLETE', evaluation_id = ?
                WHERE idempotency_key = ?
                """,
                (audit.evaluation_id, job["idempotency_key"]),
            )
            self._append_event(
                connection,
                evaluation_id=audit.evaluation_id,
                event_type="evaluation_completed",
                details={
                    "call_reference_sha256": hashlib.sha256(
                        call.call_id.encode("utf-8")
                    ).hexdigest(),
                    "policy_version": audit.policy_bundle_version,
                    "policy_sha256": audit.policy_bundle_hash,
                    "transcript_sha256": audit.transcript_hash,
                    "final_status": audit.final_status.value,
                    "risk_index": audit.risk_score,
                    "violation_count": len(audit.violations),
                },
                created_at=now,
            )
            self._purge_expired_jobs(connection, now)

    def fail_submission(self, *, job_id: str, failure: ProcessingFailure) -> None:
        """Persist a bounded failure code and make the job safely retryable."""
        now = _utc_iso(failure.occurred_at)
        failure_json = _canonical_json(failure.model_dump(mode="json"))
        with self._managed_connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            job = connection.execute(
                """
                SELECT idempotency_key, evaluation_id, state
                FROM phase6_processing_jobs WHERE job_id = ?
                """,
                (job_id,),
            ).fetchone()
            if job is None:
                raise KeyError("Cannot mark a missing processing job as failed.")
            if job["state"] != "RUNNING":
                raise RuntimeError("Cannot fail a job that is no longer running.")
            expiry = self._job_expiry(now)
            connection.execute(
                """
                UPDATE phase6_processing_jobs
                SET state = 'FAILED', failure_json = ?, completed_at = ?, expires_at = ?
                WHERE job_id = ?
                """,
                (failure_json, now, expiry, job_id),
            )
            connection.execute(
                """
                UPDATE phase6_idempotency SET state = 'FAILED'
                WHERE idempotency_key = ?
                """,
                (job["idempotency_key"],),
            )
            self._append_event(
                connection,
                evaluation_id=job["evaluation_id"],
                event_type="evaluation_failed",
                details={
                    "failure_id": failure.failure_id,
                    "stage": failure.stage,
                    "reason_code": failure.reason_code,
                    "disposition": failure.disposition.value,
                    "retryable": failure.retryable,
                },
                created_at=now,
            )
            self._purge_expired_jobs(connection, now)

    def verify_audit_chain(self) -> bool:
        """Verify sequence, predecessor links, and event hashes in the stored chain."""
        with self._managed_connection() as connection:
            rows = connection.execute(
                """
                SELECT event_id, evaluation_id, event_type, details_json,
                       created_at, previous_hash, event_hash
                FROM phase6_audit_events ORDER BY event_id
                """
            ).fetchall()
        previous_hash = _GENESIS_HASH
        expected_id = 1
        for row in rows:
            if row["event_id"] != expected_id or row["previous_hash"] != previous_hash:
                return False
            event_hash = self._event_hash(
                event_id=row["event_id"],
                evaluation_id=row["evaluation_id"],
                event_type=row["event_type"],
                details_json=row["details_json"],
                created_at=row["created_at"],
                previous_hash=previous_hash,
            )
            if event_hash != row["event_hash"]:
                return False
            previous_hash = event_hash
            expected_id += 1
        return True

    def list_audits(self, call_id: str) -> tuple[HybridEvaluation, ...]:
        """Return persisted evaluation reports in immutable creation order."""
        with self._managed_connection() as connection:
            rows = connection.execute(
                """
                SELECT report_json FROM phase6_evaluation_runs
                WHERE call_id = ? ORDER BY created_at, evaluation_id
                """,
                (call_id,),
            ).fetchall()
        return tuple(HybridEvaluation.model_validate_json(row["report_json"]) for row in rows)

    def list_recent_audits(self, limit: int = 1_000) -> tuple[HybridEvaluation, ...]:
        """Return the newest immutable reports first, bounded for operator reporting."""
        if not 1 <= limit <= 10_000:
            raise ValueError("audit report limit must be between 1 and 10000")
        with self._managed_connection() as connection:
            rows = connection.execute(
                """
                SELECT report_json FROM phase6_evaluation_runs
                ORDER BY created_at DESC, evaluation_id DESC LIMIT ?
                """,
                (limit,),
            ).fetchall()
        return tuple(HybridEvaluation.model_validate_json(row["report_json"]) for row in rows)

    def get_monitoring_counters(self) -> dict[str, int]:
        """Read evaluation/status and retained processing-failure counters from SQLite."""
        with self._managed_connection() as connection:
            evaluations = connection.execute(
                """
                SELECT COUNT(*) AS completed,
                       COUNT(DISTINCT call_id) AS unique_calls,
                       COALESCE(SUM(final_status = 'PASS'), 0) AS passed,
                       COALESCE(SUM(final_status = 'FAIL'), 0) AS failed,
                       COALESCE(SUM(final_status = 'REVIEW'), 0) AS review,
                       COALESCE(SUM(evaluation_complete = 1), 0) AS complete
                FROM phase6_evaluation_runs
                """
            ).fetchone()
            failed_jobs = connection.execute(
                "SELECT COUNT(*) FROM phase6_processing_jobs WHERE state = 'FAILED'"
            ).fetchone()[0]
        return {
            "evaluation_records": int(evaluations["completed"]),
            "unique_call_references": int(evaluations["unique_calls"]),
            "successful_evaluations": int(evaluations["complete"]),
            "pass_cases": int(evaluations["passed"]),
            "fail_cases": int(evaluations["failed"]),
            "review_cases": int(evaluations["review"]),
            "failed_evaluations_retained": int(failed_jobs),
        }

    def health_check(self) -> None:
        with self._managed_connection() as connection:
            connection.execute("SELECT 1").fetchone()

    def purge_expired_processing_jobs(self, *, now: datetime | None = None) -> int:
        """Remove only terminal operational jobs past configured retention."""
        timestamp = _utc_iso(now)
        with self._managed_connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            return self._purge_expired_jobs(connection, timestamp)

    def _purge_expired_jobs(self, connection: sqlite3.Connection, now: str) -> int:
        if self.processing_job_retention_days is None:
            return 0
        return connection.execute(
            """
            DELETE FROM phase6_processing_jobs
            WHERE state IN ('COMPLETE', 'FAILED') AND expires_at <= ?
            """,
            (now,),
        ).rowcount

    def _job_expiry(self, now: str) -> str | None:
        if self.processing_job_retention_days is None:
            return None
        completed_at = datetime.fromisoformat(now)
        return _utc_iso(completed_at + timedelta(days=self.processing_job_retention_days))

    @staticmethod
    def _event_hash(
        *,
        event_id: int,
        evaluation_id: str,
        event_type: str,
        details_json: str,
        created_at: str,
        previous_hash: str,
    ) -> str:
        material = _canonical_json(
            {
                "event_id": event_id,
                "evaluation_id": evaluation_id,
                "event_type": event_type,
                "details_json": details_json,
                "created_at": created_at,
                "previous_hash": previous_hash,
            }
        )
        return hashlib.sha256(material.encode("utf-8")).hexdigest()

    @classmethod
    def _append_event(
        cls,
        connection: sqlite3.Connection,
        *,
        evaluation_id: str,
        event_type: str,
        details: dict[str, object],
        created_at: str,
    ) -> None:
        last_event = connection.execute(
            "SELECT event_id, event_hash FROM phase6_audit_events ORDER BY event_id DESC LIMIT 1"
        ).fetchone()
        event_id = last_event["event_id"] + 1 if last_event is not None else 1
        previous_hash = last_event["event_hash"] if last_event is not None else _GENESIS_HASH
        details_json = _canonical_json(details)
        event_hash = cls._event_hash(
            event_id=event_id,
            evaluation_id=evaluation_id,
            event_type=event_type,
            details_json=details_json,
            created_at=created_at,
            previous_hash=previous_hash,
        )
        connection.execute(
            """
            INSERT INTO phase6_audit_events (
                event_id, evaluation_id, event_type, details_json,
                created_at, previous_hash, event_hash
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                event_id,
                evaluation_id,
                event_type,
                details_json,
                created_at,
                previous_hash,
                event_hash,
            ),
        )


__all__ = ["SQLiteEvaluationRepository"]
