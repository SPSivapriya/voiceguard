import asyncio
import json
from pathlib import Path

from benchmarks.benchmark_runner import (
    BenchmarkConfiguration,
    run_trial,
)
from benchmarks.failure_injection import run_all_failure_injections
from benchmarks.result_processor import process_results
from benchmarks.sustained_benchmark import PROFILES, summarize_profiles
from benchmarks.workload_generator import WorkloadOptions, iter_workload
from voiceguard.domain.models import CallRecord


def test_workload_generation_is_reproducible_and_varied() -> None:
    options = WorkloadOptions(
        calls=12,
        seed=42,
        average_messages=6,
        average_message_characters=80,
        max_applicable_invariants=8,
        ai_evaluation_rate=0.5,
        invalid_input_rate=0.2,
        adversarial_input_rate=0.4,
    )
    first = tuple(iter_workload(options))
    second = tuple(iter_workload(options))

    assert [item.payload for item in first] == [item.payload for item in second]
    assert {item.target_applicable_invariants for item in first} == set(range(9))
    assert any(not item.expected_valid for item in first)
    assert any(item.adversarial for item in first)
    assert any(item.ai_candidate for item in first)
    assert all(
        CallRecord.model_validate(item.payload).call_id == item.call_id
        for item in first
        if item.expected_valid
    )


def test_local_queue_trial_records_performance_dimensions() -> None:
    result = asyncio.run(
        run_trial(
            configuration=BenchmarkConfiguration(
                "durable_workers_1",
                "queue",
                workers=1,
                contextual_enabled=True,
            ),
            target_rate=1_000.0,
            repetition=0,
            calls=4,
            seed=8,
            average_messages=4,
            average_message_characters=60,
            max_applicable_invariants=0,
            ai_evaluation_rate=1.0,
            invalid_input_rate=0.0,
            adversarial_input_rate=0.25,
            simultaneous_submissions=2,
        )
    )

    assert result["completed_calls"] == 4
    assert result["error_count"] == 0
    assert result["latency_ms"]["p95"] is not None
    assert result["queue_wait_ms"]["sample_count"] == 4
    assert result["api_ingestion_ms"]["sample_count"] == 4
    assert result["verification_execution_ms"]["sample_count"] == 4
    assert result["actual_ai_evaluation_rate"] > 0
    assert result["database_persisted_audits_per_second"] > 0
    assert result["worker_utilization_percent"] >= 0


def test_result_processor_writes_reproducible_report_and_plots(tmp_path: Path) -> None:
    raw_path = tmp_path / "trials.jsonl"
    records = []
    for repetition, throughput in enumerate((20.0, 22.0, 21.0)):
        for configuration, adjustment in (
            ("durable_workers_4", 0.0),
            ("durable_workers_8", 1.0),
        ):
            records.append(
                {
                    "repetition": repetition,
                    "paired_seed": 100 + repetition,
                    "configuration": configuration,
                    "target_rate_calls_per_second": 50.0,
                    "throughput_completed_calls_per_second": throughput + adjustment,
                    "latency_ms": {"p50": 10, "p95": 15, "p99": 18},
                    "queue_wait_ms": {"p95": 2},
                    "verification_execution_ms": {"p95": 5},
                    "error_rate": 0.0,
                    "retry_rate": 0.0,
                    "cpu_percent_of_one_core": 10.0,
                    "python_traced_memory_peak_bytes": 100_000,
                    "database_persisted_audits_per_second": throughput,
                    "database_bytes_per_second": 1000.0,
                    "worker_utilization_percent": 20.0,
                    "actual_ai_evaluation_rate": 0.0,
                    "actual_mean_applicable_invariants": 2.0,
                    "offered_calls": 10,
                    "valid_input_calls": 10,
                    "validation_rejections": 0,
                    "adversarial_inputs": 1,
                    "average_messages_target": 8,
                    "average_message_characters_target": 120,
                    "target_max_applicable_invariants": 8,
                    "simultaneous_submission_limit": 4,
                    "environment": {"python": "3.12"},
                }
            )
    raw_path.write_text(
        "".join(json.dumps(record) + "\n" for record in records),
        encoding="utf-8",
    )

    report = process_results(raw_path, tmp_path / "reports")

    assert report["trial_count"] == 6
    assert len(report["summary_groups"]) == 2
    assert (
        report["paired_configuration_comparisons_at_50_calls_per_second"][0]["paired_repetitions"]
        == 3
    )
    assert (tmp_path / "reports" / "phase9-benchmark.json").exists()
    assert (tmp_path / "reports" / "phase9-benchmark.md").exists()
    assert "<svg" in (tmp_path / "reports" / "phase9-throughput.svg").read_text(encoding="utf-8")


def test_sustained_profile_definitions_and_summary_artifacts(tmp_path: Path) -> None:
    assert set(PROFILES) == {"A", "B", "C", "D", "E"}
    assert PROFILES["A"].target_rate == 1.2
    assert PROFILES["A"].full_duration_seconds == 900
    assert PROFILES["E"].target_rate == 50.0
    assert PROFILES["E"].full_duration_seconds == 120

    raw = []
    for rep in range(2):
        res = asyncio.run(
            run_trial(
                configuration=BenchmarkConfiguration("durable_workers_4", "queue", workers=4),
                target_rate=50.0,
                repetition=rep,
                calls=6,
                seed=90 + rep,
                average_messages=4,
                average_message_characters=60,
                max_applicable_invariants=4,
                ai_evaluation_rate=0.0,
                invalid_input_rate=0.0,
                adversarial_input_rate=0.0,
                simultaneous_submissions=2,
            )
        )
        res["profile_id"] = "E"
        res["profile_description"] = PROFILES["E"].description
        res["canonical_full_duration_seconds"] = PROFILES["E"].full_duration_seconds
        res["executed_duration_scale"] = 0.001
        res["executed_offer_window_seconds"] = 0.12
        raw.append(res)

    summary = summarize_profiles(raw, tmp_path / "reports", raw_path=tmp_path / "sustained.jsonl")
    assert summary["profiles"][0]["p99_reliable"] is False
    assert (tmp_path / "reports" / "sustained-profiles-report.md").exists()
    assert "<svg" in (tmp_path / "reports" / "sustained-queue-depth.svg").read_text(
        encoding="utf-8"
    )


def test_failure_injection_experiments_preserve_audit_guarantees() -> None:
    report = asyncio.run(run_all_failure_injections())
    assert report["all_passed"] is True
    names = {exp["experiment"] for exp in report["experiments"]}
    assert names == {
        "terminate_worker",
        "duplicate_task_delivery",
        "database_lock",
        "pause_and_resume_processing",
        "bounded_queue_backpressure",
    }
    for exp in report["experiments"]:
        assert exp["lost_calls"] == 0
        assert exp["duplicate_audit_effects"] == 0
        assert exp["silent_pass_count"] == 0
