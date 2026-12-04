from hypothesis import given, settings
from hypothesis import strategies as st

from tests.support import (
    EVALUATION_TIME,
    EVALUATOR_INSTRUCTIONS,
    all_not_applicable_results,
    demo_policy,
    result_for,
    sample_call,
)
from voiceguard.domain.enums import InvariantStatus
from voiceguard.orchestration.aggregation import aggregate_results

_CALL = sample_call()
_POLICY = demo_policy()
_REMAINING_RESULTS = all_not_applicable_results(except_invariant="INV-01")
_CONFIRMED_FAILURE = result_for("INV-01", status=InvariantStatus.FAIL)


@settings(deadline=None)
@given(st.floats(min_value=0.0, max_value=1.0, allow_nan=False, allow_infinity=False))
def test_ai_reported_confidence_never_overrides_confirmed_failure(score: float) -> None:
    ai_pass = result_for(
        "INV-01",
        source="ai",
        confidence=score,
        confidence_interpretation="uncalibrated_evaluator_score",
    )

    audit = aggregate_results(
        call=_CALL,
        policy_bundle=_POLICY,
        results=[*_REMAINING_RESULTS, _CONFIRMED_FAILURE, ai_pass],
        evaluation_id="property-evaluation",
        evaluation_timestamp=EVALUATION_TIME,
        evaluator_instructions=EVALUATOR_INSTRUCTIONS,
    )

    assert audit.final_status == "FAIL"
    assert audit.risk_score == 100
