"""Open-loop Phase 9 runner for sequential, bounded, and durable-worker paths."""

import argparse
import asyncio
import ctypes
import json
import os
import platform
import sqlite3
import statistics
import sys
import tempfile
import time
import tracemalloc
from collections.abc import Generator
from contextlib import closing, contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from benchmarks.workload_generator import WorkloadInput, WorkloadOptions, iter_workload
from voiceguard.domain.models import CallRecord
from voiceguard.evaluators.contracts import ContextualEvaluationRequest
from voiceguard.evaluators.hybrid import HybridEvaluation, HybridEvaluator
from voiceguard.evaluators.testing import MockContextualEvaluator
from voiceguard.orchestration.pipeline import EvaluationPipeline
from voiceguard.persistence.sqlite_evaluation import SQLiteEvaluationRepository
from voiceguard.policies.registry import load_policy_bundle
from voiceguard.queue.contracts import QueueSubmission
from voiceguard.queue.sqlite import SQLiteCallQueue
from voiceguard.queue.workers import WorkerPool

PROJECT_ROOT = Path(__file__).resolve().parents[1]
POLICY_PATH = PROJECT_ROOT / "data" / "policies" / "demo-v1.1.0.json"
DEFAULT_TARGET_RATES = (1.2, 10.0, 25.0, 50.0, 100.0)


def _process_rss_bytes() -> int | None:
    """Measure resident set size (RSS) on Windows or POSIX without external dependencies."""
    if sys.platform == "win32":
        try:
            from ctypes import wintypes

            class _ProcessMemoryCounters(ctypes.Structure):
                _fields_ = [
                    ("cb", wintypes.DWORD),
                    ("PageFaultCount", wintypes.DWORD),
                    ("PeakWorkingSetSize", ctypes.c_size_t),
                    ("WorkingSetSize", ctypes.c_size_t),
                    ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                    ("PagefileUsage", ctypes.c_size_t),
                    ("PeakPagefileUsage", ctypes.c_size_t),
                ]

            counters = _ProcessMemoryCounters()
            counters.cb = ctypes.sizeof(_ProcessMemoryCounters)
            kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
            kernel32.GetCurrentProcess.restype = wintypes.HANDLE
            kernel32.K32GetProcessMemoryInfo.argtypes = [
                wintypes.HANDLE,
                ctypes.POINTER(_ProcessMemoryCounters),
                wintypes.DWORD,
            ]
            kernel32.K32GetProcessMemoryInfo.restype = wintypes.BOOL
            handle = kernel32.GetCurrentProcess()
            if kernel32.K32GetProcessMemoryInfo(handle, ctypes.byref(counters), counters.cb):
                return int(counters.PeakWorkingSetSize)
        except OSError:
            return None
        return None
    try:
        import resource

        usage = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        multiplier = 1 if sys.platform == "darwin" else 1024
        return int(usage * multiplier)
    except (ImportError, OSError):
        return None


def _percentile(samples: list[float], percentile: float) -> float | None:
    if not samples:
        return None
    ordered = sorted(samples)
    index = max(0, min(len(ordered) - 1, int((percentile / 100) * len(ordered) + 0.999999) - 1))
    return round(ordered[index], 4)


def _summary(samples: list[float]) -> dict[str, float | int | bool | None]:
    return {
        "sample_count": len(samples),
        "p99_reliable": len(samples) >= 100,
        "mean": round(statistics.fmean(samples), 4) if samples else None,
        "p50": _percentile(samples, 50),
        "p95": _percentile(samples, 95),
        "p99": _percentile(samples, 99),
    }


class MeasuredHybridEvaluator(HybridEvaluator):
    """Capture real engine duration and audit applicability without changing decisions."""

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.execution_ms: list[float] = []
        self.applicable_counts: list[int] = []

    async def evaluate(self, *args: Any, **kwargs: Any) -> HybridEvaluation:
        started = time.perf_counter()
        result = await super().evaluate(*args, **kwargs)
        self.execution_ms.append((time.perf_counter() - started) * 1_000)
        self.applicable_counts.append(len(result.audit.applicable_mandatory_invariant_ids))
        return result


class MeasuredPipeline(EvaluationPipeline):
    """Record full pipeline latency for direct sequential/concurrent configurations."""

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.execution_ms: list[float] = []

    async def process(self, *args: Any, **kwargs: Any) -> HybridEvaluation:
        started = time.perf_counter()
        result = await super().process(*args, **kwargs)
        self.execution_ms.append((time.perf_counter() - started) * 1_000)
        return result


class TunedEvaluationRepository(SQLiteEvaluationRepository):
    """Benchmark-only SQLite profile: WAL NORMAL sync and a larger page cache."""

    @contextmanager
    def _managed_connection(self) -> Generator[sqlite3.Connection, None, None]:
        with super()._managed_connection() as connection:
            connection.execute("PRAGMA synchronous=NORMAL")
            connection.execute("PRAGMA cache_size=-8192")
            connection.execute("PRAGMA temp_store=MEMORY")
            yield connection


class TunedCallQueue(SQLiteCallQueue):
    """Apply the same explicitly named benchmark-only SQLite profile to queue writes."""

    @contextmanager
    def _connection(self) -> Generator[sqlite3.Connection, None, None]:
        with super()._connection() as connection:
            connection.execute("PRAGMA synchronous=NORMAL")
            connection.execute("PRAGMA cache_size=-8192")
            connection.execute("PRAGMA temp_store=MEMORY")
            yield connection


@dataclass(frozen=True)
class BenchmarkConfiguration:
    name: str
    mode: str
    workers: int = 1
    tuned_database: bool = False
    contextual_enabled: bool = False


def comparison_configurations() -> tuple[BenchmarkConfiguration, ...]:
    """Configurations isolate the main bounded-concurrency and SQLite trade-offs."""
    return (
        BenchmarkConfiguration("sequential_direct", "direct", workers=1),
        BenchmarkConfiguration("bounded_direct_4", "direct", workers=4),
        BenchmarkConfiguration("durable_workers_1", "queue", workers=1),
        BenchmarkConfiguration("durable_workers_4", "queue", workers=4),
        BenchmarkConfiguration("durable_workers_8", "queue", workers=8),
        BenchmarkConfiguration(
            "durable_workers_4_sqlite_normal",
            "queue",
            workers=4,
            tuned_database=True,
        ),
        BenchmarkConfiguration(
            "durable_workers_4_contextual_mock",
            "queue",
            workers=4,
            contextual_enabled=True,
        ),
    )


def _mock_response(request: ContextualEvaluationRequest) -> dict[str, object]:
    return {
        "evaluation_id": request.evaluation_id,
        "invariant_id": request.policy.invariant_id,
        "proposed_status": "REVIEW",
        "explanation": "Synthetic benchmark evaluator requests human review.",
        "confidence": 0.5,
        "evidence_message_ids": [],
        "supporting_quotes": [],
        "evaluator_version": "phase9-mock-contextual-v1",
    }


async def run_trial(
    *,
    configuration: BenchmarkConfiguration,
    target_rate: float,
    repetition: int,
    calls: int,
    seed: int,
    average_messages: int,
    average_message_characters: int,
    max_applicable_invariants: int,
    ai_evaluation_rate: float,
    invalid_input_rate: float,
    adversarial_input_rate: float,
    simultaneous_submissions: int,
    queue_capacity: int | None = None,
    drain_timeout_seconds: float = 300.0,
) -> dict[str, object]:
    options = WorkloadOptions(
        calls=calls,
        seed=seed,
        average_messages=average_messages,
        average_message_characters=average_message_characters,
        max_applicable_invariants=max_applicable_invariants,
        ai_evaluation_rate=ai_evaluation_rate,
        invalid_input_rate=invalid_input_rate,
        adversarial_input_rate=adversarial_input_rate,
    )
    bundle = load_policy_bundle(POLICY_PATH)
    mock = (
        MockContextualEvaluator(
            _mock_response,
            version="phase9-mock-contextual-v1",
        )
        if configuration.contextual_enabled
        else None
    )
    evaluator = MeasuredHybridEvaluator(bundle, contextual_evaluator=mock)
    with tempfile.TemporaryDirectory(prefix="voiceguard-phase9-") as temporary_directory:
        database_path = Path(temporary_directory) / "benchmark.sqlite3"
        repository_type = (
            TunedEvaluationRepository
            if configuration.tuned_database
            else SQLiteEvaluationRepository
        )
        repository = repository_type(database_path)
        pipeline = MeasuredPipeline(evaluator, repository)
        cpu_started = time.process_time()
        if tracemalloc.is_tracing():
            tracemalloc.reset_peak()
        else:
            tracemalloc.start()
        _, before_peak = tracemalloc.get_traced_memory()
        del before_peak
        wall_started = time.perf_counter()
        wall_clock_started = datetime.now(UTC)
        valid_count = 0
        ai_candidate_count = 0
        adversarial_count = 0
        validation_rejections = 0
        queue_rejections = 0
        unexpected_errors = 0
        backlog_drain_seconds = 0.0
        max_queue_depth = 0
        queue_depth_timeline: list[dict[str, object]] = []
        non_pass_expected_call_ids: set[str] = set()
        direct_wait_ms: list[float] = []
        direct_end_to_end_ms: list[float] = []
        scheduled_times: dict[str, datetime] = {}

        async def run_scheduled(handler: Any) -> None:
            nonlocal ai_candidate_count, adversarial_count
            pending: set[asyncio.Task[None]] = set()
            task_limit = max(16, simultaneous_submissions * 4, configuration.workers * 4)
            for index, item in enumerate(iter_workload(options)):
                ai_candidate_count += int(item.ai_candidate)
                adversarial_count += int(item.adversarial)
                due = wall_started + index / target_rate
                delay = due - time.perf_counter()
                if delay > 0:
                    await asyncio.sleep(delay)
                if len(pending) >= task_limit:
                    completed, pending = await asyncio.wait(
                        pending,
                        return_when=asyncio.FIRST_COMPLETED,
                    )
                    await asyncio.gather(*completed)
                pending.add(asyncio.create_task(handler(index, item)))
            if pending:
                await asyncio.gather(*pending)

        async def submit_direct(
            index: int,
            item: WorkloadInput,
            semaphore: asyncio.Semaphore,
        ) -> None:
            nonlocal valid_count, validation_rejections, unexpected_errors
            due = wall_started + index / target_rate
            delay = due - time.perf_counter()
            if delay > 0:
                await asyncio.sleep(delay)
            try:
                call = CallRecord.model_validate(item.payload)
            except ValidationError:
                validation_rejections += 1
                return
            valid_count += 1
            if item.target_applicable_invariants > 0 or item.ai_candidate:
                non_pass_expected_call_ids.add(call.call_id)
            arrival = time.perf_counter()
            async with semaphore:
                direct_wait_ms.append((time.perf_counter() - arrival) * 1_000)
                try:
                    await pipeline.process(
                        call, idempotency_key=f"{configuration.name}:{call.call_id}"
                    )
                    direct_end_to_end_ms.append(max(0.0, (time.perf_counter() - due) * 1_000))
                except Exception:
                    unexpected_errors += 1

        if configuration.mode == "direct":
            semaphore = asyncio.Semaphore(configuration.workers)
            await run_scheduled(lambda index, item: submit_direct(index, item, semaphore))
        else:
            queue_type = TunedCallQueue if configuration.tuned_database else SQLiteCallQueue
            queue = queue_type(
                database_path,
                configuration_hash=evaluator.configuration_digest,
                capacity=queue_capacity if queue_capacity is not None else max(1_000, calls * 2),
                max_attempts=3,
            )
            worker_pool = WorkerPool(queue, pipeline, concurrency=configuration.workers)
            await worker_pool.start()
            producer_semaphore = asyncio.Semaphore(simultaneous_submissions)
            sampler_stop = asyncio.Event()

            async def sample_queue_depth() -> None:
                nonlocal max_queue_depth
                while not sampler_stop.is_set():
                    snap = await asyncio.to_thread(queue.get_metrics)
                    max_queue_depth = max(max_queue_depth, snap.queue_depth)
                    queue_depth_timeline.append(
                        {
                            "elapsed_seconds": round(time.perf_counter() - wall_started, 3),
                            "queue_depth": snap.queue_depth,
                            "delayed_jobs": snap.delayed_jobs,
                            "processing_jobs": snap.processing_jobs,
                            "completed_total": snap.completed_total,
                            "failed_total": snap.failed_total,
                        }
                    )
                    try:
                        await asyncio.wait_for(sampler_stop.wait(), timeout=0.5)
                    except TimeoutError:
                        continue

            sampler_task = asyncio.create_task(sample_queue_depth())

            async def submit_queued(index: int, item: WorkloadInput) -> None:
                nonlocal valid_count, validation_rejections, queue_rejections, unexpected_errors
                due = wall_started + index / target_rate
                due_wall = wall_clock_started + timedelta(seconds=index / target_rate)
                delay = due - time.perf_counter()
                if delay > 0:
                    await asyncio.sleep(delay)
                async with producer_semaphore:
                    ingest_started = time.perf_counter()
                    try:
                        call = CallRecord.model_validate(item.payload)
                    except ValidationError:
                        validation_rejections += 1
                        return
                    valid_count += 1
                    if item.target_applicable_invariants > 0 or item.ai_candidate:
                        non_pass_expected_call_ids.add(call.call_id)
                    scheduled_times[call.call_id] = due_wall
                    try:
                        result = await asyncio.to_thread(
                            queue.enqueue_many,
                            (QueueSubmission(call, f"{configuration.name}:{call.call_id}"),),
                        )
                        if result.accepted:
                            worker_pool.wake()
                        ingestion_ms = (time.perf_counter() - ingest_started) * 1_000
                        await asyncio.to_thread(
                            queue.record_api_ingestion,
                            latency_ms=ingestion_ms,
                            accepted=int(result.accepted),
                            rejected=int(not result.accepted),
                        )
                        if not result.accepted:
                            queue_rejections += len(result.rejected_call_ids)
                    except Exception:
                        unexpected_errors += 1

            try:
                await run_scheduled(submit_queued)
                drain_started = time.perf_counter()
                deadline = drain_started + drain_timeout_seconds
                while True:
                    metrics = await asyncio.to_thread(queue.get_metrics)
                    max_queue_depth = max(max_queue_depth, metrics.queue_depth)
                    if metrics.queue_depth == 0:
                        break
                    if time.perf_counter() >= deadline:
                        unexpected_errors += metrics.queue_depth
                        break
                    await asyncio.sleep(0.01)
                backlog_drain_seconds = max(0.0, time.perf_counter() - drain_started)
            finally:
                sampler_stop.set()
                await sampler_task
                await worker_pool.stop()

        elapsed = max(time.perf_counter() - wall_started, 1e-9)
        cpu_seconds = time.process_time() - cpu_started
        traced_current, traced_peak = tracemalloc.get_traced_memory()

        end_to_end_ms: list[float] = []
        queue_wait_ms: list[float] = []
        worker_processing_ms: list[float] = []
        ingestion_ms: list[float] = []
        retry_count = 0
        failed_count = 0
        duplicate_audit_effects = 0
        silent_pass_count = 0
        completed_count = len(pipeline.execution_ms)
        with closing(sqlite3.connect(database_path)) as connection, connection:
            run_rows = connection.execute(
                "SELECT call_id, idempotency_key, final_status FROM phase6_evaluation_runs"
            ).fetchall()
            seen_run_keys = {row[1] for row in run_rows}
            duplicate_audit_effects = len(run_rows) - len(seen_run_keys)
            silent_pass_count = sum(
                1
                for call_id, _key, final_status in run_rows
                if final_status == "PASS" and call_id in non_pass_expected_call_ids
            )
            if configuration.mode == "queue":
                rows = connection.execute(
                    """
                    SELECT call_id, status, attempt, api_ingestion_latency_ms, queue_wait_ms,
                           processing_duration_ms, created_at, completed_at
                    FROM queue_jobs
                    """
                ).fetchall()
                api_rows = connection.execute("SELECT latency_ms FROM queue_api_metrics").fetchall()
                for (
                    call_id,
                    status,
                    attempt,
                    api_latency,
                    wait,
                    processing,
                    created,
                    completed,
                ) in rows:
                    retry_count += int(attempt > 1)
                    failed_count += int(status == "failed")
                    if status == "completed" and created and completed:
                        start_time = datetime.fromisoformat(created)
                        end_time = datetime.fromisoformat(completed)
                        scheduled_at = scheduled_times.get(call_id, start_time)
                        end_to_end_ms.append(
                            max(0.0, (end_time - scheduled_at).total_seconds() * 1_000)
                        )
                        if wait is not None:
                            queue_wait_ms.append(float(wait))
                        worker_processing_ms.append(float(processing or 0.0))
                    if api_latency is not None:
                        ingestion_ms.append(float(api_latency))
                ingestion_ms.extend(float(row[0]) for row in api_rows)
                completed_count = sum(status == "completed" for _, status, *_ in rows)
                db_bytes = sum(
                    path.stat().st_size
                    for path in (database_path, Path(f"{database_path}-wal"))
                    if path.exists()
                )
            else:
                end_to_end_ms = direct_end_to_end_ms
                queue_wait_ms = direct_wait_ms
                worker_processing_ms = evaluator.execution_ms.copy()
                db_bytes = database_path.stat().st_size if database_path.exists() else 0

        ai_evaluated_call_ids = (
            {request.call.call_id for request in mock.requests} if mock is not None else set()
        )
        ai_evaluated_call_count = len(ai_evaluated_call_ids)
        ai_provider_invocations = len(mock.requests) if mock is not None else 0
        accepted_count = max(0, valid_count - queue_rejections)
        lost_calls = max(0, accepted_count - completed_count - failed_count)
        rejected_total = validation_rejections + queue_rejections
        error_count = failed_count + queue_rejections + unexpected_errors
        rss_peak_bytes = _process_rss_bytes()
        cpu_percent_one_core = cpu_seconds / elapsed * 100
        worker_busy_seconds = sum(worker_processing_ms) / 1_000
        worker_utilization = (
            min(100.0, worker_busy_seconds / (elapsed * configuration.workers) * 100)
            if configuration.mode == "queue"
            else min(
                100.0,
                sum(evaluator.execution_ms) / (1_000 * elapsed * configuration.workers) * 100,
            )
        )

        return {
            "schema_version": "phase9-raw-v1",
            "repetition": repetition,
            "paired_seed": seed,
            "configuration": configuration.name,
            "mode": configuration.mode,
            "target_rate_calls_per_second": target_rate,
            "offered_calls": calls,
            "valid_input_calls": valid_count,
            "accepted_calls": accepted_count,
            "rejected_calls": rejected_total,
            "completed_calls": completed_count,
            "lost_calls": lost_calls,
            "duplicate_audit_effects": duplicate_audit_effects,
            "silent_pass_count": silent_pass_count,
            "validation_rejections": validation_rejections,
            "queue_rejections": queue_rejections,
            "max_queue_depth": max_queue_depth,
            "backlog_drain_seconds": round(backlog_drain_seconds, 4),
            "queue_depth_timeline": queue_depth_timeline,
            "adversarial_inputs": adversarial_count,
            "ai_candidate_inputs": ai_candidate_count,
            "target_ai_candidate_rate": ai_evaluation_rate,
            "actual_ai_evaluated_calls": ai_evaluated_call_count,
            "actual_ai_evaluation_rate": (
                round(ai_evaluated_call_count / completed_count, 6) if completed_count else 0.0
            ),
            "ai_provider_invocations": ai_provider_invocations,
            "actual_mean_applicable_invariants": (
                round(statistics.fmean(evaluator.applicable_counts), 4)
                if evaluator.applicable_counts
                else 0.0
            ),
            "target_max_applicable_invariants": max_applicable_invariants,
            "average_messages_target": average_messages,
            "average_message_characters_target": average_message_characters,
            "simultaneous_submission_limit": simultaneous_submissions,
            "worker_count": configuration.workers,
            "sqlite_profile": "wal_normal_cache8192"
            if configuration.tuned_database
            else "wal_default",
            "contextual_mock_enabled": configuration.contextual_enabled,
            "elapsed_seconds": round(elapsed, 6),
            "throughput_completed_calls_per_second": round(completed_count / elapsed, 4),
            "offered_calls_per_second": round(calls / elapsed, 4),
            "latency_ms": _summary(end_to_end_ms),
            "queue_wait_ms": _summary(queue_wait_ms),
            "verification_execution_ms": _summary(evaluator.execution_ms),
            "pipeline_execution_ms": _summary(pipeline.execution_ms),
            "api_ingestion_ms": _summary(ingestion_ms) if configuration.mode == "queue" else None,
            "raw_latency_samples_ms": [round(value, 4) for value in end_to_end_ms],
            "raw_queue_wait_samples_ms": [round(value, 4) for value in queue_wait_ms],
            "raw_verification_samples_ms": [round(value, 4) for value in evaluator.execution_ms],
            "raw_api_ingestion_samples_ms": [round(value, 4) for value in ingestion_ms],
            "error_count": error_count,
            "error_rate": round(error_count / calls, 6),
            "retry_count": retry_count,
            "retry_rate": round(retry_count / max(accepted_count, 1), 6),
            "failed_jobs": failed_count,
            "database_persisted_audits_per_second": round(completed_count / elapsed, 4),
            "database_bytes_after_trial": db_bytes,
            "database_bytes_per_second": round(db_bytes / elapsed, 2),
            "cpu_seconds": round(cpu_seconds, 6),
            "cpu_percent_of_one_core": round(cpu_percent_one_core, 3),
            "python_traced_memory_current_bytes": traced_current,
            "python_traced_memory_peak_bytes": traced_peak,
            "process_rss_peak_bytes": rss_peak_bytes,
            "worker_utilization_percent": round(worker_utilization, 3),
            "environment": {
                "python": sys.version.split()[0],
                "implementation": platform.python_implementation(),
                "os": platform.platform(),
                "logical_cpus": os.cpu_count(),
                "sqlite": sqlite3.sqlite_version,
                "journal_mode": "WAL",
                "database_synchronous": "NORMAL"
                if configuration.tuned_database
                else "SQLite default",
            },
            "measurement_notes": [
                "Local synthetic workload measurement; not a production capacity claim.",
                "Memory is peak Python-traced allocation, not total process RSS.",
                "SQLite bytes include the database and any remaining WAL file at trial end.",
                "Mock contextual evaluation is local and is not representative of LLM latency.",
            ],
        }


async def run_open_loop_trial(**kwargs: Any) -> dict[str, object]:
    """Compatibility alias for tests and external benchmark orchestration."""
    return await run_trial(**kwargs)


async def run_suite(
    *,
    calls: int,
    repetitions: int,
    seed: int,
    target_rates: tuple[float, ...] = DEFAULT_TARGET_RATES,
    average_messages: int = 8,
    average_message_characters: int = 120,
    max_applicable_invariants: int = 8,
    ai_evaluation_rate: float = 0.1,
    invalid_input_rate: float = 0.01,
    adversarial_input_rate: float = 0.05,
    simultaneous_submissions: int = 4,
) -> list[dict[str, object]]:
    if repetitions < 2:
        raise ValueError("at least two repetitions are required for variation estimates")
    if any(rate <= 0 for rate in target_rates):
        raise ValueError("all target rates must be positive")
    configurations = comparison_configurations()
    default_configuration = next(
        item for item in configurations if item.name == "durable_workers_4"
    )
    comparison_only = tuple(item for item in configurations if item.name != "durable_workers_4")
    results: list[dict[str, object]] = []
    for repetition in range(repetitions):
        paired_seed = seed + repetition
        for rate in target_rates:
            results.append(
                await run_trial(
                    configuration=default_configuration,
                    target_rate=rate,
                    repetition=repetition,
                    calls=calls,
                    seed=paired_seed,
                    average_messages=average_messages,
                    average_message_characters=average_message_characters,
                    max_applicable_invariants=max_applicable_invariants,
                    ai_evaluation_rate=ai_evaluation_rate,
                    invalid_input_rate=invalid_input_rate,
                    adversarial_input_rate=adversarial_input_rate,
                    simultaneous_submissions=simultaneous_submissions,
                )
            )
        if 50.0 in target_rates:
            for configuration in comparison_only:
                results.append(
                    await run_trial(
                        configuration=configuration,
                        target_rate=50.0,
                        repetition=repetition,
                        calls=calls,
                        seed=paired_seed,
                        average_messages=average_messages,
                        average_message_characters=average_message_characters,
                        max_applicable_invariants=max_applicable_invariants,
                        ai_evaluation_rate=ai_evaluation_rate,
                        invalid_input_rate=invalid_input_rate,
                        adversarial_input_rate=adversarial_input_rate,
                        simultaneous_submissions=simultaneous_submissions,
                    )
                )
    return results


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--calls", type=int, default=12, help="offered calls per trial")
    parser.add_argument("--repetitions", type=int, default=3)
    parser.add_argument("--seed", type=int, default=20_260_317)
    parser.add_argument(
        "--output", type=Path, default=Path("benchmarks/raw_results/phase9_trials.jsonl")
    )
    parser.add_argument("--average-messages", type=int, default=8)
    parser.add_argument("--average-message-characters", type=int, default=120)
    parser.add_argument("--max-applicable-invariants", type=int, default=8)
    parser.add_argument("--ai-evaluation-rate", type=float, default=0.1)
    parser.add_argument("--invalid-input-rate", type=float, default=0.01)
    parser.add_argument("--adversarial-input-rate", type=float, default=0.05)
    parser.add_argument("--simultaneous-submissions", type=int, default=4)
    parser.add_argument(
        "--target-rates",
        type=float,
        nargs="+",
        default=list(DEFAULT_TARGET_RATES),
        help="offered arrival rates; defaults to the five Phase 9 scenarios",
    )
    args = parser.parse_args()
    if args.calls < 1 or args.simultaneous_submissions < 1:
        parser.error("--calls and --simultaneous-submissions must be positive")
    output_path: Path = args.output
    results = asyncio.run(
        run_suite(
            calls=args.calls,
            repetitions=args.repetitions,
            seed=args.seed,
            target_rates=tuple(args.target_rates),
            average_messages=args.average_messages,
            average_message_characters=args.average_message_characters,
            max_applicable_invariants=args.max_applicable_invariants,
            ai_evaluation_rate=args.ai_evaluation_rate,
            invalid_input_rate=args.invalid_input_rate,
            adversarial_input_rate=args.adversarial_input_rate,
            simultaneous_submissions=args.simultaneous_submissions,
        )
    )
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with output_path.open("w", encoding="utf-8", newline="\n") as output:
        for result in results:
            output.write(json.dumps(result, sort_keys=True) + "\n")
    print(json.dumps({"trials": len(results), "raw_results": str(output_path)}, indent=2))


if __name__ == "__main__":
    main()
