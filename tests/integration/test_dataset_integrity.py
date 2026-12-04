import json
from pathlib import Path

from voiceguard.datasets.generator import (
    DEFAULT_GENERATION_SEED,
    load_seed_catalog,
    read_generated_cases,
    write_dataset,
)
from voiceguard.datasets.models import DatasetSplit

PROJECT_ROOT = Path(__file__).resolve().parents[2]
SEED_FILE = PROJECT_ROOT / "data" / "golden" / "scenario_seeds.jsonl"
GENERATED_DIR = PROJECT_ROOT / "data" / "generated" / "datasets"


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
