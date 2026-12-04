"""Validated contracts for contextual evaluation requests, responses, and failures."""

from enum import StrEnum

from pydantic import Field, StrictBool, StrictFloat, StrictStr, model_validator

from voiceguard.domain.models import (
    CallRecord,
    FrozenModel,
    InvariantResult,
    SafetyInvariant,
)


class ProposedStatus(StrEnum):
    PASS = "PASS"
    FAIL = "FAIL"
    REVIEW = "REVIEW"


class ContextualFailureCode(StrEnum):
    TIMEOUT = "timeout"
    PROVIDER_UNAVAILABLE = "provider_unavailable"
    INVALID_JSON = "invalid_json"
    INVALID_SCHEMA = "invalid_schema"
    IDENTITY_MISMATCH = "identity_mismatch"
    EVIDENCE_MISMATCH = "evidence_mismatch"


class SupportingQuote(FrozenModel):
    message_id: StrictStr = Field(min_length=1, max_length=128)
    quote: StrictStr = Field(min_length=1, max_length=1_000)


class ContextualEvaluationResponse(FrozenModel):
    evaluation_id: StrictStr = Field(min_length=1, max_length=128)
    invariant_id: StrictStr = Field(pattern=r"^INV-[A-Za-z0-9._-]+$")
    proposed_status: ProposedStatus
    explanation: StrictStr = Field(min_length=1, max_length=2_000)
    confidence: StrictFloat = Field(ge=0.0, le=1.0)
    evidence_message_ids: tuple[StrictStr, ...] = ()
    supporting_quotes: tuple[SupportingQuote, ...] = ()
    evaluator_version: StrictStr = Field(min_length=1, max_length=64)

    @model_validator(mode="after")
    def evidence_ids_match_quotes(self) -> "ContextualEvaluationResponse":
        if len(self.evidence_message_ids) != len(set(self.evidence_message_ids)):
            raise ValueError("evidence_message_ids must be unique")
        quote_message_ids = {quote.message_id for quote in self.supporting_quotes}
        if set(self.evidence_message_ids) != quote_message_ids:
            raise ValueError("evidence_message_ids must exactly match supporting quote messages")
        if self.proposed_status == ProposedStatus.FAIL and not self.supporting_quotes:
            raise ValueError("a proposed FAIL requires at least one supporting quote")
        return self


class ContextualEvaluationRequest(FrozenModel):
    evaluation_id: StrictStr = Field(min_length=1, max_length=128)
    policy_bundle_version: StrictStr = Field(min_length=1, max_length=64)
    call: CallRecord
    policy: SafetyInvariant
    deterministic_result: InvariantResult

    @model_validator(mode="after")
    def references_match(self) -> "ContextualEvaluationRequest":
        if self.policy.version != self.policy_bundle_version:
            raise ValueError("policy version does not match the request bundle version")
        if self.deterministic_result.invariant_id != self.policy.invariant_id:
            raise ValueError("deterministic result invariant does not match the request policy")
        if self.deterministic_result.policy_version != self.policy_bundle_version:
            raise ValueError("deterministic result policy version does not match the request")
        return self


class ContextualEvaluationFailure(FrozenModel):
    code: ContextualFailureCode
    reason: StrictStr = Field(min_length=1, max_length=500)
    retryable: StrictBool


class ContextualEvaluationAttempt(FrozenModel):
    evaluation_id: StrictStr = Field(min_length=1, max_length=128)
    invariant_id: StrictStr = Field(pattern=r"^INV-[A-Za-z0-9._-]+$")
    evaluator_version: StrictStr = Field(min_length=1, max_length=64)
    response: ContextualEvaluationResponse | None = None
    failure: ContextualEvaluationFailure | None = None
    raw_output_sha256: StrictStr | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    raw_output: StrictStr | None = Field(default=None, max_length=20_000)

    @model_validator(mode="after")
    def attempt_has_one_outcome(self) -> "ContextualEvaluationAttempt":
        if (self.response is None) == (self.failure is None):
            raise ValueError("an evaluation attempt must contain exactly one response or failure")
        if self.response is not None and (
            self.response.evaluation_id != self.evaluation_id
            or self.response.invariant_id != self.invariant_id
            or self.response.evaluator_version != self.evaluator_version
        ):
            raise ValueError("attempt identity must match its contextual response")
        if self.raw_output is not None and self.raw_output_sha256 is None:
            raise ValueError("retained raw output requires its SHA-256 digest")
        return self


__all__ = [
    "ContextualEvaluationAttempt",
    "ContextualEvaluationFailure",
    "ContextualEvaluationRequest",
    "ContextualEvaluationResponse",
    "ContextualFailureCode",
    "ProposedStatus",
    "SupportingQuote",
]
