"""Regenerate the curated synthetic evaluation corpus and its integrity manifest."""

import argparse
from pathlib import Path

from voiceguard.datasets.generator import (
    DEFAULT_GENERATION_SEED,
    load_seed_catalog,
    write_dataset,
)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed-file", type=Path, default=Path("data/golden/scenario_seeds.jsonl"))
    parser.add_argument("--output-dir", type=Path, default=Path("data/generated/datasets"))
    parser.add_argument("--seed", type=int, default=DEFAULT_GENERATION_SEED)
    args = parser.parse_args()

    seeds = load_seed_catalog(args.seed_file)
    stats = write_dataset(seeds, args.output_dir, args.seed, args.seed_file)
    print(f"Generated {stats['total_cases']} labelled cases in {args.output_dir}")
    print(f"Statistics: {args.output_dir / 'statistics.json'}")


if __name__ == "__main__":
    main()
