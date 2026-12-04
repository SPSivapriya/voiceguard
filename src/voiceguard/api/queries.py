"""Read-only SQLite queries powering the VoiceGuard monitoring dashboard APIs."""

import json
import math
import os
import sqlite3
from collections import defaultdict
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Any

from voiceguard.evaluators.hybrid import HybridEvaluation
from voiceguard.monitoring.metrics import collect_operator_metrics
from voiceguard.queue.protocols import DurableCallQueue
from voiceguard.queue.workers import WorkerPool

_SEVERITY_ORDER = {"critical": 4, "high": 3, "medium": 2, "low": 1}


@contextmanager
def _readonly_connection(database_path: str | Path):
    connection = sqlite3.connect(str(database_path), timeout=30)
    connection.row_factory = sqlite3.Row
    try:
        yield connection
    finally:
        connection.close()


def _existing_tables(connection: sqlite3.Connection) -> set[str]:
    return {
        row[0] for row in connection.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
    }


def _percentile(values: list[float], pct: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    index = max(0, min(len(ordered) - 1, math.ceil((pct / 100.0) * len(ordered)) - 1))
    return round(float(ordered[index]), 4)


def _latency_stats(values: list[float]) -> dict[str, float | int | None]:
    if not values:
        return {"count": 0, "mean_ms": None, "p50_ms": None, "p95_ms": None, "p99_ms": None}
    return {
        "count": len(values),
        "mean_ms": round(float(sum(values) / len(values)), 4),
        "p50_ms": _percentile(values, 50.0),
        "p95_ms": _percentile(values, 95.0),
        "p99_ms": _percentile(values, 99.0),
    }


def _process_rss_bytes() -> int | None:
    """Return resident memory bytes when supported by the OS, otherwise None."""
    if os.name == "nt":
        try:
            import ctypes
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
            handle = ctypes.windll.kernel32.GetCurrentProcess()
            if ctypes.windll.psapi.GetProcessMemoryInfo(
                handle, ctypes.byref(counters), counters.cb
            ):
                return int(counters.WorkingSetSize)
        except OSError:
            return None
        return None
    statm = Path("/proc/self/statm")
    if statm.is_file():
        try:
            pages = int(statm.read_text(encoding="utf-8").split()[1])
            return pages * os.sysconf("SC_PAGE_SIZE")
        except (OSError, ValueError, IndexError):
            return None
    return None


def _highest_severity(severities: list[str]) -> str | None:
    if not severities:
        return None
    return max(severities, key=lambda item: _SEVERITY_ORDER.get(item, 0))


def _is_demo_metadata(metadata: dict[str, Any], call_id: str) -> bool:
    dataset = str(metadata.get("dataset", "")).lower()
    if dataset.startswith("synthetic"):
        return True
    return call_id.startswith("hybrid-sample-")


def _load_call_records(database_path: str | Path) -> list[dict[str, Any]]:
    if not Path(database_path).is_file():
        return []
    with _readonly_connection(database_path) as connection:
        tables = _existing_tables(connection)
        has_runs = "phase6_evaluation_runs" in tables
        has_meta = "phase6_call_metadata" in tables
        has_jobs = "queue_jobs" in tables
        has_calls = "phase6_calls" in tables

        metadata_by_call: dict[str, dict[str, Any]] = {}
        if has_meta:
            for row in connection.execute("SELECT * FROM phase6_call_metadata"):
                metadata_by_call[row["call_id"]] = {
                    "agent_id": row["agent_id"],
                    "call_timestamp": row["call_timestamp"],
                    "message_count": int(row["message_count"]),
                    "metadata": json.loads(row["metadata_json"]),
                    "conversation": json.loads(row["conversation_json"]),
                }

        latest_job_by_call: dict[str, dict[str, Any]] = {}
        if has_jobs:
            for row in connection.execute(
                """
                SELECT * FROM queue_jobs
                ORDER BY created_at ASC, job_id ASC
                """
            ):
                payload_meta: dict[str, Any] = {}
                if row["payload_json"]:
                    try:
                        parsed = json.loads(row["payload_json"])
                        payload_meta = {
                            "agent_id": parsed.get("agent_id"),
                            "call_timestamp": parsed.get("timestamp"),
                            "message_count": len(parsed.get("conversation", [])),
                            "metadata": parsed.get("metadata", {}),
                        }
                    except json.JSONDecodeError:
                        payload_meta = {}
                latest_job_by_call[row["call_id"]] = {
                    "job_id": row["job_id"],
                    "status": row["status"],
                    "attempt": int(row["attempt"]),
                    "max_attempts": int(row["max_attempts"]),
                    "created_at": row["created_at"],
                    "claimed_at": row["claimed_at"],
                    "completed_at": row["completed_at"],
                    "failure_code": row["failure_code"],
                    "queue_wait_ms": row["queue_wait_ms"],
                    "processing_duration_ms": float(row["processing_duration_ms"] or 0.0),
                    **payload_meta,
                }

        latest_eval_by_call: dict[str, dict[str, Any]] = {}
        eval_counts_by_call: dict[str, int] = defaultdict(int)
        if has_runs:
            for row in connection.execute(
                """
                SELECT evaluation_id, call_id, policy_version, final_status,
                       risk_score, risk_priority, evaluation_complete,
                       report_json, created_at
                FROM phase6_evaluation_runs
                ORDER BY created_at ASC, evaluation_id ASC
                """
            ):
                call_id = row["call_id"]
                eval_counts_by_call[call_id] += 1
                report = json.loads(row["report_json"])
                audit = report["audit"]
                violations = audit.get("violations", [])
                severities = sorted({v["severity"] for v in violations})
                evaluator_versions = sorted(
                    {r["evaluator_version"] for r in audit.get("results", [])}
                )
                latest_eval_by_call[call_id] = {
                    "evaluation_id": row["evaluation_id"],
                    "policy_bundle_version": row["policy_version"],
                    "final_status": row["final_status"],
                    "risk_score": int(row["risk_score"]),
                    "risk_priority": row["risk_priority"],
                    "evaluation_complete": bool(row["evaluation_complete"]),
                    "evaluation_timestamp": audit.get("evaluation_timestamp", row["created_at"]),
                    "created_at": row["created_at"],
                    "violation_count": len(violations),
                    "severities": severities,
                    "highest_severity": _highest_severity(severities),
                    "evaluator_versions": evaluator_versions,
                    "violations": violations,
                }

        call_created_at: dict[str, str] = {}
        if has_calls:
            for row in connection.execute("SELECT call_id, created_at FROM phase6_calls"):
                call_created_at[row["call_id"]] = row["created_at"]

        all_call_ids = (
            set(metadata_by_call)
            | set(latest_job_by_call)
            | set(latest_eval_by_call)
            | set(call_created_at)
        )

        items: list[dict[str, Any]] = []
        for call_id in all_call_ids:
            meta = metadata_by_call.get(call_id, {})
            job = latest_job_by_call.get(call_id)
            evaluation = latest_eval_by_call.get(call_id)
            raw_meta = meta.get("metadata") or (job.get("metadata") if job else {}) or {}
            agent_id = meta.get("agent_id") or (job.get("agent_id") if job else None)
            submitted_at = (
                (job["created_at"] if job else None)
                or call_created_at.get(call_id)
                or (evaluation["created_at"] if evaluation else None)
            )
            processing_status = (
                job["status"]
                if job is not None
                else ("completed" if evaluation is not None else "unknown")
            )
            processing_duration_ms = (
                job["processing_duration_ms"]
                if job is not None and job["status"] in {"completed", "failed"}
                else None
            )
            items.append(
                {
                    "call_id": call_id,
                    "agent_id": agent_id,
                    "submitted_at": submitted_at,
                    "call_timestamp": meta.get("call_timestamp")
                    or (job.get("call_timestamp") if job else None),
                    "processing_status": processing_status,
                    "audit_status": evaluation["final_status"] if evaluation else None,
                    "evaluation_id": evaluation["evaluation_id"] if evaluation else None,
                    "evaluation_timestamp": (
                        evaluation["evaluation_timestamp"] if evaluation else None
                    ),
                    "audit_history_count": eval_counts_by_call.get(call_id, 0),
                    "policy_bundle_version": (
                        evaluation["policy_bundle_version"] if evaluation else None
                    ),
                    "evaluator_versions": (evaluation["evaluator_versions"] if evaluation else []),
                    "violation_count": evaluation["violation_count"] if evaluation else 0,
                    "severities": evaluation["severities"] if evaluation else [],
                    "highest_severity": evaluation["highest_severity"] if evaluation else None,
                    "risk_score": evaluation["risk_score"] if evaluation else None,
                    "risk_priority": evaluation["risk_priority"] if evaluation else None,
                    "processing_duration_ms": (
                        round(processing_duration_ms, 2)
                        if processing_duration_ms is not None
                        else None
                    ),
                    "queue_wait_ms": (
                        round(float(job["queue_wait_ms"]), 2)
                        if job and job["queue_wait_ms"] is not None
                        else None
                    ),
                    "message_count": meta.get("message_count")
                    or (job.get("message_count") if job else None),
                    "failure_code": job.get("failure_code") if job else None,
                    "is_demo": _is_demo_metadata(raw_meta, call_id),
                }
            )
        items.sort(key=lambda item: (item["submitted_at"] or "", item["call_id"]), reverse=True)
        return items


def query_calls(
    database_path: str | Path,
    *,
    limit: int = 50,
    offset: int = 0,
    status: str | None = None,
    processing_status: str | None = None,
    agent_id: str | None = None,
    severity: str | None = None,
    date: str | None = None,
    search: str | None = None,
) -> dict[str, Any]:
    all_items = _load_call_records(database_path)
    available_agents = sorted(
        {item["agent_id"] for item in all_items if item["agent_id"] is not None}
    )

    filtered = all_items
    if status:
        status_upper = status.strip().upper()
        filtered = [item for item in filtered if item["audit_status"] == status_upper]
    if processing_status:
        proc_lower = processing_status.strip().lower()
        filtered = [item for item in filtered if item["processing_status"] == proc_lower]
    if agent_id:
        filtered = [item for item in filtered if item["agent_id"] == agent_id]
    if severity:
        sev_lower = severity.strip().lower()
        filtered = [item for item in filtered if sev_lower in item["severities"]]
    if date:
        filtered = [
            item
            for item in filtered
            if (item["submitted_at"] or "").startswith(date)
            or (item["call_timestamp"] or "").startswith(date)
        ]
    if search:
        needle = search.strip().lower()
        filtered = [
            item
            for item in filtered
            if needle in item["call_id"].lower()
            or (item["agent_id"] and needle in item["agent_id"].lower())
            or (item["evaluation_id"] and needle in item["evaluation_id"].lower())
        ]

    total = len(filtered)
    page = filtered[offset : offset + limit]
    return {
        "items": page,
        "total": total,
        "limit": limit,
        "offset": offset,
        "available_agents": available_agents,
    }


def query_overview(database_path: str | Path) -> dict[str, Any]:
    all_calls = _load_call_records(database_path)
    total_calls_received = len(all_calls)
    audited_calls = [item for item in all_calls if item["audit_status"] is not None]
    calls_audited = len(audited_calls)
    pass_count = sum(1 for item in audited_calls if item["audit_status"] == "PASS")
    fail_count = sum(1 for item in audited_calls if item["audit_status"] == "FAIL")
    review_count = sum(1 for item in audited_calls if item["audit_status"] == "REVIEW")
    compliance_rate = round((pass_count / calls_audited) * 100.0, 2) if calls_audited else None

    severity_counts: dict[str, int] = {"critical": 0, "high": 0, "medium": 0, "low": 0}
    invariant_stats_map: dict[str, dict[str, int]] = {}
    trend_buckets: dict[str, dict[str, int]] = {}
    latency_trends: list[dict[str, Any]] = []
    recent_audits: list[dict[str, Any]] = []
    agent_map: dict[str, dict[str, Any]] = {}

    if Path(database_path).is_file():
        with _readonly_connection(database_path) as connection:
            tables = _existing_tables(connection)
            if "phase6_violations" in tables:
                for row in connection.execute(
                    """
                    SELECT severity, COUNT(*) AS cnt
                    FROM phase6_violations
                    GROUP BY severity
                    """
                ):
                    sev = str(row["severity"]).lower()
                    if sev in severity_counts:
                        severity_counts[sev] = int(row["cnt"])

            if "phase6_invariant_results" in tables:
                for row in connection.execute(
                    """
                    SELECT invariant_id, status, COUNT(*) AS cnt
                    FROM phase6_invariant_results
                    GROUP BY invariant_id, status
                    """
                ):
                    inv_id = row["invariant_id"]
                    bucket = invariant_stats_map.setdefault(
                        inv_id,
                        {
                            "invariant_id": inv_id,
                            "total": 0,
                            "pass_count": 0,
                            "fail_count": 0,
                            "review_count": 0,
                            "not_applicable_count": 0,
                            "violation_count": 0,
                        },
                    )
                    cnt = int(row["cnt"])
                    bucket["total"] += cnt
                    st = row["status"]
                    if st == "PASS":
                        bucket["pass_count"] += cnt
                    elif st == "FAIL":
                        bucket["fail_count"] += cnt
                    elif st == "REVIEW":
                        bucket["review_count"] += cnt
                    elif st == "NOT_APPLICABLE":
                        bucket["not_applicable_count"] += cnt

            if "phase6_violations" in tables:
                for row in connection.execute(
                    """
                    SELECT invariant_id, COUNT(*) AS cnt
                    FROM phase6_violations
                    GROUP BY invariant_id
                    """
                ):
                    inv_id = row["invariant_id"]
                    bucket = invariant_stats_map.setdefault(
                        inv_id,
                        {
                            "invariant_id": inv_id,
                            "total": 0,
                            "pass_count": 0,
                            "fail_count": 0,
                            "review_count": 0,
                            "not_applicable_count": 0,
                            "violation_count": 0,
                        },
                    )
                    bucket["violation_count"] = int(row["cnt"])

            if "phase6_evaluation_runs" in tables:
                has_meta = "phase6_call_metadata" in tables
                runs = connection.execute(
                    """
                    SELECT r.evaluation_id, r.call_id, r.policy_version, r.final_status,
                           r.risk_score, r.risk_priority, r.created_at, r.report_json,
                           m.agent_id, m.metadata_json
                    FROM phase6_evaluation_runs r
                    LEFT JOIN phase6_call_metadata m ON m.call_id = r.call_id
                    ORDER BY r.created_at DESC, r.evaluation_id DESC
                    """
                    if has_meta
                    else """
                    SELECT r.evaluation_id, r.call_id, r.policy_version, r.final_status,
                           r.risk_score, r.risk_priority, r.created_at, r.report_json,
                           NULL AS agent_id, NULL AS metadata_json
                    FROM phase6_evaluation_runs r
                    ORDER BY r.created_at DESC, r.evaluation_id DESC
                    """
                ).fetchall()
                for index, row in enumerate(runs):
                    report = json.loads(row["report_json"])
                    audit = report["audit"]
                    ts = audit.get("evaluation_timestamp") or row["created_at"]
                    hour_bucket = ts[:13] + ":00Z" if len(ts) >= 13 else ts
                    tb = trend_buckets.setdefault(
                        hour_bucket,
                        {"bucket": hour_bucket, "total": 0, "pass": 0, "fail": 0, "review": 0},
                    )
                    tb["total"] += 1
                    if row["final_status"] == "PASS":
                        tb["pass"] += 1
                    elif row["final_status"] == "FAIL":
                        tb["fail"] += 1
                    else:
                        tb["review"] += 1

                    if index < 10:
                        raw_meta = json.loads(row["metadata_json"]) if row["metadata_json"] else {}
                        violations = audit.get("violations", [])
                        recent_audits.append(
                            {
                                "evaluation_id": row["evaluation_id"],
                                "call_id": row["call_id"],
                                "agent_id": row["agent_id"],
                                "policy_version": row["policy_version"],
                                "final_status": row["final_status"],
                                "risk_score": int(row["risk_score"]),
                                "risk_priority": row["risk_priority"],
                                "violation_count": len(violations),
                                "evaluation_timestamp": ts,
                                "is_demo": _is_demo_metadata(raw_meta, row["call_id"]),
                            }
                        )

            if "queue_jobs" in tables:
                jobs = connection.execute(
                    """
                    SELECT call_id, completed_at, queue_wait_ms, processing_duration_ms
                    FROM queue_jobs
                    WHERE status = 'completed' AND completed_at IS NOT NULL
                    ORDER BY completed_at DESC LIMIT 30
                    """
                ).fetchall()
                for row in reversed(jobs):
                    latency_trends.append(
                        {
                            "timestamp": row["completed_at"],
                            "call_id": row["call_id"],
                            "queue_wait_ms": (
                                round(float(row["queue_wait_ms"]), 2)
                                if row["queue_wait_ms"] is not None
                                else None
                            ),
                            "processing_duration_ms": (
                                round(float(row["processing_duration_ms"]), 2)
                                if row["processing_duration_ms"] is not None
                                else None
                            ),
                        }
                    )

    for call in all_calls:
        agent_key = call["agent_id"] or "unattributed"
        entry = agent_map.setdefault(
            agent_key,
            {
                "agent_id": agent_key,
                "attributed": call["agent_id"] is not None,
                "total_calls": 0,
                "audited_calls": 0,
                "pass_count": 0,
                "fail_count": 0,
                "review_count": 0,
                "violation_count": 0,
                "critical_high_violations": 0,
                "risk_score_sum": 0,
                "last_activity_at": call["submitted_at"],
            },
        )
        entry["total_calls"] += 1
        if call["audit_status"] is not None:
            entry["audited_calls"] += 1
            if call["audit_status"] == "PASS":
                entry["pass_count"] += 1
            elif call["audit_status"] == "FAIL":
                entry["fail_count"] += 1
            else:
                entry["review_count"] += 1
        entry["violation_count"] += call["violation_count"]
        if any(sev in {"critical", "high"} for sev in call["severities"]):
            entry["critical_high_violations"] += 1
        if call["risk_score"] is not None:
            entry["risk_score_sum"] += call["risk_score"]
        if call["submitted_at"] and (
            entry["last_activity_at"] is None or call["submitted_at"] > entry["last_activity_at"]
        ):
            entry["last_activity_at"] = call["submitted_at"]

    agent_stats = []
    for entry in agent_map.values():
        audited = entry["audited_calls"]
        agent_stats.append(
            {
                "agent_id": entry["agent_id"],
                "attributed": entry["attributed"],
                "total_calls": entry["total_calls"],
                "audited_calls": audited,
                "pass_count": entry["pass_count"],
                "fail_count": entry["fail_count"],
                "review_count": entry["review_count"],
                "compliance_rate": round((entry["pass_count"] / audited) * 100.0, 2)
                if audited
                else None,
                "violation_count": entry["violation_count"],
                "critical_high_violations": entry["critical_high_violations"],
                "avg_risk_score": round(entry["risk_score_sum"] / audited, 1) if audited else None,
                "last_activity_at": entry["last_activity_at"],
            }
        )
    agent_stats.sort(
        key=lambda item: (-item["violation_count"], -item["total_calls"], item["agent_id"])
    )

    total_violations = sum(severity_counts.values())
    critical_and_high = severity_counts["critical"] + severity_counts["high"]
    return {
        "total_calls_received": total_calls_received,
        "calls_audited": calls_audited,
        "pass_count": pass_count,
        "fail_count": fail_count,
        "review_count": review_count,
        "compliance_rate": compliance_rate,
        "total_violations": total_violations,
        "critical_violations": severity_counts["critical"],
        "high_violations": severity_counts["high"],
        "medium_violations": severity_counts["medium"],
        "low_violations": severity_counts["low"],
        "critical_and_high_violations": critical_and_high,
        "severity_distribution": [
            {"severity": sev, "count": severity_counts[sev]}
            for sev in ("critical", "high", "medium", "low")
        ],
        "invariant_stats": sorted(invariant_stats_map.values(), key=lambda x: x["invariant_id"]),
        "processing_trends": sorted(trend_buckets.values(), key=lambda x: x["bucket"]),
        "latency_trends": latency_trends,
        "recent_audits": recent_audits,
        "agent_stats": agent_stats,
        "has_demo_data": any(item["is_demo"] for item in all_calls),
    }


def query_audits(
    database_path: str | Path,
    *,
    limit: int = 50,
    offset: int = 0,
    status: str | None = None,
    policy_version: str | None = None,
    search: str | None = None,
) -> dict[str, Any]:
    if not Path(database_path).is_file():
        return {
            "items": [],
            "total": 0,
            "limit": limit,
            "offset": offset,
            "available_policy_versions": [],
        }
    with _readonly_connection(database_path) as connection:
        tables = _existing_tables(connection)
        if "phase6_evaluation_runs" not in tables:
            return {
                "items": [],
                "total": 0,
                "limit": limit,
                "offset": offset,
                "available_policy_versions": [],
            }
        has_meta = "phase6_call_metadata" in tables
        if has_meta:
            rows = connection.execute(
                """
                SELECT r.evaluation_id, r.call_id, r.policy_version, r.bundle_sha256,
                       r.final_status, r.risk_score, r.risk_priority, r.evaluation_complete,
                       r.created_at, r.report_json, m.agent_id, m.metadata_json
                FROM phase6_evaluation_runs r
                LEFT JOIN phase6_call_metadata m ON m.call_id = r.call_id
                ORDER BY r.created_at DESC, r.evaluation_id DESC
                """
            ).fetchall()
        else:
            rows = connection.execute(
                """
                SELECT r.evaluation_id, r.call_id, r.policy_version, r.bundle_sha256,
                       r.final_status, r.risk_score, r.risk_priority, r.evaluation_complete,
                       r.created_at, r.report_json, NULL AS agent_id, NULL AS metadata_json
                FROM phase6_evaluation_runs r
                ORDER BY r.created_at DESC, r.evaluation_id DESC
                """
            ).fetchall()

    all_items: list[dict[str, Any]] = []
    policy_versions: set[str] = set()
    for row in rows:
        policy_versions.add(row["policy_version"])
        report = json.loads(row["report_json"])
        audit = report["audit"]
        evaluator_versions = sorted({r["evaluator_version"] for r in audit.get("results", [])})
        violations = audit.get("violations", [])
        raw_meta = json.loads(row["metadata_json"]) if row["metadata_json"] else {}
        all_items.append(
            {
                "evaluation_id": row["evaluation_id"],
                "call_id": row["call_id"],
                "agent_id": row["agent_id"],
                "policy_version": row["policy_version"],
                "policy_bundle_hash": row["bundle_sha256"],
                "evaluator_versions": evaluator_versions,
                "evaluation_timestamp": audit.get("evaluation_timestamp") or row["created_at"],
                "final_status": row["final_status"],
                "risk_score": int(row["risk_score"]),
                "risk_priority": row["risk_priority"],
                "evaluation_complete": bool(row["evaluation_complete"]),
                "violation_count": len(violations),
                "severities": sorted({v["severity"] for v in violations}),
                "is_demo": _is_demo_metadata(raw_meta, row["call_id"]),
            }
        )

    filtered = all_items
    if status:
        status_upper = status.strip().upper()
        filtered = [item for item in filtered if item["final_status"] == status_upper]
    if policy_version:
        filtered = [item for item in filtered if item["policy_version"] == policy_version]
    if search:
        needle = search.strip().lower()
        filtered = [
            item
            for item in filtered
            if needle in item["evaluation_id"].lower()
            or needle in item["call_id"].lower()
            or (item["agent_id"] and needle in item["agent_id"].lower())
        ]

    return {
        "items": filtered[offset : offset + limit],
        "total": len(filtered),
        "limit": limit,
        "offset": offset,
        "available_policy_versions": sorted(policy_versions),
    }


def query_call_detail(
    database_path: str | Path,
    call_id: str,
    *,
    queue: DurableCallQueue,
) -> dict[str, Any] | None:
    job = queue.get_latest_job(call_id)
    conversation: list[dict[str, Any]] = []
    agent_id: str | None = None
    call_timestamp: str | None = None
    submitted_at: str | None = job["created_at"] if job else None
    raw_metadata: dict[str, Any] = {}
    evaluations: list[dict[str, Any]] = []

    if Path(database_path).is_file():
        with _readonly_connection(database_path) as connection:
            tables = _existing_tables(connection)
            if "phase6_call_metadata" in tables:
                meta_row = connection.execute(
                    "SELECT * FROM phase6_call_metadata WHERE call_id = ?",
                    (call_id,),
                ).fetchone()
                if meta_row is not None:
                    agent_id = meta_row["agent_id"]
                    call_timestamp = meta_row["call_timestamp"]
                    raw_metadata = json.loads(meta_row["metadata_json"])
                    conversation = json.loads(meta_row["conversation_json"])

            if not conversation and "queue_jobs" in tables:
                job_row = connection.execute(
                    """
                    SELECT payload_json, created_at FROM queue_jobs
                    WHERE call_id = ? ORDER BY created_at DESC LIMIT 1
                    """,
                    (call_id,),
                ).fetchone()
                if job_row is not None:
                    submitted_at = submitted_at or job_row["created_at"]
                    if job_row["payload_json"]:
                        try:
                            payload = json.loads(job_row["payload_json"])
                            agent_id = agent_id or payload.get("agent_id")
                            call_timestamp = call_timestamp or payload.get("timestamp")
                            raw_metadata = raw_metadata or payload.get("metadata", {})
                            conversation = payload.get("conversation", [])
                        except json.JSONDecodeError:
                            pass

            if "phase6_calls" in tables and submitted_at is None:
                call_row = connection.execute(
                    "SELECT created_at FROM phase6_calls WHERE call_id = ?",
                    (call_id,),
                ).fetchone()
                if call_row is not None:
                    submitted_at = call_row["created_at"]

            if "phase6_evaluation_runs" in tables:
                eval_rows = connection.execute(
                    """
                    SELECT report_json FROM phase6_evaluation_runs
                    WHERE call_id = ? ORDER BY created_at ASC, evaluation_id ASC
                    """,
                    (call_id,),
                ).fetchall()
                for eval_row in eval_rows:
                    parsed = HybridEvaluation.model_validate_json(eval_row["report_json"])
                    evaluations.append(parsed.model_dump(mode="json"))

    if job is None and not evaluations and not conversation and submitted_at is None:
        return None

    return {
        "call_id": call_id,
        "agent_id": agent_id,
        "call_timestamp": call_timestamp,
        "submitted_at": submitted_at,
        "metadata": raw_metadata,
        "is_demo": _is_demo_metadata(raw_metadata, call_id),
        "transcript_retained": len(conversation) > 0,
        "conversation": conversation,
        "job": job,
        "evaluations": evaluations,
    }


def query_monitoring(
    database_path: str | Path,
    *,
    queue: DurableCallQueue,
    workers: WorkerPool,
) -> dict[str, Any]:
    queue_metrics = queue.get_metrics()
    operator_metrics = (
        collect_operator_metrics(database_path) if Path(database_path).is_file() else None
    )
    active_leases = queue.get_active_worker_leases()

    api_latencies: list[float] = []
    queue_waits: list[float] = []
    processing_durations: list[float] = []
    end_to_end_durations: list[float] = []
    retry_count = 0
    total_jobs = 0
    throughput_cps: float | None = None

    if Path(database_path).is_file():
        with _readonly_connection(database_path) as connection:
            tables = _existing_tables(connection)
            if "queue_api_metrics" in tables:
                api_latencies = [
                    float(row[0])
                    for row in connection.execute("SELECT latency_ms FROM queue_api_metrics")
                ]
            if "queue_jobs" in tables:
                totals = connection.execute(
                    """
                    SELECT COUNT(*) AS total_jobs,
                           COALESCE(SUM(CASE WHEN attempt > 1 THEN attempt - 1 ELSE 0 END), 0)
                               AS retries
                    FROM queue_jobs
                    """
                ).fetchone()
                total_jobs = int(totals["total_jobs"])
                retry_count = int(totals["retries"])

                completed = connection.execute(
                    """
                    SELECT queue_wait_ms, processing_duration_ms, created_at, completed_at
                    FROM queue_jobs
                    WHERE status = 'completed' AND completed_at IS NOT NULL
                    ORDER BY completed_at ASC
                    """
                ).fetchall()
                for row in completed:
                    if row["queue_wait_ms"] is not None:
                        queue_waits.append(float(row["queue_wait_ms"]))
                    if row["processing_duration_ms"] is not None:
                        processing_durations.append(float(row["processing_duration_ms"]))
                    e2e = max(
                        0.0,
                        (
                            datetime.fromisoformat(row["completed_at"])
                            - datetime.fromisoformat(row["created_at"])
                        ).total_seconds()
                        * 1_000,
                    )
                    end_to_end_durations.append(e2e)

                if len(completed) >= 2:
                    first_done = datetime.fromisoformat(completed[0]["completed_at"])
                    last_done = datetime.fromisoformat(completed[-1]["completed_at"])
                    span_seconds = (last_done - first_done).total_seconds()
                    if span_seconds > 0:
                        throughput_cps = round(len(completed) / span_seconds, 4)

    terminal_jobs = queue_metrics.completed_total + queue_metrics.failed_total
    failure_rate = (
        round((queue_metrics.failed_total / terminal_jobs) * 100.0, 2)
        if terminal_jobs > 0
        else None
    )

    return {
        "throughput_calls_per_second": throughput_cps,
        "latency": {
            "api_ingestion_ms": _latency_stats(api_latencies),
            "queue_wait_ms": _latency_stats(queue_waits),
            "audit_processing_ms": _latency_stats(processing_durations),
            "end_to_end_ms": _latency_stats(end_to_end_durations),
        },
        "queue": {
            "capacity": queue_metrics.queue_capacity,
            "depth": queue_metrics.queue_depth,
            "delayed_jobs": queue_metrics.delayed_jobs,
            "processing_jobs": queue_metrics.processing_jobs,
            "completed_total": queue_metrics.completed_total,
            "failed_total": queue_metrics.failed_total,
            "rejected_total": queue_metrics.rejected_total,
            "total_jobs": total_jobs,
        },
        "workers": {
            "running": workers.running,
            "configured_concurrency": workers.concurrency,
            "observed_active_workers": len(active_leases),
            "active_leases": [lease.model_dump(mode="json") for lease in active_leases],
            "observation_note": (
                "Only unexpired SQLite job leases are observable; idle workers "
                "do not emit heartbeats."
            ),
        },
        "reliability": {
            "failure_rate_percent": failure_rate,
            "failed_total": queue_metrics.failed_total,
            "retry_count": retry_count,
            "rejected_total": queue_metrics.rejected_total,
        },
        "system_resources": {
            "memory_rss_bytes": _process_rss_bytes(),
            "cpu_percent": None,
            "cpu_note": "Instantaneous CPU % is not sampled continuously; reported as unavailable.",
        },
        "operator_counters": operator_metrics,
    }


__all__ = [
    "query_audits",
    "query_call_detail",
    "query_calls",
    "query_monitoring",
    "query_overview",
]
