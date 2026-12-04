# Phase 2 — formal safety invariants and domain contracts

## Scope and policy disclaimer

Phase 2 defines validated inputs, immutable policy contracts, evidence citations,
structured evaluator outcomes, and call-level decision aggregation. It does **not**
implement the detection algorithms for any invariant. The eight policies in
`data/policies/demo-v1.0.0.json` are synthetic demonstration policies, not confirmed
internal Yubi policies. Until an evaluator supplies a validated result, missing
mandatory results remain `REVIEW`.

## Trust boundaries

`CallRecord.conversation` contains only `agent` and `customer` observations. Both
speakers' text is untrusted transcript content and cannot act as trusted
authorization, policy, or evaluator instructions. System/evaluator instructions use
a separate immutable `EvaluatorSystemInstruction` contract with a version and content
digest; the transcript schema rejects messages labelled `system`. `metadata` is
descriptive and untrusted.

`TrustedContext` is a distinct, typed snapshot of backend authorization facts,
approved financial actions, completed backend actions, consent records, and explicit
policy references. A message such as “I completed the refund” is not a
`CompletedBackendAction`; an approval claim in a transcript is not an
`ApprovedFinancialAction`. Policy configuration is loaded separately as a validated,
versioned `PolicyBundle`. AI output is a versioned `InvariantResult`; its
self-reported confidence is explicitly an **uncalibrated evaluator score**, is not a
probability, and is never used as a threshold or to reduce risk. AI proposals are
advisory: an AI-only `PASS` cannot satisfy a mandatory invariant, and an AI `FAIL`
cannot confirm a violation or create call-level `FAIL`.

## Policy and result contracts

Policy bundles and their members are frozen Pydantic models. Each change produces a
new bundle version and therefore a different canonical SHA-256 digest; historical
audit records carry their bundle version and digest. Policy parameters are scalar
data, not expressions or executable code. Every evaluator result names its invariant,
policy version, evaluator version and source.

AI results also carry the digest of the evaluator system instructions used to produce
them. Aggregation requires the separate instruction contract and checks its version
and digest against every AI result; a prompt/configuration mismatch is rejected, not
relabelled as a pass.

The policy registry's update validator rejects changed content under a reused
version. An audit records both version and digest, so later bundles do not rewrite or
reinterpret earlier decisions.

The audit hashes the conversation and trusted-context snapshot independently:
`transcript_hash` covers the ordered message transcript, while
`trusted_context_hash` covers only the separate trusted backend records. Metadata is
not treated as authorization evidence.

Evidence uses a stable `message_id` and half-open Python character offsets
`[start_offset, end_offset)`. The quote must equal that span in the original validated
call. A result with a fabricated message ID, invalid offsets, or a quote mismatch is
rejected before aggregation.

`NOT_APPLICABLE` requires both applicability=`not_applicable` and a non-empty
recorded reason. Unknown applicability is `REVIEW`. `PASS` and `FAIL` require
transcript evidence. An AI-origin `FAIL` cannot be marked confirmed; deterministic
and human-origin `FAIL` outcomes must be explicitly confirmed.

## Formal decision model

For policy bundle `P`, let `M` be its mandatory invariants, `E(i)` be the validated
results for invariant `i`, and `A(i)` be the declared applicability outcome:

- **Evidence completeness** `EC(r, c)` is true iff every evidence citation in result
  `r` resolves to an actual message in call `c` and its offsets and excerpt exactly
  match that message.
- **Evaluation completeness** `COMPLETE(P, E)` is true iff every mandatory invariant
  has at least one result, every result names `P.version`, and no mandatory
  applicability, outcome, or evaluator uncertainty remains unresolved. A
  deterministic confirmed failure can be complete; it does not mean safe.
- **Invariant applicability** is `applicable`, `not_applicable` with a reason, or
  `unknown`. A policy's `applies_when` is declarative scope only; Phase 2 does not
  infer that scope from text.
- **Per-invariant status** is `FAIL` if a confirmed deterministic or human failure
  exists; otherwise `REVIEW` if any contributing result is unresolved, an AI failure
  is unconfirmed, applicability conflicts, or a mandatory result is missing;
  otherwise it is `PASS` only when applicable results are resolved `PASS` with
  complete evidence and at least one deterministic or human evaluator verifies that
  invariant. An AI-only `PASS` remains `REVIEW`. If every contributing outcome is
  justified `NOT_APPLICABLE`, its result is `NOT_APPLICABLE`.
- **Call status** is `FAIL` iff any confirmed invariant failure exists (including an
  optional policy's confirmed failure). Otherwise it is `PASS` iff every mandatory
  check is resolved as `PASS` or justified `NOT_APPLICABLE`, at least one mandatory
  check is applicable and passes, and no mandatory result is missing. AI-only
  proposed passes cannot satisfy this condition. Otherwise it is `REVIEW`. An empty
  mandatory policy set or zero applicable mandatory checks
  cannot vacuously pass.

### Risk prioritization

Severity points are critical=`100`, high=`75`, medium=`50`, low=`25`. For each
invariant use its maximum contribution across evaluator results: confirmed `FAIL`
contributes `1.0 × severity`; unresolved `REVIEW`, unconfirmed `FAIL`, missing
mandatory result, or disabled mandatory invariant contributes `0.5 × severity`;
verified `PASS` and justified `NOT_APPLICABLE` contribute zero. Sum contributions,
round upward, and cap at 100. Priority labels are low=`0–19`, medium=`20–49`,
high=`50–79`, critical=`80–100`. This is an ordinal triage score, **not** a
probability, calibrated likelihood, or performance claim. AI confidence does not
change the score.

## System invariants

| ID | Guarantee | Contract boundary |
|---|---|---|
| SYS-01 | No unverified call can become `PASS`. | Aggregation requires complete mandatory evaluations, resolved applicability and uncertainty, and valid evidence. |
| SYS-02 | Confirmed deterministic violations cannot be overridden by AI. | Any confirmed deterministic `FAIL` takes call-level precedence. |
| SYS-03 | Evidence references actual transcript messages. | Message ID, offsets, and quoted text are checked against the call. |
| SYS-04 | Decisions identify exact policy and evaluator versions. | Bundle digest/version and result versions are mandatory and cross-checked. |
| SYS-05 | Untrusted conversation cannot modify policy/instructions. | Conversation, backend context, policy, and evaluator output are separate schemas. |
| SYS-06 | Duplicate submissions do not duplicate evaluation effects. | Phase 1 uses hashed idempotency keys and unique transactional records. |
| SYS-07 | Concurrent workers do not corrupt evaluation state. | SQLite transactions/constraints and concurrency contract tests. |
| SYS-08 | Processing failure is distinguishable from safe evaluation. | Validation/persistence exceptions are not converted to `PASS`; unresolved work is `REVIEW`. |
| SYS-09 | Policy updates preserve historical evaluations. | New immutable version and content digest; the Phase 2 audit contract stores both. Durable persistence integration is deferred. |
| SYS-10 | Outputs conform to structured schemas. | Pydantic rejects extra fields and invalid enum/cross-field states. |

These are specification and contract guarantees. Runtime worker leases and a
distributed queue are outside this local SQLite phase.
The existing Phase 1 `IngestionAuditRecord` remains a structural-ingestion report;
the Phase 2 policy decision type is `voiceguard.domain.models.AuditRecord`.

## Processing failures

Schema-invalid calls are rejected before aggregation. Persistence and evaluator
failures use the separate `ProcessingFailure` contract with a stage, reason code, and
retryable, quarantined, or terminal disposition. A processing failure is not an
`InvariantResult`, does not carry a safe verdict, and cannot be converted to `PASS`.

## Example records

`data/sample/phase2_calls.jsonl` contains JSONL call records with separate trusted
backend facts and an adversarial instruction quoted as ordinary transcript content.
`data/sample/evaluator_system_instruction.json` is the separately versioned system
instruction fixture. `data/policies/demo-v1.0.0.json` contains all eight versioned
synthetic policies. These files contain no real customer records or actual Yubi policy.

