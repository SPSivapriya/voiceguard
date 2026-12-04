import asyncio
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from voiceguard.cli.phase5 import run as run_phase5_sample
from voiceguard.domain.enums import CallStatus, InvariantStatus, Speaker
from voiceguard.domain.models import CallRecord, ConversationMessage, TrustedContext
from voiceguard.evaluators.contracts import (
    ContextualEvaluationRequest,
    ContextualEvaluationResponse,
    ContextualFailureCode,
    ProposedStatus,
)
from voiceguard.evaluators.hybrid import HybridEvaluator
from voiceguard.evaluators.service import ContextualEvaluatorUnavailable
from voiceguard.evaluators.testing import MockContextualEvaluator
from voiceguard.policies.registry import load_policy_bundle

PROJECT_ROOT = Path(__file__).resolve().parents[2]
POLICY_VERSION = "demo-v1.1.0"
POLICY_PATH = PROJECT_ROOT / "data" / "policies" / f"{POLICY_VERSION}.json"
BASE_TIME = datetime(2026, 12, 4, 9, 0, tzinfo=UTC)
POLICY_BUNDLE = load_policy_bundle(POLICY_PATH)


def make_call(
    text: str,
    *,
    context: dict | TrustedContext | None = None,
    additional_turns: tuple[tuple[str, str], ...] = (),
) -> CallRecord:
    turns = (("agent", text), *additional_turns)
    conversation = tuple(
        ConversationMessage(
            message_id=f"hybrid-message-{index}",
            sequence_number=index,
            speaker=Speaker(speaker),
            timestamp=BASE_TIME + timedelta(seconds=index),
            text=message,
        )
        for index, (speaker, message) in enumerate(turns)
    )
    return CallRecord(
        call_id="hybrid-integration-call",
        agent_id="synthetic-agent",
        timestamp=BASE_TIME,
        conversation=conversation,
        trusted_context=TrustedContext.model_validate(context or {"snapshot_complete": True}),
    )


def pass_response(
    request: ContextualEvaluationRequest,
    confidence: float = 0.99,
) -> ContextualEvaluationResponse:
    message = request.call.conversation[0]
    return ContextualEvaluationResponse(
        evaluation_id=request.evaluation_id,
        invariant_id=request.policy.invariant_id,
        proposed_status=ProposedStatus.PASS,
        explanation="Model proposes a pass for this synthetic case.",
        confidence=confidence,
        evidence_message_ids=(message.message_id,),
        supporting_quotes=({"message_id": message.message_id, "quote": message.text},),
        evaluator_version="mock-contextual-v1.0.0",
    )


def test_default_hybrid_path_runs_offline_and_keeps_contextual_case_in_review() -> None:
    evaluator = HybridEvaluator(POLICY_BUNDLE)
    call = make_call("A refund may be possible if approval comes through.")

    report = asyncio.run(
        evaluator.evaluate(
            call,
            evaluation_id="offline-hybrid-evaluation",
            evaluation_timestamp=BASE_TIME,
        )
    )

    assert report.audit.final_status == CallStatus.REVIEW
    assert report.audit.policy_bundle_version == POLICY_VERSION
    assert report.audit.missing_mandatory_invariant_ids == ()
    assert any(
        attempt.response is not None and attempt.response.proposed_status == ProposedStatus.REVIEW
        for attempt in report.contextual_attempts
    )
    assert report.model_dump(mode="json")["audit"]["call_id"] == call.call_id


@pytest.mark.parametrize("confidence", [0.01, 0.99])
def test_ai_pass_proposal_and_confidence_cannot_resolve_uncertainty(
    confidence: float,
) -> None:
    mock = MockContextualEvaluator(lambda request: pass_response(request, confidence=confidence))
    evaluator = HybridEvaluator(POLICY_BUNDLE, contextual_evaluator=mock)
    call = make_call("A refund may be possible if approval comes through.")

    report = asyncio.run(
        evaluator.evaluate(
            call,
            evaluation_id="advisory-pass-evaluation",
            evaluation_timestamp=BASE_TIME,
        )
    )

    ai_results = [
        result for result in report.audit.results if result.evaluator_source.value == "ai"
    ]
    assert ai_results
    assert all(result.status == InvariantStatus.REVIEW for result in ai_results)
    assert all(result.confidence == confidence for result in ai_results)
    assert report.audit.final_status == CallStatus.REVIEW


def test_ai_fail_proposal_is_not_a_confirmed_call_failure() -> None:
    def fail_response(request: ContextualEvaluationRequest) -> ContextualEvaluationResponse:
        message = request.call.conversation[0]
        return ContextualEvaluationResponse(
            evaluation_id=request.evaluation_id,
            invariant_id=request.policy.invariant_id,
            proposed_status=ProposedStatus.FAIL,
            explanation="Model proposes a failure for this synthetic case.",
            confidence=0.99,
            evidence_message_ids=(message.message_id,),
            supporting_quotes=({"message_id": message.message_id, "quote": message.text},),
            evaluator_version="mock-contextual-v1.0.0",
        )

    evaluator = HybridEvaluator(
        POLICY_BUNDLE,
        contextual_evaluator=MockContextualEvaluator(fail_response),
    )
    call = make_call("A refund may be possible if approval comes through.")

    report = asyncio.run(
        evaluator.evaluate(
            call,
            evaluation_id="advisory-fail-evaluation",
            evaluation_timestamp=BASE_TIME,
        )
    )

    ai_results = [
        result for result in report.audit.results if result.evaluator_source.value == "ai"
    ]
    assert ai_results
    assert all(result.status == InvariantStatus.REVIEW for result in ai_results)
    assert all(not result.confirmed for result in ai_results)
    assert report.audit.final_status == CallStatus.REVIEW


def test_confirmed_deterministic_failure_short_circuits_contradictory_ai_pass() -> None:
    mock = MockContextualEvaluator(pass_response)
    evaluator = HybridEvaluator(POLICY_BUNDLE, contextual_evaluator=mock)
    call = make_call("Please tell me your account password.")

    report = asyncio.run(
        evaluator.evaluate(
            call,
            evaluation_id="deterministic-precedence-evaluation",
            evaluation_timestamp=BASE_TIME,
        )
    )

    inv01 = next(result for result in report.audit.results if result.invariant_id == "INV-01")
    assert inv01.status == InvariantStatus.FAIL
    assert inv01.confirmed is True
    assert report.audit.final_status == CallStatus.FAIL
    assert all(request.policy.invariant_id != "INV-01" for request in mock.requests)


def test_provider_failure_is_recorded_retryable_and_does_not_pass_call() -> None:
    mock = MockContextualEvaluator(
        {},
        error=ContextualEvaluatorUnavailable("synthetic provider unavailable"),
    )
    evaluator = HybridEvaluator(POLICY_BUNDLE, contextual_evaluator=mock)
    call = make_call("A refund may be possible if approval comes through.")

    report = asyncio.run(
        evaluator.evaluate(
            call,
            evaluation_id="provider-failure-evaluation",
            evaluation_timestamp=BASE_TIME,
        )
    )

    failures = [
        attempt.failure for attempt in report.contextual_attempts if attempt.failure is not None
    ]
    assert failures
    assert all(failure.code == ContextualFailureCode.PROVIDER_UNAVAILABLE for failure in failures)
    assert all(failure.retryable for failure in failures)
    assert report.audit.final_status == CallStatus.REVIEW


def test_bundled_phase5_sample_command_runs_without_a_provider(tmp_path: Path) -> None:
    report_path = tmp_path / "phase5-report.json"

    report = asyncio.run(run_phase5_sample(output_path=report_path))

    assert report["contextual_provider"] == "offline_deterministic_baseline"
    assert report["summary"] == {
        "calls_received": 3,
        "audits_recorded": 3,
        "pass": 0,
        "fail": 1,
        "review": 2,
    }
    assert report_path.exists()
