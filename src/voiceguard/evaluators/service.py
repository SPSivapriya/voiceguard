"""Timed contextual evaluation with strict response and evidence validation."""

import asyncio
import hashlib
import json
import math
from collections.abc import Mapping
from json import JSONDecodeError

from pydantic import BaseModel, ValidationError

from voiceguard.domain.enums import (
    ApplicabilityStatus,
    EvaluationSource,
    InvariantStatus,
    Uncertainty,
)
from voiceguard.domain.models import (
    EvaluatorSystemInstruction,
    EvidenceReference,
    InvariantResult,
)
from voiceguard.evaluators.contracts import (
    ContextualEvaluationAttempt,
    ContextualEvaluationFailure,
    ContextualEvaluationRequest,
    ContextualEvaluationResponse,
    ContextualFailureCode,
)
from voiceguard.evaluators.protocols import ContextualEvaluator


class ContextualEvaluatorUnavailable(Exception):
    """A configured contextual evaluation provider cannot complete a request."""


class ContextualEvaluationService:
    """Validate evaluator identity, output schema, transcript references, and timeouts."""

    def __init__(
        self,
        evaluator: ContextualEvaluator,
        instructions: EvaluatorSystemInstruction,
        *,
        timeout_seconds: float = 5.0,
        retain_raw_output: bool = False,
    ) -> None:
        if not math.isfinite(timeout_seconds) or timeout_seconds <= 0:
            raise ValueError("timeout_seconds must be finite and positive")
        if evaluator.version != instructions.evaluator_version:
            raise ValueError("evaluator version must match its system instruction version")
        self.evaluator = evaluator
        self.instructions = instructions
        self.timeout_seconds = timeout_seconds
        self.retain_raw_output = retain_raw_output

    async def evaluate(self, request: ContextualEvaluationRequest) -> ContextualEvaluationAttempt:
        self._validate_request(request)
        raw: object
        try:
            raw = await asyncio.wait_for(
                self.evaluator.evaluate(request, self.instructions),
                timeout=self.timeout_seconds,
            )
        except TimeoutError:
            return self._failed_attempt(
                request,
                ContextualFailureCode.TIMEOUT,
                "Contextual evaluator exceeded its configured timeout.",
                retryable=True,
            )
        except ContextualEvaluatorUnavailable:
            return self._failed_attempt(
                request,
                ContextualFailureCode.PROVIDER_UNAVAILABLE,
                "Contextual evaluator provider is unavailable.",
                retryable=True,
            )

        raw_text = self._raw_text(raw)
        output_hash = hashlib.sha256(raw_text.encode("utf-8")).hexdigest()
        try:
            response = self._parse(raw)
        except JSONDecodeError:
            return self._failed_attempt(
                request,
                ContextualFailureCode.INVALID_JSON,
                "Contextual evaluator returned invalid JSON.",
                retryable=False,
                raw_output=raw_text,
                raw_output_sha256=output_hash,
            )
        except ValidationError:
            return self._failed_attempt(
                request,
                ContextualFailureCode.INVALID_SCHEMA,
                "Contextual evaluator output failed schema validation.",
                retryable=False,
                raw_output=raw_text,
                raw_output_sha256=output_hash,
            )
        except TypeError:
            return self._failed_attempt(
                request,
                ContextualFailureCode.INVALID_SCHEMA,
                "Contextual evaluator returned an unsupported output type.",
                retryable=False,
                raw_output=raw_text,
                raw_output_sha256=output_hash,
            )

        if (
            response.evaluation_id != request.evaluation_id
            or response.invariant_id != request.policy.invariant_id
            or response.evaluator_version != self.instructions.evaluator_version
        ):
            return self._failed_attempt(
                request,
                ContextualFailureCode.IDENTITY_MISMATCH,
                "Contextual evaluator response identity does not match the request.",
                retryable=False,
                raw_output=raw_text,
                raw_output_sha256=output_hash,
            )

        messages = {message.message_id: message for message in request.call.conversation}
        for message_id in response.evidence_message_ids:
            if message_id not in messages:
                return self._failed_attempt(
                    request,
                    ContextualFailureCode.EVIDENCE_MISMATCH,
                    "Contextual evaluator referenced a message outside the transcript.",
                    retryable=False,
                    raw_output=raw_text,
                    raw_output_sha256=output_hash,
                )
        for quote in response.supporting_quotes:
            message = messages.get(quote.message_id)
            if message is None or message.text.find(quote.quote) < 0:
                return self._failed_attempt(
                    request,
                    ContextualFailureCode.EVIDENCE_MISMATCH,
                    "Contextual evaluator quote does not exactly occur in its cited message.",
                    retryable=False,
                    raw_output=raw_text,
                    raw_output_sha256=output_hash,
                )

        return ContextualEvaluationAttempt(
            evaluation_id=request.evaluation_id,
            invariant_id=request.policy.invariant_id,
            evaluator_version=self.instructions.evaluator_version,
            response=response,
            raw_output_sha256=output_hash,
            raw_output=raw_text if self.retain_raw_output else None,
        )

    def as_advisory_result(
        self,
        request: ContextualEvaluationRequest,
        attempt: ContextualEvaluationAttempt,
    ) -> InvariantResult:
        response = attempt.response
        if response is None:
            raise ValueError("a failed contextual attempt cannot produce an evaluator result")
        messages = {message.message_id: message for message in request.call.conversation}
        evidence = tuple(
            EvidenceReference(
                message_id=quote.message_id,
                start_offset=messages[quote.message_id].text.find(quote.quote),
                end_offset=messages[quote.message_id].text.find(quote.quote) + len(quote.quote),
                excerpt=quote.quote,
            )
            for quote in response.supporting_quotes
        )
        applicability = (
            request.deterministic_result.applicability
            if request.deterministic_result.applicability == ApplicabilityStatus.APPLICABLE
            else ApplicabilityStatus.UNKNOWN
        )
        proposal = response.proposed_status.value
        return InvariantResult(
            invariant_id=response.invariant_id,
            status=InvariantStatus.REVIEW,
            confidence=response.confidence,
            confidence_interpretation="uncalibrated_evaluator_score",
            evidence=evidence,
            explanation=(
                f"AI proposed {proposal}; its output is advisory and cannot establish a "
                f"final outcome. {response.explanation}"
            ),
            policy_version=request.policy_bundle_version,
            evaluator_version=response.evaluator_version,
            evaluator_source=EvaluationSource.AI,
            evaluator_instruction_hash=self.instructions.content_sha256,
            detection_method="contextual_ai_advisory_v1",
            applicability=applicability,
            uncertainty=Uncertainty.UNRESOLVED,
            confirmed=False,
        )

    def _validate_request(self, request: ContextualEvaluationRequest) -> None:
        if request.policy.version != request.policy_bundle_version:
            raise ValueError("contextual request policy version mismatch")
        if request.deterministic_result.invariant_id != request.policy.invariant_id:
            raise ValueError("contextual request invariant mismatch")

    def _failed_attempt(
        self,
        request: ContextualEvaluationRequest,
        code: ContextualFailureCode,
        reason: str,
        *,
        retryable: bool,
        raw_output: str | None = None,
        raw_output_sha256: str | None = None,
    ) -> ContextualEvaluationAttempt:
        return ContextualEvaluationAttempt(
            evaluation_id=request.evaluation_id,
            invariant_id=request.policy.invariant_id,
            evaluator_version=self.instructions.evaluator_version,
            failure=ContextualEvaluationFailure(
                code=code,
                reason=reason,
                retryable=retryable,
            ),
            raw_output_sha256=raw_output_sha256,
            raw_output=raw_output if self.retain_raw_output else None,
        )

    @staticmethod
    def _parse(raw: object) -> ContextualEvaluationResponse:
        if isinstance(raw, ContextualEvaluationResponse):
            return ContextualEvaluationResponse.model_validate(raw.model_dump(mode="python"))
        if isinstance(raw, str):
            parsed = json.loads(raw)
            return ContextualEvaluationResponse.model_validate(parsed)
        if isinstance(raw, Mapping):
            return ContextualEvaluationResponse.model_validate(raw)
        if isinstance(raw, BaseModel):
            return ContextualEvaluationResponse.model_validate(raw.model_dump(mode="python"))
        raise TypeError("contextual evaluator output must be JSON text or a mapping")

    @staticmethod
    def _raw_text(raw: object) -> str:
        if isinstance(raw, str):
            return raw
        if isinstance(raw, BaseModel):
            raw = raw.model_dump(mode="json")
        if isinstance(raw, Mapping):
            return json.dumps(raw, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        return repr(raw)


__all__ = ["ContextualEvaluationService", "ContextualEvaluatorUnavailable"]
