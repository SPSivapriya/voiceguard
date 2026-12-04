"""Storage interface for completed evaluations and idempotent processing jobs."""

from dataclasses import dataclass
from datetime import datetime
from typing import TYPE_CHECKING, Literal, Protocol

from voiceguard.domain.models import CallRecord, PolicyBundle, ProcessingFailure

if TYPE_CHECKING:
    from voiceguard.evaluators.hybrid import HybridEvaluation

ClaimStatus = Literal["claimed", "complete", "in_progress"]


@dataclass(frozen=True)
class EvaluationClaim:
    status: ClaimStatus
    job_id: str | None = None
    attempt: int | None = None
    evaluation: "HybridEvaluation | None" = None


class EvaluationRepository(Protocol):
    """Persistence port; evaluation logic depends on this contract, not SQLite."""

    def claim_submission(
        self,
        *,
        client_scope_key: str,
        configuration_hash: str,
        request_fingerprint: str,
        idempotency_key: str,
        evaluation_id: str,
        call_id: str,
        payload_digest: str,
        transcript_hash: str,
        trusted_context_hash: str,
    ) -> EvaluationClaim: ...

    def complete_submission(
        self,
        *,
        job_id: str,
        call: CallRecord,
        evaluation: "HybridEvaluation",
        policy_bundle: PolicyBundle,
        configuration_manifest: dict[str, object],
    ) -> None: ...

    def fail_submission(
        self,
        *,
        job_id: str,
        failure: ProcessingFailure,
    ) -> None: ...

    def verify_audit_chain(self) -> bool: ...

    def purge_expired_processing_jobs(self, *, now: datetime | None = None) -> int: ...

    def list_audits(self, call_id: str) -> tuple["HybridEvaluation", ...]: ...

    def list_recent_audits(self, limit: int = 1_000) -> tuple["HybridEvaluation", ...]: ...

    def get_monitoring_counters(self) -> dict[str, int]: ...

    def health_check(self) -> None: ...
