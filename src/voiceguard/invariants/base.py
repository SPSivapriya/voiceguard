"""Shared contracts and fail-closed result construction for deterministic checks."""

from abc import ABC, abstractmethod

from voiceguard.domain.enums import (
    ApplicabilityStatus,
    EvaluationSource,
    InvariantStatus,
    Uncertainty,
)
from voiceguard.domain.models import (
    CallRecord,
    EvidenceReference,
    InvariantResult,
    SafetyInvariant,
    TrustedContext,
)

DETERMINISTIC_EVALUATOR_VERSION = "deterministic-rules-v1.1.0"


class DeterministicInvariant(ABC):
    """One policy-bound invariant implementation with a stable public interface."""

    invariant_id: str
    detection_method: str

    def __init__(self, policy: SafetyInvariant) -> None:
        if policy.invariant_id != self.invariant_id:
            raise ValueError(
                f"{type(self).__name__} cannot evaluate policy {policy.invariant_id!r}"
            )
        self.policy = policy
        self.parameters = {parameter.name: parameter.value for parameter in policy.parameters}

    def evaluate(
        self,
        call: CallRecord,
        trusted_context: TrustedContext,
        policy_version: str,
    ) -> InvariantResult:
        """Validate all trust boundaries before running the invariant implementation."""
        checked_call = CallRecord.model_validate(call.model_dump(mode="python"))
        checked_context = TrustedContext.model_validate(trusted_context.model_dump(mode="python"))
        return self._evaluate_validated(checked_call, checked_context, policy_version)

    def _evaluate_validated(
        self,
        checked_call: CallRecord,
        checked_context: TrustedContext,
        policy_version: str,
    ) -> InvariantResult:
        if checked_context != checked_call.trusted_context:
            raise ValueError("trusted_context must match the validated call snapshot")
        if policy_version != self.policy.version:
            raise ValueError("policy_version does not match the loaded invariant version")
        return self._evaluate(checked_call, checked_context)

    def text_parameters(self, name: str) -> tuple[str, ...]:
        if name not in self.parameters:
            raise ValueError(f"{self.invariant_id} policy is missing required parameter {name!r}")
        value = self.parameters[name]
        if not isinstance(value, tuple) or any(not isinstance(item, str) for item in value):
            raise ValueError(f"{self.invariant_id} policy parameter {name!r} must be a string list")
        return value

    def result(
        self,
        status: InvariantStatus,
        explanation: str,
        *,
        evidence: tuple[EvidenceReference, ...] = (),
        applicability: ApplicabilityStatus = ApplicabilityStatus.APPLICABLE,
        applicability_reason: str | None = None,
    ) -> InvariantResult:
        if status == InvariantStatus.NOT_APPLICABLE:
            applicability = ApplicabilityStatus.NOT_APPLICABLE
            applicability_reason = applicability_reason or explanation
        uncertainty = (
            Uncertainty.UNRESOLVED if status == InvariantStatus.REVIEW else Uncertainty.RESOLVED
        )
        return InvariantResult(
            invariant_id=self.invariant_id,
            status=status,
            evidence=evidence,
            explanation=explanation,
            policy_version=self.policy.version,
            evaluator_version=DETERMINISTIC_EVALUATOR_VERSION,
            evaluator_source=EvaluationSource.DETERMINISTIC,
            detection_method=self.detection_method,
            applicability=applicability,
            applicability_reason=applicability_reason,
            uncertainty=uncertainty,
            confirmed=status == InvariantStatus.FAIL,
        )

    @abstractmethod
    def _evaluate(self, call: CallRecord, trusted_context: TrustedContext) -> InvariantResult:
        """Run the invariant implementation against validated inputs."""
