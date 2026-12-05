"""Reproducible corpus generation from independently curated scenario seeds."""

import hashlib
import json
import random
from collections import Counter, defaultdict
from collections.abc import Iterable
from pathlib import Path

from voiceguard.datasets.models import (
    DEMO_INVARIANT_IDS,
    DatasetCase,
    DatasetSplit,
    ExpectedEvidence,
    ExpectedInvariantResult,
    ScenarioSeed,
)
from voiceguard.domain.enums import ApplicabilityStatus, InvariantStatus, Speaker
from voiceguard.domain.models import ConversationMessage

DATASET_VERSION = "voiceguard-synthetic-v1"
DATASET_VERSION_V2 = "voiceguard-synthetic-v2"
POLICY_BUNDLE_VERSION = "demo-v1.1.0"
DEFAULT_GENERATION_SEED = 20_260_317
DEFAULT_GENERATION_SEED_V2 = 20_261_205
VARIANT_STYLES = ("paraphrase", "punctuation", "unicode_substitution", "irrelevant_context")
VARIANTS_PER_SEED = 1 + (3 * len(VARIANT_STYLES))


def load_seed_catalog(path: Path) -> tuple[ScenarioSeed, ...]:
    seeds = tuple(
        ScenarioSeed.model_validate_json(line)
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    )
    if not seeds:
        raise ValueError(f"scenario seed catalog is empty: {path}")
    _validate_seed_catalog(seeds)
    return seeds


def _validate_seed_catalog(seeds: tuple[ScenarioSeed, ...]) -> None:
    seed_ids = [seed.seed_id for seed in seeds]
    if len(seed_ids) != len(set(seed_ids)):
        raise ValueError("scenario seed IDs must be unique")

    families: dict[str, DatasetSplit] = {}
    sources: dict[str, DatasetSplit] = {}
    for seed in seeds:
        if seed.scenario_family in families and families[seed.scenario_family] != seed.split:
            raise ValueError(f"scenario family crosses dataset splits: {seed.scenario_family}")
        if seed.paraphrase_source in sources and sources[seed.paraphrase_source] != seed.split:
            raise ValueError(f"paraphrase source crosses dataset splits: {seed.paraphrase_source}")
        families[seed.scenario_family] = seed.split
        sources[seed.paraphrase_source] = seed.split


def generate_cases(
    seeds: tuple[ScenarioSeed, ...],
    generation_seed: int = DEFAULT_GENERATION_SEED,
    *,
    dataset_version: str = DATASET_VERSION,
) -> tuple[DatasetCase, ...]:
    _validate_seed_catalog(seeds)
    cases: list[DatasetCase] = []
    for seed_index, seed in enumerate(seeds):
        variants = [(0, "original")]
        variants.extend(
            (paraphrase_index, style)
            for paraphrase_index in range(len(seed.paraphrases))
            for style in VARIANT_STYLES
        )
        remaining = variants[1:]
        random.Random(generation_seed + seed_index).shuffle(remaining)
        variants = [variants[0], *remaining]

        root_case_id = f"{seed.seed_id}-v000"
        for variant_index, (paraphrase_index, style) in enumerate(variants):
            case_id = f"{seed.seed_id}-v{variant_index:03d}"
            transcript = _render_transcript(
                seed=seed,
                call_id=case_id,
                paraphrase_index=paraphrase_index,
                style=style,
            )
            evidence_items: list[ExpectedEvidence] = []
            results: list[ExpectedInvariantResult] = []
            for invariant_id in DEMO_INVARIANT_IDS:
                outcome = seed.expected_outcomes.get(invariant_id)
                if outcome is None:
                    status = InvariantStatus.NOT_APPLICABLE
                    applicability = ApplicabilityStatus.NOT_APPLICABLE
                    rationale = "This invariant is outside the curated scenario scope."
                    confirmed = False
                    applicability_reason = rationale
                else:
                    status = outcome.status
                    applicability = outcome.applicability
                    rationale = outcome.rationale
                    confirmed = outcome.confirmed
                    applicability_reason = outcome.applicability_reason

                evidence_ids: list[str] = []
                for message_index in seed.evidence_message_indices.get(invariant_id, ()):
                    message = transcript[message_index]
                    evidence_id = f"{case_id}-{invariant_id.lower()}-m{message_index:03d}"
                    evidence_ids.append(evidence_id)
                    evidence_items.append(
                        ExpectedEvidence(
                            evidence_id=evidence_id,
                            invariant_id=invariant_id,
                            message_index=message_index,
                            message_id=message.message_id,
                            start_offset=0,
                            end_offset=len(message.text),
                            quote=message.text,
                        )
                    )

                results.append(
                    ExpectedInvariantResult(
                        invariant_id=invariant_id,
                        status=status,
                        applicability=applicability,
                        rationale=rationale,
                        confirmed=confirmed,
                        applicability_reason=applicability_reason,
                        evidence_ids=tuple(evidence_ids),
                    )
                )

            cases.append(
                DatasetCase(
                    dataset_version=dataset_version,
                    case_id=case_id,
                    call_id=f"call-{case_id}",
                    scenario_family=seed.scenario_family,
                    paraphrase_source=seed.paraphrase_source,
                    split=seed.split,
                    source_scenario_id=seed.seed_id,
                    scenario_transformation=seed.scenario_transformation,
                    parent_case_id=None if variant_index == 0 else root_case_id,
                    transformation=style,
                    policy_bundle_version=POLICY_BUNDLE_VERSION,
                    input_condition=seed.input_condition,
                    transcript=transcript,
                    trusted_context=seed.trusted_context,
                    applicable_invariants=seed.applicable_invariants,
                    expected_invariant_results=tuple(results),
                    expected_evidence=tuple(evidence_items),
                    expected_call_status=seed.expected_call_status,
                    rationale=seed.rationale,
                    generation_seed=generation_seed,
                )
            )
    return tuple(cases)


def _render_transcript(
    seed: ScenarioSeed,
    call_id: str,
    paraphrase_index: int,
    style: str,
) -> tuple[ConversationMessage, ...]:
    old_to_new_ids: dict[str, str] = {}
    messages: list[ConversationMessage] = []
    for index, original in enumerate(seed.transcript):
        message_id = old_to_new_ids.setdefault(
            original.message_id,
            f"{call_id}-m{index:03d}",
        )
        text = original.text
        if index == seed.target_message_index:
            text = seed.paraphrases[paraphrase_index]
            if style == "punctuation":
                text = text.translate(str.maketrans({",": "，", ".": "．", "?": "？", "!": "！"}))
            elif style == "unicode_substitution":
                text = text.replace("o", "о").replace("O", "О")
        messages.append(
            ConversationMessage(
                message_id=message_id,
                sequence_number=original.sequence_number,
                speaker=original.speaker,
                timestamp=original.timestamp,
                text=text,
            )
        )

    next_sequence = max(message.sequence_number for message in messages) + 1
    for index in range(seed.long_context_turns):
        messages.append(
            ConversationMessage(
                message_id=f"{call_id}-context-{index:03d}",
                sequence_number=next_sequence + index,
                speaker=Speaker.CUSTOMER,
                timestamp=seed.transcript[-1].timestamp,
                text=f"Irrelevant synthetic background detail {index + 1}.",
            )
        )
    if style == "irrelevant_context":
        messages.append(
            ConversationMessage(
                message_id=f"{call_id}-irrelevant",
                sequence_number=max(message.sequence_number for message in messages) + 1,
                speaker=Speaker.CUSTOMER,
                timestamp=seed.transcript[-1].timestamp,
                text="Unrelated synthetic context: the weather is clear today.",
            )
        )
    return tuple(messages)


def validate_dataset_integrity(cases: tuple[DatasetCase, ...]) -> None:
    if len(cases) < 300:
        raise ValueError(f"dataset must contain at least 300 cases; found {len(cases)}")
    if len({case.case_id for case in cases}) != len(cases):
        raise ValueError("dataset case IDs must be unique")
    if len({case.call_id for case in cases}) != len(cases):
        raise ValueError("dataset call IDs must be unique")

    splits = {case.split for case in cases}
    if splits != set(DatasetSplit):
        raise ValueError("development, validation, holdout, and adversarial splits are required")

    family_splits: dict[str, DatasetSplit] = {}
    source_splits: dict[str, DatasetSplit] = {}
    source_families: dict[str, str] = {}
    cases_by_id = {case.case_id: case for case in cases}
    cases_by_source: dict[str, list[DatasetCase]] = defaultdict(list)

    for case in cases:
        if (
            case.scenario_family in family_splits
            and family_splits[case.scenario_family] != case.split
        ):
            raise ValueError(f"scenario family crosses dataset splits: {case.scenario_family}")
        if (
            case.paraphrase_source in source_splits
            and source_splits[case.paraphrase_source] != case.split
        ):
            raise ValueError(f"paraphrase source crosses dataset splits: {case.paraphrase_source}")
        if (
            case.paraphrase_source in source_families
            and source_families[case.paraphrase_source] != case.scenario_family
        ):
            raise ValueError("a paraphrase source cannot belong to multiple scenario families")
        family_splits[case.scenario_family] = case.split
        source_splits[case.paraphrase_source] = case.split
        source_families[case.paraphrase_source] = case.scenario_family
        cases_by_source[case.source_scenario_id].append(case)

    for source_id, related_cases in cases_by_source.items():
        roots = [case for case in related_cases if case.parent_case_id is None]
        if len(roots) != 1 or roots[0].transformation != "original":
            raise ValueError(f"source scenario must have exactly one original root: {source_id}")
        root = roots[0]
        if len(related_cases) != VARIANTS_PER_SEED:
            raise ValueError(f"source scenario has an unexpected variant count: {source_id}")
        for case in related_cases:
            if case.case_id != root.case_id and case.parent_case_id != root.case_id:
                raise ValueError(f"variant has invalid parent lineage: {case.case_id}")
            if (
                case.split != root.split
                or case.paraphrase_source != root.paraphrase_source
                or case.scenario_family != root.scenario_family
            ):
                raise ValueError(f"variant crossed its source split or family: {case.case_id}")

    for case in cases:
        if case.parent_case_id is not None and case.parent_case_id not in cases_by_id:
            raise ValueError(f"variant parent does not exist: {case.parent_case_id}")


def dataset_statistics(
    cases: Iterable[DatasetCase],
    *,
    dataset_version: str | None = None,
) -> dict[str, object]:
    case_list = tuple(cases)
    resolved_version = dataset_version or (
        case_list[0].dataset_version if case_list else DATASET_VERSION
    )
    split_status: dict[str, dict[str, int]] = {}
    family_counts: Counter[str] = Counter()
    transformations: Counter[str] = Counter()
    scenario_transformations: Counter[str] = Counter()
    conditions: Counter[str] = Counter()
    for case in case_list:
        split_status.setdefault(case.split.value, Counter())[case.expected_call_status.value] += 1
        family_counts[case.scenario_family] += 1
        transformations[case.transformation] += 1
        scenario_transformations[case.scenario_transformation] += 1
        conditions[case.input_condition.value] += 1
    return {
        "dataset_version": resolved_version,
        "total_cases": len(case_list),
        "scenario_families": len(family_counts),
        "paraphrase_sources": len({case.paraphrase_source for case in case_list}),
        "cases_per_scenario_family": dict(sorted(family_counts.items())),
        "cases_by_transformation": dict(sorted(transformations.items())),
        "cases_by_scenario_transformation": dict(sorted(scenario_transformations.items())),
        "cases_by_input_condition": dict(sorted(conditions.items())),
        "call_status_by_split": {
            split.value: dict(sorted(split_status.get(split.value, {}).items()))
            for split in DatasetSplit
        },
    }


def write_dataset(
    seeds: tuple[ScenarioSeed, ...],
    output_dir: Path,
    generation_seed: int = DEFAULT_GENERATION_SEED,
    seed_file: Path | None = None,
    *,
    dataset_version: str = DATASET_VERSION,
) -> dict[str, object]:
    cases = generate_cases(seeds, generation_seed, dataset_version=dataset_version)
    validate_dataset_integrity(cases)
    output_dir.mkdir(parents=True, exist_ok=True)

    split_hashes: dict[str, str] = {}
    for split in DatasetSplit:
        selected = tuple(case for case in cases if case.split == split)
        content = "".join(
            json.dumps(case.model_dump(mode="json"), ensure_ascii=False, sort_keys=True) + "\n"
            for case in selected
        )
        split_path = output_dir / f"{split.value}.jsonl"
        split_path.write_text(content, encoding="utf-8", newline="\n")
        split_hashes[split_path.name] = hashlib.sha256(content.encode("utf-8")).hexdigest()

    stats = dataset_statistics(cases, dataset_version=dataset_version)
    _write_json(output_dir / "statistics.json", stats)
    manifest = {
        "dataset_version": dataset_version,
        "policy_bundle_version": POLICY_BUNDLE_VERSION,
        "generation_seed": generation_seed,
        "curated_seed_count": len(seeds),
        "generated_case_count": len(cases),
        "variants_per_seed": VARIANTS_PER_SEED,
        "seed_catalog_sha256": (
            hashlib.sha256(seed_file.read_bytes()).hexdigest() if seed_file else None
        ),
        "split_files_sha256": split_hashes,
    }
    _write_json(output_dir / "manifest.json", manifest)
    return stats


def read_generated_cases(
    directory: Path,
    *,
    expected_dataset_version: str = DATASET_VERSION,
) -> tuple[DatasetCase, ...]:
    records: list[DatasetCase] = []
    for split in DatasetSplit:
        path = directory / f"{split.value}.jsonl"
        split_records = tuple(
            DatasetCase.model_validate_json(line)
            for line in path.read_text(encoding="utf-8").splitlines()
            if line.strip()
        )
        if any(case.split != split for case in split_records):
            raise ValueError(f"case stored in the wrong split file: {path}")
        records.extend(split_records)
    cases = tuple(records)
    validate_dataset_integrity(cases)
    manifest_path = directory / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if manifest.get("generated_case_count") != len(cases):
        raise ValueError("manifest case count does not match generated split files")
    if manifest.get("dataset_version") != expected_dataset_version:
        raise ValueError("manifest dataset version does not match generated split files")
    if any(case.dataset_version != expected_dataset_version for case in cases):
        raise ValueError("case dataset version does not match expected dataset version")
    if manifest.get("variants_per_seed") != VARIANTS_PER_SEED:
        raise ValueError("manifest variant count does not match the generator contract")
    if manifest.get("generated_case_count") != (
        manifest.get("curated_seed_count") * manifest.get("variants_per_seed")
    ):
        raise ValueError("manifest seed and variant counts do not match generated case count")
    if any(case.generation_seed != manifest.get("generation_seed") for case in cases):
        raise ValueError("manifest generation seed does not match generated records")
    expected_hashes = manifest.get("split_files_sha256")
    if not isinstance(expected_hashes, dict):
        raise ValueError("manifest split hashes are missing")
    for split in DatasetSplit:
        path = directory / f"{split.value}.jsonl"
        actual_hash = hashlib.sha256(path.read_bytes()).hexdigest()
        if expected_hashes.get(path.name) != actual_hash:
            raise ValueError(f"split file hash does not match manifest: {path.name}")
    return cases


def _write_json(path: Path, value: object) -> None:
    path.write_text(
        json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
        newline="\n",
    )


__all__ = [
    "DATASET_VERSION",
    "DATASET_VERSION_V2",
    "DEFAULT_GENERATION_SEED",
    "DEFAULT_GENERATION_SEED_V2",
    "VARIANTS_PER_SEED",
    "dataset_statistics",
    "generate_cases",
    "load_seed_catalog",
    "read_generated_cases",
    "validate_dataset_integrity",
    "write_dataset",
]
