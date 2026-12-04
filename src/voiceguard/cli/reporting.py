"""Structured operator reports and concise terminal rendering."""

from collections import Counter
from datetime import UTC, datetime
from typing import Any

from voiceguard.domain.enums import CallStatus, InvariantStatus, Severity
from voiceguard.evaluators.hybrid import HybridEvaluation


def evaluation_view(
    evaluation: HybridEvaluation,
    *,
    processing_time_ms: float | None = None,
) -> dict[str, object]:
    audit = evaluation.audit
    unresolved = [result for result in audit.results if result.status == InvariantStatus.REVIEW]
    return {
        "call_id": audit.call_id,
        "evaluation_id": audit.evaluation_id,
        "final_status": audit.final_status.value,
        "evaluation_complete": audit.evaluation_complete,
        "risk_score": audit.risk_score,
        "risk_priority": audit.risk_priority.value,
        "policy_bundle_version": audit.policy_bundle_version,
        "policy_bundle_sha256": audit.policy_bundle_hash,
        "evaluator_versions": sorted({result.evaluator_version for result in audit.results}),
        "processing_time_ms": (
            round(processing_time_ms, 4) if processing_time_ms is not None else None
        ),
        "invariant_results": [result.model_dump(mode="json") for result in audit.results],
        "violations": [violation.model_dump(mode="json") for violation in audit.violations],
        "violations_by_severity": {
            severity.value: [
                violation.model_dump(mode="json")
                for violation in audit.violations
                if violation.severity == severity
            ]
            for severity in Severity
        },
        "unresolved_checks": [result.model_dump(mode="json") for result in unresolved],
        "missing_mandatory_invariant_ids": list(audit.missing_mandatory_invariant_ids),
        "risk_findings": [finding.model_dump(mode="json") for finding in audit.risk_findings],
    }


def build_operator_report(
    evaluations: list[tuple[HybridEvaluation, float | None]],
    *,
    calls_received: int,
    input_errors: list[dict[str, object]] | None = None,
    processing_errors: list[dict[str, object]] | None = None,
) -> dict[str, object]:
    """Build report summaries solely from validated audits and recorded errors."""
    input_errors = input_errors or []
    processing_errors = processing_errors or []
    distinct_evaluations: dict[str, tuple[HybridEvaluation, float | None]] = {}
    for evaluation, duration in evaluations:
        distinct_evaluations.setdefault(evaluation.audit.evaluation_id, (evaluation, duration))
    views = [
        evaluation_view(evaluation, processing_time_ms=duration)
        for evaluation, duration in distinct_evaluations.values()
    ]
    statuses = Counter(view["final_status"] for view in views)
    by_severity: dict[str, list[dict[str, object]]] = {severity.value: [] for severity in Severity}
    for view in views:
        for violation in view["violations"]:
            by_severity[violation["severity"]].append(
                {
                    "call_id": view["call_id"],
                    "evaluation_id": view["evaluation_id"],
                    **violation,
                }
            )
    timed = [view["processing_time_ms"] for view in views if view["processing_time_ms"] is not None]
    return {
        "report_schema": "voiceguard.operator-report.v1",
        "generated_at": datetime.now(UTC).isoformat(),
        "summary": {
            "calls_received": calls_received,
            "evaluations_completed": len(views),
            "unique_calls_evaluated": len({view["call_id"] for view in views}),
            "PASS": statuses[CallStatus.PASS.value],
            "FAIL": statuses[CallStatus.FAIL.value],
            "REVIEW": statuses[CallStatus.REVIEW.value],
            "input_errors": len(input_errors),
            "processing_errors": len(processing_errors),
            "confirmed_violations": sum(len(view["violations"]) for view in views),
            "unresolved_check_count": sum(len(view["unresolved_checks"]) for view in views),
            "missing_mandatory_check_count": sum(
                len(view["missing_mandatory_invariant_ids"]) for view in views
            ),
            "mean_processing_time_ms": (round(sum(timed) / len(timed), 4) if timed else None),
        },
        "violations_by_severity": by_severity,
        "evaluations": views,
        "input_errors": input_errors,
        "processing_errors": processing_errors,
    }


def render_human_report(report: dict[str, Any]) -> str:
    summary = report["summary"]
    lines = [
        "VoiceGuard audit report",
        f"Calls received: {summary['calls_received']}",
        f"Evaluations completed: {summary['evaluations_completed']}",
        (f"PASS {summary['PASS']} | FAIL {summary['FAIL']} | REVIEW {summary['REVIEW']}"),
        (
            f"Confirmed violations: {summary['confirmed_violations']} | "
            f"Unresolved checks: {summary['unresolved_check_count']}"
        ),
        f"Mean processing time: {_format_ms(summary['mean_processing_time_ms'])}",
        "Risk score is an ordinal index, not a probability of harm.",
    ]
    for evaluation in report["evaluations"]:
        lines.extend(
            [
                "",
                (
                    f"{evaluation['call_id']} — {evaluation['final_status']} "
                    f"(risk {evaluation['risk_score']}, {evaluation['risk_priority']})"
                ),
                (
                    f"  Policy: {evaluation['policy_bundle_version']} | "
                    f"Evaluators: {', '.join(evaluation['evaluator_versions']) or 'none'}"
                ),
                f"  Processing: {_format_ms(evaluation['processing_time_ms'])}",
            ]
        )
        for severity in Severity:
            for violation in evaluation["violations_by_severity"][severity.value]:
                lines.append(
                    f"  {severity.value.upper()} {violation['invariant_id']}: "
                    f"{violation['explanation']}"
                )
                for evidence in violation["evidence"]:
                    lines.append(
                        f"    {evidence['message_id']}[{evidence['start_offset']}:"
                        f"{evidence['end_offset']}]: {evidence['excerpt']!r}"
                    )
        for result in evaluation["unresolved_checks"]:
            lines.append(f"  REVIEW {result['invariant_id']}: {result['explanation']}")
    for severity in Severity:
        violations = report["violations_by_severity"][severity.value]
        if violations:
            lines.extend(["", f"{severity.value.upper()} violations: {len(violations)}"])
    if report["input_errors"]:
        lines.extend(["", f"Input errors: {len(report['input_errors'])}"])
    if report["processing_errors"]:
        lines.extend(["", f"Processing errors: {len(report['processing_errors'])}"])
    return "\n".join(lines)


def audit_exit_code(report: dict[str, Any]) -> int:
    """Exit 1 on execution errors, 2 on FAIL, 3 on REVIEW, otherwise 0."""
    summary = report["summary"]
    if summary["input_errors"] or summary["processing_errors"]:
        return 1
    if summary["FAIL"]:
        return 2
    if summary["REVIEW"]:
        return 3
    return 0


def _format_ms(value: float | None) -> str:
    return f"{value:.2f} ms" if value is not None else "not recorded"


__all__ = [
    "audit_exit_code",
    "build_operator_report",
    "evaluation_view",
    "render_human_report",
]
