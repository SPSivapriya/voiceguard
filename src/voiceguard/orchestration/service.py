"""Phase 1 ingestion and audit-recording workflow."""

import asyncio
import hashlib
import uuid

from voiceguard.domain.audit import CheckResult, IngestionAuditRecord
from voiceguard.persistence.sqlite import IdempotencyConflict, SQLiteAuditStore
from voiceguard.preprocessing.redact import (
    canonical_transcript,
    redact_call,
    transcript_digest,
)
from voiceguard.schemas.call import CallRequest


class AuditService:
    """Validate, redact, and durably record calls without claiming policy evaluation."""

    def __init__(self, store: SQLiteAuditStore) -> None:
        self._store = store

    async def audit_call(self, call: CallRequest, idempotency_key: str) -> IngestionAuditRecord:
        redacted_call = redact_call(call)
        canonical_json = canonical_transcript(redacted_call)
        digest = transcript_digest(canonical_json)
        record = IngestionAuditRecord(
            audit_id=str(uuid.uuid4()),
            call_id=redacted_call.call_id,
            transcript_sha256=digest,
            structural_validation="PASS",
            status="REVIEW",
            reason="invariant_engine_not_implemented",
            check_results=[
                CheckResult(
                    check_id="safety_invariants",
                    status="REVIEW",
                    rationale="Safety invariant evaluation is not implemented in Phase 1.",
                )
            ],
        )
        return await asyncio.to_thread(
            self._store.record_audit,
            hashlib.sha256(idempotency_key.encode("utf-8")).hexdigest(),
            digest,
            canonical_json,
            record,
        )

    async def audit_many(
        self,
        calls: list[CallRequest],
        *,
        concurrency: int = 16,
    ) -> list[IngestionAuditRecord]:
        if concurrency < 1:
            raise ValueError("concurrency must be at least one")
        results: list[IngestionAuditRecord] = []
        for start in range(0, len(calls), concurrency):
            batch = calls[start : start + concurrency]
            results.extend(
                await asyncio.gather(
                    *(self.audit_call(call, f"sample:{call.call_id}") for call in batch)
                )
            )
        return results


__all__ = ["AuditService", "IdempotencyConflict"]
