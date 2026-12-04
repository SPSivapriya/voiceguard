"""Redact common sensitive-looking values before persistence."""

import hashlib
import json
import re

from voiceguard.schemas.call import CallRequest

_EMAIL = re.compile(r"\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b", re.IGNORECASE)
_PHONE = re.compile(r"(?<!\w)(?:\+?1[\s.-]?)?(?:\(\d{3}\)|\d{3})[\s.-]?\d{3}[\s.-]?\d{4}(?!\w)")


def redact_call(call: CallRequest) -> CallRequest:
    """Return a copy with common email and North American phone patterns redacted."""
    turns = [
        turn.model_copy(
            update={
                "text": _PHONE.sub(
                    "[REDACTED_PHONE]",
                    _EMAIL.sub("[REDACTED_EMAIL]", turn.text),
                )
            }
        )
        for turn in call.turns
    ]
    return call.model_copy(update={"turns": turns})


def canonical_transcript(call: CallRequest) -> str:
    """Serialize a validated, preprocessed call deterministically."""
    return json.dumps(
        call.model_dump(mode="json"),
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )


def transcript_digest(canonical_json: str) -> str:
    """Return the SHA-256 digest of the redacted canonical transcript."""
    return hashlib.sha256(canonical_json.encode("utf-8")).hexdigest()
