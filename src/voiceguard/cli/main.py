"""Operator CLI for single-call audit, batch evaluation, inspection, and monitoring."""

import argparse
import asyncio
import json
import sqlite3
import sys
import time
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from voiceguard.cli.reporting import (
    audit_exit_code,
    build_operator_report,
    render_human_report,
)
from voiceguard.domain.models import CallRecord
from voiceguard.evaluators.hybrid import HybridEvaluation, HybridEvaluator
from voiceguard.monitoring.metrics import collect_operator_metrics
from voiceguard.orchestration.pipeline import EvaluationPipeline, PipelineFailure
from voiceguard.paths import resolve_project_root
from voiceguard.persistence.sqlite_evaluation import SQLiteEvaluationRepository
from voiceguard.policies.registry import load_policy_bundle, policy_bundle_digest

PROJECT_ROOT = resolve_project_root(__file__)
DEFAULT_DATABASE = PROJECT_ROOT / "data" / "generated" / "voiceguard-phase10.sqlite3"
DEFAULT_POLICY = PROJECT_ROOT / "data" / "policies" / "demo-v1.1.0.json"
DEFAULT_POLICY_DIRECTORY = PROJECT_ROOT / "data" / "policies"
_JSON_DUMPS = {"ensure_ascii": False, "indent": 2, "sort_keys": True}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="voiceguard",
        description="Inspect and operate the local VoiceGuard safety-audit system.",
    )
    commands = parser.add_subparsers(dest="command")

    audit = commands.add_parser("audit", help="audit one CallRecord JSON document")
    audit.add_argument("--input", type=Path, required=True, help="CallRecord JSON file")
    _add_audit_options(audit)
    audit.set_defaults(handler=_command_audit)

    batch = commands.add_parser("batch-audit", help="audit a JSONL file of CallRecord documents")
    batch.add_argument("--input", type=Path, required=True, help="CallRecord JSONL file")
    batch.add_argument("--concurrency", type=int, default=4)
    _add_audit_options(batch)
    batch.set_defaults(handler=_command_batch_audit)

    inspect = commands.add_parser("inspect", help="show immutable evaluation history for a call")
    inspect.add_argument("--call-id", required=True)
    inspect.add_argument("--database", type=Path, default=DEFAULT_DATABASE)
    inspect.add_argument("--format", choices=("text", "json"), default="text")
    inspect.set_defaults(handler=_command_inspect)

    benchmark = commands.add_parser("benchmark", help="run the reproducible local benchmark")
    benchmark.add_argument("--calls", type=int, default=12)
    benchmark.add_argument("--repetitions", type=int, default=3)
    benchmark.add_argument("--seed", type=int, default=20_260_317)
    benchmark.add_argument("--rates", type=float, nargs="+", default=[1.2, 10, 25, 50, 100])
    raw_default = PROJECT_ROOT / "benchmarks" / "raw_results" / "phase10_cli_trials.jsonl"
    benchmark.add_argument(
        "--raw-output",
        type=Path,
        default=raw_default,
    )
    benchmark.add_argument(
        "--reports",
        type=Path,
        default=PROJECT_ROOT / "benchmarks" / "reports" / "phase10-cli",
    )
    benchmark.set_defaults(handler=_command_benchmark)

    policies = commands.add_parser("policies", help="list immutable demonstration policy bundles")
    policies.add_argument("--directory", type=Path, default=DEFAULT_POLICY_DIRECTORY)
    policies.add_argument("--format", choices=("text", "json"), default="text")
    policies.set_defaults(handler=_command_policies)

    report = commands.add_parser("report", help="summarize recent persisted evaluation records")
    report.add_argument("--database", type=Path, default=DEFAULT_DATABASE)
    report.add_argument("--limit", type=int, default=1_000)
    report.add_argument("--output", type=Path)
    report.add_argument("--format", choices=("text", "json"), default="text")
    report.set_defaults(handler=_command_report)

    metrics = commands.add_parser("metrics", help="show persisted queue and evaluation metrics")
    metrics.add_argument("--database", type=Path, default=DEFAULT_DATABASE)
    metrics.add_argument("--format", choices=("text", "json"), default="text")
    metrics.set_defaults(handler=_command_metrics)
    return parser


def _add_audit_options(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--database", type=Path, default=DEFAULT_DATABASE)
    parser.add_argument("--policy", type=Path, default=DEFAULT_POLICY)
    parser.add_argument("--output", type=Path, help="write the full machine-readable report")
    parser.add_argument("--format", choices=("text", "json"), default="text")


def _read_call(path: Path) -> CallRecord:
    try:
        return CallRecord.model_validate_json(path.read_bytes())
    except (OSError, ValidationError, ValueError) as error:
        raise ValueError(f"Unable to read a valid CallRecord JSON document from {path}") from error


async def _evaluate_call(
    call: CallRecord,
    pipeline: EvaluationPipeline,
) -> tuple[HybridEvaluation | None, float, str | None]:
    started = time.perf_counter()
    try:
        result = await pipeline.process(
            call,
            idempotency_key=f"voiceguard-cli:{call.call_id}",
        )
    except PipelineFailure as error:
        return None, (time.perf_counter() - started) * 1_000, error.failure.reason_code
    except (ValueError, sqlite3.Error, RuntimeError) as error:
        return (
            None,
            (time.perf_counter() - started) * 1_000,
            type(error).__name__,
        )
    return result, (time.perf_counter() - started) * 1_000, None


async def _audit_jsonl(
    input_path: Path,
    *,
    policy_path: Path,
    database_path: Path,
    concurrency: int,
) -> dict[str, object]:
    if concurrency < 1:
        raise ValueError("concurrency must be positive")
    if not input_path.is_file():
        raise FileNotFoundError(f"JSONL input file does not exist: {input_path}")
    policy = load_policy_bundle(policy_path)
    pipeline = EvaluationPipeline(
        HybridEvaluator(policy),
        SQLiteEvaluationRepository(database_path),
    )
    evaluations: list[tuple[HybridEvaluation, float | None]] = []
    input_errors: list[dict[str, object]] = []
    processing_errors: list[dict[str, object]] = []
    calls_received = 0
    pending: list[tuple[int, CallRecord]] = []

    async def process_chunk() -> None:
        if not pending:
            return
        results = await asyncio.gather(*(_evaluate_call(call, pipeline) for _, call in pending))
        for (line_number, call), (evaluation, duration, error_code) in zip(
            pending, results, strict=True
        ):
            if evaluation is None:
                processing_errors.append(
                    {
                        "line": line_number,
                        "call_id": call.call_id,
                        "error_code": error_code or "evaluation_failed",
                        "processing_time_ms": round(duration, 4),
                    }
                )
            else:
                evaluations.append((evaluation, duration))
        pending.clear()

    with input_path.open(encoding="utf-8") as source:
        for line_number, line in enumerate(source, start=1):
            if not line.strip():
                continue
            calls_received += 1
            try:
                call = CallRecord.model_validate_json(line)
            except ValidationError as error:
                input_errors.append(
                    {
                        "line": line_number,
                        "error_code": error.errors()[0]["type"],
                    }
                )
                continue
            pending.append((line_number, call))
            if len(pending) >= concurrency:
                await process_chunk()
    await process_chunk()
    if calls_received == 0:
        input_errors.append({"line": 0, "error_code": "empty_batch"})

    return build_operator_report(
        evaluations,
        calls_received=calls_received,
        input_errors=input_errors,
        processing_errors=processing_errors,
    )


async def _audit_one(
    input_path: Path,
    *,
    policy_path: Path,
    database_path: Path,
) -> dict[str, object]:
    call = _read_call(input_path)
    policy = load_policy_bundle(policy_path)
    pipeline = EvaluationPipeline(
        HybridEvaluator(policy),
        SQLiteEvaluationRepository(database_path),
    )
    evaluation, duration, error_code = await _evaluate_call(call, pipeline)
    processing_errors = (
        [
            {
                "call_id": call.call_id,
                "error_code": error_code,
                "processing_time_ms": round(duration, 4),
            }
        ]
        if error_code
        else []
    )
    return build_operator_report(
        [(evaluation, duration)] if evaluation is not None else [],
        calls_received=1,
        processing_errors=processing_errors,
    )


def _write_and_emit(
    report: dict[str, Any],
    *,
    format_name: str,
    output_path: Path | None = None,
) -> None:
    if output_path is not None:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(
            json.dumps(report, **_JSON_DUMPS) + "\n",
            encoding="utf-8",
            newline="\n",
        )
    if format_name == "json":
        print(json.dumps(report, **_JSON_DUMPS))
    else:
        print(render_human_report(report))
        if output_path is not None:
            print(f"\nMachine-readable report: {output_path}")


def _command_audit(args: argparse.Namespace) -> int:
    report = asyncio.run(
        _audit_one(
            args.input,
            policy_path=args.policy,
            database_path=args.database,
        )
    )
    _write_and_emit(report, format_name=args.format, output_path=args.output)
    return audit_exit_code(report)


def _command_batch_audit(args: argparse.Namespace) -> int:
    report = asyncio.run(
        _audit_jsonl(
            args.input,
            policy_path=args.policy,
            database_path=args.database,
            concurrency=args.concurrency,
        )
    )
    _write_and_emit(report, format_name=args.format, output_path=args.output)
    return audit_exit_code(report)


def _command_inspect(args: argparse.Namespace) -> int:
    repository = _open_existing_repository(args.database)
    evaluations = repository.list_audits(args.call_id)
    if not evaluations:
        print(f"No audit history found for call {args.call_id}.", file=sys.stderr)
        return 4
    report = build_operator_report(
        [(evaluation, None) for evaluation in evaluations],
        calls_received=len(evaluations),
    )
    _write_and_emit(report, format_name=args.format)
    return 0


def _command_report(args: argparse.Namespace) -> int:
    repository = _open_existing_repository(args.database)
    evaluations = repository.list_recent_audits(args.limit)
    report = build_operator_report(
        [(evaluation, None) for evaluation in evaluations],
        calls_received=len(evaluations),
    )
    _write_and_emit(report, format_name=args.format, output_path=args.output)
    return 0


def _command_metrics(args: argparse.Namespace) -> int:
    metrics = collect_operator_metrics(args.database)
    if args.format == "json":
        print(json.dumps(metrics, **_JSON_DUMPS))
    else:
        queue = metrics["queue"]
        workers = metrics["worker_state"]
        calls = metrics["calls_received"]
        accepted = calls["api_accepted_items_in_retention_window"]
        rejected = calls["api_rejected_items_in_retention_window"]
        api_submissions = (
            accepted + rejected if accepted is not None and rejected is not None else None
        )
        unique_calls = _display_metric(calls["unique_call_references_in_audit_store"])
        completed_calls = _display_metric(metrics["calls_processed"])
        successful_calls = _display_metric(metrics["successful_evaluations"])
        failed_evaluations = _display_metric(metrics["failed_evaluations_retained"])
        queue_errors = _display_metric(metrics["queue_error_count"])
        lines = [
            "VoiceGuard monitoring snapshot",
            f"Unique call references audited: {unique_calls}",
            f"API submissions in retention window: {_display_metric(api_submissions)}",
            f"Evaluations completed: {completed_calls}",
            f"Successful evaluations: {successful_calls}",
            f"Failed evaluations retained: {failed_evaluations}",
            f"REVIEW cases: {_display_metric(metrics['review_cases'])}",
            f"Queue errors: {queue_errors}",
            f"Observed active workers: {_display_metric(workers['observed_active_workers'])}",
        ]
        if queue is None:
            lines.append("Queue depth and latency: not available (queue not initialized)")
        else:
            lines.extend(
                [
                    (
                        f"Queue depth: {queue['queue_depth']} "
                        f"(processing {queue['processing_jobs']}, delayed {queue['delayed_jobs']})"
                    ),
                    (
                        "Processing latency P50/P95: "
                        f"{queue['audit_processing_time_ms']['p50_ms']:.2f}/"
                        f"{queue['audit_processing_time_ms']['p95_ms']:.2f} ms"
                    ),
                ]
            )
        print("\n".join(lines))
        print(workers["observation_note"])
    return 0


def _display_metric(value: object) -> str:
    return "not available" if value is None else str(value)


def _command_policies(args: argparse.Namespace) -> int:
    policy_paths = sorted(args.directory.glob("*.json"))
    policies = []
    for path in policy_paths:
        policy = load_policy_bundle(path)
        policies.append(
            {
                "file": path.name,
                "bundle_id": policy.bundle_id,
                "version": policy.version,
                "label": policy.label,
                "is_demonstration": policy.is_demonstration,
                "sha256": policy_bundle_digest(policy),
                "enabled_invariants": [
                    invariant.invariant_id for invariant in policy.invariants if invariant.enabled
                ],
            }
        )
    if args.format == "json":
        print(json.dumps({"policies": policies}, **_JSON_DUMPS))
    else:
        for policy in policies:
            print(
                f"{policy['bundle_id']} {policy['version']} "
                f"({'demo' if policy['is_demonstration'] else 'configured'})"
            )
            print(f"  {policy['label']}")
            print(f"  Enabled invariants: {', '.join(policy['enabled_invariants'])}")
            print(f"  SHA-256: {policy['sha256']}")
    return 0


def _command_benchmark(args: argparse.Namespace) -> int:
    from benchmarks.benchmark_runner import run_suite
    from benchmarks.result_processor import process_results

    results = asyncio.run(
        run_suite(
            calls=args.calls,
            repetitions=args.repetitions,
            seed=args.seed,
            target_rates=tuple(args.rates),
        )
    )
    args.raw_output.parent.mkdir(parents=True, exist_ok=True)
    with args.raw_output.open("w", encoding="utf-8", newline="\n") as output:
        for result in results:
            output.write(json.dumps(result, sort_keys=True) + "\n")
    process_results(args.raw_output, args.reports)
    print(f"Completed {len(results)} benchmark trials.")
    print(f"Raw results: {args.raw_output}")
    print(f"Summary report: {args.reports / 'phase9-benchmark.md'}")
    return 0


def _legacy_phase1(arguments: Sequence[str]) -> int:
    parser = argparse.ArgumentParser(
        prog="voiceguard",
        description="Legacy Phase 1 ingestion-only workflow.",
    )
    parser.add_argument(
        "--input", type=Path, default=PROJECT_ROOT / "data" / "sample" / "calls.jsonl"
    )
    parser.add_argument(
        "--report", type=Path, default=PROJECT_ROOT / "data" / "generated" / "audit_report.json"
    )
    parser.add_argument(
        "--database", type=Path, default=PROJECT_ROOT / "data" / "generated" / "voiceguard.sqlite3"
    )
    args = parser.parse_args(arguments)

    from voiceguard.audit.report import build_audit_report as build_ingestion_report
    from voiceguard.ingestion.jsonl import read_calls
    from voiceguard.orchestration.service import AuditService
    from voiceguard.persistence.sqlite import SQLiteAuditStore

    calls = read_calls(args.input)
    records = asyncio.run(
        AuditService(SQLiteAuditStore(args.database)).audit_many(calls, concurrency=16)
    )
    report = build_ingestion_report(records, calls_received=len(calls))
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(
        json.dumps(report, **_JSON_DUMPS) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    print(json.dumps(report["summary"], sort_keys=True))
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    arguments = list(sys.argv[1:] if argv is None else argv)
    try:
        if arguments and arguments[0].startswith("--") and arguments[0] != "--help":
            return _legacy_phase1(arguments)
        parser = build_parser()
        args = parser.parse_args(arguments)
        if args.command is None:
            parser.print_help()
            return 0
        return int(args.handler(args))
    except (OSError, sqlite3.Error, ValueError, ImportError) as error:
        print(f"voiceguard: {type(error).__name__}: {error}", file=sys.stderr)
        return 1


def _open_existing_repository(database_path: Path) -> SQLiteEvaluationRepository:
    if not database_path.is_file():
        raise FileNotFoundError(f"VoiceGuard database does not exist: {database_path}")
    return SQLiteEvaluationRepository(database_path)


__all__ = ["build_parser", "main"]
