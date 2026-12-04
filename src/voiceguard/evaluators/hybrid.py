"""Hybrid deterministic-first evaluator with advisory contextual review."""

import hashlib
import json
from datetime import datetime

from voiceguard.domain.enums import (
    ApplicabilityStatus,
    EvaluationSource,
    InvariantStatus,
    Uncertainty,
)
from voiceguard.domain.models import (
    AuditRecord,
    CallRecord,
    EvaluatorSystemInstruction,
    EvidenceReference,
    FrozenModel,
    InvariantResult,
    PolicyBundle,
)
from voiceguard.evaluators.baseline import DeterministicContextualBaseline
from voiceguard.evaluators.contracts import (
    ContextualEvaluationAttempt,
    ContextualEvaluationRequest,
    ContextualEvaluationResponse,
    ProposedStatus,
)
from voiceguard.evaluators.protocols import ContextualEvaluator, create_evaluator_instructions
from voiceguard.evaluators.service import ContextualEvaluationService
from voiceguard.invariants.base import DETERMINISTIC_EVALUATOR_VERSION
from voiceguard.invariants.registry import InvariantRegistry
from voiceguard.orchestration.aggregation import AGGREGATION_VERSION, aggregate_results
from voiceguard.policies.registry import policy_bundle_digest
from voiceguard.risk.scoring import RISK_INDEX_VERSION


class HybridEvaluation(FrozenModel):
    """Audit record plus evaluator-level trace for a single call."""

    audit: AuditRecord
    deterministic_results: tuple[InvariantResult, ...]
    contextual_attempts: tuple[ContextualEvaluationAttempt, ...]


class HybridEvaluator:
    """Run deterministic checks first, then use context only to retain or raise review."""

    version = "voiceguard-hybrid-v1.0.0"

    def __init__(
        self,
        policy_bundle: PolicyBundle,
        *,
        contextual_evaluator: ContextualEvaluator | None = None,
        evaluator_instructions: EvaluatorSystemInstruction | None = None,
        timeout_seconds: float = 5.0,
        retain_raw_output: bool = False,
    ) -> None:
        self.policy_bundle = PolicyBundle.model_validate(policy_bundle.model_dump(mode="python"))
        self.registry = InvariantRegistry(self.policy_bundle)
        self.baseline = DeterministicContextualBaseline()
        self.baseline_service = ContextualEvaluationService(
            self.baseline,
            create_evaluator_instructions(self.baseline.version),
            timeout_seconds=timeout_seconds,
        )
        self.contextual_service = None
        self.timeout_seconds = timeout_seconds
        if contextual_evaluator is not None:
            instructions = evaluator_instructions or create_evaluator_instructions(
                contextual_evaluator.version
            )
            self.contextual_service = ContextualEvaluationService(
                contextual_evaluator,
                instructions,
                timeout_seconds=timeout_seconds,
                retain_raw_output=retain_raw_output,
            )
        self._policy_bundle_hash = policy_bundle_digest(self.policy_bundle)
        self._configuration_manifest = self._build_configuration_manifest()
        self._configuration_digest = hashlib.sha256(
            json.dumps(
                self._configuration_manifest,
                ensure_ascii=False,
                sort_keys=True,
                separators=(",", ":"),
            ).encode("utf-8")
        ).hexdigest()

    def _build_configuration_manifest(self) -> dict[str, object]:
        contextual: dict[str, object] | None = None
        if self.contextual_service is not None:
            evaluator = self.contextual_service.evaluator
            provider = getattr(evaluator, "provider", None)
            contextual = {
                "evaluator_class": f"{type(evaluator).__module__}.{type(evaluator).__qualname__}",
                "evaluator_version": evaluator.version,
                "instruction_sha256": self.contextual_service.instructions.content_sha256,
                "provider_class": (
                    f"{type(provider).__module__}.{type(provider).__qualname__}"
                    if provider is not None
                    else None
                ),
                "provider_model": getattr(provider, "model", None),
                "provider_timeout_seconds": getattr(provider, "timeout_seconds", None),
            }
        return {
            "hybrid_version": self.version,
            "policy_bundle_version": self.policy_bundle.version,
            "policy_bundle_sha256": self._policy_bundle_hash,
            "baseline_evaluator_version": self.baseline.version,
            "deterministic_evaluator_version": DETERMINISTIC_EVALUATOR_VERSION,
            "aggregation_version": AGGREGATION_VERSION,
            "risk_index_version": RISK_INDEX_VERSION,
            "contextual": contextual,
            "timeout_seconds": self.timeout_seconds,
        }

    @property
    def configuration_manifest(self) -> dict[str, object]:
        return dict(self._configuration_manifest)

    @property
    def configuration_digest(self) -> str:
        return self._configuration_digest

    async def evaluate(
        self,
        call: CallRecord,
        *,
        evaluation_id: str,
        evaluation_timestamp: datetime,
    ) -> HybridEvaluation:
        deterministic_results = self.registry.evaluate_all(
            call,
            call.trusted_context,
            self.policy_bundle.version,
        )
        policy_by_id = {policy.invariant_id: policy for policy in self.policy_bundle.invariants}
        final_results = list(deterministic_results)
        attempts: list[ContextualEvaluationAttempt] = []

        for index, deterministic_result in enumerate(deterministic_results):
            if (
                deterministic_result.status == InvariantStatus.FAIL
                and deterministic_result.confirmed
            ):
                continue
            policy = policy_by_id[deterministic_result.invariant_id]
            request = ContextualEvaluationRequest(
                evaluation_id=evaluation_id,
                policy_bundle_version=self.policy_bundle.version,
                call=call,
                policy=policy,
                deterministic_result=deterministic_result,
            )
            baseline_attempt = await self.baseline_service.evaluate(request)
            attempts.append(baseline_attempt)
            baseline_response = baseline_attempt.response
            if baseline_response is None:
                raise RuntimeError("deterministic contextual baseline returned no response")
            baseline_requires_review = baseline_response.proposed_status == ProposedStatus.REVIEW
            if baseline_requires_review:
                final_results[index] = self._baseline_review_result(
                    request,
                    deterministic_result,
                    baseline_response,
                )

            if self.contextual_service is None or not (
                deterministic_result.status == InvariantStatus.REVIEW or baseline_requires_review
            ):
                continue

            contextual_attempt = await self.contextual_service.evaluate(request)
            attempts.append(contextual_attempt)
            if contextual_attempt.response is not None:
                final_results.append(
                    self.contextual_service.as_advisory_result(request, contextual_attempt)
                )

        instructions = (
            self.contextual_service.instructions
            if self.contextual_service is not None
            and any(result.evaluator_source == EvaluationSource.AI for result in final_results)
            else None
        )
        audit = aggregate_results(
            call=call,
            policy_bundle=self.policy_bundle,
            results=final_results,
            evaluation_id=evaluation_id,
            evaluation_timestamp=evaluation_timestamp,
            evaluator_instructions=instructions,
        )
        return HybridEvaluation(
            audit=audit,
            deterministic_results=deterministic_results,
            contextual_attempts=tuple(attempts),
        )

    @staticmethod
    def _baseline_review_result(
        request: ContextualEvaluationRequest,
        deterministic_result: InvariantResult,
        response: ContextualEvaluationResponse,
    ) -> InvariantResult:
        messages = {message.message_id: message for message in request.call.conversation}
        baseline_evidence = tuple(
            EvidenceReference(
                message_id=quote.message_id,
                start_offset=messages[quote.message_id].text.find(quote.quote),
                end_offset=messages[quote.message_id].text.find(quote.quote) + len(quote.quote),
                excerpt=quote.quote,
            )
            for quote in response.supporting_quotes
        )
        evidence = tuple(dict.fromkeys((*deterministic_result.evidence, *baseline_evidence)))
        applicability = (
            ApplicabilityStatus.APPLICABLE
            if deterministic_result.applicability == ApplicabilityStatus.APPLICABLE
            else ApplicabilityStatus.UNKNOWN
        )
        return InvariantResult(
            invariant_id=deterministic_result.invariant_id,
            status=InvariantStatus.REVIEW,
            evidence=evidence,
            explanation=response.explanation,
            policy_version=request.policy_bundle_version,
            evaluator_version=response.evaluator_version,
            evaluator_source=deterministic_result.evaluator_source,
            detection_method="deterministic_contextual_baseline_v1",
            applicability=applicability,
            uncertainty=Uncertainty.UNRESOLVED,
            confirmed=False,
        )


__all__ = ["HybridEvaluation", "HybridEvaluator"]
