from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError

from voiceguard.datasets.generator import read_generated_cases
from voiceguard.datasets.models import DatasetCase

PROJECT_ROOT = Path(__file__).resolve().parents[2]
GENERATED_DIR = PROJECT_ROOT / "data" / "generated" / "datasets"
EVIDENCE_CASE = next(
    candidate for candidate in read_generated_cases(GENERATED_DIR) if candidate.expected_evidence
)


@given(start_offset=st.integers(min_value=1, max_value=1_000))
def test_evidence_offsets_cannot_shift_away_from_the_transcript(start_offset: int) -> None:
    payload = EVIDENCE_CASE.model_dump(mode="python")
    payload["expected_evidence"][0]["start_offset"] = start_offset
    with pytest.raises(ValidationError):
        DatasetCase.model_validate(payload)
