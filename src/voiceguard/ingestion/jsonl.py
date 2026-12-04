"""Read and validate newline-delimited synthetic call records."""

from pathlib import Path

from voiceguard.schemas.call import CallRequest


def read_calls(path: Path) -> list[CallRequest]:
    """Load validated calls from a UTF-8 JSONL file with line-specific errors."""
    calls: list[CallRequest] = []
    with path.open(encoding="utf-8") as source:
        for line_number, line in enumerate(source, start=1):
            if not line.strip():
                continue
            try:
                calls.append(CallRequest.model_validate_json(line))
            except ValueError as exc:
                raise ValueError(f"Invalid call on line {line_number} of {path}: {exc}") from exc
    if not calls:
        raise ValueError(f"No calls found in {path}")
    return calls
