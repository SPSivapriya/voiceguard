"""Measure deterministic invariant outcomes on development data only."""

import argparse
import json
from pathlib import Path

from benchmarks.dataset_evaluation import evaluate_dataset
from voiceguard.datasets.models import DatasetSplit

PROJECT_ROOT = Path(__file__).resolve().parents[1]
POLICY_VERSION = "demo-v1.1.0"
POLICY_PATH = PROJECT_ROOT / "data" / "policies" / f"{POLICY_VERSION}.json"
DEVELOPMENT_PATH = PROJECT_ROOT / "data" / "generated" / "datasets" / "development.jsonl"
REPORT_PATH = PROJECT_ROOT / "data" / "generated" / "engine_development_metrics.json"


def evaluate_development(
    development_path: Path = DEVELOPMENT_PATH,
    policy_path: Path = POLICY_PATH,
) -> dict[str, object]:
    return evaluate_dataset(
        development_path,
        policy_path,
        expected_split=DatasetSplit.DEVELOPMENT,
        evaluation_protocol="development-measurement",
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--development", type=Path, default=DEVELOPMENT_PATH)
    parser.add_argument("--policy", type=Path, default=POLICY_PATH)
    parser.add_argument("--output", type=Path, default=REPORT_PATH)
    args = parser.parse_args()

    report = evaluate_development(args.development, args.policy)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    print(f"Evaluated {report['dataset_case_count']} development calls.")
    print(f"Metrics report: {args.output}")
    print(f"Elapsed: {report['evaluation_duration_ms']} ms")
    for invariant_id, metrics in report["invariants"].items():
        print(
            f"{invariant_id}: support={metrics['applicable_support']}, "
            f"precision={metrics['precision']}, recall={metrics['recall']}, "
            f"F1={metrics['f1']}, reviews={metrics['review_outputs']}"
        )


if __name__ == "__main__":
    main()
