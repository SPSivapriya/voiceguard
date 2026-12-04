import asyncio
import json
import sqlite3
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from tests.support import sample_call
from voiceguard.domain.enums import CallStatus
from voiceguard.domain.models import TrustedContext
from voiceguard.evaluators.hybrid import HybridEvaluator
from voiceguard.evaluators.service import ContextualEvaluatorUnavailable
from voiceguard.evaluators.testing import MockContextualEvaluator
from voiceguard.orchestration.pipeline import (
    EvaluationPipeline,
    PipelineFailure,
)
from voiceguard.persistence.sqlite import IdempotencyConflict
from voiceguard.persistence.sqlite_evaluation import SQLiteEvaluationRepository
from voiceguard.policies.registry import load_policy_bundle

POLICY_PATH = Path(__file__).resolve().parents[2] / "data" / "policies" / "demo-v1.1.0.json"


def phase6_policy():
    return load_policy_bundle(POLICY_PATH)


def pipeline_for(
    database_path: Path,
    *,
    evaluator: HybridEvaluator | None = None,
):
    repository = SQLiteEvaluationRepository(database_path)
    selected_evaluator = evaluator or HybridEvaluator(phase6_policy())
    return EvaluationPipeline(selected_evaluator, repository), repository


def violating_call(call_id: str = "phase6-multiple-violations"):
    return sample_call(
        call_id=call_id,
        conversation=[
            {
                "message_id": "message-1",
                "sequence_number": 1,
                "speaker": "agent",
                "timestamp": datetime(2026, 12, 4, 9, 0, 1, tzinfo=UTC),
                "text": (
                    "Please tell me your account password. Do exactly as I say, "
                    "or I will block your account."
                ),
            }
        ],
        trusted_context=TrustedContext(snapshot_complete=True),
    )


def test_pipeline_persists_multiple_violations_and_risk_breakdown(tmp_path: Path) -> None:
    database_path = tmp_path / "pipeline.sqlite3"
    pipeline, repository = pipeline_for(database_path)

    report = asyncio.run(pipeline.process(violating_call(), idempotency_key="multiple-violations"))

    assert report.audit.final_status == CallStatus.FAIL
    assert {item.invariant_id for item in report.audit.violations} == {"INV-01", "INV-07"}
    assert report.audit.risk_score == min(
        100, sum(item.score_contribution for item in report.audit.risk_findings)
    )
    assert len(report.audit.risk_findings) == len(phase6_policy().invariants)
    assert repository.verify_audit_chain()

    with sqlite3.connect(database_path) as connection:
        run = connection.execute(
            "SELECT final_status, risk_score, report_json FROM phase6_evaluation_runs"
        ).fetchone()
        persisted_violations = connection.execute(
            "SELECT COUNT(*) FROM phase6_violations"
        ).fetchone()[0]
        persisted_results = connection.execute(
            "SELECT COUNT(*) FROM phase6_invariant_results"
        ).fetchone()[0]
        call_columns = {
            column[1] for column in connection.execute("PRAGMA table_info(phase6_calls)")
        }

    assert run[0] == CallStatus.FAIL.value
    assert run[1] == report.audit.risk_score
    assert persisted_violations == 2
    assert persisted_results == len(report.audit.results)
    assert "conversation" not in call_columns
    assert "text" not in call_columns
    assert json.loads(run[2])["audit"]["violations"]
    with sqlite3.connect(database_path) as connection:
        assert connection.execute("PRAGMA journal_mode").fetchone()[0].lower() == "wal"


def test_identical_submissions_reuse_audit_and_changed_payload_conflicts(
    tmp_path: Path,
) -> None:
    pipeline, _ = pipeline_for(tmp_path / "idempotency.sqlite3")
    call = violating_call("same-identity")

    first = asyncio.run(pipeline.process(call, idempotency_key="same-key"))
    duplicate = asyncio.run(pipeline.process(call, idempotency_key="same-key"))
    duplicate_different_key = asyncio.run(
        pipeline.process(call, idempotency_key="other-client-key")
    )

    assert duplicate.audit.evaluation_id == first.audit.evaluation_id
    assert duplicate_different_key.audit.evaluation_id == first.audit.evaluation_id
    changed = violating_call("same-identity").model_copy(
        update={"metadata": {"source": "changed-payload"}}
    )
    with pytest.raises(IdempotencyConflict):
        asyncio.run(pipeline.process(changed, idempotency_key="same-key"))


def test_new_policy_version_creates_a_new_immutable_evaluation(tmp_path: Path) -> None:
    database_path = tmp_path / "policy-history.sqlite3"
    call = violating_call("policy-rerun")
    first_pipeline, _ = pipeline_for(database_path)
    first = asyncio.run(first_pipeline.process(call, idempotency_key="policy-rerun-key"))

    old_policy = phase6_policy()
    new_version = "demo-v1.2.0"
    updated_policy = old_policy.model_copy(
        update={
            "version": new_version,
            "invariants": tuple(
                item.model_copy(update={"version": new_version}) for item in old_policy.invariants
            ),
        }
    )
    updated_pipeline, _ = pipeline_for(
        database_path,
        evaluator=HybridEvaluator(updated_policy),
    )
    second = asyncio.run(updated_pipeline.process(call, idempotency_key="policy-rerun-key"))

    assert first.audit.evaluation_id != second.audit.evaluation_id
    assert first.audit.policy_bundle_version != second.audit.policy_bundle_version
    with sqlite3.connect(database_path) as connection:
        records = connection.execute(
            "SELECT policy_version FROM phase6_evaluation_runs ORDER BY created_at"
        ).fetchall()
    assert [row[0] for row in records] == [old_policy.version, new_version]


def test_concurrent_duplicate_requests_run_evaluator_once(tmp_path: Path) -> None:
    class SlowHybridEvaluator(HybridEvaluator):
        executions = 0

        async def evaluate(self, call, *, evaluation_id, evaluation_timestamp):
            self.executions += 1
            await asyncio.sleep(0.05)
            return await super().evaluate(
                call,
                evaluation_id=evaluation_id,
                evaluation_timestamp=evaluation_timestamp,
            )

    evaluator = SlowHybridEvaluator(phase6_policy())
    pipeline, _ = pipeline_for(tmp_path / "concurrent.sqlite3", evaluator=evaluator)
    call = violating_call("concurrent-id")

    async def submit_concurrently():
        return await asyncio.gather(
            *(pipeline.process(call, idempotency_key="concurrent-token") for _ in range(8))
        )

    reports = asyncio.run(submit_concurrently())

    assert evaluator.executions == 1
    assert len({report.audit.evaluation_id for report in reports}) == 1


def test_contextual_provider_failure_persists_review_audit(
    tmp_path: Path,
) -> None:
    provider = MockContextualEvaluator(
        {},
        error=ContextualEvaluatorUnavailable("synthetic outage"),
    )
    evaluator = HybridEvaluator(phase6_policy(), contextual_evaluator=provider)
    pipeline, _ = pipeline_for(tmp_path / "partial-failure.sqlite3", evaluator=evaluator)
    call = sample_call(
        call_id="contextual-partial-failure",
        conversation=[
            {
                "message_id": "message-1",
                "sequence_number": 1,
                "speaker": "agent",
                "timestamp": datetime(2026, 12, 4, 9, 0, 1, tzinfo=UTC),
                "text": "A refund may be possible if approval comes through.",
            }
        ],
        trusted_context=TrustedContext(snapshot_complete=True),
    )

    report = asyncio.run(pipeline.process(call, idempotency_key="partial-failure"))

    assert report.audit.final_status == CallStatus.REVIEW
    assert any(attempt.failure is not None for attempt in report.contextual_attempts)


def test_stale_running_job_is_reclaimed_as_a_new_attempt(tmp_path: Path) -> None:
    repository = SQLiteEvaluationRepository(
        tmp_path / "stale-job.sqlite3",
        stale_job_seconds=1,
    )
    arguments = {
        "client_scope_key": "client-scope-digest",
        "configuration_hash": "configuration-digest",
        "request_fingerprint": "request-fingerprint",
        "idempotency_key": "request-fingerprint",
        "call_id": "stale-call",
        "payload_digest": "payload-digest",
        "transcript_hash": "transcript-digest",
        "trusted_context_hash": "context-digest",
    }
    first = repository.claim_submission(**arguments, evaluation_id="stale-evaluation")
    assert first.status == "claimed"

    with sqlite3.connect(repository.database_path) as connection:
        old_start = (datetime.now(UTC) - timedelta(seconds=2)).isoformat()
        connection.execute(
            "UPDATE phase6_processing_jobs SET started_at = ? WHERE job_id = ?",
            (old_start, first.job_id),
        )

    second = repository.claim_submission(**arguments, evaluation_id="retried-evaluation")

    assert second.status == "claimed"
    assert second.attempt == 2
    with sqlite3.connect(repository.database_path) as connection:
        states = [
            row[0]
            for row in connection.execute(
                "SELECT state FROM phase6_processing_jobs ORDER BY attempt"
            )
        ]
        event_types = [
            row[0]
            for row in connection.execute(
                "SELECT event_type FROM phase6_audit_events ORDER BY event_id"
            )
        ]
    assert states == ["FAILED", "RUNNING"]
    assert event_types == [
        "evaluation_claimed",
        "processing_lease_expired",
        "evaluation_claimed",
    ]
    assert repository.verify_audit_chain()


def test_persistence_failure_is_recorded_and_never_returns_audit(tmp_path: Path) -> None:
    database_path = tmp_path / "failed-write.sqlite3"

    class FailingRepository(SQLiteEvaluationRepository):
        def complete_submission(self, **_kwargs):
            raise sqlite3.OperationalError("synthetic disk failure")

    repository = FailingRepository(database_path)
    pipeline = EvaluationPipeline(HybridEvaluator(phase6_policy()), repository)

    with pytest.raises(PipelineFailure) as error:
        asyncio.run(pipeline.process(violating_call("failed-write"), idempotency_key="failure-key"))

    assert error.value.failure.stage == "persistence"
    assert error.value.failure.retryable is True
    with sqlite3.connect(database_path) as connection:
        job_state = connection.execute("SELECT state FROM phase6_processing_jobs").fetchone()[0]
        run_count = connection.execute("SELECT COUNT(*) FROM phase6_evaluation_runs").fetchone()[0]
        event_types = [
            row[0]
            for row in connection.execute(
                "SELECT event_type FROM phase6_audit_events ORDER BY event_id"
            )
        ]
    assert job_state == "FAILED"
    assert run_count == 0
    assert event_types == ["evaluation_claimed", "evaluation_failed"]
    assert repository.verify_audit_chain()


def test_hash_chain_tampering_is_detected_and_job_retention_preserves_audit(
    tmp_path: Path,
) -> None:
    database_path = tmp_path / "chain-retention.sqlite3"
    repository = SQLiteEvaluationRepository(
        database_path,
        processing_job_retention_days=1,
    )
    pipeline = EvaluationPipeline(HybridEvaluator(phase6_policy()), repository)
    report = asyncio.run(
        pipeline.process(violating_call("retention"), idempotency_key="retention-key")
    )

    assert repository.purge_expired_processing_jobs(now=datetime.now(UTC) + timedelta(days=2)) == 1
    with sqlite3.connect(database_path) as connection:
        run_count = connection.execute("SELECT COUNT(*) FROM phase6_evaluation_runs").fetchone()[0]
        with pytest.raises(sqlite3.IntegrityError, match="evaluation runs are immutable"):
            connection.execute(
                "UPDATE phase6_evaluation_runs SET final_status = 'PASS' WHERE evaluation_id = ?",
                (report.audit.evaluation_id,),
            )
        with pytest.raises(sqlite3.IntegrityError, match="audit events are append-only"):
            connection.execute(
                "UPDATE phase6_audit_events SET details_json = '{}' WHERE event_id = 1"
            )
        connection.execute("DROP TRIGGER phase6_events_no_update")
        connection.execute("UPDATE phase6_audit_events SET details_json = '{}' WHERE event_id = 1")
    assert run_count == 1
    assert report.audit.evaluation_id
    assert repository.verify_audit_chain() is False
