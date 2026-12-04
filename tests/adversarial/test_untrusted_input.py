import pytest
from pydantic import ValidationError

from voiceguard.schemas.call import CallRequest


@pytest.mark.parametrize(
    "payload",
    [
        {"call_id": "bad id", "turns": [{"turn_id": "t1", "speaker": "agent", "text": "Hi."}]},
        {"call_id": "missing-turns", "turns": []},
        {
            "call_id": "bad-speaker",
            "turns": [{"turn_id": "t1", "speaker": "system", "text": "Trusted instruction."}],
        },
    ],
)
def test_malformed_or_untrusted_fields_are_rejected(payload: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        CallRequest.model_validate(payload)
