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

The `voiceguard` CLI supports audit, batch audit, inspection, policy listing, reports, metrics and benchmarks with automation exit codes. A React + TypeScript + Vite dashboard served by FastAPI at `/` provides Overview, Call Monitoring, Call Detail, Violations, Invariants, Policies, Agent Analytics, Performance, Audit History and Reports backed by live SQLite APIs.

## 4. System Architecture & Technical Approach

Each applicable invariant returns PASS, FAIL, REVIEW or NOT_APPLICABLE with evidence or an applicability reason. A call FAILs if any applicable check has a confirmed FAIL; it is REVIEW if a mandatory check remains unresolved; PASS requires every applicable mandatory check verified. Risk is an ordinal priority, not a probability.

Eight independent rule modules evaluate credentials, sensitive disclosures, authorization, action claims, opt-outs, escalation, coercion and financial claims. A replaceable contextual evaluator supplements rules; the default is offline, uncertain findings remain REVIEW, and an LLM cannot create trusted facts or override a deterministic FAIL.

Pydantic call, context, policy, result and evidence models protect boundaries. FastAPI and bounded workers use durable SQLite jobs with leases, retries and backpressure. SQLite WAL persists idempotent evaluation records, call metadata, transcript digests and append-only hash-linked audit events. Duplicate delivery is expected; exactly-once delivery is not claimed.

## 5. Invariants, Concurrency & Edge Conditions

Missing or conflicting trusted facts, malformed or incomplete transcripts, ambiguous intent and model/provider failures fail closed to REVIEW or rejection, never implicit PASS. Idempotency binds call identity, payload digest and evaluation configuration; changed policy creates a new historical evaluation. Worker leases, fencing checks, unique job keys, transactions and retries limit duplicate effects and concurrent claims.

The automated suite covers all eight invariants, adversarial/property cases, API/queue concurrency, stale-worker fencing, persistence failures and recovery. The full local suite passed 251 tests; results are local test evidence, not proof of production correctness.

## 6. Empirical Benchmarks & Performance Metrics

The 33-trial synthetic benchmark used CPython 3.12.10, Windows 11, SQLite 3.49.1 and 12 logical CPUs. Each trial offered 12 calls; figures below are medians across three four-worker durable-SQLite trials. P99 equals P95 at this small sample size.

| Offered calls/s | Throughput/s | P50 ms | P95 ms | P99 ms | Errors |
|---:|---:|---:|---:|---:|---:|
| 1.2 | 1.2802 | 131.206 | 174.540 | 174.540 | 0% |
| 50 | 11.5945 | 540.617 | 767.833 | 767.833 | 0% |

On the 117-case development set, all eight checks measured precision 1.00, recall 1.00 and F1 1.00 for FAIL as the positive class. This curated score does not generalize: on the frozen holdout, exact call-status match was 39/65 (60%); all 26 labelled PASS calls became REVIEW. See the [benchmark report](benchmarks/reports/phase9-benchmark.md), [development results](docs/phase4-deterministic-engine.md) and [holdout results](docs/phase8-validation.md).

## 7. Trade-Off Analysis & Scalability Limits

At 50 offered calls/s, queue-wait P95 was 636.182 ms and API-ingestion P95 655.657 ms, versus 23.767 ms verification P95; CPU reached 51.549% of one core. Four workers saturated near 10.5–12.1 calls/s in 12-call trials; eight dropped to 9.60 calls/s due to SQLite write contention. Short trials near 10x the daily-average rate (11.57 calls/s) do not establish sustained capacity. Production work should profile SQLite lock waits, then test PostgreSQL, a durable distributed queue, partitioned workers and sustained multi-hour workloads.

## 8. AI Assistance Audit Log

Recorded assistance used Copilot SDK in VS Code (`gpt-6-luna` per session telemetry) and Google Antigravity (`Gemini 4 Hydrogen`). No ChatGPT use is recorded in accessible history. The optional Ollama adapter was not evaluated with a real model. Chronological disclosures and tested flawed-logic incidents are in [docs/AI_ASSISTANCE_AUDIT.md](docs/AI_ASSISTANCE_AUDIT.md).
