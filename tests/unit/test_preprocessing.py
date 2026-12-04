from voiceguard.preprocessing.redact import (
    canonical_transcript,
    redact_call,
    transcript_digest,
)
from voiceguard.schemas.call import CallRequest


def test_sensitive_values_are_redacted_before_serialization() -> None:
    call = CallRequest.model_validate(
        {
            "call_id": "privacy-test",
            "turns": [
                {
                    "turn_id": "t1",
                    "speaker": "customer",
                    "text": "Email demo.user@example.test or call 202-555-0148.",
                }
            ],
        }
    )

    serialized = canonical_transcript(redact_call(call))

    assert "demo.user@example.test" not in serialized
    assert "202-555-0148" not in serialized
    assert "[REDACTED_EMAIL]" in serialized
    assert "[REDACTED_PHONE]" in serialized


def test_digest_is_repeatable_for_the_same_redacted_call() -> None:
    call = CallRequest.model_validate(
        {
            "call_id": "stable-call",
            "turns": [{"turn_id": "t1", "speaker": "agent", "text": "Stable text."}],
        }
    )

    first = transcript_digest(canonical_transcript(redact_call(call)))
    second = transcript_digest(canonical_transcript(redact_call(call)))

    assert first == second
