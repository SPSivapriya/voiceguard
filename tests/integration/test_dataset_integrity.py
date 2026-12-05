import json
from collections import Counter
from pathlib import Path

from voiceguard.datasets.generator import (
    DATASET_VERSION_V2,
    DEFAULT_GENERATION_SEED,
    DEFAULT_GENERATION_SEED_V2,
    load_seed_catalog,
    read_generated_cases,
    write_dataset,
)
from voiceguard.datasets.models import DEMO_INVARIANT_IDS, DatasetSplit
from voiceguard.domain.enums import ApplicabilityStatus, CallStatus, InvariantStatus

PROJECT_ROOT = Path(__file__).resolve().parents[2]
SEED_FILE = PROJECT_ROOT / "data" / "golden" / "scenario_seeds.jsonl"
GENERATED_DIR = PROJECT_ROOT / "data" / "generated" / "datasets"
SEED_FILE_V2 = PROJECT_ROOT / "data" / "golden" / "scenario_seeds_v2.jsonl"
GENERATED_DIR_V2 = PROJECT_ROOT / "data" / "generated" / "datasets_v2"


def test_generated_dataset_meets_count_split_and_lineage_contracts() -> None:
    cases = read_generated_cases(GENERATED_DIR)
    assert len(cases) == 338
    assert {case.split for case in cases} == set(DatasetSplit)
    assert len({case.scenario_family for case in cases}) == 26
    assert len({case.paraphrase_source for case in cases}) == 26
    assert {
        "negation",
        "quoted_speech",
        "speaker_role_change",
        "indirect_request",
        "polite_coercion",
        "aggressive_language",
        "message_ordering",
        "text_split_across_turns",
        "contradictory_context",
    }.issubset({case.scenario_transformation for case in cases})
    assert {
        "original",
        "paraphrase",
        "punctuation",
        "unicode_substitution",
        "irrelevant_context",
    } == {case.transformation for case in cases}

    for split in DatasetSplit:
        split_cases = [case for case in cases if case.split == split]
        assert split_cases
        assert len({case.scenario_family for case in split_cases}) == len(
            {case.paraphrase_source for case in split_cases}
        )
    assert all(
        evidence.quote
        == case.transcript[evidence.message_index].text[evidence.start_offset : evidence.end_offset]
        for case in cases
        for evidence in case.expected_evidence
    )


def test_generated_artifacts_are_byte_for_byte_reproducible(tmp_path: Path) -> None:
    seeds = load_seed_catalog(SEED_FILE)
    write_dataset(seeds, tmp_path, DEFAULT_GENERATION_SEED, SEED_FILE)

    for filename in (
        "development.jsonl",
        "validation.jsonl",
        "holdout.jsonl",
        "adversarial.jsonl",
        "manifest.json",
        "statistics.json",
    ):
        assert (tmp_path / filename).read_bytes() == (GENERATED_DIR / filename).read_bytes()

    manifest = json.loads((GENERATED_DIR / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["generated_case_count"] == 338
    assert manifest["generation_seed"] == DEFAULT_GENERATION_SEED


def test_v2_dataset_covers_all_invariants_without_v1_overlap_and_is_reproducible(
    tmp_path: Path,
) -> None:
    v1_seeds = load_seed_catalog(SEED_FILE)
    v2_seeds = load_seed_catalog(SEED_FILE_V2)

    assert {seed.seed_id for seed in v1_seeds}.isdisjoint({seed.seed_id for seed in v2_seeds})
    assert {seed.scenario_family for seed in v1_seeds}.isdisjoint(
        {seed.scenario_family for seed in v2_seeds}
    )
    assert {seed.paraphrase_source for seed in v1_seeds}.isdisjoint(
        {seed.paraphrase_source for seed in v2_seeds}
    )

    v2_cases = read_generated_cases(GENERATED_DIR_V2, expected_dataset_version=DATASET_VERSION_V2)
    assert len(v2_cases) >= 1_000

    holdout_cases = [case for case in v2_cases if case.split == DatasetSplit.HOLDOUT]
    assert any(case.expected_call_status == CallStatus.REVIEW for case in holdout_cases)
    assert any(
        evidence.quote
        == case.transcript[evidence.message_index].text[evidence.start_offset : evidence.end_offset]
        for case in v2_cases
        for evidence in case.expected_evidence
    )

    for invariant_id in DEMO_INVARIANT_IDS:
        counts: Counter[InvariantStatus] = Counter()
        for case in holdout_cases:
            for result in case.expected_invariant_results:
                if (
                    result.invariant_id == invariant_id
                    and result.applicability == ApplicabilityStatus.APPLICABLE
                ):
                    counts[result.status] += 1
        assert counts[InvariantStatus.FAIL] >= 30, (invariant_id, counts)
        assert counts[InvariantStatus.PASS] >= 30, (invariant_id, counts)

    write_dataset(
        v2_seeds,
        tmp_path,
        DEFAULT_GENERATION_SEED_V2,
        SEED_FILE_V2,
        dataset_version=DATASET_VERSION_V2,
    )
    for filename in (
        "development.jsonl",
        "validation.jsonl",
        "holdout.jsonl",
        "adversarial.jsonl",
        "manifest.json",
        "statistics.json",
    ):
        assert (tmp_path / filename).read_bytes() == (GENERATED_DIR_V2 / filename).read_bytes()
