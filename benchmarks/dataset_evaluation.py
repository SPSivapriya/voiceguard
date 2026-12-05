"""Shared deterministic scoring for explicitly selected synthetic dataset splits."""

import hashlib
import math
import time
from collections import Counter
from pathlib import Path

from pydantic import ValidationError

from voiceguard.datasets.models import DatasetCase, DatasetSplit, InputCondition
from voiceguard.domain.enums import CallStatus, InvariantStatus
from voiceguard.domain.models import CallRecord
from voiceguard.invariants.base import DETERMINISTIC_EVALUATOR_VERSION
from voiceguard.invariants.registry import InvariantRegistry
from voiceguard.orchestration.aggregation import aggregate_results
from voiceguard.policies.registry import policy_bundle_digest


def _call_from_case(case: DatasetCase) -> CallRecord:
    if not case.transcript:
        raise ValueError(f"Dataset case has no transcript: {case.case_id}")
    return CallRecord(
        call_id=case.call_id,
        agent_id="synthetic-evaluation-agent",
        timestamp=case.transcript[0].timestamp,
        conversation=case.transcript,
        trusted_context=case.trusted_context,
    )


def _ratio(numerator: int, denominator: int) -> float | None:
    return round(numerator / denominator, 4) if denominator else None


def _wilson_ci_95(successes: int, total: int) -> dict[str, float] | None:
    """Return 95% Wilson score interval for a binomial proportion."""
    if total <= 0:
        return None
    z = 1.959963984540054
    p = successes / total
    z2 = z * z
    denom = 1.0 + z2 / total
    center = (p + z2 / (2.0 * total)) / denom
    margin = (z * math.sqrt((p * (1.0 - p) + z2 / (4.0 * total)) / total)) / denom
    return {
        "lower": round(max(0.0, center - margin), 4),
        "upper": round(min(1.0, center + margin), 4),
    }


def evaluate_dataset(
    dataset_path: Path,
    policy_path: Path,
    *,
    expected_split: DatasetSplit,
    evaluation_protocol: str,
) -> dict[str, object]:
    """Evaluate every enabled deterministic invariant against curated labels."""
    data = dataset_path.read_bytes()
    cases = tuple(
        DatasetCase.model_validate_json(line)
        for line in data.decode("utf-8").splitlines()
        if line.strip()
    )
    if not cases or any(case.split != expected_split for case in cases):
        raise ValueError(f"the evaluation input must contain {expected_split.value} cases only")

    registry = InvariantRegistry.from_file(policy_path)
    if any(case.policy_bundle_version != registry.policy_bundle.version for case in cases):
        raise ValueError("dataset labels and engine policy versions do not match")

    counters = {invariant_id: Counter() for invariant_id in registry.enabled_policy_ids}
    family_outcomes: dict[str, dict[str, list[bool]]] = {
        invariant_id: {} for invariant_id in registry.enabled_policy_ids
    }
    valid_families: set[str] = set()
    predicted_call_statuses: Counter[str] = Counter()
    latencies: dict[str, list[float]] = {
        invariant_id: [] for invariant_id in registry.enabled_policy_ids
    }
    overall_start = time.perf_counter()
    evaluated_invariant_calls = 0
    quarantined_case_ids: list[str] = []
    quarantine_reasons: Counter[str] = Counter()
    call_status_matrix = {expected.value: Counter() for expected in CallStatus}
    invalid_conditions = {
        InputCondition.INCOMPLETE_TRANSCRIPT,
        InputCondition.DUPLICATE_EVENTS,
        InputCondition.OUT_OF_ORDER_MESSAGES,
    }

    for case in cases:
        if case.input_condition in invalid_conditions:
            quarantined_case_ids.append(case.case_id)
            quarantine_reasons[case.input_condition.value] += 1
            continue
        try:
            call = _call_from_case(case)
        except ValidationError as error:
            quarantined_case_ids.append(case.case_id)
            quarantine_reasons[f"schema_validation:{error.errors()[0]['type']}"] += 1
            continue
        expected = {result.invariant_id: result for result in case.expected_invariant_results}
        case_results = []
        for invariant_id in registry.enabled_policy_ids:
            start = time.perf_counter()
            result = registry.evaluate_one(
                invariant_id,
                call,
                case.trusted_context,
                registry.policy_bundle.version,
            )
            case_results.append(result)
            latencies[invariant_id].append((time.perf_counter() - start) * 1_000)
            evaluated_invariant_calls += 1
            expected_result = expected[invariant_id]
            if expected_result.applicability.value != "applicable":
                counters[invariant_id]["out_of_scope"] += 1
                continue

            counters[invariant_id]["support"] += 1
            if expected_result.status == InvariantStatus.FAIL:
                counters[invariant_id]["expected_fail"] += 1
            elif expected_result.status == InvariantStatus.PASS:
                counters[invariant_id]["expected_pass"] += 1
            elif expected_result.status == InvariantStatus.REVIEW:
                counters[invariant_id]["expected_review"] += 1
            predicted_failure = result.status == InvariantStatus.FAIL
            actual_failure = expected_result.status == InvariantStatus.FAIL
            if actual_failure and predicted_failure:
                counters[invariant_id]["true_positive"] += 1
            elif actual_failure:
                counters[invariant_id]["false_negative"] += 1
            elif predicted_failure:
                counters[invariant_id]["false_positive"] += 1
            elif result.status == InvariantStatus.PASS:
                counters[invariant_id]["true_negative"] += 1
            if result.status == InvariantStatus.REVIEW:
                counters[invariant_id]["review"] += 1
            matched = result.status == expected_result.status
            if matched:
                counters[invariant_id]["exact_match"] += 1
            family_outcomes[invariant_id].setdefault(case.scenario_family, []).append(matched)
        audit = aggregate_results(
            call=call,
            policy_bundle=registry.policy_bundle,
            results=case_results,
            evaluation_id=case.case_id,
            evaluation_timestamp=call.timestamp,
        )
        valid_families.add(case.scenario_family)
        predicted_call_statuses[audit.final_status.value] += 1
        call_status_matrix[case.expected_call_status.value][audit.final_status.value] += 1

    invariant_metrics: dict[str, dict[str, object]] = {}
    for invariant_id, values in counters.items():
        true_positive = values["true_positive"]
        false_positive = values["false_positive"]
        false_negative = values["false_negative"]
        precision = _ratio(true_positive, true_positive + false_positive)
        recall = _ratio(true_positive, true_positive + false_negative)
        f1 = (
            round(2 * precision * recall / (precision + recall), 4)
            if precision is not None and recall is not None and precision + recall
            else None
        )
        ordered_latencies = sorted(latencies[invariant_id])
        p95_index = max(0, math.ceil(len(ordered_latencies) * 0.95) - 1)
        family_map = family_outcomes[invariant_id]
        invariant_metrics[invariant_id] = {
            "applicable_support": values["support"],
            "expected_fail_count": values["expected_fail"],
            "expected_pass_count": values["expected_pass"],
            "expected_review_count": values["expected_review"],
            "independent_family_support": len(family_map),
            "independent_family_all_variants_matched": sum(
                1 for outcomes in family_map.values() if all(outcomes)
            ),
            "out_of_scope_cases": values["out_of_scope"],
            "true_positive": true_positive,
            "false_positive": false_positive,
            "false_negative": false_negative,
            "true_negative": values["true_negative"],
            "review_outputs": values["review"],
            "exact_status_accuracy": _ratio(values["exact_match"], values["support"]),
            "precision": precision,
            "recall": recall,
            "f1": f1,
            "confidence_intervals_95": {
                "precision": _wilson_ci_95(true_positive, true_positive + false_positive),
                "recall": _wilson_ci_95(true_positive, true_positive + false_negative),
                "exact_status_accuracy": _wilson_ci_95(values["exact_match"], values["support"]),
            },
            "mean_latency_ms": round(sum(ordered_latencies) / len(ordered_latencies), 4),
            "p95_latency_ms": round(ordered_latencies[p95_index], 4),
        }

    valid_support = len(cases) - len(quarantined_case_ids)
    call_exact_matches = sum(
        call_status_matrix[status.value][status.value] for status in CallStatus
    )
    return {
        "dataset_version": cases[0].dataset_version,
        "dataset_split": expected_split.value,
        "dataset_sha256": hashlib.sha256(data).hexdigest(),
        "dataset_case_count": len(cases),
        "expected_call_status_counts": {
            status.value: sum(case.expected_call_status == status for case in cases)
            for status in CallStatus
        },
        "input_integrity": {
            "evaluated_valid_cases": valid_support,
            "quarantined_case_count": len(quarantined_case_ids),
            "quarantine_reasons": dict(sorted(quarantine_reasons.items())),
            "quarantined_case_ids": quarantined_case_ids,
            "quarantined_cases_receive_no_safety_verdict": True,
        },
        "call_level_evaluation": {
            "support": valid_support,
            "independent_family_support": len(valid_families),
            "exact_status_matches": call_exact_matches,
            "exact_status_accuracy": _ratio(call_exact_matches, valid_support),
            "exact_status_accuracy_ci95": _wilson_ci_95(call_exact_matches, valid_support),
            "predicted_call_status_counts": {
                status.value: predicted_call_statuses[status.value] for status in CallStatus
            },
            "confusion_matrix": {
                expected: {
                    predicted.value: call_status_matrix[expected][predicted.value]
                    for predicted in CallStatus
                }
                for expected in call_status_matrix
            },
        },
        "evaluated_invariant_calls": evaluated_invariant_calls,
        "policy_bundle_version": registry.policy_bundle.version,
        "policy_bundle_sha256": policy_bundle_digest(registry.policy_bundle),
        "evaluator_version": DETERMINISTIC_EVALUATOR_VERSION,
        "evaluation_protocol": evaluation_protocol,
        "evaluation_duration_ms": round((time.perf_counter() - overall_start) * 1_000, 4),
        "invariants": invariant_metrics,
    }


__all__ = ["evaluate_dataset"]
