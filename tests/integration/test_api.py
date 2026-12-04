import asyncio
import sqlite3
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

from httpx import ASGITransport, AsyncClient

from voiceguard.api.app import create_app
from voiceguard.api.context import TrustedContextUnavailable
from voiceguard.domain.models import TrustedContext
from voiceguard.schemas.submission import CallSubmission


def submission(call_id: str, text: str) -> dict[str, object]:
    timestamp = datetime(2026, 12, 4, 9, 0, tzinfo=UTC).isoformat()
    return {
        "call_id": call_id,
        "agent_id": "synthetic-agent",
        "timestamp": timestamp,
        "conversation": [
            {
                "message_id": f"{call_id}-message-1",
                "sequence_number": 1,
                "speaker": "agent",
                "timestamp": (datetime.fromisoformat(timestamp) + timedelta(seconds=1)).isoformat(),
                "text": text,
            }
        ],
        "metadata": {"source": "synthetic-test"},
    }


def test_versioned_api_runs_worker_and_returns_audit_history(tmp_path: Path) -> None:
    database_path = tmp_path / "api.sqlite3"
    app = create_app(database_path, worker_concurrency=2, queue_capacity=10)

    async def exercise_api():
        async with app.router.lifespan_context(app):
            async with AsyncClient(
                transport=ASGITransport(app=app),
                base_url="http://voiceguard.test",
            ) as client:
                accepted = await client.post(
                    "/api/v1/calls",
                    headers={"Idempotency-Key": "api-key-1"},
                    json=submission("api-call-1", "Synthetic greeting."),
                )
                assert accepted.status_code == 202
                first_job = accepted.json()["jobs"][0]
                assert first_job["status"] in {"pending", "processing", "completed"}

                deadline = time.monotonic() + 5
                status_response = None
                while time.monotonic() < deadline:
                    status_response = await client.get("/api/v1/calls/api-call-1")
                    if status_response.json()["job"]["status"] == "completed":
                        break
                    await asyncio.sleep(0.02)
                assert status_response is not None
                assert status_response.json()["job"]["status"] == "completed"
                assert status_response.json()["audit_status"] in {"PASS", "FAIL", "REVIEW"}
                assert status_response.json()["audit_history_count"] == 1

                root = await client.get("/")
                info = await client.get("/api/v1/info")
                calls = await client.get("/api/v1/calls")
                detail = await client.get("/api/v1/calls/api-call-1/detail")
                overview = await client.get("/api/v1/overview")
                audits = await client.get("/api/v1/audits")
                monitoring = await client.get("/api/v1/monitoring")
                audit = await client.get("/api/v1/calls/api-call-1/audit")
                policies = await client.get("/api/v1/policies")
                metrics = await client.get("/api/v1/metrics")
                health = await client.get("/health")
                return (
                    root,
                    info,
                    calls,
                    detail,
                    overview,
                    audits,
                    monitoring,
                    audit,
                    policies,
                    metrics,
                    health,
                )

    (
        root,
        info,
        calls,
        detail,
        overview,
        audits,
        monitoring,
        audit,
        policies,
        metrics,
        health,
    ) = asyncio.run(exercise_api())

    assert root.status_code == 200
    assert info.status_code == 200
    assert info.json()["docs"] == "/docs"
    assert info.json()["health"] == "/health"
    assert calls.status_code == 200
    assert calls.json()["total"] == 1
    assert calls.json()["items"][0]["call_id"] == "api-call-1"
    assert calls.json()["items"][0]["agent_id"] == "synthetic-agent"
    assert detail.status_code == 200
    assert detail.json()["transcript_retained"] is True
    assert len(detail.json()["conversation"]) == 1
    assert overview.status_code == 200
    assert overview.json()["calls_audited"] == 1
    assert audits.status_code == 200
    assert audits.json()["total"] == 1
    assert monitoring.status_code == 200
    assert monitoring.json()["queue"]["completed_total"] == 1
    assert audit.status_code == 200
    assert len(audit.json()["evaluations"]) == 1
    assert policies.status_code == 200
    assert any(item["is_demonstration"] for item in policies.json()["policies"])
    assert metrics.status_code == 200
    assert metrics.json()["completed_total"] == 1
    assert metrics.json()["api_ingestion_latency_ms"]["count"] == 1
    assert health.status_code == 200
    with sqlite3.connect(database_path) as connection:
        payload = connection.execute(
            "SELECT payload_json FROM queue_jobs WHERE call_id = 'api-call-1'"
        ).fetchone()[0]
    assert payload is None


def test_repeated_api_submission_is_idempotent_and_payload_change_conflicts(
    tmp_path: Path,
) -> None:
    app = create_app(tmp_path / "idempotent-api.sqlite3", worker_concurrency=1)

    async def submit():
        async with AsyncClient(
            transport=ASGITransport(app=app),
            base_url="http://voiceguard.test",
        ) as client:
            headers = {"Idempotency-Key": "same-api-key"}
            body = submission("same-api-call", "A synthetic call.")
            first, duplicate = await asyncio.gather(
                client.post("/api/v1/calls", headers=headers, json=body),
                client.post("/api/v1/calls", headers=headers, json=body),
            )
            equivalent = await client.post(
                "/api/v1/calls",
                headers={"Idempotency-Key": "different-client-key"},
                json=body,
            )
            changed = await client.post(
                "/api/v1/calls",
                headers=headers,
                json=submission("same-api-call", "Changed transcript."),
            )
            return first, duplicate, equivalent, changed

    first, duplicate, equivalent, changed = asyncio.run(submit())

    assert first.status_code == 202
    assert duplicate.status_code == 202
    assert first.json()["jobs"][0]["job_id"] == duplicate.json()["jobs"][0]["job_id"]
    assert {
        first.json()["jobs"][0]["duplicate"],
        duplicate.json()["jobs"][0]["duplicate"],
    } == {False, True}
    assert equivalent.status_code == 202
    assert equivalent.json()["jobs"][0]["job_id"] == first.json()["jobs"][0]["job_id"]
    assert equivalent.json()["jobs"][0]["duplicate"] is True
    assert changed.status_code == 409


def test_batch_backpressure_is_explicit_and_records_rejections(tmp_path: Path) -> None:
    database_path = tmp_path / "capacity.sqlite3"
    app = create_app(database_path, queue_capacity=1, worker_concurrency=1)

    async def submit():
        async with AsyncClient(
            transport=ASGITransport(app=app),
            base_url="http://voiceguard.test",
        ) as client:
            batch = await client.post(
                "/api/v1/calls/batch",
                headers={"Idempotency-Key": "batch-key"},
                json={
                    "calls": [
                        submission("batch-call-1", "First call."),
                        submission("batch-call-2", "Second call."),
                    ]
                },
            )
            first = await client.post(
                "/api/v1/calls",
                headers={"Idempotency-Key": "single-key-1"},
                json=submission("single-call-1", "Accepted call."),
            )
            saturated = await client.post(
                "/api/v1/calls",
                headers={"Idempotency-Key": "single-key-2"},
                json=submission("single-call-2", "Rejected call."),
            )
            metrics = await client.get("/api/v1/metrics")
            return batch, first, saturated, metrics

    batch, first, saturated, metrics = asyncio.run(submit())

    assert batch.status_code == 429
    assert batch.json()["detail"]["reason"] == "queue_capacity_exceeded"
    assert first.status_code == 202
    assert saturated.status_code == 429
    assert saturated.headers["Retry-After"] == "1"
    assert metrics.json()["queue_depth"] == 1
    assert metrics.json()["rejected_total"] == 3
    with sqlite3.connect(database_path) as connection:
        assert connection.execute("SELECT COUNT(*) FROM queue_rejections").fetchone()[0] == 3
        assert connection.execute("SELECT COUNT(*) FROM queue_jobs").fetchone()[0] == 1


def test_public_api_rejects_client_supplied_trusted_context(tmp_path: Path) -> None:
    app = create_app(tmp_path / "trust-boundary.sqlite3")

    async def submit():
        async with AsyncClient(
            transport=ASGITransport(app=app),
            base_url="http://voiceguard.test",
        ) as client:
            body = submission("untrusted-context-call", "Hello.")
            body["trusted_context"] = {"snapshot_complete": True}
            return await client.post(
                "/api/v1/calls",
                headers={"Idempotency-Key": "untrusted"},
                json=body,
            )

    response = asyncio.run(submit())

    assert response.status_code == 422


def test_trusted_context_failure_is_retryable_and_never_queued(tmp_path: Path) -> None:
    class UnavailableResolver:
        async def resolve(self, _submission: CallSubmission) -> TrustedContext:
            raise TrustedContextUnavailable

    database_path = tmp_path / "context-unavailable.sqlite3"
    app = create_app(
        database_path,
        trusted_context_resolver=UnavailableResolver(),
    )

    async def submit():
        async with AsyncClient(
            transport=ASGITransport(app=app),
            base_url="http://voiceguard.test",
        ) as client:
            return await client.post(
                "/api/v1/calls",
                headers={"Idempotency-Key": "context-down"},
                json=submission("context-down-call", "Hello."),
            )

    response = asyncio.run(submit())

    assert response.status_code == 503
    assert response.headers["Retry-After"] == "1"
    with sqlite3.connect(database_path) as connection:
        assert connection.execute("SELECT COUNT(*) FROM queue_jobs").fetchone()[0] == 0


def test_database_unavailable_is_reported_as_retryable_service_error(
    tmp_path: Path,
) -> None:
    app = create_app(tmp_path / "database-error.sqlite3")

    def unavailable(*_args, **_kwargs):
        raise sqlite3.OperationalError("synthetic database outage")

    app.state.queue.enqueue_many = unavailable

    async def submit():
        async with AsyncClient(
            transport=ASGITransport(app=app),
            base_url="http://voiceguard.test",
        ) as client:
            return await client.post(
                "/api/v1/calls",
                headers={"Idempotency-Key": "database-down"},
                json=submission("database-down-call", "Hello."),
            )

    response = asyncio.run(submit())

    assert response.status_code == 503
    assert response.headers["Retry-After"] == "1"


def test_demo_load_sample_filters_and_legacy_db_compatibility(tmp_path: Path) -> None:
    database_path = tmp_path / "demo-and-filters.sqlite3"
    app = create_app(database_path, worker_concurrency=2, queue_capacity=20)

    async def exercise():
        async with app.router.lifespan_context(app):
            async with AsyncClient(
                transport=ASGITransport(app=app),
                base_url="http://voiceguard.test",
            ) as client:
                loaded = await client.post("/api/v1/demo/load-sample")
                assert loaded.status_code == 202
                assert loaded.json()["accepted"] is True
                assert len(loaded.json()["jobs"]) == 3

                deadline = time.monotonic() + 5
                while time.monotonic() < deadline:
                    overview = await client.get("/api/v1/overview")
                    if overview.json()["calls_audited"] == 3:
                        break
                    await asyncio.sleep(0.02)
                assert overview.json()["fail_count"] == 1
                assert overview.json()["review_count"] == 2

                fail_calls = await client.get("/api/v1/calls?status=FAIL&severity=critical")
                search_calls = await client.get("/api/v1/calls?search=hybrid-sample-003")
                audits = await client.get("/api/v1/audits?status=FAIL&policy_version=demo-v1.1.0")
                detail = await client.get("/api/v1/calls/hybrid-sample-003/detail")
                return fail_calls, search_calls, audits, detail

    fail_calls, search_calls, audits, detail = asyncio.run(exercise())

    assert fail_calls.status_code == 200
    assert fail_calls.json()["total"] == 1
    assert fail_calls.json()["items"][0]["is_demo"] is True
    assert search_calls.json()["total"] == 1
    assert audits.status_code == 200
    assert audits.json()["total"] == 1
    assert detail.status_code == 200
    assert detail.json()["transcript_retained"] is True

    # Simulate legacy DB lacking phase6_call_metadata
    with sqlite3.connect(database_path) as connection:
        connection.execute("DROP TABLE phase6_call_metadata")

    async def read_legacy():
        async with AsyncClient(
            transport=ASGITransport(app=app),
            base_url="http://voiceguard.test",
        ) as client:
            ov = await client.get("/api/v1/overview")
            au = await client.get("/api/v1/audits")
            cl = await client.get("/api/v1/calls")
            return ov, au, cl

    ov, au, cl = asyncio.run(read_legacy())
    assert ov.status_code == 200
    assert ov.json()["calls_audited"] == 3
    assert au.status_code == 200
    assert au.json()["total"] == 3
    assert cl.status_code == 200
    assert cl.json()["total"] == 3
