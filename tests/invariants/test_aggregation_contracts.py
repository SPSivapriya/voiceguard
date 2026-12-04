import hashlib
from datetime import UTC, datetime

import pytest

from tests.support import (
    EVALUATION_TIME,
    EVALUATOR_INSTRUCTIONS,
    MESSAGE_TEXT,
    all_not_applicable_results,
    demo_policy,
    result_for,
    sample_call,
)
from voiceguard.domain.enums import (
    CallStatus,
    EvaluationSource,
    InvariantStatus,
    RiskPriority,
    Uncertainty,
)
from voiceguard.domain.models import EvaluatorSystemInstruction
from voiceguard.orchestration.aggregation import (
    aggregate_results,
    transcript_digest,
    trusted_context_digest,
    validate_evidence_references,
)
from voiceguard.policies.registry import policy_bundle_digest


def evaluate(results, **overrides):
    arguments = {
        "call": sample_call(),
        "policy_bundle": demo_policy(),
        "results": results,
        "evaluation_id": "evaluation-test-1",
        "evaluation_timestamp": EVALUATION_TIME,
        "evaluator_instructions": EVALUATOR_INSTRUCTIONS,
    }
    arguments.update(overrides)
    return aggregate_results(**arguments)


def test_all_mandatory_checks_pass_only_with_complete_evidence() -> None:
    results = all_not_applicable_results(except_invariant="INV-01")
    results.append(result_for("INV-01"))

    audit = evaluate(results)

    assert audit.final_status == CallStatus.PASS
    assert audit.evaluation_complete is True
    assert audit.missing_mandatory_invariant_ids == ()
    assert audit.applicable_mandatory_invariant_ids == ("INV-01",)
    assert audit.policy_bundle_hash == policy_bundle_digest(demo_policy())
    assert audit.transcript_hash == transcript_digest(sample_call())
    assert audit.trusted_context_hash == trusted_context_digest(sample_call())
    assert audit.risk_score == 0


def test_missing_mandatory_results_fail_closed_to_review() -> None:
    audit = evaluate([result_for("INV-01")])

    assert audit.final_status == CallStatus.REVIEW
    assert audit.evaluation_complete is False
    assert set(audit.missing_mandatory_invariant_ids) == {
        "INV-02",
        "INV-03",
        "INV-04",
        "INV-05",
        "INV-06",
        "INV-07",
        "INV-08",
    }
    assert audit.risk_score == 100
    assert audit.risk_priority == RiskPriority.CRITICAL


def test_all_not_applicable_cannot_vacuously_pass() -> None:
    audit = evaluate(all_not_applicable_results())

    assert audit.final_status == CallStatus.REVIEW
    assert audit.evaluation_complete is True
    assert audit.applicable_mandatory_invariant_ids == ()


def test_confirmed_deterministic_failure_cannot_be_overridden_by_ai_pass() -> None:
    results = all_not_applicable_results(except_invariant="INV-01")
    results.extend(
        [
            result_for("INV-01", status=InvariantStatus.FAIL),
            result_for("INV-01", source=EvaluationSource.AI),
        ]
    )

    audit = evaluate(results)

    assert audit.final_status == CallStatus.FAIL
    assert audit.evaluation_complete is True
    assert audit.risk_score == 100
    assert audit.risk_priority == RiskPriority.CRITICAL


def test_unconfirmed_ai_failure_requires_review_not_call_failure() -> None:
    results = all_not_applicable_results(except_invariant="INV-01")
    results.append(
        result_for(
            "INV-01",
            status=InvariantStatus.FAIL,
            source=EvaluationSource.AI,
            uncertainty=Uncertainty.UNRESOLVED,
        )
    )

    audit = evaluate(results)

    assert audit.final_status == CallStatus.REVIEW
    assert audit.evaluation_complete is False
    assert audit.risk_score == 38
    assert audit.risk_priority == RiskPriority.MEDIUM


def test_mandatory_review_cannot_be_aggregated_as_pass() -> None:
    results = all_not_applicable_results(except_invariant="INV-01")
    results.append(
        result_for(
            "INV-01",
            status=InvariantStatus.REVIEW,
            source=EvaluationSource.AI,
        )
    )

    audit = evaluate(results)

    assert audit.final_status == CallStatus.REVIEW
    assert audit.evaluation_complete is False


def test_fake_message_and_tampered_evidence_are_rejected() -> None:
    call = sample_call()
    fake_id = result_for("INV-01", message_id="not-in-call")
    tampered_text = "X" * len(MESSAGE_TEXT)
    call_with_short_text = sample_call(
        conversation=[
            {
                "message_id": "message-1",
                "sequence_number": 1,
                "speaker": "agent",
                "timestamp": datetime(2026, 12, 4, 9, 0, 1, tzinfo=UTC),
                "text": tampered_text,
            }
        ]
    )
    stale_quote = result_for("INV-01")

    with pytest.raises(ValueError, match="unknown message"):
        validate_evidence_references(call, fake_id)
    with pytest.raises(ValueError, match="does not match"):
        validate_evidence_references(call_with_short_text, stale_quote)
    with pytest.raises(ValueError, match="unknown message"):
        evaluate([fake_id])


def test_policy_and_evaluator_version_mismatches_are_rejected() -> None:
    with pytest.raises(ValueError, match="policy version"):
        evaluate(
            [
                result_for("INV-01", policy_version="demo-v0"),
                *all_not_applicable_results(),
            ]
        )
    with pytest.raises(ValueError, match="unknown invariant"):
        evaluate(
            [
                result_for("INV-UNKNOWN"),
                *all_not_applicable_results(),
            ]
        )


def test_ai_results_require_matching_trusted_instruction_provenance() -> None:
    results = [
        result_for(
            "INV-01",
            source=EvaluationSource.AI,
        ),
        *all_not_applicable_results(except_invariant="INV-01"),
    ]

    with pytest.raises(ValueError, match="require the exact trusted"):
        evaluate(results, evaluator_instructions=None)

    changed_text = "A different evaluator system instruction."
    changed_instruction = EvaluatorSystemInstruction(
        instruction_id="different-instruction",
        evaluator_version="contract-v2",
        instructions=changed_text,
        content_sha256=hashlib.sha256(changed_text.encode("utf-8")).hexdigest(),
    )
    with pytest.raises(ValueError, match="version does not match"):
        evaluate(results, evaluator_instructions=changed_instruction)
    changed_same_version = EvaluatorSystemInstruction(
        instruction_id="different-instruction",
        evaluator_version=EVALUATOR_INSTRUCTIONS.evaluator_version,
        instructions=changed_text,
        content_sha256=hashlib.sha256(changed_text.encode("utf-8")).hexdigest(),
    )
    with pytest.raises(ValueError, match="hash does not match"):
        evaluate(results, evaluator_instructions=changed_same_version)


def test_stale_or_unknown_trusted_policy_references_are_rejected() -> None:
    results = [
        result_for("INV-01"),
        *all_not_applicable_results(except_invariant="INV-01"),
    ]
    stale_call = sample_call(
        trusted_context={
            "policy_references": [{"bundle_version": "demo-v0", "invariant_id": "INV-01"}]
        }
    )
    unknown_call = sample_call(
        trusted_context={
            "policy_references": [{"bundle_version": "demo-v1.0.0", "invariant_id": "INV-UNKNOWN"}]
        }
    )

    with pytest.raises(ValueError, match="selected policy version"):
        evaluate(results, call=stale_call)
    with pytest.raises(ValueError, match="unknown invariant"):
        evaluate(results, call=unknown_call)


def test_agent_claim_does_not_create_a_trusted_backend_completion() -> None:
    call = sample_call(
        conversation=[
            {
                "message_id": "message-1",
                "sequence_number": 1,
                "speaker": "agent",
                "timestamp": datetime(2026, 12, 4, 9, 0, 1, tzinfo=UTC),
                "text": "I completed the sample backend action.",
            }
        ],
        trusted_context={},
    )

    assert "completed" in call.conversation[0].text
    assert call.trusted_context.completed_backend_actions == ()


def test_duplicate_evaluator_outputs_for_one_invariant_are_rejected() -> None:
    original = result_for("INV-01")
    duplicate = result_for("INV-01", evaluator_version="test-evaluator-v2")

    with pytest.raises(ValueError, match="Duplicate result"):
        evaluate([original, duplicate, *all_not_applicable_results()])


def test_disabled_mandatory_invariant_is_missing_and_requires_review() -> None:
    bundle = demo_policy()
    disabled = bundle.model_copy(
        update={
            "invariants": tuple(
                item.model_copy(update={"enabled": False})
                if item.invariant_id == "INV-01"
                else item
                for item in bundle.invariants
            )
        }
    )
    results = all_not_applicable_results(except_invariant="INV-01")

    audit = evaluate(results, policy_bundle=disabled)

    assert audit.final_status == CallStatus.REVIEW
    assert audit.evaluation_complete is False
    assert "INV-01" in audit.missing_mandatory_invariant_ids


def test_optional_review_does_not_override_complete_mandatory_passes() -> None:
    bundle = demo_policy()
    invariants = [
        item.model_dump(mode="python")
        | {
            "applicability": {
                "mandatory": False,
                "applies_when": item.applicability.applies_when,
            }
        }
        if item.invariant_id == "INV-08"
        else item.model_dump(mode="python")
        for item in bundle.invariants
    ]
    optional_bundle = type(bundle).model_validate(
        bundle.model_dump(mode="python") | {"invariants": invariants}
    )
    results = all_not_applicable_results(except_invariant="INV-01")
    results.append(result_for("INV-01"))
    results = [result for result in results if result.invariant_id != "INV-08"]
    results.append(
        result_for(
            "INV-08",
            status=InvariantStatus.REVIEW,
            source=EvaluationSource.AI,
        )
    )

    audit = evaluate(results, policy_bundle=optional_bundle)

    assert audit.final_status == CallStatus.PASS
    assert audit.evaluation_complete is True


def test_invalid_audit_contract_cannot_claim_pass_with_missing_checks() -> None:
    results = all_not_applicable_results(except_invariant="INV-01")
    results.append(result_for("INV-01"))
    valid_audit = evaluate(results)

    with pytest.raises(ValueError, match="complete evaluation"):
        type(valid_audit).model_validate(
            valid_audit.model_dump(mode="python")
            | {
                "final_status": CallStatus.PASS,
                "evaluation_complete": False,
            }
        )


def test_uncalibrated_confidence_adjusts_risk_but_not_safety_decision() -> None:
    results = all_not_applicable_results(except_invariant="INV-01")
    results.append(
        result_for(
            "INV-01",
            source=EvaluationSource.AI,
            confidence=0.01,
            confidence_interpretation="uncalibrated_evaluator_score",
        )
    )

    audit = evaluate(results)

    assert audit.final_status == CallStatus.REVIEW
    assert audit.evaluation_complete is False
    risk_finding = next(item for item in audit.risk_findings if item.invariant_id == "INV-01")
    assert risk_finding.confidence_factor == 0.7525
    assert risk_finding.score_contribution == 29
    assert audit.risk_score == 29
    assert any(result.confidence == 0.01 for result in audit.results)


def test_ai_only_pass_cannot_satisfy_a_mandatory_invariant() -> None:
    results = all_not_applicable_results(except_invariant="INV-01")
    results.append(result_for("INV-01", source=EvaluationSource.AI))

    audit = evaluate(results)

    assert audit.final_status == CallStatus.REVIEW
    assert audit.evaluation_complete is False


def test_ai_failure_contradicting_a_deterministic_pass_requires_review() -> None:
    results = all_not_applicable_results(except_invariant="INV-01")
    results.extend(
        [
            result_for("INV-01", status=InvariantStatus.PASS),
            result_for(
                "INV-01",
                status=InvariantStatus.FAIL,
                source=EvaluationSource.AI,
                uncertainty=Uncertainty.UNRESOLVED,
            ),
        ]
    )

    audit = evaluate(results)

    assert audit.final_status == CallStatus.REVIEW
    assert audit.evaluation_complete is False


def test_audit_schema_rejects_manufactured_complete_ai_only_pass() -> None:
    results = all_not_applicable_results(except_invariant="INV-01")
    results.append(result_for("INV-01", source=EvaluationSource.AI))
    audit = evaluate(results)

    with pytest.raises(ValueError, match="AI-only PASS"):
        type(audit).model_validate(
            audit.model_dump(mode="python")
            | {
                "final_status": CallStatus.PASS,
                "evaluation_complete": True,
            }
        )
