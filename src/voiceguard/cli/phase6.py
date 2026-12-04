"""Run the complete offline Phase 6 pipeline with durable SQLite audit records."""

import argparse
import asyncio
import json
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path

from voiceguard.cli.phase5 import DEFAULT_INPUT, DEFAULT_POLICY, read_hybrid_calls
from voiceguard.domain.enums import CallStatus
from voiceguard.evaluators.hybrid import HybridEvaluator
from voiceguard.orchestration.pipeline import EvaluationPipeline
from voiceguard.paths import resolve_project_root
from voiceguard.persistence.sqlite_evaluation import SQLiteEvaluationRepository
from voiceguard.policies.registry import load_policy_bundle

PROJECT_ROOT = resolve_project_root(__file__)
DEFAULT_OUTPUT = PROJECT_ROOT / "data" / "generated" / "phase6_audit_report.json"
DEFAULT_DATABASE = PROJECT_ROOT / "data" / "generated" / "voiceguard-phase6.sqlite3"


async def run(
    *,
    input_path: Path = DEFAULT_INPUT,
    output_path: Path = DEFAULT_OUTPUT,
    policy_path: Path = DEFAULT_POLICY,
    database_path: Path = DEFAULT_DATABASE,
) -> dict[str, object]:
    calls = read_hybrid_calls(input_path)
    policy_bundle = load_policy_bundle(policy_path)
    evaluator = HybridEvaluator(policy_bundle)
    repository = SQLiteEvaluationRepository(database_path)
    pipeline = EvaluationPipeline(evaluator, repository)
    evaluations = []
    for call in calls:
        evaluations.append(
            (
                await pipeline.process(
                    call,
                    idempotency_key=f"phase6-sample:{call.call_id}",
                )
            ).model_dump(mode="json")
        )

    audits = [evaluation["audit"] for evaluation in evaluations]
    statuses = Counter(audit["final_status"] for audit in audits)
    report: dict[str, object] = {
        "report_schema": "voiceguard.phase6.pipeline-report.v1",
        "generated_at": datetime.now(UTC).isoformat(),
        "policy_bundle_version": policy_bundle.version,
        "evaluation_configuration_sha256": evaluator.configuration_digest,
        "storage": "sqlite_wal",
        "summary": {
            "calls_received": len(calls),
            "audits_recorded": len(evaluations),
            "pass": statuses[CallStatus.PASS.value],
            "fail": statuses[CallStatus.FAIL.value],
            "review": statuses[CallStatus.REVIEW.value],
            "confirmed_violations": sum(len(audit["violations"]) for audit in audits),
            "highest_risk_index": max((audit["risk_score"] for audit in audits), default=0),
        },
        "evaluations": evaluations,
    }
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(
        json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, default=DEFAULT_INPUT)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--policy", type=Path, default=DEFAULT_POLICY)
    parser.add_argument("--database", type=Path, default=DEFAULT_DATABASE)
    args = parser.parse_args()
    report = asyncio.run(
        run(
            input_path=args.input,
            output_path=args.output,
            policy_path=args.policy,
            database_path=args.database,
        )
    )
    print(json.dumps(report["summary"], sort_keys=True))


if __name__ == "__main__":
    main()
