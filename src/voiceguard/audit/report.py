"""Machine-readable report construction for persisted Phase 1 audits."""

from datetime import UTC, datetime

from voiceguard.domain.audit import IngestionAuditRecord


def build_audit_report(
    records: list[IngestionAuditRecord], calls_received: int
) -> dict[str, object]:
    """Summarize actual workflow outcomes without implying policy evaluation."""
    return {
        "report_schema": "voiceguard.phase1.audit-report.v1",
        "generated_at": datetime.now(UTC).isoformat(),
        "phase": 1,
        "evaluation_scope": "ingestion_validation_and_privacy_preprocessing",
        "safety_engine": "not_implemented",
        "summary": {
            "calls_received": calls_received,
            "audits_recorded": len(records),
            "structural_validation_passed": sum(
                record.structural_validation == "PASS" for record in records
            ),
            "safety_review_required": sum(record.status == "REVIEW" for record in records),
        },
        "audits": [record.model_dump(mode="json") for record in records],
    }
