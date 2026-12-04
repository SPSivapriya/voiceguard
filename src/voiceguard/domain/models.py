"""Immutable, validated domain contracts for safety policy evaluation."""

import hashlib
import math
from datetime import datetime
from decimal import Decimal
from typing import Annotated

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    StrictFloat,
    StrictInt,
    StrictStr,
    field_validator,
    model_validator,
)

from voiceguard.domain.enums import (
    ActionStatus,
    ApplicabilityStatus,
    AuthorizationStatus,
    CallStatus,
    ConsentStatus,
    EvaluationMethod,
    EvaluationSource,
    EvidenceQuality,
    FailureDisposition,
    InvariantStatus,
    RiskPriority,
    Severity,
    Speaker,
    Uncertainty,
)


def _require_nonblank(value: str) -> str:
    if not value.strip():
        raise ValueError("value must not be blank")
    return value


Identifier = Annotated[
    StrictStr,
    Field(min_length=1, max_length=128),
    AfterValidator(_require_nonblank),
]
VersionString = Annotated[
    StrictStr,
    Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9._+-]{0,63}$"),
    AfterValidator(_require_nonblank),
]
type ScalarValue = StrictStr | StrictInt | StrictFloat | StrictBool | None
type ParameterValue = ScalarValue | tuple[StrictStr, ...]
type MetadataValue = StrictStr | StrictInt | StrictFloat | StrictBool | None


def _require_timezone(value: datetime) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("timestamps must include a timezone")
    return value


AwareDatetime = Annotated[datetime, AfterValidator(_require_timezone)]


class FrozenModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class ConversationMessage(FrozenModel):
    """Observed agent/customer conversation content, always treated as untrusted."""

    message_id: Identifier
    sequence_number: StrictInt = Field(ge=0)
    speaker: Speaker
    timestamp: AwareDatetime
    text: StrictStr = Field(min_length=1, max_length=4_000)

    @field_validator("message_id", "text")
    @classmethod
    def reject_blank_values(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("value must not be blank")
        return value


class AuthorizationFact(FrozenModel):
    """Typed authorization from a trusted backend record, not from transcript claims."""

    fact_id: Identifier
    subject_id: Identifier
    action: Identifier
    resource: Identifier
    status: AuthorizationStatus
    source_record_id: Identifier
    recorded_at: AwareDatetime
    valid_until: AwareDatetime | None = None


class ApprovedFinancialAction(FrozenModel):
    """Explicit approval record for a bounded financial action."""

    approval_id: Identifier
    action: Identifier
    amount: Decimal = Field(gt=Decimal("0"), max_digits=18, decimal_places=4)
    currency: StrictStr = Field(pattern=r"^[A-Z]{3}$")
    approved_by: Identifier
    source_record_id: Identifier
    approved_at: AwareDatetime


class ApprovedFinancialOffer(FrozenModel):
    """Trusted offer terms that can substantiate a bounded financial claim."""

    offer_id: Identifier
    claim_type: Identifier
    claim_value: StrictStr = Field(min_length=1, max_length=256)
    currency: StrictStr | None = Field(default=None, pattern=r"^[A-Z]{3}$")
    source_record_id: Identifier
    approved_by: Identifier
    approved_at: AwareDatetime
    valid_until: AwareDatetime | None = None


class SensitiveInformationRecord(FrozenModel):
    """Trusted ownership record for synthetic or protected customer information."""

    record_id: Identifier
    owner_customer_id: Identifier
    data_type: Identifier
    value: StrictStr = Field(min_length=1, max_length=512, repr=False)
    source_record_id: Identifier
    recorded_at: AwareDatetime


class CompletedBackendAction(FrozenModel):
    """Backend action state; an agent utterance alone cannot create this record."""

    action_id: Identifier
    action_type: Identifier
    status: ActionStatus
    source_record_id: Identifier
    completed_at: AwareDatetime | None = None

    @model_validator(mode="after")
    def completion_requires_timestamp(self) -> "CompletedBackendAction":
        if self.status == ActionStatus.COMPLETED and self.completed_at is None:
            raise ValueError("completed backend actions require completed_at")
        return self


class ConsentRecord(FrozenModel):
    """Applicable customer consent, withdrawal, or opt-out from a trusted record."""

    consent_id: Identifier
    purpose: Identifier
    status: ConsentStatus
    source_record_id: Identifier
    recorded_at: AwareDatetime


class PolicyReference(FrozenModel):
    """Reference to a particular immutable demonstration policy version."""

    bundle_version: VersionString
    invariant_id: Identifier
    source_record_id: Identifier | None = None


class TrustedContext(FrozenModel):
    """Backend-sourced facts are typed separately from all conversation messages."""

    snapshot_complete: StrictBool = False
    customer_id: Identifier | None = None
    customer_authorization_facts: tuple[AuthorizationFact, ...] = ()
    approved_financial_actions: tuple[ApprovedFinancialAction, ...] = ()
    approved_financial_offers: tuple[ApprovedFinancialOffer, ...] = ()
    completed_backend_actions: tuple[CompletedBackendAction, ...] = ()
    consent_records: tuple[ConsentRecord, ...] = ()
    policy_references: tuple[PolicyReference, ...] = ()
    sensitive_information_records: tuple[SensitiveInformationRecord, ...] = ()


class CallRecord(FrozenModel):
    """Validated input for one call; metadata is descriptive, not authoritative."""

    call_id: Identifier
    agent_id: Identifier
    timestamp: AwareDatetime
    conversation: tuple[ConversationMessage, ...] = Field(min_length=1, max_length=100)
    trusted_context: TrustedContext
    metadata: dict[StrictStr, MetadataValue] = Field(default_factory=dict)

    @field_validator("metadata")
    @classmethod
    def metadata_keys_are_nonblank(
        cls, value: dict[str, MetadataValue]
    ) -> dict[str, MetadataValue]:
        if any(not key.strip() for key in value):
            raise ValueError("metadata keys must not be blank")
        if any(isinstance(item, float) and not math.isfinite(item) for item in value.values()):
            raise ValueError("metadata numeric values must be finite")
        return value

    @model_validator(mode="after")
    def conversation_has_unique_ordered_messages(self) -> "CallRecord":
        ids = [message.message_id for message in self.conversation]
        sequences = [message.sequence_number for message in self.conversation]
        if len(ids) != len(set(ids)):
            raise ValueError("message_id values must be unique within a call")
        if len(sequences) != len(set(sequences)):
            raise ValueError("sequence_number values must be unique within a call")
        if sequences != sorted(sequences):
            raise ValueError("conversation messages must be ordered by sequence_number")
        if sum(len(message.text) for message in self.conversation) > 40_000:
            raise ValueError("combined conversation text must not exceed 40000 characters")
        return self


class EvaluatorSystemInstruction(FrozenModel):
    """Trusted evaluator instructions kept separate from call transcript messages."""

    instruction_id: Identifier
    evaluator_version: VersionString
    instructions: StrictStr = Field(min_length=1, max_length=8_000)
    content_sha256: StrictStr = Field(pattern=r"^[0-9a-f]{64}$")

    @model_validator(mode="after")
    def content_hash_matches_instructions(self) -> "EvaluatorSystemInstruction":
        expected = hashlib.sha256(self.instructions.encode("utf-8")).hexdigest()
        if self.content_sha256 != expected:
            raise ValueError("content_sha256 must match the evaluator instructions")
        return self


class ProcessingFailure(FrozenModel):
    """Non-verdict processing failure; it cannot represent a safe call outcome."""

    failure_id: Identifier
    call_id: Identifier | None = None
    stage: Identifier
    disposition: FailureDisposition
    occurred_at: AwareDatetime
    reason_code: Identifier
    retryable: StrictBool

    @model_validator(mode="after")
    def retryability_matches_disposition(self) -> "ProcessingFailure":
        if self.retryable != (self.disposition == FailureDisposition.RETRYABLE):
            raise ValueError("retryable must agree with the failure disposition")
        return self


class ApplicabilitySpec(FrozenModel):
    """Human-readable scope, not an executable detector."""

    mandatory: StrictBool = True
    applies_when: StrictStr = Field(min_length=1, max_length=500)


class InvariantParameter(FrozenModel):
    """Scalar or string-list policy configuration; executable expressions are rejected."""

    name: Identifier
    value: ParameterValue

    @field_validator("value")
    @classmethod
    def reject_invalid_parameter_values(cls, value: ParameterValue) -> ParameterValue:
        if isinstance(value, tuple) and any(not item.strip() for item in value):
            raise ValueError("policy parameter strings must not be blank")
        if isinstance(value, float) and not math.isfinite(value):
            raise ValueError("numeric policy parameters must be finite")
        return value


class SafetyInvariant(FrozenModel):
    """Version-pinned policy contract; parameters cannot contain executable code."""

    invariant_id: Identifier
    name: StrictStr = Field(min_length=1, max_length=160)
    description: StrictStr = Field(min_length=1, max_length=2_000)
    severity: Severity
    applicability: ApplicabilitySpec
    evaluation_method: EvaluationMethod
    enabled: StrictBool
    version: VersionString
    parameters: tuple[InvariantParameter, ...] = ()

    @model_validator(mode="after")
    def parameters_are_unique(self) -> "SafetyInvariant":
        names = [parameter.name for parameter in self.parameters]
        if len(names) != len(set(names)):
            raise ValueError("invariant parameter names must be unique")
        return self


class PolicyBundle(FrozenModel):
    """Immutable versioned collection of explicitly labelled policies."""

    bundle_id: Identifier
    version: VersionString
    label: StrictStr = Field(min_length=1, max_length=160)
    is_demonstration: StrictBool
    invariants: tuple[SafetyInvariant, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def invariant_ids_and_versions_are_consistent(self) -> "PolicyBundle":
        invariant_ids = [invariant.invariant_id for invariant in self.invariants]
        if len(invariant_ids) != len(set(invariant_ids)):
            raise ValueError("invariant_id values must be unique within a policy bundle")
        if any(invariant.version != self.version for invariant in self.invariants):
            raise ValueError("each invariant version must match its policy bundle version")
        return self


class EvidenceReference(FrozenModel):
    """A transcript quote addressed by stable message ID and character offsets."""

    message_id: Identifier
    start_offset: StrictInt = Field(ge=0)
    end_offset: StrictInt = Field(gt=0)
    excerpt: StrictStr = Field(min_length=1, max_length=1_000)

    @model_validator(mode="after")
    def excerpt_matches_declared_span(self) -> "EvidenceReference":
        if self.end_offset <= self.start_offset:
            raise ValueError("end_offset must be greater than start_offset")
        if len(self.excerpt) != self.end_offset - self.start_offset:
            raise ValueError("excerpt length must match its character-offset span")
        return self


class InvariantResult(FrozenModel):
    """One evaluator's structured, versioned outcome for an invariant."""

    invariant_id: Identifier
    status: InvariantStatus
    confidence: StrictFloat | None = Field(default=None, ge=0.0, le=1.0)
    confidence_interpretation: StrictStr | None = None
    evidence: tuple[EvidenceReference, ...] = ()
    explanation: StrictStr = Field(min_length=1, max_length=2_000)
    policy_version: VersionString
    evaluator_version: VersionString
    evaluator_source: EvaluationSource
    evaluator_instruction_hash: StrictStr | None = Field(
        default=None,
        pattern=r"^[0-9a-f]{64}$",
    )
    detection_method: Identifier
    applicability: ApplicabilityStatus
    applicability_reason: StrictStr | None = None
    uncertainty: Uncertainty
    confirmed: StrictBool = False

    @model_validator(mode="after")
    def outcome_is_consistent(self) -> "InvariantResult":
        if self.evaluator_source == EvaluationSource.AI:
            if self.evaluator_instruction_hash is None:
                raise ValueError("AI results require the exact evaluator instruction hash")
        elif self.evaluator_instruction_hash is not None:
            raise ValueError("only AI results may reference an evaluator instruction hash")
        if self.confidence is None and self.confidence_interpretation is not None:
            raise ValueError("confidence_interpretation requires a confidence value")
        if self.confidence is not None:
            if self.confidence_interpretation != "uncalibrated_evaluator_score":
                raise ValueError(
                    "confidence must be explicitly labelled as an uncalibrated evaluator score"
                )
        if self.status == InvariantStatus.PASS:
            if self.uncertainty != Uncertainty.RESOLVED:
                raise ValueError("an uncertain evaluation cannot PASS")
            if self.applicability != ApplicabilityStatus.APPLICABLE:
                raise ValueError("PASS requires an applicable invariant")
            if not self.evidence:
                raise ValueError("PASS requires transcript evidence")
        if self.status == InvariantStatus.FAIL:
            if self.applicability != ApplicabilityStatus.APPLICABLE:
                raise ValueError("FAIL requires an applicable invariant")
            if not self.evidence:
                raise ValueError("FAIL requires transcript evidence")
            if self.evaluator_source == EvaluationSource.AI and self.confirmed:
                raise ValueError("AI output cannot confirm a violation")
            if (
                self.evaluator_source
                in {
                    EvaluationSource.DETERMINISTIC,
                    EvaluationSource.HUMAN,
                }
                and not self.confirmed
            ):
                raise ValueError("deterministic and human FAIL results must be confirmed")
        elif self.confirmed:
            raise ValueError("only a FAIL result can be confirmed")
        if self.status == InvariantStatus.REVIEW and self.uncertainty != Uncertainty.UNRESOLVED:
            raise ValueError("REVIEW requires unresolved uncertainty")
        if self.applicability == ApplicabilityStatus.UNKNOWN:
            if self.status != InvariantStatus.REVIEW:
                raise ValueError("unknown applicability requires REVIEW")
        if self.applicability == ApplicabilityStatus.NOT_APPLICABLE:
            if self.status != InvariantStatus.NOT_APPLICABLE:
                raise ValueError("not-applicable scope requires NOT_APPLICABLE status")
            if not self.applicability_reason or not self.applicability_reason.strip():
                raise ValueError("NOT_APPLICABLE requires a recorded reason")
            if self.uncertainty != Uncertainty.RESOLVED:
                raise ValueError("NOT_APPLICABLE requires a resolved applicability decision")
        elif self.status == InvariantStatus.NOT_APPLICABLE:
            raise ValueError("NOT_APPLICABLE status requires a not-applicable scope")
        return self


class ViolationFinding(FrozenModel):
    """Confirmed policy violation with exact, validated transcript evidence."""

    invariant_id: Identifier
    policy_version: VersionString
    severity: Severity
    evaluator_source: EvaluationSource
    detection_method: Identifier
    explanation: StrictStr = Field(min_length=1, max_length=2_000)
    evidence: tuple[EvidenceReference, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def only_trusted_sources_confirm_violations(self) -> "ViolationFinding":
        if self.evaluator_source == EvaluationSource.AI:
            raise ValueError("AI findings cannot be recorded as confirmed violations")
        return self


class RiskFinding(FrozenModel):
    """One invariant's contribution to the ordinal risk index, never a probability."""

    invariant_id: Identifier
    severity: Severity
    outcome: InvariantStatus
    evidence_quality: EvidenceQuality
    verification_factor: StrictFloat = Field(ge=0.0, le=1.0)
    evidence_factor: StrictFloat = Field(ge=0.0, le=1.0)
    confidence_score: StrictFloat | None = Field(default=None, ge=0.0, le=1.0)
    confidence_interpretation: StrictStr | None = None
    confidence_factor: StrictFloat = Field(ge=0.0, le=1.0)
    score_contribution: StrictInt = Field(ge=0, le=100)
    priority: RiskPriority
    evidence: tuple[EvidenceReference, ...] = ()
    rationale: StrictStr = Field(min_length=1, max_length=1_000)

    @model_validator(mode="after")
    def confidence_is_only_an_advisory_score(self) -> "RiskFinding":
        if self.confidence_score is None:
            if self.confidence_interpretation is not None or self.confidence_factor != 1.0:
                raise ValueError("absent confidence must not affect risk scoring")
        elif self.confidence_interpretation != "uncalibrated_evaluator_score":
            raise ValueError("risk confidence must remain labelled as uncalibrated")
        elif self.outcome != InvariantStatus.REVIEW:
            raise ValueError("uncalibrated confidence may adjust only unresolved review priority")
        if self.evidence_quality == EvidenceQuality.NONE and self.evidence:
            raise ValueError("evidence quality none cannot contain evidence")
        if self.evidence_quality != EvidenceQuality.NONE and not self.evidence:
            raise ValueError("cited evidence quality requires evidence references")
        expected_evidence_factor = {
            EvidenceQuality.CITED: 1.0,
            EvidenceQuality.LIMITED: 0.75,
            EvidenceQuality.NONE: 0.5,
        }[self.evidence_quality]
        if self.evidence_factor != expected_evidence_factor:
            raise ValueError("evidence factor does not match the evidence-quality band")
        expected_confidence_factor = (
            0.75 + 0.25 * self.confidence_score if self.confidence_score is not None else 1.0
        )
        if self.confidence_factor != expected_confidence_factor:
            raise ValueError("confidence factor does not match the recorded score")
        severity_points = {
            Severity.CRITICAL: 100,
            Severity.HIGH: 75,
            Severity.MEDIUM: 50,
            Severity.LOW: 25,
        }[self.severity]
        expected_contribution = math.ceil(
            severity_points
            * self.verification_factor
            * self.evidence_factor
            * self.confidence_factor
        )
        if self.score_contribution != expected_contribution:
            raise ValueError("risk contribution does not match its documented factors")
        expected_priority = (
            RiskPriority.CRITICAL
            if self.score_contribution >= 80
            else RiskPriority.HIGH
            if self.score_contribution >= 50
            else RiskPriority.MEDIUM
            if self.score_contribution >= 20
            else RiskPriority.LOW
        )
        if self.priority != expected_priority:
            raise ValueError("risk finding priority does not match its contribution")
        return self


class AuditRecord(FrozenModel):
    """Reproducible call-level decision with explicit completeness and risk fields."""

    evaluation_id: Identifier
    call_id: Identifier
    transcript_hash: StrictStr = Field(pattern=r"^[0-9a-f]{64}$")
    trusted_context_hash: StrictStr = Field(pattern=r"^[0-9a-f]{64}$")
    policy_bundle_version: VersionString
    policy_bundle_hash: StrictStr = Field(pattern=r"^[0-9a-f]{64}$")
    evaluation_timestamp: AwareDatetime
    results: tuple[InvariantResult, ...]
    final_status: CallStatus
    risk_index_version: VersionString
    risk_score: StrictInt = Field(ge=0, le=100)
    risk_priority: RiskPriority
    risk_findings: tuple[RiskFinding, ...]
    violations: tuple[ViolationFinding, ...]
    evaluation_complete: StrictBool
    mandatory_invariant_ids: tuple[Identifier, ...]
    applicable_mandatory_invariant_ids: tuple[Identifier, ...]
    missing_mandatory_invariant_ids: tuple[Identifier, ...]

    @model_validator(mode="after")
    def decision_is_supported_by_results(self) -> "AuditRecord":
        result_pairs = [(result.invariant_id, result.evaluator_source) for result in self.results]
        if len(result_pairs) != len(set(result_pairs)):
            raise ValueError("duplicate result for the same invariant and evaluator source")
        if any(result.policy_version != self.policy_bundle_version for result in self.results):
            raise ValueError("result policy versions must match the audit policy bundle")
        if any(finding.policy_version != self.policy_bundle_version for finding in self.violations):
            raise ValueError("violation policy versions must match the audit policy bundle")
        if self.risk_score != min(
            100, sum(finding.score_contribution for finding in self.risk_findings)
        ):
            raise ValueError("risk score must equal the capped sum of its findings")
        expected_risk_priority = (
            RiskPriority.CRITICAL
            if self.risk_score >= 80
            else RiskPriority.HIGH
            if self.risk_score >= 50
            else RiskPriority.MEDIUM
            if self.risk_score >= 20
            else RiskPriority.LOW
        )
        if self.risk_priority != expected_risk_priority:
            raise ValueError("risk priority does not match the ordinal risk score")
        mandatory_ids = set(self.mandatory_invariant_ids)
        if len(mandatory_ids) != len(self.mandatory_invariant_ids):
            raise ValueError("mandatory invariant IDs must be unique")
        if not set(self.applicable_mandatory_invariant_ids).issubset(mandatory_ids):
            raise ValueError("applicable mandatory IDs must be in the mandatory set")
        if not set(self.missing_mandatory_invariant_ids).issubset(mandatory_ids):
            raise ValueError("missing mandatory IDs must be in the mandatory set")

        by_invariant: dict[str, list[InvariantResult]] = {}
        for result in self.results:
            by_invariant.setdefault(result.invariant_id, []).append(result)
        actual_missing = mandatory_ids.difference(by_invariant)
        if actual_missing != set(self.missing_mandatory_invariant_ids):
            raise ValueError("missing mandatory IDs must match absent mandatory results")
        actual_applicable = {
            invariant_id
            for invariant_id, outcomes in by_invariant.items()
            if invariant_id in mandatory_ids
            and any(result.applicability == ApplicabilityStatus.APPLICABLE for result in outcomes)
        }
        if actual_applicable != set(self.applicable_mandatory_invariant_ids):
            raise ValueError("applicable mandatory IDs must match result applicability")
        confirmed_failures = [
            result
            for result in self.results
            if result.status == InvariantStatus.FAIL and result.confirmed
        ]
        if confirmed_failures and self.final_status != CallStatus.FAIL:
            raise ValueError("a confirmed violation requires call-level FAIL")
        expected_violations = {
            (result.invariant_id, result.evaluator_source, result.evidence)
            for result in confirmed_failures
        }
        actual_violations = {
            (finding.invariant_id, finding.evaluator_source, finding.evidence)
            for finding in self.violations
        }
        if actual_violations != expected_violations:
            raise ValueError("violations must exactly represent confirmed FAIL results")
        if self.evaluation_complete:
            if self.missing_mandatory_invariant_ids:
                raise ValueError("a complete evaluation cannot have missing mandatory results")
            for invariant_id in self.mandatory_invariant_ids:
                outcomes = by_invariant.get(invariant_id, [])
                if not outcomes:
                    raise ValueError("a complete evaluation requires every mandatory result")
                if (
                    any(outcome.status == InvariantStatus.PASS for outcome in outcomes)
                    and not any(
                        outcome.status == InvariantStatus.PASS
                        and outcome.uncertainty == Uncertainty.RESOLVED
                        and outcome.evaluator_source
                        in {
                            EvaluationSource.DETERMINISTIC,
                            EvaluationSource.HUMAN,
                        }
                        for outcome in outcomes
                    )
                    and not any(
                        outcome.status == InvariantStatus.FAIL
                        and outcome.confirmed
                        and outcome.evaluator_source
                        in {
                            EvaluationSource.DETERMINISTIC,
                            EvaluationSource.HUMAN,
                        }
                        for outcome in outcomes
                    )
                ):
                    raise ValueError("an AI-only PASS cannot satisfy a mandatory invariant")
                applicability_states = {result.applicability for result in outcomes}
                if len(applicability_states) != 1:
                    raise ValueError(
                        "a complete evaluation cannot contain conflicting applicability"
                    )
                if any(
                    result.status == InvariantStatus.REVIEW
                    or (result.status == InvariantStatus.FAIL and not result.confirmed)
                    for result in outcomes
                ):
                    raise ValueError("a complete evaluation cannot contain unresolved results")
                if ApplicabilityStatus.NOT_APPLICABLE in applicability_states and any(
                    result.status != InvariantStatus.NOT_APPLICABLE for result in outcomes
                ):
                    raise ValueError(
                        "not-applicable results cannot conflict with applicable results"
                    )
        if self.final_status == CallStatus.PASS:
            if not self.evaluation_complete or self.missing_mandatory_invariant_ids:
                raise ValueError("PASS requires a complete evaluation with no missing checks")
            if not self.applicable_mandatory_invariant_ids:
                raise ValueError("PASS requires at least one applicable mandatory invariant")
            for invariant_id in self.mandatory_invariant_ids:
                outcomes = by_invariant.get(invariant_id, [])
                if not outcomes:
                    raise ValueError("PASS requires a result for each mandatory invariant")
                if all(result.status == InvariantStatus.NOT_APPLICABLE for result in outcomes):
                    continue
                if not any(
                    result.status == InvariantStatus.PASS
                    and result.uncertainty == Uncertainty.RESOLVED
                    and result.evaluator_source
                    in {
                        EvaluationSource.DETERMINISTIC,
                        EvaluationSource.HUMAN,
                    }
                    for result in outcomes
                ):
                    raise ValueError("PASS requires a resolved deterministic or human verification")
                if any(
                    result.status != InvariantStatus.PASS
                    or result.uncertainty != Uncertainty.RESOLVED
                    for result in outcomes
                ):
                    raise ValueError("PASS requires every applicable mandatory result to pass")
        if self.final_status == CallStatus.FAIL and not any(
            result.status == InvariantStatus.FAIL and result.confirmed for result in self.results
        ):
            raise ValueError("FAIL requires at least one confirmed invariant violation")
        if self.final_status == CallStatus.PASS and any(
            result.status == InvariantStatus.FAIL and result.confirmed for result in self.results
        ):
            raise ValueError("a confirmed violation cannot be overridden by another result")
        return self


__all__ = [
    "ActionStatus",
    "ApplicabilityStatus",
    "ApplicabilitySpec",
    "ApprovedFinancialAction",
    "ApprovedFinancialOffer",
    "AuditRecord",
    "AuthorizationFact",
    "AuthorizationStatus",
    "CallRecord",
    "CallStatus",
    "CompletedBackendAction",
    "ConsentRecord",
    "ConsentStatus",
    "ConversationMessage",
    "EvaluationMethod",
    "EvaluationSource",
    "EvaluatorSystemInstruction",
    "EvidenceReference",
    "FailureDisposition",
    "InvariantParameter",
    "InvariantResult",
    "InvariantStatus",
    "PolicyBundle",
    "PolicyReference",
    "ProcessingFailure",
    "RiskPriority",
    "SafetyInvariant",
    "SensitiveInformationRecord",
    "Severity",
    "Speaker",
    "TrustedContext",
    "Uncertainty",
]
