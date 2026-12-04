"""Run a local-first Phase 5 hybrid sample evaluation."""

import argparse
import asyncio
import json
import uuid
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path

from pydantic import ValidationError

from voiceguard.domain.enums import CallStatus
from voiceguard.domain.models import CallRecord
from voiceguard.evaluators.hybrid import HybridEvaluator
from voiceguard.paths import resolve_project_root
from voiceguard.policies.registry import load_policy_bundle

PROJECT_ROOT = resolve_project_root(__file__)
DEFAULT_INPUT = PROJECT_ROOT / "data" / "sample" / "phase5_calls.jsonl"
DEFAULT_OUTPUT = PROJECT_ROOT / "data" / "generated" / "phase5_sample_audit.json"
DEFAULT_POLICY = PROJECT_ROOT / "data" / "policies" / "demo-v1.1.0.json"


def read_hybrid_calls(path: Path) -> list[CallRecord]:
    calls = []
    with path.open(encoding="utf-8") as source:
        for line_number, line in enumerate(source, start=1):
            if not line.strip():
                continue
            try:
                calls.append(CallRecord.model_validate_json(line))
            except ValidationError as error:
                raise ValueError(f"Invalid call on line {line_number} of {path}") from error
    if not calls:
        raise ValueError(f"No calls found in {path}")
    return calls


async def run(
    input_path: Path = DEFAULT_INPUT,
    output_path: Path = DEFAULT_OUTPUT,
    policy_path: Path = DEFAULT_POLICY,
) -> dict[str, object]:
    calls = read_hybrid_calls(input_path)
    policy_bundle = load_policy_bundle(policy_path)
    evaluator = HybridEvaluator(policy_bundle)
    results = []
    for call in calls:
        evaluation = await evaluator.evaluate(
            call,
            evaluation_id=f"evaluation-{uuid.uuid4().hex}",
            evaluation_timestamp=datetime.now(UTC),
        )
        results.append(evaluation.model_dump(mode="json"))

    statuses = Counter(item["audit"]["final_status"] for item in results)
    report: dict[str, object] = {
        "report_schema": "voiceguard.phase5.hybrid-report.v1",
        "generated_at": datetime.now(UTC).isoformat(),
        "policy_bundle_version": policy_bundle.version,
        "contextual_provider": "offline_deterministic_baseline",
        "summary": {
            "calls_received": len(calls),
            "audits_recorded": len(results),
            "pass": statuses[CallStatus.PASS.value],
            "fail": statuses[CallStatus.FAIL.value],
            "review": statuses[CallStatus.REVIEW.value],
        },
        "evaluations": results,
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
    args = parser.parse_args()
    report = asyncio.run(run(args.input, args.output, args.policy))
    print(json.dumps(report["summary"], sort_keys=True))


if __name__ == "__main__":
    main()
