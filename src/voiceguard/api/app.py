"""Versioned FastAPI adapter for durable, asynchronous VoiceGuard auditing."""

import asyncio
import os
import sqlite3
import time
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated

from fastapi import FastAPI, Header, HTTPException, Query, Response
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles

from voiceguard.api.context import (
    EmptyTrustedContextResolver,
    TrustedContextResolver,
    TrustedContextUnavailable,
)
from voiceguard.api.queries import (
    query_audits,
    query_call_detail,
    query_calls,
    query_monitoring,
    query_overview,
)
from voiceguard.domain.models import CallRecord, PolicyBundle
from voiceguard.evaluators.hybrid import HybridEvaluator
from voiceguard.orchestration.pipeline import EvaluationPipeline
from voiceguard.paths import resolve_project_root
from voiceguard.persistence.sqlite import IdempotencyConflict
from voiceguard.persistence.sqlite_evaluation import SQLiteEvaluationRepository
from voiceguard.policies.registry import load_policy_bundle, policy_bundle_digest
from voiceguard.queue.contracts import EnqueueResult, QueueMetrics, QueueSubmission
from voiceguard.queue.protocols import DurableCallQueue
from voiceguard.queue.sqlite import QueueConflict, SQLiteCallQueue
from voiceguard.queue.workers import WorkerPool
from voiceguard.schemas.submission import CallBatchRequest, CallSubmission

PROJECT_ROOT = resolve_project_root(__file__)
DEFAULT_POLICY_PATH = PROJECT_ROOT / "data" / "policies" / "demo-v1.1.0.json"
DEFAULT_POLICY_DIRECTORY = PROJECT_ROOT / "data" / "policies"
DEFAULT_SAMPLE_PATH = PROJECT_ROOT / "data" / "sample" / "phase5_calls.jsonl"
DEFAULT_FRONTEND_DIST = PROJECT_ROOT / "frontend" / "dist"


def _environment_integer(name: str, default: int) -> int:
    value = os.environ.get(name)
    if value is None:
        return default
    try:
        return int(value)
    except ValueError as error:
        raise ValueError(f"{name} must be an integer") from error


def create_app(
    database_path: str | Path | None = None,
    *,
    policy_bundle: PolicyBundle | None = None,
    policy_directory: str | Path = DEFAULT_POLICY_DIRECTORY,
    trusted_context_resolver: TrustedContextResolver | None = None,
    worker_concurrency: int | None = None,
    queue_capacity: int | None = None,
    retry_limit: int | None = None,
    lease_seconds: float = 300.0,
) -> FastAPI:
    """Create an API with durable queue, Phase 6 repository, and bounded workers."""
    selected_path = database_path or os.environ.get(
        "VOICEGUARD_DATABASE", "data/generated/voiceguard-phase7.sqlite3"
    )
    selected_policy = policy_bundle or load_policy_bundle(DEFAULT_POLICY_PATH)
    evaluator = HybridEvaluator(selected_policy)
    repository = SQLiteEvaluationRepository(selected_path)
    queue: DurableCallQueue = SQLiteCallQueue(
        selected_path,
        configuration_hash=evaluator.configuration_digest,
        capacity=queue_capacity
        if queue_capacity is not None
        else _environment_integer("VOICEGUARD_QUEUE_CAPACITY", 1_000),
        max_attempts=retry_limit
        if retry_limit is not None
        else _environment_integer("VOICEGUARD_MAX_ATTEMPTS", 3),
        lease_seconds=lease_seconds,
    )
    pipeline = EvaluationPipeline(evaluator, repository)
    resolver = trusted_context_resolver or EmptyTrustedContextResolver()
    workers = WorkerPool(
        queue,
        pipeline,
        concurrency=worker_concurrency
        if worker_concurrency is not None
        else _environment_integer("VOICEGUARD_WORKERS", 4),
    )

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        await workers.start()
        try:
            yield
        finally:
            await workers.stop()

    app = FastAPI(title="VoiceGuard Call Audit API", version="1.0.0", lifespan=lifespan)
    app.state.queue = queue
    app.state.repository = repository
    app.state.pipeline = pipeline
    app.state.workers = workers

    @app.get("/api/v1/info")
    async def api_info() -> dict[str, object]:
        return {
            "service": app.title,
            "version": app.version,
            "api_version": "v1",
            "status": "ok",
            "docs": "/docs",
            "redoc": "/redoc",
            "openapi": "/openapi.json",
            "health": "/health",
            "endpoints": {
                "overview": "GET /api/v1/overview",
                "list_calls": "GET /api/v1/calls",
                "submit_call": "POST /api/v1/calls",
                "submit_batch": "POST /api/v1/calls/batch",
                "call_status": "GET /api/v1/calls/{call_id}",
                "call_detail": "GET /api/v1/calls/{call_id}/detail",
                "call_audit": "GET /api/v1/calls/{call_id}/audit",
                "audits": "GET /api/v1/audits",
                "policies": "GET /api/v1/policies",
                "metrics": "GET /api/v1/metrics",
                "monitoring": "GET /api/v1/monitoring",
                "load_demo_sample": "POST /api/v1/demo/load-sample",
            },
        }

    @app.get("/health")
    async def health() -> dict[str, object]:
        try:
            await asyncio.to_thread(queue.health_check)
            await asyncio.to_thread(repository.health_check)
        except sqlite3.Error as error:
            raise HTTPException(status_code=503, detail="database_unavailable") from error
        return {
            "status": "ok",
            "api_version": "v1",
            "workers_running": workers.running,
            "worker_concurrency": workers.concurrency,
        }

    async def resolve_call(submission: CallSubmission):
        try:
            trusted_context = await resolver.resolve(submission)
        except TrustedContextUnavailable as error:
            raise HTTPException(
                status_code=503,
                detail="trusted_context_unavailable",
                headers={"Retry-After": "1"},
            ) from error
        return submission.to_call(trusted_context)

    async def enqueue(
        submissions: tuple[QueueSubmission, ...],
        *,
        started_at: float,
        response: Response,
    ) -> EnqueueResult:
        try:
            result = await asyncio.to_thread(queue.enqueue_many, submissions)
        except (QueueConflict, IdempotencyConflict) as error:
            await _record_api_metric(queue, started_at, accepted=0, rejected=0)
            raise HTTPException(status_code=409, detail=str(error)) from error
        except sqlite3.Error as error:
            raise HTTPException(
                status_code=503,
                detail="queue_database_unavailable",
                headers={"Retry-After": "1"},
            ) from error

        rejected = len(result.rejected_call_ids)
        accepted = len(result.jobs) if result.accepted else 0
        await _record_api_metric(queue, started_at, accepted=accepted, rejected=rejected)
        if not result.accepted:
            response.status_code = 429
            response.headers["Retry-After"] = "1"
            raise HTTPException(
                status_code=429,
                detail={
                    "reason": "queue_capacity_exceeded",
                    "rejected_call_ids": result.rejected_call_ids,
                    "retry_after_seconds": 1,
                },
                headers={"Retry-After": "1"},
            )
        workers.wake()
        return result

    @app.post("/api/v1/calls", response_model=EnqueueResult, status_code=202)
    async def submit_call(
        submission: CallSubmission,
        response: Response,
        idempotency_key: Annotated[
            str, Header(alias="Idempotency-Key", min_length=1, max_length=128)
        ],
    ) -> EnqueueResult:
        started_at = time.perf_counter()
        call = await resolve_call(submission)
        return await enqueue(
            (QueueSubmission(call=call, idempotency_key=idempotency_key),),
            started_at=started_at,
            response=response,
        )

    @app.post("/api/v1/calls/batch", response_model=EnqueueResult, status_code=202)
    async def submit_batch(
        batch: CallBatchRequest,
        response: Response,
        idempotency_key: Annotated[
            str, Header(alias="Idempotency-Key", min_length=1, max_length=128)
        ],
    ) -> EnqueueResult:
        started_at = time.perf_counter()
        calls = await asyncio.gather(*(resolve_call(item) for item in batch.calls))
        submissions = tuple(
            QueueSubmission(
                call=call,
                idempotency_key=f"batch:{idempotency_key}:{call.call_id}",
            )
            for call in calls
        )
        return await enqueue(submissions, started_at=started_at, response=response)

    @app.get("/api/v1/calls")
    async def list_calls(
        limit: Annotated[int, Query(ge=1, le=200)] = 50,
        offset: Annotated[int, Query(ge=0)] = 0,
        status: str | None = None,
        processing_status: str | None = None,
        agent_id: str | None = None,
        severity: str | None = None,
        date: str | None = None,
        search: str | None = None,
    ) -> dict[str, object]:
        try:
            return await asyncio.to_thread(
                query_calls,
                selected_path,
                limit=limit,
                offset=offset,
                status=status,
                processing_status=processing_status,
                agent_id=agent_id,
                severity=severity,
                date=date,
                search=search,
            )
        except sqlite3.Error as error:
            raise HTTPException(status_code=503, detail="database_unavailable") from error

    @app.get("/api/v1/calls/{call_id}")
    async def get_call_status(call_id: str) -> dict[str, object]:
        job, audits = await asyncio.gather(
            asyncio.to_thread(queue.get_latest_job, call_id),
            asyncio.to_thread(repository.list_audits, call_id),
        )
        if job is None and not audits:
            raise HTTPException(status_code=404, detail="call_not_found")
        latest_audit = audits[-1].audit if audits else None
        return {
            "call_id": call_id,
            "job": job,
            "audit_status": latest_audit.final_status.value if latest_audit else None,
            "evaluation_id": latest_audit.evaluation_id if latest_audit else None,
            "audit_history_count": len(audits),
        }

    @app.get("/api/v1/calls/{call_id}/audit")
    async def get_call_audit_history(call_id: str) -> dict[str, object]:
        audits = await asyncio.to_thread(repository.list_audits, call_id)
        job = await asyncio.to_thread(queue.get_latest_job, call_id)
        if not audits and job is None:
            raise HTTPException(status_code=404, detail="call_not_found")
        return {
            "call_id": call_id,
            "evaluations": [report.model_dump(mode="json") for report in audits],
        }

    @app.get("/api/v1/calls/{call_id}/detail")
    async def get_call_detail(call_id: str) -> dict[str, object]:
        try:
            detail = await asyncio.to_thread(
                query_call_detail,
                selected_path,
                call_id,
                queue=queue,
            )
        except sqlite3.Error as error:
            raise HTTPException(status_code=503, detail="database_unavailable") from error
        if detail is None:
            raise HTTPException(status_code=404, detail="call_not_found")
        return detail

    @app.get("/api/v1/overview")
    async def get_overview() -> dict[str, object]:
        try:
            return await asyncio.to_thread(query_overview, selected_path)
        except sqlite3.Error as error:
            raise HTTPException(status_code=503, detail="database_unavailable") from error

    @app.get("/api/v1/audits")
    async def list_audits(
        limit: Annotated[int, Query(ge=1, le=200)] = 50,
        offset: Annotated[int, Query(ge=0)] = 0,
        status: str | None = None,
        policy_version: str | None = None,
        search: str | None = None,
    ) -> dict[str, object]:
        try:
            return await asyncio.to_thread(
                query_audits,
                selected_path,
                limit=limit,
                offset=offset,
                status=status,
                policy_version=policy_version,
                search=search,
            )
        except sqlite3.Error as error:
            raise HTTPException(status_code=503, detail="database_unavailable") from error

    @app.get("/api/v1/policies")
    async def get_policies() -> dict[str, object]:
        directory = Path(policy_directory)
        policy_paths = sorted(directory.glob("*.json"))
        policies = [load_policy_bundle(path) for path in policy_paths]
        if selected_policy.version not in {policy.version for policy in policies}:
            policies.append(selected_policy)
        return {
            "active_policy_version": selected_policy.version,
            "policies": [
                {
                    "bundle_id": policy.bundle_id,
                    "version": policy.version,
                    "label": policy.label,
                    "is_demonstration": policy.is_demonstration,
                    "enabled_invariants": [
                        invariant.invariant_id
                        for invariant in policy.invariants
                        if invariant.enabled
                    ],
                    "invariants": [
                        invariant.model_dump(mode="json") for invariant in policy.invariants
                    ],
                    "sha256": policy_bundle_digest(policy),
                }
                for policy in sorted(policies, key=lambda item: (item.bundle_id, item.version))
            ],
        }

    @app.get("/api/v1/metrics", response_model=QueueMetrics)
    async def get_metrics() -> QueueMetrics:
        try:
            return await asyncio.to_thread(queue.get_metrics)
        except sqlite3.Error as error:
            raise HTTPException(status_code=503, detail="metrics_database_unavailable") from error

    @app.get("/api/v1/monitoring")
    async def get_monitoring() -> dict[str, object]:
        try:
            return await asyncio.to_thread(
                query_monitoring,
                selected_path,
                queue=queue,
                workers=workers,
            )
        except sqlite3.Error as error:
            raise HTTPException(status_code=503, detail="metrics_database_unavailable") from error

    @app.post("/api/v1/demo/load-sample", response_model=EnqueueResult, status_code=202)
    async def load_demo_sample(response: Response) -> EnqueueResult:
        if not DEFAULT_SAMPLE_PATH.is_file():
            raise HTTPException(status_code=404, detail="sample_dataset_not_found")
        started_at = time.perf_counter()
        calls = tuple(
            CallRecord.model_validate_json(line)
            for line in DEFAULT_SAMPLE_PATH.read_text(encoding="utf-8").splitlines()
            if line.strip()
        )
        submissions = tuple(
            QueueSubmission(call=call, idempotency_key=f"demo-sample:{call.call_id}")
            for call in calls
        )
        return await enqueue(submissions, started_at=started_at, response=response)

    _mount_frontend(app, DEFAULT_FRONTEND_DIST)

    return app


def _mount_frontend(app: FastAPI, dist_dir: Path) -> None:
    assets_dir = dist_dir / "assets"
    if assets_dir.is_dir():
        app.mount("/assets", StaticFiles(directory=assets_dir), name="frontend-assets")

    resolved_dist = dist_dir.resolve()
    index_file = dist_dir / "index.html"

    @app.get("/", include_in_schema=False)
    async def serve_root() -> Response:
        if index_file.is_file():
            return FileResponse(index_file)
        return HTMLResponse(
            content=(
                "<html><body><h2>VoiceGuard Dashboard Not Built</h2>"
                "<p>Run <code>npm run build</code> inside <code>frontend/</code>, "
                "or visit <a href='/docs'>/docs</a> and "
                "<a href='/api/v1/info'>/api/v1/info</a>.</p></body></html>"
            ),
            status_code=200,
        )

    @app.get("/{full_path:path}", include_in_schema=False)
    async def serve_spa(full_path: str) -> Response:
        if (
            full_path == "api"
            or full_path.startswith("api/")
            or full_path
            in {
                "docs",
                "redoc",
                "openapi.json",
                "health",
            }
        ):
            raise HTTPException(status_code=404, detail="Not Found")
        if dist_dir.is_dir():
            candidate = (dist_dir / full_path).resolve()
            if candidate.is_relative_to(resolved_dist) and candidate.is_file():
                return FileResponse(candidate)
        if index_file.is_file():
            return FileResponse(index_file)
        raise HTTPException(status_code=404, detail="Not Found")


async def _record_api_metric(
    queue: DurableCallQueue,
    started_at: float,
    *,
    accepted: int,
    rejected: int,
) -> None:
    latency_ms = max(0.0, (time.perf_counter() - started_at) * 1_000)
    try:
        await asyncio.to_thread(
            queue.record_api_ingestion,
            latency_ms=latency_ms,
            accepted=accepted,
            rejected=rejected,
        )
    except sqlite3.Error as error:
        raise HTTPException(
            status_code=503,
            detail="ingestion_metrics_unavailable",
            headers={"Retry-After": "1"},
        ) from error


__all__ = ["create_app"]
