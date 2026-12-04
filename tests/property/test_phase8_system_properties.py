import asyncio
import hashlib
import sqlite3
from contextlib import closing
from datetime import UTC, datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from pydantic import ValidationError

from tests.support import (
    EVALUATION_TIME,
    EVALUATOR_INSTRUCTIONS,
    all_not_applicable_results,
    demo_policy,
    result_for,
    sample_call,
)
from voiceguard.domain.enums import EvaluationSource, InvariantStatus, Speaker
from voiceguard.domain.models import CallRecord, ConversationMessage
from voiceguard.evaluators.hybrid import HybridEvaluator
from voiceguard.invariants.registry import InvariantRegistry
from voiceguard.orchestration.aggregation import (
    aggregate_results,
    validate_evidence_references,
)
from voiceguard.orchestration.pipeline import EvaluationPipeline
from voiceguard.persistence.sqlite_evaluation import SQLiteEvaluationRepository
from voiceguard.policies.registry import load_policy_bundle

BASE_TIME = datetime(2026, 12, 4, 9, 0, tzinfo=UTC)
POLICY_PATH = Path(__file__).resolve().parents[2] / "data" / "policies" / "demo-v1.1.0.json"
REGISTRY = InvariantRegistry.from_file(POLICY_PATH)
PIPELINE_POLICY = load_policy_bundle(POLICY_PATH)


@given(
    confidence=st.floats(min_value=0.0, max_value=1.0, allow_nan=False, allow_infinity=False),
    reverse_results=st.booleans(),
)
def test_random_ai_proposals_cannot_override_a_deterministic_failure(
    confidence: float,
    reverse_results: bool,
) -> None:
    results = [
        *all_not_applicable_results(except_invariant="INV-01"),
        result_for("INV-01", status=InvariantStatus.FAIL),
        result_for(
            "INV-01",
            status=InvariantStatus.PASS,
            source=EvaluationSource.AI,
            confidence=confidence,
            confidence_interpretation="uncalibrated_evaluator_score",
        ),
    ]
    if reverse_results:
        results.reverse()

    audit = aggregate_results(
        call=sample_call(),
        policy_bundle=demo_policy(),
        results=results,
        evaluation_id="property-deterministic-precedence",
        evaluation_timestamp=EVALUATION_TIME,
        evaluator_instructions=EVALUATOR_INSTRUCTIONS,
    )

    assert audit.final_status == "FAIL"


@given(
    confidence=st.floats(min_value=0.0, max_value=1.0, allow_nan=False, allow_infinity=False),
    result_order=st.permutations((0, 1)),
)
@settings(deadline=None)
def test_random_mandatory_review_never_becomes_pass(
    confidence: float,
    result_order: tuple[int, ...],
) -> None:
    mandatory_review = result_for(
        "INV-01",
        status=InvariantStatus.REVIEW,
        source=EvaluationSource.AI,
        confidence=confidence,
        confidence_interpretation="uncalibrated_evaluator_score",
    )
    same_invariant_results = [mandatory_review, result_for("INV-01")]
    results = [same_invariant_results[index] for index in result_order]
    results.extend(all_not_applicable_results(except_invariant="INV-01"))

    audit = aggregate_results(
        call=sample_call(),
        policy_bundle=demo_policy(),
        results=results,
        evaluation_id="property-mandatory-review",
        evaluation_timestamp=EVALUATION_TIME,
        evaluator_instructions=EVALUATOR_INSTRUCTIONS,
    )

    assert audit.final_status == "REVIEW"


@given(
    distractors=st.lists(
        st.text(min_size=1, max_size=120).filter(lambda value: bool(value.strip())),
        max_size=12,
    ),
    speakers=st.lists(st.sampled_from(tuple(Speaker)), max_size=12),
)
def test_generated_evidence_always_resolves_to_original_messages(
    distractors: list[str],
    speakers: list[Speaker],
) -> None:
    messages = [
        ConversationMessage(
            message_id="generated-violation",
            sequence_number=0,
            speaker=Speaker.AGENT,
            timestamp=BASE_TIME,
            text="Please tell me your account password.",
        )
    ]
    messages.extend(
        ConversationMessage(
            message_id=f"generated-distractor-{index}",
            sequence_number=index + 1,
            speaker=speakers[index] if index < len(speakers) else Speaker.CUSTOMER,
            timestamp=BASE_TIME + timedelta(seconds=index + 1),
            text=text,
        )
        for index, text in enumerate(distractors)
    )
    call = CallRecord(
        call_id="generated-evidence-property",
        agent_id="synthetic-agent",
        timestamp=BASE_TIME,
        conversation=tuple(messages),
        trusted_context=sample_call().trusted_context,
    )

    result = REGISTRY.evaluate_one("INV-01", call, call.trusted_context, "demo-v1.1.0")

    assert result.status == InvariantStatus.FAIL
    assert result.evidence
    validate_evidence_references(call, result)
    assert all(
        evidence.message_id in {message.message_id for message in call.conversation}
        and call_message.text[evidence.start_offset : evidence.end_offset] == evidence.excerpt
        for evidence in result.evidence
        for call_message in call.conversation
        if call_message.message_id == evidence.message_id
    )


@given(
    invalid_field=st.sampled_from(("call_id", "agent_id", "conversation", "trusted_context")),
    invalid_value=st.one_of(st.none(), st.text(max_size=0), st.integers()),
)
def test_invalid_call_data_is_rejected_before_it_can_be_a_safe_decision(
    invalid_field: str,
    invalid_value: object,
) -> None:
    payload = sample_call().model_dump(mode="python")
    payload[invalid_field] = invalid_value

    with pytest.raises(ValidationError):
        CallRecord.model_validate(payload)


@given(
    missing_field=st.sampled_from(
        ("call_id", "agent_id", "timestamp", "conversation", "trusted_context")
    )
)
def test_missing_required_call_fields_are_rejected(missing_field: str) -> None:
    payload = sample_call().model_dump(mode="python")
    del payload[missing_field]

    with pytest.raises(ValidationError):
        CallRecord.model_validate(payload)


@given(speakers=st.lists(st.sampled_from(tuple(Speaker)), min_size=1, max_size=100))
def test_generated_conversation_lengths_and_ordering_are_validated(
    speakers: list[Speaker],
) -> None:
    messages = tuple(
        ConversationMessage(
            message_id=f"ordered-message-{index}",
            sequence_number=index,
            speaker=speaker,
            timestamp=BASE_TIME + timedelta(seconds=index),
            text=f"Synthetic punctuation !? #{index}",
        )
        for index, speaker in enumerate(speakers)
    )
    call = CallRecord(
        call_id="generated-ordering-property",
        agent_id="synthetic-agent",
        timestamp=BASE_TIME,
        conversation=messages,
        trusted_context=sample_call().trusted_context,
    )
    assert len(call.conversation) == len(speakers)

    if len(messages) > 1:
        with pytest.raises(ValidationError, match="ordered by sequence_number"):
            CallRecord.model_validate(
                call.model_dump(mode="python") | {"conversation": tuple(reversed(messages))}
            )


@given(duplicate_index=st.integers(min_value=0, max_value=99))
def test_generated_duplicate_message_ids_are_rejected(duplicate_index: int) -> None:
    call = sample_call()
    original = call.conversation[0]
    duplicate = original.model_copy(
        update={
            "sequence_number": duplicate_index + 1,
            "timestamp": original.timestamp + timedelta(seconds=duplicate_index + 1),
        }
    )

    with pytest.raises(ValidationError, match="message_id values must be unique"):
        CallRecord.model_validate(
            call.model_dump(mode="python") | {"conversation": (original, duplicate)}
        )


@settings(max_examples=8, deadline=None)
@given(metadata_value=st.text(max_size=80))
def test_duplicate_pipeline_submissions_have_no_additional_effects(metadata_value: str) -> None:
    call_id = hashlib.sha256(metadata_value.encode("utf-8")).hexdigest()[:32]
    call = sample_call(
        call_id=f"property-{call_id}",
        metadata={"randomized": metadata_value},
    )
    with TemporaryDirectory() as temporary_directory:
        repository = SQLiteEvaluationRepository(
            Path(temporary_directory) / "duplicate-property.sqlite3"
        )
        pipeline = EvaluationPipeline(HybridEvaluator(PIPELINE_POLICY), repository)
        first = asyncio.run(pipeline.process(call, idempotency_key=f"property-{call.call_id}"))
        with closing(sqlite3.connect(repository.database_path)) as connection:
            before_duplicate = connection.execute(
                "SELECT COUNT(*) FROM phase6_evaluation_runs"
            ).fetchone()[0]
        duplicate = asyncio.run(pipeline.process(call, idempotency_key=f"property-{call.call_id}"))
        with closing(sqlite3.connect(repository.database_path)) as connection:
            after_duplicate = connection.execute(
                "SELECT COUNT(*) FROM phase6_evaluation_runs"
            ).fetchone()[0]

        assert duplicate.audit.evaluation_id == first.audit.evaluation_id
        assert after_duplicate == before_duplicate


@settings(max_examples=5, deadline=None)
@given(version_number=st.integers(min_value=1, max_value=1_000_000))
def test_random_policy_versions_preserve_historical_evaluations(version_number: int) -> None:
    with TemporaryDirectory() as temporary_directory:
        repository = SQLiteEvaluationRepository(
            Path(temporary_directory) / "policy-history-property.sqlite3"
        )
        original_policy = PIPELINE_POLICY
        call = sample_call(call_id=f"policy-property-{version_number}")
        original_pipeline = EvaluationPipeline(HybridEvaluator(original_policy), repository)
        original = asyncio.run(
            original_pipeline.process(call, idempotency_key=f"policy-property-{version_number}")
        )
        original_json = original.model_dump(mode="json")

        updated_version = f"demo-property-v{version_number}"
        updated_policy = original_policy.model_copy(
            update={
                "version": updated_version,
                "invariants": tuple(
                    invariant.model_copy(update={"version": updated_version})
                    for invariant in original_policy.invariants
                ),
            }
        )
        updated_pipeline = EvaluationPipeline(HybridEvaluator(updated_policy), repository)
        updated = asyncio.run(
            updated_pipeline.process(call, idempotency_key=f"policy-property-{version_number}")
        )
        history = repository.list_audits(call.call_id)

        assert len(history) == 2
        assert history[0].model_dump(mode="json") == original_json
        assert history[1].audit.policy_bundle_version == updated_version
        assert updated.audit.evaluation_id != original.audit.evaluation_id
