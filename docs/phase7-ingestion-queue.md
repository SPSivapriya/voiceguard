# Phase 7: Call Ingestion and Concurrent Processing

## Architecture

```text
Client
  │ POST /api/v1/calls[/{batch}]
  ▼
FastAPI + Pydantic ── trusted-context resolver (server-side only)
  │ validated CallRecord
  ▼
SQLite WAL durable queue ── bounded WorkerPool (asyncio)
  │ leased job
  ▼
EvaluationPipeline ── hybrid policy evaluator
  │ immutable report, findings, audit events
  ▼
SQLite evaluation repository
```

The public schema accepts call identity, agent identity, timestamps, messages, and
metadata. It rejects a client-supplied `trusted_context`. The default
`EmptyTrustedContextResolver` returns an incomplete context; it never converts
conversation statements into authorization evidence. A deployment must inject an
authenticated backend resolver before relying on backend facts.

## API contract

| Method and path | Behavior |
| --- | --- |
| `POST /api/v1/calls` | Validate and enqueue one call; returns `202` with job status. |
| `POST /api/v1/calls/batch` | Validate/enqueue up to 100 unique calls atomically. |
| `GET /api/v1/calls/{call_id}` | Return latest queue status and audit summary. |
| `GET /api/v1/calls/{call_id}/audit` | Return immutable audit history. |
| `GET /api/v1/policies` | Return available demonstration policy versions and digests. |
| `GET /api/v1/metrics` | Return queue depth, outcomes, and bounded latency summaries. |
| `GET /health` | Check queue/repository database health and worker state. |

Submissions require an `Idempotency-Key` header. Invalid input returns `422`; reuse of
the same client key with changed content or reuse of a call ID for a different payload
returns `409`; queue capacity returns `429` with `Retry-After`; unavailable storage or
trusted context returns retryable `503`. A batch is atomic: when capacity cannot fit
all new calls, none of those new jobs are enqueued, and hashed rejection records are
written. Existing duplicates in a batch remain deduplicated.

## Idempotency and transaction boundaries

The queue binds `call_id` to the canonical validated payload digest. Its job key is
the Phase 6 fingerprint:

```text
payload_digest = SHA256(canonical_json(CallRecord))
configuration_digest = SHA256(policy + evaluator configuration)
job_key = SHA256(canonical_json(call_id, payload_digest, configuration_digest))
client_scope = SHA256(Idempotency-Key)
```

Under `BEGIN IMMEDIATE`, one transaction checks prior call/client bindings and
capacity, inserts a job and its first event, and records the client mapping. Repeated
content/configuration returns the same job, even with a different client key. Changed
content conflicts; a new policy/evaluator configuration gets a new job and immutable
evaluation. No claim is made of exactly-once delivery.

Workers claim one ready job in a short write transaction, increment its attempt, and
persist a lease owner/expiry and ordered event. Evaluation runs outside that
transaction. The Phase 6 pipeline independently enforces evaluation idempotency and
persists the report. A final short transaction marks the queue job completed or
schedules retry. If a worker exits after evaluation but before queue completion, lease
expiry permits redelivery; the pipeline returns the existing evaluation rather than
creating duplicate audit effects. SQLite `BEGIN IMMEDIATE`, unique constraints, and
busy timeout serialize claims/writes. Worker concurrency is bounded per API process.

Retryable failures use capped exponential backoff:
`min(retry_max_seconds, retry_base_seconds * 2**(attempt-1))`. A job becomes terminal
after `VOICEGUARD_MAX_ATTEMPTS` attempts. Lease expiry is also retried up to that
limit. Graceful shutdown stops new claims and awaits active processing; abrupt
termination relies on leases. This is at-least-once processing with idempotent
effects, not exactly-once execution.

## Backpressure, privacy, and measurements

`VOICEGUARD_QUEUE_CAPACITY` bounds pending plus processing jobs;
`VOICEGUARD_WORKERS` configures worker count. Queue-full submissions are not silently
dropped. Rejection events contain hashes and a reason, not transcripts. The queue
temporarily stores the serialized validated call to recover pending work after
restart; it clears that payload on terminal completion/failure. A cleared SQLite
value is not cryptographic erasure: old page/WAL content can remain until checkpoint
or database-file lifecycle controls run. Restrict database access, protect backups,
use opaque non-PII call IDs, and do not log request bodies. The Phase 6 audit store
retains hashes and evidence excerpts but not full transcripts; evidence may itself be
sensitive.

Metrics are real persisted observations, not estimates:

* **API ingestion latency**: endpoint start through successful queue transaction,
  before recording its metric.
* **Queue wait**: job creation until its first claim (not retry backoff).
* **Audit processing**: cumulative worker processing duration across attempts.
* **End-to-end**: job creation to terminal successful completion, including queueing
  and retry delays.

Latency distributions use up to the latest 10,000 observations completed within the
30-day API-metric retention window. Percentiles use nearest-rank selection. Queue
depth includes pending and processing jobs. API request logs must exclude bodies.
Persistent history includes job identifiers and opaque hashes; call IDs should be
random references rather than customer identifiers.

## Single-node limits and future adapter

This implementation is a reproducible single-node SQLite WAL backend. It is not
production-ready distributed processing: write serialization, a local filesystem,
and one bounded worker pool limit horizontal scale. Do not put its SQLite database on
a network filesystem or claim a measured 100,000-call/day capacity from the target
arrival rate alone.

For a multi-node deployment, retain the `DurableCallQueue` and
`EvaluationRepository` boundaries. Implement a PostgreSQL repository with unique
idempotency constraints, short transactions, and `SELECT ... FOR UPDATE SKIP LOCKED`
job claims; add an outbox in the same commit as evaluation/job state. A Kafka or Redis
Streams adapter can publish outbox events and consume with consumer groups, explicit
acknowledgements, bounded retries, and a dead-letter state. Keep the database
idempotency fingerprint authoritative because brokers can redeliver. Migrate with
shadow reads/writes, reconciliation of fingerprints and audit hashes, and a measured
cutover plan. Those distributed adapters are design guidance only and are not
implemented here.

## Run locally

```powershell
uv run --locked --no-dev uvicorn voiceguard.api.app:create_app --factory `
  --host 127.0.0.1 --port 8000
```

Configure `VOICEGUARD_DATABASE`, `VOICEGUARD_WORKERS`,
`VOICEGUARD_QUEUE_CAPACITY`, and `VOICEGUARD_MAX_ATTEMPTS` through the process
environment. The API defaults to local SQLite, demonstration policies, and the
fail-closed empty trusted-context resolver. Do not expose it to untrusted networks
without authentication, authorization, transport security, and operational controls.
