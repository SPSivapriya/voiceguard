"""Evaluate frozen policy/evaluator versions on holdout and adversarial corpora."""

import json
from pathlib import Path

from benchmarks.dataset_evaluation import evaluate_dataset
from voiceguard.datasets.models import DatasetSplit

PROJECT_ROOT = Path(__file__).resolve().parents[1]
POLICY_VERSION = "demo-v1.1.0"
POLICY_PATH = PROJECT_ROOT / "data" / "policies" / f"{POLICY_VERSION}.json"
DATASET_DIRECTORY = PROJECT_ROOT / "data" / "generated" / "datasets"
DATASET_V2_DIRECTORY = PROJECT_ROOT / "data" / "generated" / "datasets_v2"
REPORT_DIRECTORY = PROJECT_ROOT / "data" / "generated" / "phase8"
SPLITS = (
    (DatasetSplit.HOLDOUT, "holdout_evaluation.json"),
    (DatasetSplit.ADVERSARIAL, "adversarial_evaluation.json"),
)
V2_SPLITS = (
    (DatasetSplit.HOLDOUT, "holdout_v2_evaluation.json"),
    (DatasetSplit.ADVERSARIAL, "adversarial_v2_evaluation.json"),
)


def generate_phase8_evaluation_reports(
    report_directory: Path = REPORT_DIRECTORY,
) -> dict[str, dict[str, object]]:
    reports = {}
    for split, filename in SPLITS:
        report = evaluate_dataset(
            DATASET_DIRECTORY / f"{split.value}.jsonl",
            POLICY_PATH,
            expected_split=split,
            evaluation_protocol=(
                f"frozen-{POLICY_VERSION}-deterministic-no-rule-or-threshold-selection"
            ),
        )
        report_directory.mkdir(parents=True, exist_ok=True)
        (report_directory / filename).write_text(
            json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
            newline="\n",
        )
        reports[split.value] = report

    if DATASET_V2_DIRECTORY.is_dir() and (DATASET_V2_DIRECTORY / "holdout.jsonl").is_file():
        for split, filename in V2_SPLITS:
            report = evaluate_dataset(
                DATASET_V2_DIRECTORY / f"{split.value}.jsonl",
                POLICY_PATH,
                expected_split=split,
                evaluation_protocol=(
                    f"frozen-{POLICY_VERSION}-v2-independent-no-rule-or-threshold-selection"
                ),
            )
            (report_directory / filename).write_text(
                json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
                encoding="utf-8",
                newline="\n",
            )
            reports[f"v2_{split.value}"] = report
    return reports


def main() -> None:
    reports = generate_phase8_evaluation_reports()
    for split, report in reports.items():
        print(
            f"{split}: {report['dataset_case_count']} cases, "
            f"{report['evaluated_invariant_calls']} invariant evaluations, "
            f"policy={report['policy_bundle_version']}"
        )
        print(f"Report: {REPORT_DIRECTORY / f'{split}_evaluation.json'}")


if __name__ == "__main__":
    main()
