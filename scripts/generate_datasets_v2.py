"""Regenerate the voiceguard-synthetic-v2 evaluation corpus and manifest."""

import argparse
from pathlib import Path

from voiceguard.datasets.generator import (
    DATASET_VERSION_V2,
    DEFAULT_GENERATION_SEED_V2,
    load_seed_catalog,
    write_dataset,
)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--seed-file",
        type=Path,
        default=Path("data/golden/scenario_seeds_v2.jsonl"),
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=Path("data/generated/datasets_v2"),
    )
    parser.add_argument("--seed", type=int, default=DEFAULT_GENERATION_SEED_V2)
    args = parser.parse_args()

    seeds = load_seed_catalog(args.seed_file)
    stats = write_dataset(
        seeds,
        args.output_dir,
        args.seed,
        args.seed_file,
        dataset_version=DATASET_VERSION_V2,
    )
    print(f"Generated {stats['total_cases']} labelled v2 cases in {args.output_dir}")
    print(f"Statistics: {args.output_dir / 'statistics.json'}")
    print(f"Manifest: {args.output_dir / 'manifest.json'}")


if __name__ == "__main__":
    main()
