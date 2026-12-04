"""Transparent ordinal risk scoring; scores are not probabilities of harm."""

import math
from collections.abc import Sequence

from voiceguard.domain.enums import (
    EvidenceQuality,
    InvariantStatus,
    RiskPriority,
    Severity,
)
from voiceguard.domain.models import InvariantResult, RiskFinding

RISK_INDEX_VERSION = "ordinal-risk-index-v1"

_SEVERITY_POINTS = {
    Severity.CRITICAL: 100,
    Severity.HIGH: 75,
    Severity.MEDIUM: 50,
    Severity.LOW: 25,
}
_EVIDENCE_FACTORS = {
    EvidenceQuality.CITED: 1.0,
    EvidenceQuality.LIMITED: 0.75,
    EvidenceQuality.NONE: 0.5,
}


def priority_for_score(score: int) -> RiskPriority:
    if score >= 80:
        return RiskPriority.CRITICAL
    if score >= 50:
        return RiskPriority.HIGH
    if score >= 20:
        return RiskPriority.MEDIUM
    return RiskPriority.LOW


def create_risk_finding(
    *,
    invariant_id: str,
    severity: Severity,
    outcome: InvariantStatus,
    results: Sequence[InvariantResult],
    missing_mandatory: bool,
) -> RiskFinding:
    """Score one invariant using severity, verification, evidence, and score hints."""
    confirmed_failure = any(
        result.status == InvariantStatus.FAIL and result.confirmed for result in results
    )
    if confirmed_failure:
        verification_factor = 1.0
    elif outcome in {InvariantStatus.REVIEW, InvariantStatus.FAIL} or missing_mandatory:
        verification_factor = 0.5
    else:
        verification_factor = 0.0

    evidence = tuple(
        dict.fromkeys(reference for result in results for reference in result.evidence)
    )
    if not evidence:
        evidence_quality = EvidenceQuality.NONE
    elif outcome == InvariantStatus.REVIEW:
        evidence_quality = EvidenceQuality.LIMITED
    else:
        evidence_quality = EvidenceQuality.CITED
    evidence_factor = _EVIDENCE_FACTORS[evidence_quality]

    confidence_results = [
        result
        for result in results
        if outcome == InvariantStatus.REVIEW and result.confidence is not None
    ]
    confidence_result = max(
        confidence_results,
        key=lambda result: result.confidence or 0.0,
        default=None,
    )
    confidence_score = confidence_result.confidence if confidence_result is not None else None
    confidence_interpretation = (
        confidence_result.confidence_interpretation if confidence_result is not None else None
    )
    confidence_factor = 0.75 + 0.25 * confidence_score if confidence_score is not None else 1.0
    contribution = math.ceil(
        _SEVERITY_POINTS[severity] * verification_factor * evidence_factor * confidence_factor
    )
    rationale = (
        "Ordinal contribution = severity points "
        f"{_SEVERITY_POINTS[severity]} × verification factor {verification_factor:.2f} "
        f"× evidence factor {evidence_factor:.2f} × confidence factor "
        f"{confidence_factor:.2f}; this is not a probability."
    )
    return RiskFinding(
        invariant_id=invariant_id,
        severity=severity,
        outcome=outcome,
        evidence_quality=evidence_quality,
        verification_factor=verification_factor,
        evidence_factor=evidence_factor,
        confidence_score=confidence_score,
        confidence_interpretation=confidence_interpretation,
        confidence_factor=confidence_factor,
        score_contribution=contribution,
        priority=priority_for_score(contribution),
        evidence=evidence,
        rationale=rationale,
    )


def aggregate_risk_index(findings: Sequence[RiskFinding]) -> tuple[int, RiskPriority]:
    """Cap summed invariant contributions at 100 and assign an ordinal priority band."""
    score = min(100, sum(finding.score_contribution for finding in findings))
    return score, priority_for_score(score)


__all__ = [
    "RISK_INDEX_VERSION",
    "aggregate_risk_index",
    "create_risk_finding",
    "priority_for_score",
]
