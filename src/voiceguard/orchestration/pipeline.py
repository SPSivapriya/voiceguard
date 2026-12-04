"""Idempotent orchestration from validated call through durable final report."""

import asyncio
import hashlib
import json
import math
import re
import uuid
from datetime import UTC, datetime

from voiceguard.domain.enums import FailureDisposition
from voiceguard.domain.models import CallRecord, ProcessingFailure
from voiceguard.evaluators.hybrid import HybridEvaluation, HybridEvaluator
from voiceguard.orchestration.aggregation import (
    transcript_digest,
    trusted_context_digest,
    validate_evidence_references,
)
from voiceguard.persistence.repository import EvaluationRepository


class ProcessingInProgress(RuntimeError):
    """The same idempotent evaluation is currently owned by another worker."""


class PipelineFailure(RuntimeError):
    """Processing failed; inspect failure for a retryable/terminal disposition."""

    def __init__(self, failure: ProcessingFailure) -> None:
        self.failure = failure
        super().__init__(f"VoiceGuard processing failed at stage {failure.stage}.")


def _canonical_json(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def payload_digest(call: CallRecord) -> str:
    """Hash the complete validated payload, including trusted context and metadata."""
    canonical = _canonical_json(call.model_dump(mode="json"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def evaluation_fingerprint(call: CallRecord, configuration_hash: str) -> str:
    """Derive the shared queue/pipeline identity from call, payload, and configuration."""
    return hashlib.sha256(
        _canonical_json(
            {
                "call_identity": call.call_id,
                "payload_sha256": payload_digest(call),
                "configuration_sha256": configuration_hash,
            }
        ).encode("utf-8")
    ).hexdigest()


class EvaluationPipeline:
    """Coordinate validation, hybrid evaluation, aggregation, risk, and persistence."""

    def __init__(
        self,
        evaluator: HybridEvaluator,
        repository: EvaluationRepository,
        *,
        duplicate_wait_seconds: float = 60.0,
    ) -> None:
        if not math.isfinite(duplicate_wait_seconds) or duplicate_wait_seconds < 0:
            raise ValueError("duplicate_wait_seconds must be finite and non-negative")
        self.evaluator = evaluator
        self.repository = repository
        self.duplicate_wait_seconds = duplicate_wait_seconds

    async def process(self, call: CallRecord, *, idempotency_key: str) -> HybridEvaluation:
        """Return a persisted audit, or raise an explicit conflict/failure condition."""
        if not idempotency_key.strip():
            raise ValueError("idempotency_key must not be blank")
        configuration_manifest = self.evaluator.configuration_manifest
        configuration_hash = self.evaluator.configuration_digest
        transcript_hash = transcript_digest(call)
        trusted_hash = trusted_context_digest(call)
        request_payload_digest = payload_digest(call)
        request_fingerprint = evaluation_fingerprint(call, configuration_hash)
        client_scope_key = hashlib.sha256(idempotency_key.encode("utf-8")).hexdigest()
        deadline = asyncio.get_running_loop().time() + self.duplicate_wait_seconds

        while True:
            evaluation_id = f"evaluation-{uuid.uuid4().hex}"
            claim = await asyncio.to_thread(
                self.repository.claim_submission,
                client_scope_key=client_scope_key,
                configuration_hash=configuration_hash,
                request_fingerprint=request_fingerprint,
                idempotency_key=request_fingerprint,
                evaluation_id=evaluation_id,
                call_id=call.call_id,
                payload_digest=request_payload_digest,
                transcript_hash=transcript_hash,
                trusted_context_hash=trusted_hash,
            )
            if claim.status == "complete":
                if claim.evaluation is None:
                    raise RuntimeError("Completed idempotency claim returned no evaluation.")
                return claim.evaluation
            if claim.status == "claimed":
                if claim.job_id is None:
                    raise RuntimeError("Claimed evaluation has no processing job ID.")
                return await self._evaluate_and_persist(
                    call=call,
                    evaluation_id=evaluation_id,
                    job_id=claim.job_id,
                    configuration_manifest=configuration_manifest,
                )
            if asyncio.get_running_loop().time() >= deadline:
                raise ProcessingInProgress(
                    "An identical VoiceGuard evaluation is still processing; retry this request."
                )
            await asyncio.sleep(0.025)

    async def _evaluate_and_persist(
        self,
        *,
        call: CallRecord,
        evaluation_id: str,
        job_id: str,
        configuration_manifest: dict[str, object],
    ) -> HybridEvaluation:
        stage = "evaluation"
        try:
            evaluation = await self.evaluator.evaluate(
                call,
                evaluation_id=evaluation_id,
                evaluation_timestamp=datetime.now(UTC),
            )
            self._validate_evaluation(call, evaluation, evaluation_id)
            evaluation = self._minimize_report(evaluation)
            stage = "persistence"
            await asyncio.to_thread(
                self.repository.complete_submission,
                job_id=job_id,
                call=call,
                evaluation=evaluation,
                policy_bundle=self.evaluator.policy_bundle,
                configuration_manifest=configuration_manifest,
            )
            return evaluation
        except asyncio.CancelledError as error:
            await self._record_failure(job_id, call, stage, error, retryable=True)
            raise
        except Exception as error:
            retryable = not isinstance(error, (TypeError, ValueError))
            failure = await self._record_failure(job_id, call, stage, error, retryable=retryable)
            raise PipelineFailure(failure) from error

    async def _record_failure(
        self,
        job_id: str,
        call: CallRecord,
        stage: str,
        error: BaseException,
        *,
        retryable: bool,
    ) -> ProcessingFailure:
        failure = self._failure(call, stage, error, retryable=retryable)
        try:
            await asyncio.to_thread(
                self.repository.fail_submission,
                job_id=job_id,
                failure=failure,
            )
        except Exception as persistence_error:
            raise RuntimeError(
                "VoiceGuard failed and could not persist its processing-failure state."
            ) from persistence_error
        return failure

    @staticmethod
    def _failure(
        call: CallRecord,
        stage: str,
        error: BaseException,
        *,
        retryable: bool,
    ) -> ProcessingFailure:
        error_name = re.sub(r"(?<!^)(?=[A-Z])", "_", type(error).__name__).lower()
        disposition = FailureDisposition.RETRYABLE if retryable else FailureDisposition.TERMINAL
        return ProcessingFailure(
            failure_id=f"failure-{uuid.uuid4().hex}",
            call_id=call.call_id,
            stage=stage,
            disposition=disposition,
            occurred_at=datetime.now(UTC),
            reason_code=f"{stage}_{error_name}",
            retryable=retryable,
        )

    def _validate_evaluation(
        self, call: CallRecord, result: HybridEvaluation, expected_evaluation_id: str
    ) -> None:
        audit = result.audit
        if audit.call_id != call.call_id:
            raise ValueError("evaluation call identity does not match the submitted call")
        if audit.transcript_hash != transcript_digest(call):
            raise ValueError("evaluation transcript digest does not match the submitted call")
        if audit.trusted_context_hash != trusted_context_digest(call):
            raise ValueError("evaluation trusted-context digest does not match the submitted call")
        if audit.policy_bundle_version != self.evaluator.policy_bundle.version:
            raise ValueError("evaluation policy version does not match the loaded policy")
        if (
            audit.policy_bundle_hash
            != self.evaluator.configuration_manifest["policy_bundle_sha256"]
        ):
            raise ValueError("evaluation policy digest does not match the loaded policy")
        if audit.evaluation_id != expected_evaluation_id or any(
            attempt.evaluation_id != audit.evaluation_id for attempt in result.contextual_attempts
        ):
            raise ValueError("evaluation attempts do not match the audit identity")
        for invariant_result in audit.results:
            validate_evidence_references(call, invariant_result)

    @staticmethod
    def _minimize_report(evaluation: HybridEvaluation) -> HybridEvaluation:
        """Do not persist optional raw provider text; retain its digest and validated result."""
        attempts = tuple(
            attempt.model_copy(update={"raw_output": None})
            for attempt in evaluation.contextual_attempts
        )
        return evaluation.model_copy(update={"contextual_attempts": attempts})


__all__ = [
    "EvaluationPipeline",
    "PipelineFailure",
    "ProcessingInProgress",
    "evaluation_fingerprint",
    "payload_digest",
]
