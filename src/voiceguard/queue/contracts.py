"""Typed contracts for durable queue submissions, worker claims, and metrics."""

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

from pydantic import Field, StrictBool, StrictFloat, StrictInt, StrictStr

from voiceguard.domain.models import CallRecord, FrozenModel


class JobStatus(StrEnum):
    PENDING = "pending"
    PROCESSING = "processing"
    COMPLETED = "completed"
    FAILED = "failed"


@dataclass(frozen=True)
class QueueSubmission:
    call: CallRecord
    idempotency_key: str


class QueueJobSummary(FrozenModel):
    job_id: StrictStr
    call_id: StrictStr
    status: JobStatus
    attempt: StrictInt = Field(ge=0)
    max_attempts: StrictInt = Field(gt=0)
    created_at: datetime
    available_at: datetime
    claimed_at: datetime | None = None
    completed_at: datetime | None = None
    failure_code: StrictStr | None = None
    duplicate: StrictBool = False


class EnqueueResult(FrozenModel):
    accepted: StrictBool
    jobs: tuple[QueueJobSummary, ...] = ()
    rejected_call_ids: tuple[StrictStr, ...] = ()


@dataclass(frozen=True)
class ClaimedJob:
    job_id: str
    call: CallRecord
    evaluation_idempotency_key: str
    worker_id: str
    attempt: int


class QueueLatencySummary(FrozenModel):
    count: StrictInt = Field(ge=0)
    mean_ms: StrictFloat = Field(ge=0.0)
    p50_ms: StrictFloat = Field(ge=0.0)
    p95_ms: StrictFloat = Field(ge=0.0)


class QueueMetrics(FrozenModel):
    queue_capacity: StrictInt = Field(gt=0)
    queue_depth: StrictInt = Field(ge=0)
    delayed_jobs: StrictInt = Field(ge=0)
    processing_jobs: StrictInt = Field(ge=0)
    rejected_total: StrictInt = Field(ge=0)
    completed_total: StrictInt = Field(ge=0)
    failed_total: StrictInt = Field(ge=0)
    api_ingestion_latency_ms: QueueLatencySummary
    queue_wait_time_ms: QueueLatencySummary
    audit_processing_time_ms: QueueLatencySummary
    end_to_end_time_ms: QueueLatencySummary


class QueueSubmissionMetrics(FrozenModel):
    """Accepted/rejected API items observed within queue metric retention."""

    accepted_items: StrictInt = Field(ge=0)
    rejected_items: StrictInt = Field(ge=0)
    request_count: StrictInt = Field(ge=0)


class ActiveWorkerLease(FrozenModel):
    """A worker with at least one currently unexpired durable job lease."""

    worker_id: StrictStr = Field(min_length=1)
    active_jobs: StrictInt = Field(gt=0)
    earliest_lease_expiry: datetime


__all__ = [
    "ActiveWorkerLease",
    "ClaimedJob",
    "EnqueueResult",
    "JobStatus",
    "QueueJobSummary",
    "QueueLatencySummary",
    "QueueMetrics",
    "QueueSubmissionMetrics",
    "QueueSubmission",
]
