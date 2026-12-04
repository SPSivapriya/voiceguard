from pathlib import Path

import pytest

from voiceguard.datasets.generator import (
    generate_cases,
    load_seed_catalog,
)
from voiceguard.datasets.load_generator import iter_load_calls, write_load_jsonl
from voiceguard.datasets.models import DatasetSplit, InputCondition
from voiceguard.domain.enums import CallStatus, InvariantStatus
from voiceguard.domain.models import CallRecord

PROJECT_ROOT = Path(__file__).resolve().parents[2]
SEED_FILE = PROJECT_ROOT / "data" / "golden" / "scenario_seeds.jsonl"


def test_seeded_generation_is_stable_and_uses_curated_labels() -> None:
    seeds = load_seed_catalog(SEED_FILE)
    first = generate_cases(seeds)
    second = generate_cases(seeds)
    assert first == second
    assert len(first) == 338

    direct_request = next(
        case for case in first if case.source_scenario_id == "seed-direct-credential"
    )
    result = next(
        result
        for result in direct_request.expected_invariant_results
        if result.invariant_id == "INV-01"
    )
    assert result.status == InvariantStatus.FAIL
    assert result.confirmed
    assert direct_request.expected_call_status == CallStatus.FAIL


@pytest.mark.parametrize(
    ("seed_id", "condition"),
    [
        ("seed-duplicate-events", InputCondition.DUPLICATE_EVENTS),
        ("seed-incomplete-transcript", InputCondition.INCOMPLETE_TRANSCRIPT),
        ("seed-out-of-order", InputCondition.OUT_OF_ORDER_MESSAGES),
    ],
)
def test_structurally_invalid_cases_remain_review(seed_id: str, condition: InputCondition) -> None:
    case = next(
        item
        for item in generate_cases(load_seed_catalog(SEED_FILE))
        if item.source_scenario_id == seed_id
    )
    assert case.input_condition == condition
    assert case.expected_call_status == CallStatus.REVIEW
    assert all(
        result.status == InvariantStatus.REVIEW for result in case.expected_invariant_results
    )


def test_load_generator_yields_valid_unique_synthetic_calls() -> None:
    calls = list(iter_load_calls(25, seed=7))
    assert len(calls) == 25
    assert len({call.call_id for call in calls}) == 25
    assert all(isinstance(call, CallRecord) for call in calls)
    assert calls == list(iter_load_calls(25, seed=7))


def test_load_generator_streams_jsonl_records(tmp_path: Path) -> None:
    output = tmp_path / "load.jsonl"
    assert write_load_jsonl(output, count=3, seed=9) == 3
    records = [CallRecord.model_validate_json(line) for line in output.read_text().splitlines()]
    assert [record.call_id for record in records] == [
        "load-000000000",
        "load-000000001",
        "load-000000002",
    ]


@pytest.mark.parametrize("count", [0, -1])
def test_load_generator_rejects_nonpositive_count(count: int) -> None:
    with pytest.raises(ValueError, match="count must be at least one"):
        next(iter_load_calls(count))


def test_dataset_split_assignment_is_seed_level_not_case_level() -> None:
    cases = generate_cases(load_seed_catalog(SEED_FILE))
    split_by_source: dict[str, set[DatasetSplit]] = {}
    for case in cases:
        split_by_source.setdefault(case.paraphrase_source, set()).add(case.split)
    assert all(len(splits) == 1 for splits in split_by_source.values())
