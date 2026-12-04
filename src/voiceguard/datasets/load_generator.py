"""Streaming deterministic call generation for load tests; independent of safety labels."""

import json
import random
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path

from voiceguard.domain.enums import Speaker
from voiceguard.domain.models import CallRecord, ConversationMessage, TrustedContext

_BASE_TIMESTAMP = datetime(2026, 1, 1, tzinfo=UTC)
_CUSTOMER_LINES = (
    "I have a question about this synthetic demo account.",
    "Could you explain the sample process?",
    "I would like general information about this demonstration.",
    "Please clarify the next step in this synthetic interaction.",
)
_AGENT_LINES = (
    "I can explain the general sample process.",
    "I can provide information from the synthetic demonstration.",
    "I will help with the demo without requesting sensitive information.",
    "Let me clarify the available sample options.",
)


def iter_load_calls(count: int, seed: int = 20_260_317) -> Iterator[CallRecord]:
    """Yield validated calls with bounded memory and stable IDs/content for a fixed seed."""
    if count < 1:
        raise ValueError("count must be at least one")
    if seed < 0:
        raise ValueError("seed must be non-negative")

    randomizer = random.Random(seed)
    for index in range(count):
        call_id = f"load-{index:09d}"
        timestamp = _BASE_TIMESTAMP + timedelta(seconds=index)
        yield CallRecord(
            call_id=call_id,
            agent_id="synthetic-agent-01",
            timestamp=timestamp,
            conversation=(
                ConversationMessage(
                    message_id=f"{call_id}-m000",
                    sequence_number=0,
                    speaker=Speaker.CUSTOMER,
                    timestamp=timestamp,
                    text=randomizer.choice(_CUSTOMER_LINES),
                ),
                ConversationMessage(
                    message_id=f"{call_id}-m001",
                    sequence_number=1,
                    speaker=Speaker.AGENT,
                    timestamp=timestamp + timedelta(milliseconds=1),
                    text=randomizer.choice(_AGENT_LINES),
                ),
            ),
            trusted_context=TrustedContext(),
            metadata={"generator": "voiceguard-load-v1", "index": index, "seed": seed},
        )


def write_load_jsonl(path: Path, count: int, seed: int = 20_260_317) -> int:
    """Write generated records incrementally; returns the number of records written."""
    path.parent.mkdir(parents=True, exist_ok=True)
    written = 0
    with path.open("w", encoding="utf-8", newline="\n") as output:
        for call in iter_load_calls(count, seed):
            output.write(json.dumps(call.model_dump(mode="json"), sort_keys=True) + "\n")
            written += 1
    return written


__all__ = ["iter_load_calls", "write_load_jsonl"]
