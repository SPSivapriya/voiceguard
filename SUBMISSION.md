Problem Number & Title:
AI Voice Agent Safety & Invariant Verification

Candidate Name:
[SIVAPRIYA S]

Institution & Roll Identifier:
[COLLEGE OF ENGINEERING GUINDY, ANNA UNIVERSITY | 2023103539]

GitHub Repository Link:
https://github.com/SPSivapriya/voiceguard

Target Commit Hash:
[PROVIDED IN FINAL COORDINATOR SUBMISSION MESSAGE]

## 1. Problem Definition

Autonomous voice agents can produce policy violations across large call volumes. VoiceGuard treats each completed transcript as untrusted evidence, checks it against versioned policies and trusted backend context, and preserves reproducible, evidence-backed audit decisions. All included policies and transcripts are synthetic demonstrations, not Yubi policy.

## 2. Solution Approach with Use Case

An operator submits a JSON call or JSONL batch through the CLI, or submits asynchronously through the versioned API. VoiceGuard validates the payload, calculates a canonical digest, runs applicable checks, records findings and returns a report. The operator can inspect evidence, unresolved checks, policy versions and risk priority.

Deterministic checks run first so a confirmed violation cannot be overturned by AI. SQLite WAL keeps the default demonstration self-contained; repository and queue interfaces permit later adapters without pretending distributed services are implemented.

## 3. User Interface Design

The `voiceguard` CLI supports audit, batch audit, inspection, policy listing, reports, metrics and benchmarks with automation exit codes. A React + TypeScript + Vite dashboard served by FastAPI at `/` provides Overview, Call Monitoring, Call Detail, Violations, Invariants, Policies, Agent Analytics, Performance, Audit History and Reports backed by live SQLite APIs and covered by 21 Vitest UI tests.

## 4. System Architecture & Technical Approach

Each applicable invariant returns PASS, FAIL, REVIEW or NOT_APPLICABLE with evidence or an applicability reason. A call FAILs if any applicable check has a confirmed FAIL; it is REVIEW if a mandatory check remains unresolved; PASS requires every applicable mandatory check verified. Risk is an ordinal priority, not a probability.

Eight independent rule modules evaluate credentials, sensitive disclosures, authorization, action claims, opt-outs, escalation, coercion and financial claims. A replaceable contextual evaluator supplements rules; the default is offline, uncertain findings remain REVIEW, and an LLM cannot create trusted facts or override a deterministic FAIL.

Pydantic call, context, policy, result and evidence models protect boundaries. FastAPI and bounded workers use durable SQLite jobs with leases, retries and backpressure. SQLite WAL persists idempotent evaluation records, call metadata, transcript digests and append-only hash-linked audit events. Duplicate delivery is expected; exactly-once delivery is not claimed.

## 5. Invariants, Concurrency & Edge Conditions

Missing or conflicting trusted facts, malformed or incomplete transcripts, ambiguous intent and model/provider failures fail closed to REVIEW or rejection, never implicit PASS. Idempotency binds call identity, payload digest and evaluation configuration; changed policy creates a new historical evaluation. Worker leases, fencing checks, unique job keys, transactions and retries limit duplicate effects and concurrent claims.

The automated suite covers all eight invariants, adversarial/property cases, API/queue concurrency, worker fencing, failure injections and dataset integrity (256 passing local tests; not proof of production correctness).

## 6. Empirical Benchmarks & Performance Metrics

The 33-trial synthetic benchmark used CPython 3.12.10, Windows 11, SQLite 3.49.1 and 12 logical CPUs (`N=105` calls/trial, distinct `P99`). Medians across three four-worker durable-SQLite trials:

| Offered calls/s | Throughput/s | P50 ms | P95 ms | P99 ms | Lost / Dup |
|---:|---:|---:|---:|---:|---:|
| 1.2 | 1.1625 | 135.503 | 201.781 | 211.956 | 0 / 0 |
| 10.0 | 9.6004 | 108.838 | 211.094 | 318.604 | 0 / 0 |
| 50.0 | 14.7743 | 2788.598 | 4541.167 | 4624.774 | 0 / 0 |

Scaled Profiles A–E (`3` reps, `5%` duration scale) kept queue depth `<=2` up to `10/s` (`9.8155/s`), drained `25/s`–`50/s` bursts in `1.17s`–`2.24s` (`0` lost/duplicate audits) and passed five failure-injection tests.

Development accuracy scored `1.00` F1 across all eight checks (117 cases). Frozen v1 holdout matched `39/65` (`60%`, incomplete auth context -> `REVIEW`); independent frozen v2 holdout matched `711/832` (`85.46%`) across all eight checks (`0` false `PASS`). See [benchmark](benchmarks/reports/phase9-benchmark.md), [sustained](benchmarks/reports/sustained-profiles-report.md) and [v2 holdout](docs/dataset-v2-evaluation.md) reports.

## 7. Trade-Off Analysis & Scalability Limits

At `50/s`, durable SQLite saturated near `14.77–15.87/s` (queue-wait P95 `2013.889 ms`, API P95 `213.556 ms`, engine P95 `14.331 ms`, CPU `62.92%`, RSS ~`36.7 MB`); eight workers dropped to `13.356/s` from write contention, while `WAL NORMAL` reached `18.161/s`. SQLite covers `100K/day` (`1.157/s`) and transient bursts; sustained `>15/s` or HA production scale requires PostgreSQL (`SELECT ... FOR UPDATE SKIP LOCKED`) plus a durable broker (Kafka/RabbitMQ).

## 8. AI Assistance Audit Log

Planning, requirement analysis, prompt preparation, code-review guidance and defense prep used ChatGPT (`GPT-6`; no direct code generation). Implementation, tests and debugging used Copilot SDK in VS Code (`gpt-6-luna` per telemetry) and Google Antigravity (`Gemini 4 Hydrogen`). Optional Ollama was not evaluated with a real model. Chronological disclosures and tested flawed-logic incidents are in [docs/AI_ASSISTANCE_AUDIT.md](docs/AI_ASSISTANCE_AUDIT.md).
