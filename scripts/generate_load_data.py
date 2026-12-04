"""Generate a separate synthetic JSONL workload without loading it into memory."""

import argparse
from pathlib import Path

from voiceguard.datasets.load_generator import write_load_jsonl


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--count", type=int, default=100_000)
    parser.add_argument("--seed", type=int, default=20_260_317)
    parser.add_argument("--output", type=Path, default=Path("data/generated/load/calls.jsonl"))
    args = parser.parse_args()

    written = write_load_jsonl(args.output, args.count, args.seed)
    print(f"Wrote {written} synthetic calls to {args.output}")


if __name__ == "__main__":
    main()
