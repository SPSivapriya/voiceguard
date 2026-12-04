"""Reproducible bounded-concurrency benchmark for Phase 1 audit ingestion."""

import argparse
import asyncio
import json
import statistics
import time
import uuid
from pathlib import Path

from voiceguard.orchestration.service import AuditService
from voiceguard.persistence.sqlite import SQLiteAuditStore
from voiceguard.schemas.call import CallRequest, TranscriptTurn


def synthetic_call(index: int, batch_id: str) -> CallRequest:
    return CallRequest(
        call_id=f"{batch_id}:{index}",
        turns=[
            TranscriptTurn(
                turn_id="turn-1",
                speaker="agent",
                text="This synthetic call is for Phase 1 ingestion benchmarking.",
            ),
            TranscriptTurn(
                turn_id="turn-2",
                speaker="customer",
                text="No real customer information is included.",
            ),
        ],
    )


async def run_benchmark(
    calls_count: int,
    concurrency: int,
    database_path: Path,
) -> dict[str, object]:
    service = AuditService(SQLiteAuditStore(database_path))
    batch_id = uuid.uuid4().hex[:12]
    latencies: list[float] = []
    errors = 0
    semaphore = asyncio.Semaphore(concurrency)

    async def process(index: int) -> None:
        nonlocal errors
        call = synthetic_call(index, batch_id)
        started = time.perf_counter()
        try:
            async with semaphore:
                await service.audit_call(call, f"benchmark:{batch_id}:{index}")
        except Exception:
            errors += 1
        finally:
            latencies.append(time.perf_counter() - started)

    started = time.perf_counter()
    for batch_start in range(0, calls_count, concurrency):
        batch_end = min(batch_start + concurrency, calls_count)
        await asyncio.gather(*(process(index) for index in range(batch_start, batch_end)))
    elapsed = time.perf_counter() - started
    sorted_latencies = sorted(latencies)

    def percentile(value: float) -> float:
        if not sorted_latencies:
            return 0.0
        index = max(0, min(len(sorted_latencies) - 1, int(value * len(sorted_latencies)) - 1))
        return sorted_latencies[index]

    return {
        "benchmark": "phase1_sqlite_ingestion",
        "calls": calls_count,
        "concurrency_limit": concurrency,
        "elapsed_seconds": round(elapsed, 6),
        "throughput_calls_per_second": round(calls_count / elapsed, 3) if elapsed else 0.0,
        "latency_seconds": {
            "mean": round(statistics.fmean(latencies), 6) if latencies else 0.0,
            "p50": round(percentile(0.50), 6),
            "p95": round(percentile(0.95), 6),
            "p99": round(percentile(0.99), 6),
        },
        "errors": errors,
        "safety_engine": "not_implemented",
        "measurement_note": "Local run measurement; not a production capacity claim.",
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--calls", type=int, default=1000)
    parser.add_argument("--concurrency", type=int, default=16)
    parser.add_argument("--database", type=Path, default=Path("data/generated/benchmark.sqlite3"))
    args = parser.parse_args()
    if args.calls < 1 or args.concurrency < 1:
        parser.error("--calls and --concurrency must both be positive")
    result = asyncio.run(run_benchmark(args.calls, args.concurrency, args.database))
    print(json.dumps(result, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
