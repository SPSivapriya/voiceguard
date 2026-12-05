"""Summarize repeated trials, calculate paired comparisons, and emit SVG plots."""

import argparse
import html
import json
import random
import statistics
from collections import defaultdict
from pathlib import Path
from typing import Any

THEORETICAL_CALLS_PER_SECOND = 100_000 / 86_400
_METRIC_PATHS: dict[str, tuple[str, ...]] = {
    "throughput_calls_per_second": ("throughput_completed_calls_per_second",),
    "latency_p50_ms": ("latency_ms", "p50"),
    "latency_p95_ms": ("latency_ms", "p95"),
    "latency_p99_ms": ("latency_ms", "p99"),
    "queue_wait_p95_ms": ("queue_wait_ms", "p95"),
    "api_ingestion_p95_ms": ("api_ingestion_ms", "p95"),
    "verification_p95_ms": ("verification_execution_ms", "p95"),
    "pipeline_execution_p95_ms": ("pipeline_execution_ms", "p95"),
    "end_to_end_p95_ms": ("latency_ms", "p95"),
    "accepted_calls": ("accepted_calls",),
    "rejected_calls": ("rejected_calls",),
    "lost_calls": ("lost_calls",),
    "duplicate_audit_effects": ("duplicate_audit_effects",),
    "silent_pass_count": ("silent_pass_count",),
    "max_queue_depth": ("max_queue_depth",),
    "backlog_drain_seconds": ("backlog_drain_seconds",),
    "error_count": ("error_count",),
    "error_rate": ("error_rate",),
    "retry_count": ("retry_count",),
    "retry_rate": ("retry_rate",),
    "cpu_percent_of_one_core": ("cpu_percent_of_one_core",),
    "python_traced_memory_peak_bytes": ("python_traced_memory_peak_bytes",),
    "process_rss_peak_bytes": ("process_rss_peak_bytes",),
    "database_persisted_audits_per_second": ("database_persisted_audits_per_second",),
    "database_bytes_per_second": ("database_bytes_per_second",),
    "worker_utilization_percent": ("worker_utilization_percent",),
    "actual_ai_evaluation_rate": ("actual_ai_evaluation_rate",),
    "actual_mean_applicable_invariants": ("actual_mean_applicable_invariants",),
}


def _value(record: dict[str, Any], path: tuple[str, ...]) -> float | None:
    current: Any = record
    for key in path:
        if not isinstance(current, dict):
            return None
        current = current.get(key)
    if current is None:
        return None
    return float(current)


def _bootstrap_median_ci(
    values: list[float], *, seed: int, samples: int = 2_000
) -> list[float] | None:
    if len(values) < 2:
        return None
    randomizer = random.Random(seed)
    bootstrapped = sorted(
        statistics.median(randomizer.choices(values, k=len(values))) for _ in range(samples)
    )
    low = bootstrapped[max(0, int(0.025 * samples) - 1)]
    high = bootstrapped[min(samples - 1, int(0.975 * samples))]
    return [round(low, 4), round(high, 4)]


def _aggregate(records: list[dict[str, Any]], key: str) -> dict[str, object]:
    path = _METRIC_PATHS[key]
    values = [value for record in records if (value := _value(record, path)) is not None]
    return {
        "median": round(statistics.median(values), 4) if values else None,
        "mean": round(statistics.fmean(values), 4) if values else None,
        "sample_standard_deviation": (
            round(statistics.stdev(values), 4) if len(values) > 1 else None
        ),
        "min": round(min(values), 4) if values else None,
        "max": round(max(values), 4) if values else None,
        "bootstrap_95_percentile_ci_for_median": _bootstrap_median_ci(
            values, seed=len(records) * 100 + len(key)
        ),
        "repetitions": len(values),
    }


def process_results(raw_path: Path, report_directory: Path) -> dict[str, Any]:
    """Create machine-readable summary and a concise human-readable report."""
    records = [
        json.loads(line)
        for line in raw_path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    if not records:
        raise ValueError(f"No benchmark trials found in {raw_path}")
    groups: dict[tuple[str, float], list[dict[str, Any]]] = defaultdict(list)
    for record in records:
        groups[
            (str(record["configuration"]), float(record["target_rate_calls_per_second"]))
        ].append(record)

    summaries: list[dict[str, Any]] = []
    for (configuration, target_rate), trials in sorted(groups.items(), key=lambda item: item[0][1]):
        metrics = {name: _aggregate(trials, name) for name in _METRIC_PATHS}
        sample_counts = [
            int(trial["latency_ms"].get("sample_count") or 0)
            for trial in trials
            if isinstance(trial.get("latency_ms"), dict)
        ]
        p99_reliable = bool(sample_counts) and min(sample_counts) >= 100
        summaries.append(
            {
                "configuration": configuration,
                "target_rate_calls_per_second": target_rate,
                "trial_count": len(trials),
                "p99_reliable": p99_reliable,
                "min_latency_sample_count": min(sample_counts) if sample_counts else None,
                "paired_seeds": [
                    trial["paired_seed"]
                    for trial in sorted(trials, key=lambda row: row["repetition"])
                ],
                "metrics": metrics,
                "workload": {
                    "offered_calls_per_trial": trials[0]["offered_calls"],
                    "valid_input_calls_median": statistics.median(
                        trial["valid_input_calls"] for trial in trials
                    ),
                    "validation_rejections_median": statistics.median(
                        trial["validation_rejections"] for trial in trials
                    ),
                    "adversarial_inputs_median": statistics.median(
                        trial["adversarial_inputs"] for trial in trials
                    ),
                    "average_messages_target": trials[0]["average_messages_target"],
                    "average_message_characters_target": trials[0][
                        "average_message_characters_target"
                    ],
                    "max_applicable_invariants_target": trials[0][
                        "target_max_applicable_invariants"
                    ],
                    "simultaneous_submission_limit": trials[0]["simultaneous_submission_limit"],
                },
            }
        )

    base_trials = {
        int(record["repetition"]): record
        for record in records
        if record["configuration"] == "durable_workers_4"
        and float(record["target_rate_calls_per_second"]) == 50.0
    }
    comparisons: list[dict[str, Any]] = []
    for configuration in sorted({str(record["configuration"]) for record in records}):
        if configuration == "durable_workers_4":
            continue
        variant_trials = {
            int(record["repetition"]): record
            for record in records
            if record["configuration"] == configuration
            and float(record["target_rate_calls_per_second"]) == 50.0
        }
        common_repetitions = sorted(set(base_trials) & set(variant_trials))
        if not common_repetitions:
            continue
        differences = [
            float(variant_trials[rep]["throughput_completed_calls_per_second"])
            - float(base_trials[rep]["throughput_completed_calls_per_second"])
            for rep in common_repetitions
        ]
        comparisons.append(
            {
                "target_rate_calls_per_second": 50.0,
                "baseline": "durable_workers_4",
                "configuration": configuration,
                "paired_repetitions": len(differences),
                "paired_throughput_difference_calls_per_second": {
                    "median": round(statistics.median(differences), 4),
                    "sample_standard_deviation": (
                        round(statistics.stdev(differences), 4) if len(differences) > 1 else None
                    ),
                    "bootstrap_95_percentile_ci_for_median": _bootstrap_median_ci(
                        differences, seed=len(configuration) + 50
                    ),
                    "individual_differences": [round(value, 4) for value in differences],
                },
            }
        )

    output = {
        "report_version": "phase9-summary-v1",
        "raw_results_file": str(raw_path),
        "trial_count": len(records),
        "theoretical_target": {
            "calls_per_day": 100_000,
            "average_calls_per_second": round(THEORETICAL_CALLS_PER_SECOND, 6),
            "status": "calculation only; not a measured capacity",
        },
        "measurement_classification": {
            "local_measurements": True,
            "production_projection": False,
            "production_capacity_claim": False,
            "holdout_or_safety_accuracy_tuning": False,
        },
        "environment": records[0]["environment"],
        "summary_groups": summaries,
        "paired_configuration_comparisons_at_50_calls_per_second": comparisons,
        "interpretation_limits": [
            (
                "Results measure this machine, the synthetic calls, SQLite, and local "
                "mock configuration only."
            ),
            "Target arrival rates are offered-load scenarios, not proven production capacity.",
            (
                "Confidence intervals resample independent trial-level medians; small "
                "repetition counts produce wide and coarse intervals."
            ),
            (
                "P99 from small per-trial samples is an empirical maximum-like tail "
                "statistic and is unstable."
            ),
            "Python-traced memory excludes native allocations and total process resident memory.",
            "The contextual mock has no remote-model or real local-model inference latency.",
        ],
    }
    report_directory.mkdir(parents=True, exist_ok=True)
    json_path = report_directory / "phase9-benchmark.json"
    json_path.write_text(json.dumps(output, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    (report_directory / "phase9-throughput.svg").write_text(
        _render_svg(summaries, metric="throughput_calls_per_second"),
        encoding="utf-8",
    )
    (report_directory / "phase9-p95-latency.svg").write_text(
        _render_svg(summaries, metric="latency_p95_ms"),
        encoding="utf-8",
    )
    (report_directory / "phase9-benchmark.md").write_text(
        _render_markdown(output), encoding="utf-8"
    )
    return output


def _render_markdown(report: dict[str, Any]) -> str:
    lines = [
        "# Phase 9: Local Performance Benchmark",
        "",
        f"- Repeated trials: {report['trial_count']}",
        "- Evidence type: locally measured synthetic workload",
        "- Production capacity claim: **not made**",
        f"- Theoretical average for 100,000 calls/day: "
        f"{report['theoretical_target']['average_calls_per_second']} calls/sec "
        "(calculation only)",
        "",
        "| Configuration | Offered calls/sec | Median completed/sec | "
        "Median P50 (ms) | Median P95 (ms) | Median P99 (ms) | P99 Reliable | "
        "Max Q Depth | Drain (s) | Lost | Dup Audits | Median error rate | Median CPU (% core) |",
        "|---|---:|---:|---:|---:|---:|:---:|---:|---:|---:|---:|---:|---:|",
    ]
    for group in report["summary_groups"]:
        metrics = group["metrics"]
        lines.append(
            "| {configuration} | {rate:g} | {throughput} | {p50} | {p95} | {p99} | "
            "{p99_ok} | {qdepth} | {drain} | {lost} | {dups} | {error} | {cpu} |".format(
                configuration=group["configuration"],
                rate=group["target_rate_calls_per_second"],
                throughput=metrics["throughput_calls_per_second"]["median"],
                p50=metrics["latency_p50_ms"]["median"],
                p95=metrics["latency_p95_ms"]["median"],
                p99=metrics["latency_p99_ms"]["median"],
                p99_ok="Yes" if group.get("p99_reliable") else "No (N<100)",
                qdepth=(
                    metrics["max_queue_depth"]["median"]
                    if metrics["max_queue_depth"]["median"] is not None
                    else "n/a"
                ),
                drain=(
                    metrics["backlog_drain_seconds"]["median"]
                    if metrics["backlog_drain_seconds"]["median"] is not None
                    else "n/a"
                ),
                lost=(
                    metrics["lost_calls"]["median"]
                    if metrics["lost_calls"]["median"] is not None
                    else "n/a"
                ),
                dups=(
                    metrics["duplicate_audit_effects"]["median"]
                    if metrics["duplicate_audit_effects"]["median"] is not None
                    else "n/a"
                ),
                error=metrics["error_rate"]["median"],
                cpu=metrics["cpu_percent_of_one_core"]["median"],
            )
        )
    lines.extend(["", "## Interpretation & Architecture Boundaries", ""])
    lines.extend(f"- {note}" for note in report["interpretation_limits"])
    lines.extend(
        [
            "- **Proposed Production Scale-Out Architecture (Not Implemented):** Single-node "
            "SQLite WAL serializes all writes onto one writer lock (`~15 calls/s` ceiling "
            "with `FULL` WAL sync). Moving beyond ~15 calls/s sustained throughput with strict HA "
            "requires migrating persistence to PostgreSQL (connection pool + "
            "`SELECT ... FOR UPDATE SKIP LOCKED` / group commit) paired with a durable distributed "
            "message broker (Kafka / RabbitMQ / NATS JetStream) and horizontally partitioned "
            "worker pools.",
            "",
        ]
    )
    return "\n".join(lines)


def _render_svg(summaries: list[dict[str, Any]], *, metric: str) -> str:
    groups = [group for group in summaries if group["configuration"] == "durable_workers_4"]
    if not groups:
        groups = summaries
    value_key = (
        "throughput_calls_per_second"
        if metric == "throughput_calls_per_second"
        else "latency_p95_ms"
    )
    values = [
        group["metrics"][value_key]["median"]
        for group in groups
        if group["metrics"][value_key]["median"] is not None
    ]
    max_value = max(values, default=1.0) or 1.0
    width, height = 900, 500
    left, top, chart_width, chart_height = 80, 50, 760, 340
    bars = []
    bar_width = min(90, chart_width / max(len(groups), 1) * 0.55)
    for index, group in enumerate(groups):
        value = group["metrics"][value_key]["median"]
        if value is None:
            continue
        x = left + (index + 0.5) * chart_width / len(groups) - bar_width / 2
        bar_height = value / max_value * chart_height
        y = top + chart_height - bar_height
        label = f"{group['target_rate_calls_per_second']:g}/s"
        bars.append(
            f'<rect x="{x:.1f}" y="{y:.1f}" width="{bar_width:.1f}" '
            f'height="{bar_height:.1f}" fill="#2878b5"/>'
            f'<text x="{x + bar_width / 2:.1f}" y="{y - 8:.1f}" '
            f'text-anchor="middle" font-size="12">{value:.2f}</text>'
            f'<text x="{x + bar_width / 2:.1f}" y="{top + chart_height + 24}" '
            f'text-anchor="middle" font-size="12">{html.escape(label)}</text>'
        )
    title = (
        "Median completed-call throughput by offered rate"
        if value_key == "throughput_calls_per_second"
        else "Median empirical P95 latency by offered rate"
    )
    axis_label = (
        "Calls per second" if value_key == "throughput_calls_per_second" else "Milliseconds"
    )
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
        f'viewBox="0 0 {width} {height}">'
        '<rect width="100%" height="100%" fill="white"/>'
        f'<text x="{width / 2}" y="25" text-anchor="middle" font-size="18">'
        f"{html.escape(title)}</text>"
        f'<line x1="{left}" y1="{top + chart_height}" x2="{left + chart_width}" '
        f'y2="{top + chart_height}" stroke="#333"/>'
        f'<line x1="{left}" y1="{top}" x2="{left}" y2="{top + chart_height}" '
        'stroke="#333"/>'
        + "".join(bars)
        + f'<text transform="translate(22 {top + chart_height / 2}) rotate(-90)" '
        f'text-anchor="middle" font-size="13">{html.escape(axis_label)}</text>'
        '<text x="450" y="475" text-anchor="middle" font-size="11">'
        "Local synthetic measurements only; no production capacity claim."
        "</text></svg>\n"
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--raw", type=Path, default=Path("benchmarks/raw_results/phase9_trials.jsonl")
    )
    parser.add_argument("--reports", type=Path, default=Path("benchmarks/reports"))
    args = parser.parse_args()
    report = process_results(args.raw, args.reports)
    print(
        json.dumps(
            {
                "trials": report["trial_count"],
                "json": str(args.reports / "phase9-benchmark.json"),
                "markdown": str(args.reports / "phase9-benchmark.md"),
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
