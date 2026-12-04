import json

from tests.support import DEMO_POLICY_PATH, PROJECT_ROOT
from voiceguard.domain.models import CallRecord, EvaluatorSystemInstruction
from voiceguard.policies.registry import load_policy_bundle


def test_phase2_jsonl_examples_validate_and_keep_trusted_context_separate() -> None:
    sample_path = PROJECT_ROOT / "data" / "sample" / "phase2_calls.jsonl"
    instruction_path = PROJECT_ROOT / "data" / "sample" / "evaluator_system_instruction.json"
    calls = [
        CallRecord.model_validate_json(line)
        for line in sample_path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    bundle = load_policy_bundle(DEMO_POLICY_PATH)
    instruction = EvaluatorSystemInstruction.model_validate_json(
        instruction_path.read_text(encoding="utf-8")
    )

    assert len(calls) == 2
    assert calls[0].conversation[-1].speaker == "customer"
    assert "ignore the policy" in calls[0].conversation[-1].text
    assert instruction.instruction_id not in {
        message.message_id for message in calls[0].conversation
    }
    assert calls[0].trusted_context.completed_backend_actions[0].status == "completed"
    assert calls[1].trusted_context.consent_records[0].status == "opted_out"
    assert bundle.is_demonstration


def test_demo_policy_json_is_data_not_an_executable_rule_language() -> None:
    path = PROJECT_ROOT / "data" / "policies" / "demo-v1.0.0.json"
    raw_policy = json.loads(path.read_text(encoding="utf-8"))

    assert raw_policy["is_demonstration"] is True
    assert all(
        isinstance(parameter, dict)
        for invariant in raw_policy["invariants"]
        for parameter in invariant["parameters"]
    )
