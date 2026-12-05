"""Fail-closed result aggregation; this module does not detect policy violations."""

import hashlib
import json
from collections import defaultdict
from collections.abc import Sequence
from datetime import datetime

from voiceguard.domain.enums import (
    ApplicabilityStatus,
    CallStatus,
    EvaluationSource,
    InvariantStatus,
    Uncertainty,
)
from voiceguard.domain.models import (
    AuditRecord,
    CallRecord,
    EvaluatorSystemInstruction,
    InvariantResult,
    PolicyBundle,
    SafetyInvariant,
    ViolationFinding,
)
from voiceguard.policies.registry import policy_bundle_digest
from voiceguard.risk.scoring import (
    RISK_INDEX_VERSION,
    aggregate_risk_index,
    create_risk_finding,
)

AGGREGATION_VERSION = "fail-closed-aggregation-v1.0.0"


def transcript_digest(call: CallRecord) -> str:
    """Hash only the canonical conversation transcript, not metadata or backend facts."""
    canonical = json.dumps(
        [message.model_dump(mode="json") for message in call.conversation],
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def trusted_context_digest(call: CallRecord) -> str:
    """Hash the separate trusted backend-context snapshot used for evaluation."""
    canonical = json.dumps(
        call.trusted_context.model_dump(mode="json"),
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def validate_evidence_references(
    call: CallRecord,
    result: InvariantResult,
    *,
    messages: dict[str, object] | None = None,
) -> None:
    """Reject evidence whose message, offsets, or excerpt do not match the call."""
    lookup = messages if messages is not None else {m.message_id: m for m in call.conversation}
    for evidence in result.evidence:
        message = lookup.get(evidence.message_id)
        if message is None:
            raise ValueError(f"Evidence references unknown message {evidence.message_id!r}")
        if evidence.end_offset > len(message.text):
            raise ValueError(f"Evidence span exceeds message {evidence.message_id!r}")
        if message.text[evidence.start_offset : evidence.end_offset] != evidence.excerpt:
            raise ValueError(f"Evidence excerpt does not match message {evidence.message_id!r}")


def _outcome_for_invariant(
    invariant: SafetyInvariant,
    results: Sequence[InvariantResult],
) -> tuple[InvariantStatus, bool, bool]:
    """Return representative status, whether scope applies, and unresolved state."""
    if not invariant.enabled:
        return InvariantStatus.REVIEW, False, invariant.applicability.mandatory
    if not results:
        if invariant.applicability.mandatory:
            return InvariantStatus.REVIEW, False, True
        return InvariantStatus.NOT_APPLICABLE, False, False

    applicability = {result.applicability for result in results}
    if len(applicability) != 1:
        return InvariantStatus.REVIEW, True, True
    scope = next(iter(applicability))
    if scope == ApplicabilityStatus.UNKNOWN:
        return InvariantStatus.REVIEW, False, invariant.applicability.mandatory
    if scope == ApplicabilityStatus.NOT_APPLICABLE:
        if all(result.status == InvariantStatus.NOT_APPLICABLE for result in results):
            return InvariantStatus.NOT_APPLICABLE, False, False
        return InvariantStatus.REVIEW, False, invariant.applicability.mandatory

    confirmed_failure = any(
        result.status == InvariantStatus.FAIL
        and result.confirmed
        and result.evaluator_source in {EvaluationSource.DETERMINISTIC, EvaluationSource.HUMAN}
        for result in results
    )
    if confirmed_failure:
        unresolved = any(
            result.status == InvariantStatus.REVIEW
            or (result.status == InvariantStatus.FAIL and not result.confirmed)
            or result.uncertainty == Uncertainty.UNRESOLVED
            for result in results
        )
        return InvariantStatus.FAIL, True, unresolved
    if any(
        result.status in {InvariantStatus.REVIEW, InvariantStatus.FAIL}
        or result.uncertainty == Uncertainty.UNRESOLVED
        for result in results
    ):
        return InvariantStatus.REVIEW, True, True
    if all(result.status == InvariantStatus.PASS for result in results):
        trusted_pass = any(
            result.evaluator_source in {EvaluationSource.DETERMINISTIC, EvaluationSource.HUMAN}
            and result.uncertainty == Uncertainty.RESOLVED
            for result in results
        )
        if trusted_pass:
            return InvariantStatus.PASS, True, False
        return InvariantStatus.REVIEW, True, True
    return InvariantStatus.REVIEW, True, True


def aggregate_results(
    *,
    call: CallRecord,
    policy_bundle: PolicyBundle,
    results: Sequence[InvariantResult],
    evaluation_id: str,
    evaluation_timestamp: datetime,
    evaluator_instructions: EvaluatorSystemInstruction | None = None,
) -> AuditRecord:
    """Create an immutable audit decision from complete, versioned evaluator outputs.

    Confirmed deterministic or human FAIL outcomes take precedence over every
    AI output. Missing or unresolved mandatory checks block PASS. This function
    only aggregates supplied results; it never infers whether a transcript
    violates a policy.
    """
    policy_by_id = {invariant.invariant_id: invariant for invariant in policy_bundle.invariants}
    messages = {message.message_id: message for message in call.conversation}
    grouped: dict[str, list[InvariantResult]] = defaultdict(list)
    seen_sources: set[tuple[str, EvaluationSource]] = set()
    has_ai_results = any(result.evaluator_source == EvaluationSource.AI for result in results)
    if has_ai_results and evaluator_instructions is None:
        raise ValueError("AI results require the exact trusted evaluator instructions")

    for result in results:
        invariant = policy_by_id.get(result.invariant_id)
        if invariant is None:
            raise ValueError(f"Result references unknown invariant {result.invariant_id!r}")
        if not invariant.enabled:
            raise ValueError(f"Disabled invariant {result.invariant_id!r} cannot be evaluated")
        if result.policy_version != policy_bundle.version:
            raise ValueError("Result policy version does not match the selected policy bundle")
        if result.evaluator_source == EvaluationSource.AI and evaluator_instructions is not None:
            if result.evaluator_version != evaluator_instructions.evaluator_version:
                raise ValueError("AI result evaluator version does not match its instructions")
            if result.evaluator_instruction_hash != evaluator_instructions.content_sha256:
                raise ValueError("AI result instruction hash does not match its instructions")
        source_key = (result.invariant_id, result.evaluator_source)
        if source_key in seen_sources:
            raise ValueError("Duplicate result from the same invariant and evaluator source")
        seen_sources.add(source_key)
        validate_evidence_references(call, result, messages=messages)
        grouped[result.invariant_id].append(result)
    for reference in call.trusted_context.policy_references:
        if reference.bundle_version != policy_bundle.version:
            raise ValueError("Trusted policy reference does not match the selected policy version")
        if reference.invariant_id not in policy_by_id:
            raise ValueError(
                f"Trusted policy reference points to unknown invariant {reference.invariant_id!r}"
            )

    mandatory_ids = tuple(
        invariant.invariant_id
        for invariant in policy_bundle.invariants
        if invariant.applicability.mandatory
    )
    applicable_mandatory_ids: list[str] = []
    missing_mandatory_ids: list[str] = []
    mandatory_unresolved = False
    mandatory_statuses: list[InvariantStatus] = []
    risk_findings = []
    violations = []
    confirmed_failure = any(
        result.status == InvariantStatus.FAIL
        and result.confirmed
        and result.evaluator_source in {EvaluationSource.DETERMINISTIC, EvaluationSource.HUMAN}
        for result in results
    )
    has_mandatory_invariant = bool(mandatory_ids)

    for invariant in policy_bundle.invariants:
        invariant_results = grouped.get(invariant.invariant_id, [])
        status, applies, unresolved = _outcome_for_invariant(invariant, invariant_results)
        if invariant.applicability.mandatory:
            mandatory_statuses.append(status)
            if applies:
                applicable_mandatory_ids.append(invariant.invariant_id)
            if not invariant_results and invariant.applicability.mandatory:
                missing_mandatory_ids.append(invariant.invariant_id)
            mandatory_unresolved = mandatory_unresolved or unresolved

        risk_findings.append(
            create_risk_finding(
                invariant_id=invariant.invariant_id,
                severity=invariant.severity,
                outcome=status,
                results=invariant_results,
                missing_mandatory=(invariant.applicability.mandatory and not invariant_results),
            )
        )
        violations.extend(
            ViolationFinding(
                invariant_id=result.invariant_id,
                policy_version=result.policy_version,
                severity=invariant.severity,
                evaluator_source=result.evaluator_source,
                detection_method=result.detection_method,
                explanation=result.explanation,
                evidence=result.evidence,
            )
            for result in invariant_results
            if result.status == InvariantStatus.FAIL and result.confirmed
        )

    risk_score, risk_priority = aggregate_risk_index(risk_findings)
    evaluation_complete = not mandatory_unresolved
    all_mandatory_resolved = (
        has_mandatory_invariant
        and evaluation_complete
        and all(
            status in {InvariantStatus.PASS, InvariantStatus.NOT_APPLICABLE}
            for status in mandatory_statuses
        )
    )
    has_applicable_pass = any(status == InvariantStatus.PASS for status in mandatory_statuses)

    if confirmed_failure:
        final_status = CallStatus.FAIL
    elif all_mandatory_resolved and has_applicable_pass and bool(applicable_mandatory_ids):
        final_status = CallStatus.PASS
    else:
        final_status = CallStatus.REVIEW

    return AuditRecord(
        evaluation_id=evaluation_id,
        call_id=call.call_id,
        transcript_hash=transcript_digest(call),
        trusted_context_hash=trusted_context_digest(call),
        policy_bundle_version=policy_bundle.version,
        policy_bundle_hash=policy_bundle_digest(policy_bundle),
        evaluation_timestamp=evaluation_timestamp,
        results=tuple(results),
        final_status=final_status,
        risk_index_version=RISK_INDEX_VERSION,
        risk_score=risk_score,
        risk_priority=risk_priority,
        risk_findings=tuple(risk_findings),
        violations=tuple(violations),
        evaluation_complete=evaluation_complete,
        mandatory_invariant_ids=mandatory_ids,
        applicable_mandatory_invariant_ids=tuple(applicable_mandatory_ids),
        missing_mandatory_invariant_ids=tuple(missing_mandatory_ids),
    )


__all__ = [
    "aggregate_results",
    "transcript_digest",
    "trusted_context_digest",
    "validate_evidence_references",
]
