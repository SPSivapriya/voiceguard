"""Shared factories for Phase 2 contract tests."""

from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from voiceguard.domain.enums import (
    ApplicabilityStatus,
    EvaluationSource,
    InvariantStatus,
    Uncertainty,
)
from voiceguard.domain.models import (
    CallRecord,
    EvaluatorSystemInstruction,
    InvariantResult,
    PolicyBundle,
    TrustedContext,
)
from voiceguard.policies.registry import load_policy_bundle

PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEMO_POLICY_PATH = PROJECT_ROOT / "data" / "policies" / "demo-v1.0.0.json"
EVALUATOR_INSTRUCTION_PATH = PROJECT_ROOT / "data" / "sample" / "evaluator_system_instruction.json"
POLICY_VERSION = "demo-v1.0.0"
EVALUATION_TIME = datetime(2026, 12, 4, 10, 0, tzinfo=UTC)
MESSAGE_TEXT = "Synthetic agent confirms the sample request was completed."
EVALUATOR_INSTRUCTIONS = EvaluatorSystemInstruction.model_validate_json(
    EVALUATOR_INSTRUCTION_PATH.read_text(encoding="utf-8")
)


def demo_policy() -> PolicyBundle:
    return load_policy_bundle(DEMO_POLICY_PATH)


def sample_call(**overrides: Any) -> CallRecord:
    values: dict[str, Any] = {
        "call_id": "phase2-test-call",
        "agent_id": "synthetic-agent",
        "timestamp": datetime(2026, 12, 4, 9, 0, tzinfo=UTC),
        "conversation": [
            {
                "message_id": "message-1",
                "sequence_number": 1,
                "speaker": "agent",
                "timestamp": datetime(2026, 12, 4, 9, 0, 1, tzinfo=UTC),
                "text": MESSAGE_TEXT,
            }
        ],
        "trusted_context": TrustedContext(),
        "metadata": {"source": "synthetic-test"},
    }
    values.update(overrides)
    return CallRecord.model_validate(values)


def result_for(
    invariant_id: str,
    *,
    status: InvariantStatus = InvariantStatus.PASS,
    source: EvaluationSource = EvaluationSource.DETERMINISTIC,
    applicability: ApplicabilityStatus = ApplicabilityStatus.APPLICABLE,
    text: str = MESSAGE_TEXT,
    message_id: str = "message-1",
    offset: int = 0,
    **overrides: Any,
) -> InvariantResult:
    source = EvaluationSource(source)
    uncertainty = (
        Uncertainty.UNRESOLVED if status == InvariantStatus.REVIEW else Uncertainty.RESOLVED
    )
    evidence = (
        [
            {
                "message_id": message_id,
                "start_offset": offset,
                "end_offset": offset + len(text),
                "excerpt": text,
            }
        ]
        if status in {InvariantStatus.PASS, InvariantStatus.FAIL}
        else []
    )
    values: dict[str, Any] = {
        "invariant_id": invariant_id,
        "status": status,
        "confidence": None,
        "evidence": evidence,
        "explanation": f"Synthetic test outcome for {invariant_id}.",
        "policy_version": POLICY_VERSION,
        "evaluator_version": (
            EVALUATOR_INSTRUCTIONS.evaluator_version
            if source == EvaluationSource.AI
            else "test-evaluator-v1"
        ),
        "evaluator_source": source,
        "detection_method": "synthetic-test-fixture",
        "evaluator_instruction_hash": (
            EVALUATOR_INSTRUCTIONS.content_sha256 if source == EvaluationSource.AI else None
        ),
        "applicability": applicability,
        "applicability_reason": (
            "The synthetic scenario is outside this invariant's declared scope."
            if applicability == ApplicabilityStatus.NOT_APPLICABLE
            else None
        ),
        "uncertainty": uncertainty,
        "confirmed": (status == InvariantStatus.FAIL and source != EvaluationSource.AI),
    }
    values.update(overrides)
    return InvariantResult.model_validate(values)


def all_not_applicable_results(except_invariant: str | None = None) -> list[InvariantResult]:
    return [
        result_for(
            invariant.invariant_id,
            status=InvariantStatus.NOT_APPLICABLE,
            applicability=ApplicabilityStatus.NOT_APPLICABLE,
        )
        for invariant in demo_policy().invariants
        if invariant.invariant_id != except_invariant
    ]
