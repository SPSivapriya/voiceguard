"""Phase 1 ingestion-only audit schema; policy decisions live in domain.models."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

AuditStatus = Literal["PASS", "FAIL", "REVIEW"]


class CheckResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    check_id: str
    status: AuditStatus
    rationale: str
    evidence_turn_ids: list[str] = Field(default_factory=list)


class IngestionAuditRecord(BaseModel):
    """Structural-validation record emitted while invariant evaluation is deferred."""

    model_config = ConfigDict(extra="forbid")

    audit_id: str
    call_id: str
    transcript_sha256: str
    structural_validation: Literal["PASS"]
    status: AuditStatus
    reason: str
    policy_version: str | None = None
    risk_score: float | None = None
    check_results: list[CheckResult]
