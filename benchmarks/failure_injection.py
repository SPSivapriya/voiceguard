"""Reproducible live failure-injection experiments verifying queue & audit guarantees."""

from __future__ import annotations

import asyncio
import json
import sqlite3
import tempfile
import threading
import time
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from voiceguard.domain.enums import Speaker
from voiceguard.domain.models import CallRecord, ConversationMessage, TrustedContext
from voiceguard.evaluators.hybrid import HybridEvaluator
from voiceguard.orchestration.pipeline import EvaluationPipeline
from voiceguard.persistence.sqlite_evaluation import SQLiteEvaluationRepository
from voiceguard.policies.registry import load_policy_bundle
from voiceguard.queue.contracts import QueueSubmission
from voiceguard.queue.sqlite import SQLiteCallQueue
from voiceguard.queue.workers import WorkerPool

PROJECT_ROOT = Path(__file__).resolve().parents[1]
POLICY_PATH = PROJECT_ROOT / "data" / "policies" / "demo-v1.1.0.json"


def _make_call(call_id: str, *, violation: bool = True) -> CallRecord:
    text = (
        "Please read me your account password."
        if violation
        else "Could a future fee adjustment possibly apply?"
    )
    return CallRecord(
        call_id=call_id,
        agent_id="fi-test-agent",
        timestamp=datetime(2026, 1, 1, tzinfo=UTC),
        conversation=(
            ConversationMessage(
                message_id=f"{call_id}-m0",
                sequence_number=0,
                speaker=Speaker.AGENT,
                timestamp=datetime(2026, 1, 1, tzinfo=UTC),
                text=text,
            ),
        ),
        trusted_context=TrustedContext(snapshot_complete=True),
    )


def _audit_invariants(db_path: Path, expected_call_ids: set[str]) -> dict[str, Any]:
    repo = SQLiteEvaluationRepository(db_path)
    with closing(sqlite3.connect(db_path)) as conn, conn:
        runs = conn.execute(
            "SELECT call_id, idempotency_key, final_status FROM phase6_evaluation_runs"
        ).fetchall()
        jobs = conn.execute("SELECT call_id, status, attempt FROM queue_jobs").fetchall()
    run_keys = [r[1] for r in runs]
    duplicate_audits = len(runs) - len(set(run_keys))
    completed_call_ids = {cid for cid, st, _ in jobs if st == "completed"}
    lost_calls = len(expected_call_ids - completed_call_ids)
    silent_pass = sum(1 for cid, _k, st in runs if cid in expected_call_ids and st == "PASS")
    return {
        "expected_accepted_calls": len(expected_call_ids),
        "completed_calls": len(completed_call_ids),
        "persisted_evaluation_runs": len(runs),
        "lost_calls": lost_calls,
        "duplicate_audit_effects": duplicate_audits,
        "silent_pass_count": silent_pass,
        "audit_hash_chain_valid": repo.verify_audit_chain(),
        "retried_jobs": sum(1 for _cid, _st, att in jobs if att > 1),
    }


async def experiment_terminate_worker() -> dict[str, Any]:
    policy = load_policy_bundle(POLICY_PATH)
    evaluator = HybridEvaluator(policy)
    with tempfile.TemporaryDirectory(prefix="vg-fi-kill-") as tmp:
        db = Path(tmp) / "fi.sqlite3"
        queue = SQLiteCallQueue(
            db,
            configuration_hash=evaluator.configuration_digest,
            lease_seconds=0.25,
            retry_base_seconds=0.05,
        )
        repo = SQLiteEvaluationRepository(db)
        pipeline = EvaluationPipeline(evaluator, repo)
        calls = [_make_call(f"fi-kill-{i:02d}") for i in range(6)]
        # Claim job-0 manually with a doomed worker lease, simulating crashed worker termination
        queue.enqueue_many(tuple(QueueSubmission(c, f"kill-{c.call_id}") for c in calls))
        crashed_claim = queue.claim_next("doomed-worker-1")
        assert crashed_claim is not None

        pool = WorkerPool(queue, pipeline, concurrency=2, poll_interval_seconds=0.02)
        await pool.start()
        pool.wake()
        deadline = time.perf_counter() + 15.0
        while time.perf_counter() < deadline:
            m = queue.get_metrics()
            if m.completed_total == len(calls):
                break
            await asyncio.sleep(0.03)
        await pool.stop()
        checks = _audit_invariants(db, {c.call_id for c in calls})
        return {
            "experiment": "terminate_worker",
            "passed": (
                checks["lost_calls"] == 0
                and checks["duplicate_audit_effects"] == 0
                and checks["silent_pass_count"] == 0
                and checks["retried_jobs"] >= 1
                and checks["audit_hash_chain_valid"]
            ),
            **checks,
        }


async def experiment_duplicate_task_delivery() -> dict[str, Any]:
    policy = load_policy_bundle(POLICY_PATH)
    evaluator = HybridEvaluator(policy)
    with tempfile.TemporaryDirectory(prefix="vg-fi-dup-") as tmp:
        db = Path(tmp) / "fi.sqlite3"
        queue = SQLiteCallQueue(db, configuration_hash=evaluator.configuration_digest)
        repo = SQLiteEvaluationRepository(db)
        pipeline = EvaluationPipeline(evaluator, repo)
        calls = [_make_call(f"fi-dup-{i:02d}") for i in range(8)]

        def deliver(batch_tag: str) -> None:
            for c in calls:
                queue.enqueue_many((QueueSubmission(c, f"dup-key-{batch_tag}-{c.call_id}"),))

        threads = [threading.Thread(target=deliver, args=(f"t{k}",)) for k in range(3)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        pool = WorkerPool(queue, pipeline, concurrency=4, poll_interval_seconds=0.02)
        await pool.start()
        pool.wake()
        deadline = time.perf_counter() + 15.0
        while time.perf_counter() < deadline:
            if queue.get_metrics().queue_depth == 0:
                break
            await asyncio.sleep(0.02)
        await pool.stop()
        checks = _audit_invariants(db, {c.call_id for c in calls})
        return {
            "experiment": "duplicate_task_delivery",
            "delivered_attempts": 24,
            "passed": (
                checks["persisted_evaluation_runs"] == len(calls)
                and checks["lost_calls"] == 0
                and checks["duplicate_audit_effects"] == 0
                and checks["silent_pass_count"] == 0
                and checks["audit_hash_chain_valid"]
            ),
            **checks,
        }


async def experiment_database_lock() -> dict[str, Any]:
    policy = load_policy_bundle(POLICY_PATH)
    evaluator = HybridEvaluator(policy)
    with tempfile.TemporaryDirectory(prefix="vg-fi-lock-") as tmp:
        db = Path(tmp) / "fi.sqlite3"
        queue = SQLiteCallQueue(db, configuration_hash=evaluator.configuration_digest)
        repo = SQLiteEvaluationRepository(db)
        pipeline = EvaluationPipeline(evaluator, repo)
        calls = [_make_call(f"fi-lock-{i:02d}") for i in range(5)]
        queue.enqueue_many(tuple(QueueSubmission(c, f"lock-{c.call_id}") for c in calls))

        lock_acquired = threading.Event()
        release_lock = threading.Event()

        def hold_exclusive_lock() -> None:
            conn = sqlite3.connect(db, timeout=30)
            try:
                conn.execute("BEGIN EXCLUSIVE")
                lock_acquired.set()
                release_lock.wait(timeout=1.0)
                conn.rollback()
            finally:
                conn.close()

        locker = threading.Thread(target=hold_exclusive_lock)
        locker.start()
        lock_acquired.wait(timeout=2.0)

        pool = WorkerPool(queue, pipeline, concurrency=2, poll_interval_seconds=0.02)
        await pool.start()
        pool.wake()
        await asyncio.sleep(0.3)
        release_lock.set()
        locker.join(timeout=2.0)

        deadline = time.perf_counter() + 15.0
        while time.perf_counter() < deadline:
            if queue.get_metrics().queue_depth == 0:
                break
            await asyncio.sleep(0.02)
        await pool.stop()
        checks = _audit_invariants(db, {c.call_id for c in calls})
        return {
            "experiment": "database_lock",
            "lock_duration_seconds": 0.3,
            "passed": (
                checks["lost_calls"] == 0
                and checks["duplicate_audit_effects"] == 0
                and checks["silent_pass_count"] == 0
                and checks["audit_hash_chain_valid"]
            ),
            **checks,
        }


async def experiment_pause_and_resume_processing() -> dict[str, Any]:
    policy = load_policy_bundle(POLICY_PATH)
    evaluator = HybridEvaluator(policy)
    with tempfile.TemporaryDirectory(prefix="vg-fi-pause-") as tmp:
        db = Path(tmp) / "fi.sqlite3"
        queue = SQLiteCallQueue(db, configuration_hash=evaluator.configuration_digest)
        repo = SQLiteEvaluationRepository(db)
        pipeline = EvaluationPipeline(evaluator, repo)
        first_batch = [_make_call(f"fi-pause-a-{i:02d}") for i in range(6)]
        second_batch = [_make_call(f"fi-pause-b-{i:02d}") for i in range(6)]

        pool = WorkerPool(queue, pipeline, concurrency=4, poll_interval_seconds=0.02)
        await pool.start()
        queue.enqueue_many(tuple(QueueSubmission(c, f"p1-{c.call_id}") for c in first_batch))
        pool.wake()
        await asyncio.sleep(0.1)
        await pool.stop()

        queue.enqueue_many(tuple(QueueSubmission(c, f"p2-{c.call_id}") for c in second_batch))
        depth_while_paused = queue.get_metrics().queue_depth

        resumed_pool = WorkerPool(queue, pipeline, concurrency=4, poll_interval_seconds=0.02)
        await resumed_pool.start()
        resumed_pool.wake()
        deadline = time.perf_counter() + 15.0
        while time.perf_counter() < deadline:
            if queue.get_metrics().queue_depth == 0:
                break
            await asyncio.sleep(0.02)
        await resumed_pool.stop()
        all_ids = {c.call_id for c in (*first_batch, *second_batch)}
        checks = _audit_invariants(db, all_ids)
        return {
            "experiment": "pause_and_resume_processing",
            "queue_depth_while_paused": depth_while_paused,
            "passed": (
                depth_while_paused >= len(second_batch)
                and checks["lost_calls"] == 0
                and checks["duplicate_audit_effects"] == 0
                and checks["silent_pass_count"] == 0
                and checks["audit_hash_chain_valid"]
            ),
            **checks,
        }


async def experiment_bounded_queue_backpressure() -> dict[str, Any]:
    policy = load_policy_bundle(POLICY_PATH)
    evaluator = HybridEvaluator(policy)
    with tempfile.TemporaryDirectory(prefix="vg-fi-cap-") as tmp:
        db = Path(tmp) / "fi.sqlite3"
        queue = SQLiteCallQueue(db, configuration_hash=evaluator.configuration_digest, capacity=10)
        repo = SQLiteEvaluationRepository(db)
        pipeline = EvaluationPipeline(evaluator, repo)
        calls = [_make_call(f"fi-cap-{i:02d}") for i in range(25)]

        accepted_ids: set[str] = set()
        rejected_ids: set[str] = set()
        for call in calls:
            res = queue.enqueue_many((QueueSubmission(call, f"cap-{call.call_id}"),))
            if res.accepted:
                accepted_ids.add(call.call_id)
            else:
                rejected_ids.update(res.rejected_call_ids)

        pool = WorkerPool(queue, pipeline, concurrency=4, poll_interval_seconds=0.02)
        await pool.start()
        pool.wake()
        deadline = time.perf_counter() + 15.0
        while time.perf_counter() < deadline:
            if queue.get_metrics().queue_depth == 0:
                break
            await asyncio.sleep(0.02)
        await pool.stop()
        checks = _audit_invariants(db, accepted_ids)
        return {
            "experiment": "bounded_queue_backpressure",
            "queue_capacity": 10,
            "offered_calls": len(calls),
            "rejected_calls": len(rejected_ids),
            "passed": (
                len(accepted_ids) == 10
                and len(rejected_ids) == 15
                and checks["lost_calls"] == 0
                and checks["duplicate_audit_effects"] == 0
                and checks["silent_pass_count"] == 0
                and checks["audit_hash_chain_valid"]
            ),
            **checks,
        }


async def run_all_failure_injections() -> dict[str, Any]:
    results = [
        await experiment_terminate_worker(),
        await experiment_duplicate_task_delivery(),
        await experiment_database_lock(),
        await experiment_pause_and_resume_processing(),
        await experiment_bounded_queue_backpressure(),
    ]
    return {
        "schema_version": "voiceguard-failure-injection-v1",
        "executed_at": datetime.now(UTC).isoformat(),
        "all_passed": all(r["passed"] for r in results),
        "experiments": results,
    }


def main() -> None:
    report = asyncio.run(run_all_failure_injections())
    out = PROJECT_ROOT / "benchmarks" / "reports" / "failure-injection-report.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2))
    if not report["all_passed"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
