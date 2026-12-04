import json
from pathlib import Path

from voiceguard.cli.main import main
from voiceguard.queue.sqlite import SQLiteCallQueue

PROJECT_ROOT = Path(__file__).resolve().parents[2]
SAMPLE_JSONL = PROJECT_ROOT / "data" / "sample" / "phase5_calls.jsonl"


def test_batch_audit_reports_sample_evidence_and_persists_history(tmp_path: Path, capsys) -> None:
    database = tmp_path / "voiceguard.sqlite3"
    report_path = tmp_path / "operator-report.json"
    exit_code = main(
        [
            "batch-audit",
            "--input",
            str(SAMPLE_JSONL),
            "--database",
            str(database),
            "--output",
            str(report_path),
            "--format",
            "json",
        ]
    )
    report = json.loads(capsys.readouterr().out)

    assert exit_code == 2
    assert report["summary"]["calls_received"] == 3
    assert report["summary"]["evaluations_completed"] == 3
    assert report["summary"]["FAIL"] >= 1
    assert report["summary"]["confirmed_violations"] >= 1
    assert report["summary"]["mean_processing_time_ms"] > 0
    assert json.loads(report_path.read_text(encoding="utf-8")) == report

    original_calls = {
        call["call_id"]: {
            message["message_id"]: message["text"] for message in call["conversation"]
        }
        for line in SAMPLE_JSONL.read_text(encoding="utf-8").splitlines()
        if line.strip()
        for call in [json.loads(line)]
    }
    for evaluation in report["evaluations"]:
        for violation in evaluation["violations"]:
            for evidence in violation["evidence"]:
                message_text = original_calls[evaluation["call_id"]][evidence["message_id"]]
                start = evidence["start_offset"]
                end = evidence["end_offset"]
                assert message_text[start:end] == evidence["excerpt"]

    inspect_code = main(
        [
            "inspect",
            "--call-id",
            "hybrid-sample-003",
            "--database",
            str(database),
            "--format",
            "json",
        ]
    )
    inspected = json.loads(capsys.readouterr().out)
    assert inspect_code == 0
    assert inspected["summary"]["evaluations_completed"] == 1
    assert inspected["evaluations"][0]["call_id"] == "hybrid-sample-003"

    metrics_code = main(["metrics", "--database", str(database), "--format", "json"])
    metrics = json.loads(capsys.readouterr().out)
    assert metrics_code == 0
    assert metrics["calls_processed"] == 3
    assert metrics["status_distribution"]["FAIL"] >= 1
    assert metrics["queue"] is None


def test_batch_audit_quarantines_invalid_jsonl_and_metrics_are_persisted(
    tmp_path: Path,
    capsys,
) -> None:
    invalid_input = tmp_path / "invalid.jsonl"
    invalid_input.write_text('{"call_id":"not-a-valid-record"}\n', encoding="utf-8")
    database = tmp_path / "voiceguard.sqlite3"

    exit_code = main(
        [
            "batch-audit",
            "--input",
            str(invalid_input),
            "--database",
            str(database),
            "--format",
            "json",
        ]
    )
    report = json.loads(capsys.readouterr().out)
    assert exit_code == 1
    assert report["summary"]["calls_received"] == 1
    assert report["summary"]["input_errors"] == 1
    assert report["summary"]["PASS"] == 0

    metrics_code = main(["metrics", "--database", str(database), "--format", "json"])
    metrics = json.loads(capsys.readouterr().out)
    assert metrics_code == 0
    assert metrics["calls_processed"] == 0
    assert metrics["queue"] is None
    assert metrics["worker_state"]["idle_worker_processes_observable"] is False


def test_policy_listing_and_recent_report_are_machine_readable(
    tmp_path: Path,
    capsys,
) -> None:
    policies_code = main(["policies", "--format", "json"])
    policies = json.loads(capsys.readouterr().out)
    assert policies_code == 0
    assert policies["policies"]
    assert all(policy["is_demonstration"] for policy in policies["policies"])

    database = tmp_path / "missing.sqlite3"
    report_code = main(["report", "--database", str(database), "--format", "json"])
    error = capsys.readouterr().err
    assert report_code == 1
    assert "does not exist" in error


def test_single_audit_renders_human_evidence_and_exit_status(tmp_path: Path, capsys) -> None:
    record = SAMPLE_JSONL.read_text(encoding="utf-8").splitlines()[2]
    input_path = tmp_path / "call.json"
    input_path.write_text(record, encoding="utf-8")

    exit_code = main(
        [
            "audit",
            "--input",
            str(input_path),
            "--database",
            str(tmp_path / "voiceguard.sqlite3"),
        ]
    )
    output = capsys.readouterr().out

    assert exit_code == 2
    assert "VoiceGuard audit report" in output
    assert "FAIL" in output
    assert "synthetic demo password" in output
    assert "ordinal index, not a probability" in output


def test_repeated_submission_reports_one_persisted_evaluation(tmp_path: Path, capsys) -> None:
    first_record = SAMPLE_JSONL.read_text(encoding="utf-8").splitlines()[0]
    duplicate_input = tmp_path / "duplicate.jsonl"
    duplicate_input.write_text(f"{first_record}\n{first_record}\n", encoding="utf-8")
    database = tmp_path / "voiceguard.sqlite3"

    exit_code = main(
        [
            "batch-audit",
            "--input",
            str(duplicate_input),
            "--database",
            str(database),
            "--format",
            "json",
        ]
    )
    report = json.loads(capsys.readouterr().out)

    assert exit_code in {0, 2, 3}
    assert report["summary"]["calls_received"] == 2
    assert report["summary"]["evaluations_completed"] == 1
    assert report["summary"]["unique_calls_evaluated"] == 1


def test_metrics_reads_real_api_counters_and_queue_latency(tmp_path: Path, capsys) -> None:
    database = tmp_path / "voiceguard.sqlite3"
    queue = SQLiteCallQueue(database, configuration_hash="operator-metrics-test")
    queue.record_api_ingestion(latency_ms=12.5, accepted=2, rejected=1)

    exit_code = main(["metrics", "--database", str(database), "--format", "json"])
    metrics = json.loads(capsys.readouterr().out)

    assert exit_code == 0
    assert metrics["calls_received"]["api_accepted_items_in_retention_window"] == 2
    assert metrics["calls_received"]["api_rejected_items_in_retention_window"] == 1
    assert metrics["calls_received"]["api_metric_requests_in_retention_window"] == 1
    assert metrics["queue"]["api_ingestion_latency_ms"]["p50_ms"] == 12.5
    assert metrics["queue_capacity"] is None
    assert metrics["worker_state"]["observed_active_workers"] == 0
