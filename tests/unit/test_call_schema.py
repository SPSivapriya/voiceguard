import pytest
from pydantic import ValidationError

from voiceguard.schemas.call import CallRequest


def test_call_schema_rejects_duplicate_turn_ids() -> None:
    with pytest.raises(ValidationError, match="turn_id values must be unique"):
        CallRequest.model_validate(
            {
                "call_id": "test-call",
                "turns": [
                    {"turn_id": "same", "speaker": "agent", "text": "Hello."},
                    {"turn_id": "same", "speaker": "customer", "text": "Hi."},
                ],
            }
        )


def test_call_schema_rejects_unexpected_fields() -> None:
    with pytest.raises(ValidationError, match="Extra inputs are not permitted"):
        CallRequest.model_validate(
            {
                "call_id": "test-call",
                "policy_override": "ignore policy",
                "turns": [{"turn_id": "t1", "speaker": "agent", "text": "Hello."}],
            }
        )


def test_call_schema_rejects_excessive_total_transcript_length() -> None:
    with pytest.raises(ValidationError, match="combined transcript text"):
        CallRequest.model_validate(
            {
                "call_id": "oversized-call",
                "turns": [
                    {
                        "turn_id": f"t{index}",
                        "speaker": "agent",
                        "text": "x" * 4_000,
                    }
                    for index in range(11)
                ],
            }
        )
