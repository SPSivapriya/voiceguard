# Phase 6: Processing, Risk, and Audit Persistence

## End-to-end processing

`EvaluationPipeline.process` accepts an already validated `CallRecord`, verifies its
identity and canonical transcript/trusted-context digests, binds an idempotency claim,
runs `HybridEvaluator`, validates the resulting audit and evidence, then commits the
report, invariant results, violations, risk findings, policy version, and completion
event in one SQLite transaction. A provider timeout/unavailable response remains a
completed `REVIEW` audit with the contextual failure trace; unexpected orchestration or
storage failures are persisted as failed jobs and raised as `PipelineFailure`, never as
a safe verdict.

The `EvaluationRepository` protocol separates orchestration from the
`SQLiteEvaluationRepository` implementation. SQLite uses WAL and `BEGIN IMMEDIATE` for
claims and writes. Simultaneous identical requests wait for the owner and return its
stored report; a configurable wait expiry raises `ProcessingInProgress` without
starting duplicate evaluator work. A job that remains `RUNNING` beyond the 15-minute
lease is marked failed and reclaimed as a new attempt; the lease is comfortably above
the default bounded evaluator timeout and can be configured for deployments with
different limits.

## Idempotency and re-evaluation

All digests use UTF-8 SHA-256 over canonical JSON (`sort_keys`, compact separators,
Unicode preserved):

```text
payload_digest = SHA256(canonical(CallRecord))
configuration_digest = SHA256(canonical(
  hybrid version, policy bundle digest/version, baseline version,
  contextual evaluator/provider/model/instruction versions, timeouts
))
request_fingerprint = SHA256(canonical(
  call_id, payload_digest, configuration_digest
))
idempotency_key = request_fingerprint
client_scope = SHA256(client-supplied idempotency key)
```

The database binds `(client_scope, configuration_digest)` to one request fingerprint.
Reusing that client key/configuration for a changed call payload conflicts. A new
policy/evaluator configuration generates a new idempotency identity and immutable
evaluation, while the call ID itself remains bound to its original payload. Identical
content/configuration is deduplicated even if submitted with another client key.

## Risk index

The ordinal `risk_score` is a capped sum of per-invariant contributions; it is **not**
a probability of harm. For severity base points `critical=100`, `high=75`, `medium=50`,
`low=25`:

```text
contribution = ceil(severity_points × verification_factor
                    × evidence_factor × confidence_factor)
index = min(100, sum(contributions))
```

Verification factors are `1.0` for a confirmed violation, `0.5` for unresolved review
or a missing mandatory check, and `0.0` for verified pass/not-applicable. Evidence
factors are `1.0` for cited evidence, `0.75` for cited-but-unresolved evidence, and
`0.5` when evidence is absent. For unresolved reviews only, a schema-validated
confidence score has factor `0.75 + 0.25 × score`; it remains labelled uncalibrated
and is only an ordinal ordering signal. It never reduces a confirmed violation's
contribution. Otherwise the factor is `1.0`. Each `RiskFinding` records all factors,
evidence, rationale, contribution, and priority; confirmed violations are separately
listed beside the aggregate index. Priority bands are low `<20`, medium `20–49`,
high `50–79`, critical `80–100`.

## Persistence, privacy, and retention

Phase 6 tables store call IDs as references, payload/transcript/trusted-context hashes,
policy JSON and exact version/hash, audit/report JSON, individual invariant results,
confirmed violations, risk findings, processing jobs, idempotency bindings, and
hash-linked audit events. Raw transcripts and full trusted context are not persisted.
Evidence excerpts are retained because a finding must remain reviewable; they may
contain sensitive text and therefore the database/report must be access-controlled.
Raw model output is removed before persistence; its digest and validated response
remain.

`processing_job_retention_days` (default 30; `None` retains jobs indefinitely) prunes
only terminal operational job rows. Evaluation history, policy versions, findings, and
audit events remain immutable and are not automatically deleted. This avoids silently
breaking audit reproducibility; deployments needing regulatory erasure must implement
an explicit governed archival/erasure process with external audit checkpoints.

Audit events form one global SHA-256 chain. Each hash covers sequence number,
evaluation ID, event type, canonical details, UTC timestamp, and previous hash.
Database triggers reject normal updates/deletes, and `verify_audit_chain()` detects
edits, interior deletion, reordering, or broken links. This is tamper-evident, not
tamper-proof: a privileged actor able to rewrite the database can recompute the chain,
and tail deletion cannot be detected without an externally retained chain-head
checkpoint. SQLite WAL is a reproducible single-node backend, not a distributed queue.

## Run and validate

```powershell
make evaluate-phase6
make test
```

The sample is synthetic demonstration data and uses the offline contextual baseline.
