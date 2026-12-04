"""Queue adapter interface used by API handlers and asynchronous workers."""

from datetime import datetime
from typing import Protocol

from voiceguard.queue.contracts import (
    ActiveWorkerLease,
    ClaimedJob,
    EnqueueResult,
    QueueMetrics,
    QueueSubmission,
    QueueSubmissionMetrics,
)


class DurableCallQueue(Protocol):
    def enqueue_many(self, submissions: tuple[QueueSubmission, ...]) -> EnqueueResult: ...

    def claim_next(self, worker_id: str) -> ClaimedJob | None: ...

    def complete_job(self, job: ClaimedJob) -> None: ...

    def fail_job(
        self,
        job: ClaimedJob,
        *,
        failure_code: str,
        retryable: bool,
    ) -> None: ...

    def get_latest_job(self, call_id: str) -> dict[str, object] | None: ...

    def get_metrics(self) -> QueueMetrics: ...

    def get_submission_metrics(self) -> QueueSubmissionMetrics: ...

    def get_active_worker_leases(self) -> tuple[ActiveWorkerLease, ...]: ...

    def health_check(self) -> None: ...

    def record_api_ingestion(self, *, latency_ms: float, accepted: int, rejected: int) -> None: ...

    def retention_cleanup(self, *, now: datetime | None = None) -> int: ...
