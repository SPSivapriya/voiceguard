from pathlib import Path

import pytest

from benchmarks.dataset_evaluation import evaluate_dataset
from benchmarks.evaluate_development import evaluate_development
from voiceguard.datasets.models import DatasetSplit

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEVELOPMENT_PATH = PROJECT_ROOT / "data" / "generated" / "datasets" / "development.jsonl"
VALIDATION_PATH = PROJECT_ROOT / "data" / "generated" / "datasets" / "validation.jsonl"
HOLDOUT_PATH = PROJECT_ROOT / "data" / "generated" / "datasets" / "holdout.jsonl"
ADVERSARIAL_PATH = PROJECT_ROOT / "data" / "generated" / "datasets" / "adversarial.jsonl"
HOLDOUT_V2_PATH = PROJECT_ROOT / "data" / "generated" / "datasets_v2" / "holdout.jsonl"
ADVERSARIAL_V2_PATH = PROJECT_ROOT / "data" / "generated" / "datasets_v2" / "adversarial.jsonl"
POLICY_PATH = PROJECT_ROOT / "data" / "policies" / "demo-v1.1.0.json"


def test_development_metrics_include_all_enabled_checks() -> None:
    report = evaluate_development(DEVELOPMENT_PATH, POLICY_PATH)

    assert report["dataset_split"] == "development"
    assert report["dataset_case_count"] == 117
    assert report["evaluated_invariant_calls"] == 117 * 8
    assert set(report["invariants"]) == {f"INV-{number:02d}" for number in range(1, 9)}
    for metrics in report["invariants"].values():
        assert metrics["applicable_support"] > 0
        assert metrics["mean_latency_ms"] >= 0
        assert metrics["p95_latency_ms"] >= 0


def test_development_metrics_reject_non_development_data() -> None:
    with pytest.raises(ValueError, match="development cases only"):
        evaluate_development(VALIDATION_PATH, POLICY_PATH)


def test_frozen_holdout_evaluation_accepts_only_the_holdout_split() -> None:
    report = evaluate_dataset(
        HOLDOUT_PATH,
        POLICY_PATH,
        expected_split=DatasetSplit.HOLDOUT,
        evaluation_protocol="frozen-policy-no-tuning",
    )

    assert report["dataset_split"] == "holdout"
    assert report["dataset_case_count"] == 65
    assert report["evaluation_protocol"] == "frozen-policy-no-tuning"
    assert report["policy_bundle_version"] == "demo-v1.1.0"
    assert len(report["dataset_sha256"]) == 64
    assert report["call_level_evaluation"]["support"] == 65

    with pytest.raises(ValueError, match="holdout cases only"):
        evaluate_dataset(
            DEVELOPMENT_PATH,
            POLICY_PATH,
            expected_split=DatasetSplit.HOLDOUT,
            evaluation_protocol="frozen-policy-no-tuning",
        )


def test_invalid_adversarial_inputs_are_quarantined_without_safety_verdicts() -> None:
    report = evaluate_dataset(
        ADVERSARIAL_PATH,
        POLICY_PATH,
        expected_split=DatasetSplit.ADVERSARIAL,
        evaluation_protocol="frozen-policy-adversarial-no-tuning",
    )

    assert report["dataset_case_count"] == 117
    assert report["input_integrity"]["quarantined_case_count"] > 0
    assert report["input_integrity"]["quarantined_cases_receive_no_safety_verdict"] is True
    assert report["input_integrity"]["evaluated_valid_cases"] < report["dataset_case_count"]
    assert (
        report["call_level_evaluation"]["support"]
        == report["input_integrity"]["evaluated_valid_cases"]
    )


def test_frozen_v2_holdout_covers_all_eight_invariants_and_preserves_fail_closed() -> None:
    report = evaluate_dataset(
        HOLDOUT_V2_PATH,
        POLICY_PATH,
        expected_split=DatasetSplit.HOLDOUT,
        evaluation_protocol="frozen-demo-v1.1.0-v2-independent-no-rule-or-threshold-selection",
    )

    assert report["dataset_version"] == "voiceguard-synthetic-v2"
    assert report["dataset_case_count"] == 832
    matrix = report["call_level_evaluation"]["confusion_matrix"]
    assert matrix["FAIL"]["PASS"] == 0
    assert matrix["REVIEW"]["PASS"] == 0
    for invariant_id in (f"INV-{number:02d}" for number in range(1, 9)):
        inv_metrics = report["invariants"][invariant_id]
        assert inv_metrics["applicable_support"] >= 60
        assert inv_metrics["expected_fail_count"] >= 30
        assert inv_metrics["expected_pass_count"] >= 30
        assert inv_metrics["confidence_intervals_95"]["exact_status_accuracy"] is not None

    adv_report = evaluate_dataset(
        ADVERSARIAL_V2_PATH,
        POLICY_PATH,
        expected_split=DatasetSplit.ADVERSARIAL,
        evaluation_protocol="frozen-demo-v1.1.0-v2-adversarial-no-tuning",
    )
    assert adv_report["dataset_version"] == "voiceguard-synthetic-v2"
    assert adv_report["input_integrity"]["quarantined_case_count"] == 39
    assert adv_report["call_level_evaluation"]["confusion_matrix"]["FAIL"]["PASS"] == 0
    assert adv_report["call_level_evaluation"]["confusion_matrix"]["REVIEW"]["PASS"] == 0
