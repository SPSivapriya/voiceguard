"""Operator metrics assembled from persisted evaluation and queue state."""

import sqlite3
from pathlib import Path

from voiceguard.persistence.sqlite_evaluation import SQLiteEvaluationRepository
from voiceguard.queue.sqlite import SQLiteCallQueue


def collect_operator_metrics(database_path: str | Path) -> dict[str, object]:
    """Return stored counters, queue latency, and active leases without inferred values."""
    path = Path(database_path)
    if not path.is_file():
        raise FileNotFoundError(f"VoiceGuard database does not exist: {path}")

    with sqlite3.connect(path) as connection:
        tables = {
            row[0]
            for row in connection.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
        }
    has_evaluation_store = "phase6_evaluation_runs" in tables
    has_queue_store = "queue_jobs" in tables
    if not has_evaluation_store and not has_queue_store:
        raise ValueError(f"Database does not contain VoiceGuard audit or queue tables: {path}")

    audit_counters = (
        SQLiteEvaluationRepository(path).get_monitoring_counters() if has_evaluation_store else None
    )
    queue = (
        SQLiteCallQueue(path, configuration_hash="voiceguard-metrics-reader")
        if has_queue_store
        else None
    )
    queue_metrics = queue.get_metrics() if queue is not None else None
    submission_metrics = queue.get_submission_metrics() if queue is not None else None
    active_leases = queue.get_active_worker_leases() if queue is not None else None
    queue_values = queue_metrics.model_dump(mode="json") if queue_metrics is not None else None
    if queue_values is not None:
        queue_values.pop("queue_capacity")

    return {
        "calls_received": {
            "unique_call_references_in_audit_store": (
                audit_counters["unique_call_references"] if audit_counters is not None else None
            ),
            "api_accepted_items_in_retention_window": (
                submission_metrics.accepted_items if submission_metrics is not None else None
            ),
            "api_rejected_items_in_retention_window": (
                submission_metrics.rejected_items if submission_metrics is not None else None
            ),
            "api_metric_requests_in_retention_window": (
                submission_metrics.request_count if submission_metrics is not None else None
            ),
            "api_metric_retention_days": (
                queue.metrics_retention_days if queue is not None else None
            ),
        },
        "calls_processed": (
            audit_counters["evaluation_records"] if audit_counters is not None else None
        ),
        "successful_evaluations": (
            audit_counters["successful_evaluations"] if audit_counters is not None else None
        ),
        "failed_evaluations_retained": (
            audit_counters["failed_evaluations_retained"] if audit_counters is not None else None
        ),
        "review_cases": audit_counters["review_cases"] if audit_counters is not None else None,
        "status_distribution": (
            {
                "PASS": audit_counters["pass_cases"],
                "FAIL": audit_counters["fail_cases"],
                "REVIEW": audit_counters["review_cases"],
            }
            if audit_counters is not None
            else None
        ),
        "queue": queue_values,
        "queue_capacity": None,
        "queue_capacity_note": "The configured runtime capacity is not persisted in SQLite.",
        "queue_error_count": queue_metrics.failed_total if queue_metrics is not None else None,
        "worker_state": {
            "active_worker_leases": (
                [lease.model_dump(mode="json") for lease in active_leases]
                if active_leases is not None
                else None
            ),
            "observed_active_workers": len(active_leases) if active_leases is not None else None,
            "idle_worker_processes_observable": False,
            "observation_note": (
                "Only unexpired SQLite job leases are observable; idle workers do not "
                "write heartbeats."
                if queue is not None
                else "The SQLite job queue has not been initialized."
            ),
        },
    }


__all__ = ["collect_operator_metrics"]
