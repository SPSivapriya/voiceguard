import asyncio
import json
import sqlite3
import time
from pathlib import Path

import pytest

from tests.support import sample_call
from voiceguard.evaluators.hybrid import HybridEvaluator
from voiceguard.orchestration.pipeline import EvaluationPipeline
from voiceguard.persistence.sqlite_evaluation import SQLiteEvaluationRepository
from voiceguard.policies.registry import load_policy_bundle
from voiceguard.queue.contracts import QueueSubmission
from voiceguard.queue.sqlite import QueueConflict, SQLiteCallQueue
from voiceguard.queue.workers import WorkerPool

PROJECT_ROOT = Path(__file__).resolve().parents[2]
POLICY = load_policy_bundle(PROJECT_ROOT / "data" / "policies" / "demo-v1.1.0.json")


def create_queue(
    database_path: Path,
    *,
    capacity: int = 10,
    max_attempts: int = 3,
    lease_seconds: float = 300,
    retry_base_seconds: float = 0.01,
) -> tuple[SQLiteCallQueue, HybridEvaluator]:
    evaluator = HybridEvaluator(POLICY)
    queue = SQLiteCallQueue(
        database_path,
        configuration_hash=evaluator.configuration_digest,
        capacity=capacity,
        max_attempts=max_attempts,
        lease_seconds=lease_seconds,
        retry_base_seconds=retry_base_seconds,
        retry_max_seconds=max(retry_base_seconds, 0.05),
    )
    return queue, evaluator


def test_queue_duplicate_and_concurrent_submissions_are_idempotent(tmp_path: Path) -> None:
    queue, _ = create_queue(tmp_path / "duplicate.sqlite3")
    call = sample_call(call_id="queue-duplicate")
    submission = QueueSubmission(call, "same-queue-token")

    async def enqueue_concurrently():
        return await asyncio.gather(
            *(asyncio.to_thread(queue.enqueue_many, (submission,)) for _ in range(10))
        )

    results = asyncio.run(enqueue_concurrently())

    assert all(result.accepted for result in results)
    assert len({result.jobs[0].job_id for result in results}) == 1
    assert sum(result.jobs[0].duplicate for result in results) == 9
    with sqlite3.connect(queue.database_path) as connection:
        assert connection.execute("SELECT COUNT(*) FROM queue_jobs").fetchone()[0] == 1
        assert connection.execute("SELECT COUNT(*) FROM queue_job_events").fetchone()[0] == 1

    changed = sample_call(
        call_id="queue-duplicate",
        metadata={"source": "changed"},
    )
    with pytest.raises(QueueConflict):
        queue.enqueue_many((QueueSubmission(changed, "same-queue-token"),))


def test_changed_evaluation_configuration_creates_a_new_job(tmp_path: Path) -> None:
    database_path = tmp_path / "policy-update.sqlite3"
    first_queue, _ = create_queue(database_path)
    call = sample_call(call_id="policy-update-call")
    first = first_queue.enqueue_many((QueueSubmission(call, "policy-v1-key"),))

    updated_policy = load_policy_bundle(PROJECT_ROOT / "data" / "policies" / "demo-v1.0.0.json")
    updated_evaluator = HybridEvaluator(updated_policy)
    updated_queue = SQLiteCallQueue(
        database_path,
        configuration_hash=updated_evaluator.configuration_digest,
        capacity=10,
    )
    second = updated_queue.enqueue_many((QueueSubmission(call, "policy-v2-key"),))

    assert first.jobs[0].job_id != second.jobs[0].job_id
    with sqlite3.connect(database_path) as connection:
        assert connection.execute("SELECT COUNT(*) FROM queue_jobs").fetchone()[0] == 2


def test_concurrent_claims_lease_a_job_to_only_one_worker(tmp_path: Path) -> None:
    queue, _ = create_queue(tmp_path / "atomic-claim.sqlite3")
    queue.enqueue_many(
        (QueueSubmission(sample_call(call_id="atomic-claim-call"), "atomic-claim-key"),)
    )

    async def claim_concurrently():
        return await asyncio.gather(
            *(asyncio.to_thread(queue.claim_next, f"worker-{index}") for index in range(12))
        )

    claims = asyncio.run(claim_concurrently())

    assert sum(claim is not None for claim in claims) == 1
    with sqlite3.connect(queue.database_path) as connection:
        assert (
            connection.execute(
                "SELECT COUNT(*) FROM queue_job_events WHERE event_type = 'claimed'"
            ).fetchone()[0]
            == 1
        )


def test_retry_limit_and_exponential_backoff_are_enforced(tmp_path: Path) -> None:
    queue, _ = create_queue(
        tmp_path / "retry.sqlite3",
        max_attempts=2,
        retry_base_seconds=0.1,
    )
    queue.enqueue_many((QueueSubmission(sample_call(call_id="retry-call"), "retry-token"),))

    first = queue.claim_next("worker-one")
    assert first is not None
    queue.fail_job(first, failure_code="temporary_failure", retryable=True)
    assert queue.claim_next("worker-two") is None
    time.sleep(0.12)

    second = queue.claim_next("worker-two")
    assert second is not None
    assert second.attempt == 2
    queue.fail_job(second, failure_code="still_failing", retryable=True)

    job = queue.get_latest_job("retry-call")
    metrics = queue.get_metrics()
    assert job is not None
    assert job["status"] == "failed"
    assert job["failure_code"] == "still_failing"
    assert metrics.failed_total == 1
    with sqlite3.connect(queue.database_path) as connection:
        payload = connection.execute(
            "SELECT payload_json FROM queue_jobs WHERE call_id = 'retry-call'"
        ).fetchone()[0]
        events = connection.execute(
            "SELECT event_sequence, event_type FROM queue_job_events ORDER BY event_sequence"
        ).fetchall()
    assert payload is None
    assert [row[1] for row in events] == [
        "enqueued",
        "claimed",
        "retry_scheduled",
        "claimed",
        "failed",
    ]
    assert [row[0] for row in events] == [1, 2, 3, 4, 5]


def test_expired_worker_lease_recovers_job_for_retry(tmp_path: Path) -> None:
    queue, _ = create_queue(
        tmp_path / "crash.sqlite3",
        max_attempts=2,
        lease_seconds=0.01,
        retry_base_seconds=0.01,
    )
    queue.enqueue_many((QueueSubmission(sample_call(call_id="crashed-call"), "crash-token"),))
    abandoned = queue.claim_next("terminated-worker")
    assert abandoned is not None
    time.sleep(0.02)

    assert queue.claim_next("replacement-worker") is None
    time.sleep(0.02)
    recovered = queue.claim_next("replacement-worker")

    assert recovered is not None
    assert recovered.attempt == 2
    queue.complete_job(recovered)
    assert queue.get_latest_job("crashed-call")["status"] == "completed"
    with sqlite3.connect(queue.database_path) as connection:
        events = [
            row[0]
            for row in connection.execute(
                "SELECT event_type FROM queue_job_events ORDER BY event_sequence"
            )
        ]
    assert events == [
        "enqueued",
        "claimed",
        "lease_expired_retry_scheduled",
        "claimed",
        "completed",
    ]


def test_multiple_async_workers_process_jobs_and_record_real_latencies(
    tmp_path: Path,
) -> None:
    class SlowEvaluator(HybridEvaluator):
        async def evaluate(self, call, *, evaluation_id, evaluation_timestamp):
            await asyncio.sleep(0.04)
            return await super().evaluate(
                call,
                evaluation_id=evaluation_id,
                evaluation_timestamp=evaluation_timestamp,
            )

    database_path = tmp_path / "multiple-workers.sqlite3"
    evaluator = SlowEvaluator(POLICY)
    queue = SQLiteCallQueue(
        database_path,
        configuration_hash=evaluator.configuration_digest,
        capacity=10,
    )
    repository = SQLiteEvaluationRepository(database_path)
    pipeline = EvaluationPipeline(evaluator, repository)
    pool = WorkerPool(queue, pipeline, concurrency=2, poll_interval_seconds=0.005)
    submissions = tuple(
        QueueSubmission(sample_call(call_id=f"worker-call-{index}"), f"worker-key-{index}")
        for index in range(4)
    )
    queue.enqueue_many(submissions)
    queue.record_api_ingestion(latency_ms=2.5, accepted=4, rejected=0)

    async def run_workers():
        await pool.start()
        deadline = time.monotonic() + 5
        try:
            while time.monotonic() < deadline:
                metrics = await asyncio.to_thread(queue.get_metrics)
                if metrics.completed_total == 4:
                    return metrics
                await asyncio.sleep(0.01)
            raise AssertionError("bounded worker pool did not drain the test queue")
        finally:
            await pool.stop()

    metrics = asyncio.run(run_workers())

    assert not pool.running
    assert metrics.queue_depth == 0
    assert metrics.processing_jobs == 0
    assert metrics.api_ingestion_latency_ms.count == 1
    assert metrics.api_ingestion_latency_ms.mean_ms == 2.5
    assert metrics.queue_wait_time_ms.count == 4
    assert metrics.audit_processing_time_ms.count == 4
    assert metrics.end_to_end_time_ms.count == 4
    with sqlite3.connect(database_path) as connection:
        worker_ids = {
            json.loads(row[0])["worker_id"]
            for row in connection.execute(
                """
                SELECT details_json FROM queue_job_events
                WHERE event_type = 'claimed'
                """
            )
        }
    assert len(worker_ids) == 2


def test_unexpected_worker_exception_is_retried_without_safe_fallback(tmp_path: Path) -> None:
    queue, evaluator = create_queue(
        tmp_path / "worker-exception.sqlite3",
        max_attempts=2,
        retry_base_seconds=0.01,
    )
    repository = SQLiteEvaluationRepository(queue.database_path)
    real_pipeline = EvaluationPipeline(evaluator, repository)

    class FailOncePipeline:
        calls = 0

        async def process(self, call, *, idempotency_key):
            self.calls += 1
            if self.calls == 1:
                raise RuntimeError("synthetic worker crash")
            return await real_pipeline.process(call, idempotency_key=idempotency_key)

    failing_pipeline = FailOncePipeline()
    pool = WorkerPool(
        queue,
        failing_pipeline,
        concurrency=1,
        poll_interval_seconds=0.005,
    )
    queue.enqueue_many(
        (QueueSubmission(sample_call(call_id="worker-exception-call"), "worker-exception-key"),)
    )

    async def process_until_terminal() -> None:
        await pool.start()
        deadline = time.monotonic() + 5
        try:
            while time.monotonic() < deadline:
                job = queue.get_latest_job("worker-exception-call")
                if job is not None and job["status"] in {"completed", "failed"}:
                    return
                await asyncio.sleep(0.01)
            raise AssertionError("worker did not recover from the injected exception")
        finally:
            await pool.stop()

    asyncio.run(process_until_terminal())

    job = queue.get_latest_job("worker-exception-call")
    assert job is not None
    assert job["status"] == "completed"
    assert job["attempt"] == 2
    assert failing_pipeline.calls == 2
    assert repository.list_audits("worker-exception-call")
    with sqlite3.connect(queue.database_path) as connection:
        event_types = [
            row[0]
            for row in connection.execute(
                "SELECT event_type FROM queue_job_events ORDER BY event_sequence"
            )
        ]
    assert event_types == ["enqueued", "claimed", "retry_scheduled", "claimed", "completed"]


def test_invalid_queue_and_worker_configurations_are_rejected(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="capacity must be positive"):
        create_queue(tmp_path / "invalid-config.sqlite3", capacity=0)

    queue, evaluator = create_queue(tmp_path / "worker-config.sqlite3")
    pipeline = EvaluationPipeline(evaluator, SQLiteEvaluationRepository(queue.database_path))
    with pytest.raises(ValueError, match="concurrency must be positive"):
        WorkerPool(queue, pipeline, concurrency=0)


def test_stale_worker_cannot_overwrite_newer_committed_job_or_audit(tmp_path: Path) -> None:
    database_path = tmp_path / "stale-fencing.sqlite3"
    queue, evaluator = create_queue(
        database_path,
        max_attempts=2,
        lease_seconds=0.02,
        retry_base_seconds=0.01,
    )
    repository = SQLiteEvaluationRepository(database_path)
    pipeline = EvaluationPipeline(evaluator, repository)
    call = sample_call(call_id="stale-fencing-call")
    queue.enqueue_many((QueueSubmission(call, "stale-fencing-key"),))

    stale_job = queue.claim_next("stale-worker")
    assert stale_job is not None
    time.sleep(0.04)

    # Lease expires -> replacement worker claims attempt 2, completes evaluation & queue job.
    assert queue.claim_next("replacement-worker") is None
    time.sleep(0.02)
    fresh_job = queue.claim_next("replacement-worker")
    assert fresh_job is not None
    assert fresh_job.attempt == 2
    fresh_eval = asyncio.run(
        pipeline.process(fresh_job.call, idempotency_key=fresh_job.evaluation_idempotency_key)
    )
    queue.complete_job(fresh_job)

    # Stale worker wakes up later and tries to fail or complete its expired claim.
    with pytest.raises(RuntimeError, match="lease"):
        queue.complete_job(stale_job)
    with pytest.raises(RuntimeError, match="lease"):
        queue.fail_job(stale_job, failure_code="stale_error", retryable=True)

    # Committed audit and queue state remain intact from replacement worker.
    assert queue.get_latest_job("stale-fencing-call")["status"] == "completed"
    audits = repository.list_audits("stale-fencing-call")
    assert len(audits) == 1
    assert audits[0].audit.evaluation_id == fresh_eval.audit.evaluation_id
