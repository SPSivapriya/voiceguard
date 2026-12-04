from hypothesis import given
from hypothesis import strategies as st

from voiceguard.preprocessing.redact import canonical_transcript, redact_call, transcript_digest
from voiceguard.schemas.call import CallRequest


@given(st.text(min_size=1, max_size=100).filter(lambda value: bool(value.strip())))
def test_redacted_transcript_digest_is_stable(text: str) -> None:
    call = CallRequest(
        call_id="property-call",
        turns=[{"turn_id": "turn-1", "speaker": "customer", "text": text}],
    )

    first = transcript_digest(canonical_transcript(redact_call(call)))
    second = transcript_digest(canonical_transcript(redact_call(call)))

    assert first == second
