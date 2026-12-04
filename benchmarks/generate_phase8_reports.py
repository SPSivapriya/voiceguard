"""Combine coverage, pytest, and frozen evaluation outputs into Phase 8 summaries."""

import json
import re
import xml.etree.ElementTree as ET
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
REPORT_DIRECTORY = PROJECT_ROOT / "data" / "generated" / "phase8"
INVARIANT_PATTERN = re.compile(r"INV-0[1-8]")

FAILURE_CASES = {
    "database_unavailable": ("test_database_unavailable_is_reported_as_retryable_service_error",),
    "worker_exception": ("test_unexpected_worker_exception_is_retried_without_safe_fallback",),
    "queue_retry_exhaustion": ("test_retry_limit_and_exponential_backoff_are_enforced",),
    "lease_recovery": ("test_expired_worker_lease_recovers_job_for_retry",),
    "ai_provider_timeout": ("test_timeout_and_provider_unavailability_are_retryable_failures",),
    "invalid_configuration": ("test_invalid_queue_and_worker_configurations_are_rejected",),
    "partial_processing": ("test_contextual_provider_failure_persists_review_audit",),
    "storage_failure": ("test_persistence_failure_is_recorded_and_never_returns_audit",),
}


def _read_tests(path: Path) -> list[dict[str, str]]:
    root = ET.parse(path).getroot()
    tests = []
    for element in root.iter("testcase"):
        outcome = "passed"
        if element.find("failure") is not None:
            outcome = "failed"
        elif element.find("error") is not None:
            outcome = "error"
        elif element.find("skipped") is not None:
            outcome = "skipped"
        tests.append(
            {
                "classname": element.attrib.get("classname", ""),
                "name": element.attrib.get("name", ""),
                "outcome": outcome,
            }
        )
    return tests


def _write_json(path: Path, payload: object) -> None:
    path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
        newline="\n",
    )


def generate_phase8_reports(report_directory: Path = REPORT_DIRECTORY) -> dict[str, object]:
    coverage = json.loads((report_directory / "coverage.json").read_text(encoding="utf-8"))
    tests = _read_tests(report_directory / "pytest-junit.xml")
    holdout = json.loads((report_directory / "holdout_evaluation.json").read_text(encoding="utf-8"))
    adversarial_evaluation = json.loads(
        (report_directory / "adversarial_evaluation.json").read_text(encoding="utf-8")
    )

    module_coverage = {
        path: {
            "statements": details["summary"]["num_statements"],
            "covered_statements": details["summary"]["covered_lines"],
            "missing_statements": details["summary"]["missing_lines"],
            "coverage_percent": details["summary"]["percent_covered"],
            "branches": details["summary"].get("num_branches", 0),
            "covered_branches": details["summary"].get("covered_branches", 0),
            "missing_branches": details["summary"].get("missing_branches", 0),
        }
        for path, details in sorted(coverage["files"].items())
    }
    _write_json(
        report_directory / "coverage_by_module.json",
        {"overall": coverage["totals"], "modules": module_coverage},
    )

    per_invariant: dict[str, dict[str, int]] = {
        f"INV-{number:02d}": {"passed": 0, "failed": 0, "error": 0, "skipped": 0}
        for number in range(1, 9)
    }
    for test in tests:
        if "test_deterministic_invariants" not in test["classname"]:
            continue
        for invariant_id in set(INVARIANT_PATTERN.findall(test["name"])):
            per_invariant[invariant_id][test["outcome"]] += 1
    for invariant_id, results in per_invariant.items():
        results["total"] = sum(results.values())
        if results["total"] == 0:
            raise ValueError(f"No invariant tests were found for {invariant_id}.")
        results.update(holdout["invariants"][invariant_id])
    _write_json(
        report_directory / "per_invariant_test_results.json",
        {
            "test_source": "tests/invariants/test_deterministic_invariants.py",
            "holdout_split": holdout["dataset_split"],
            "policy_bundle_version": holdout["policy_bundle_version"],
            "invariants": per_invariant,
        },
    )

    adversarial_tests = [test for test in tests if "tests.adversarial" in test["classname"]]
    if not adversarial_tests:
        raise ValueError("No adversarial pytest cases were found.")
    _write_json(
        report_directory / "adversarial_test_report.json",
        {
            "pytest_cases": len(adversarial_tests),
            "pytest_outcomes": {
                outcome: sum(test["outcome"] == outcome for test in adversarial_tests)
                for outcome in ("passed", "failed", "error", "skipped")
            },
            "dataset_evaluation": adversarial_evaluation,
        },
    )

    recovery: dict[str, dict[str, object]] = {}
    for category, markers in FAILURE_CASES.items():
        matching = [test for test in tests if any(marker in test["name"] for marker in markers)]
        recovery[category] = {
            "cases": matching,
            "passed": sum(test["outcome"] == "passed" for test in matching),
            "failed": sum(test["outcome"] == "failed" for test in matching),
            "errors": sum(test["outcome"] == "error" for test in matching),
            "skipped": sum(test["outcome"] == "skipped" for test in matching),
        }
    recovery_report = {
        "injection_cases": recovery,
        "all_cases_present": all(item["cases"] for item in recovery.values()),
        "all_cases_passed": all(
            item["cases"] and item["failed"] == 0 and item["errors"] == 0
            for item in recovery.values()
        ),
    }
    _write_json(report_directory / "failure_recovery_report.json", recovery_report)
    if not recovery_report["all_cases_present"]:
        raise ValueError("One or more declared failure-injection tests are missing.")
    if not recovery_report["all_cases_passed"]:
        raise AssertionError("One or more failure-injection tests did not pass.")
    return {
        "coverage": coverage["totals"],
        "per_invariant": per_invariant,
        "adversarial_cases": len(adversarial_tests),
        "failure_recovery_categories": len(recovery),
        "holdout_cases": holdout["dataset_case_count"],
    }


def main() -> None:
    result = generate_phase8_reports()
    print(f"Coverage: {result['coverage']['percent_covered']}%")
    print(f"Per-invariant results: {REPORT_DIRECTORY / 'per_invariant_test_results.json'}")
    print(f"Adversarial results: {REPORT_DIRECTORY / 'adversarial_test_report.json'}")
    print(f"Recovery results: {REPORT_DIRECTORY / 'failure_recovery_report.json'}")
    print(f"Holdout cases: {result['holdout_cases']}")


if __name__ == "__main__":
    main()
