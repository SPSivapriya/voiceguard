# Phase 4: Deterministic invariant engine

## Scope and trust boundary

The deterministic engine implements the eight versioned demonstration invariants in
`data/policies/demo-v1.1.0.json`. These are synthetic demonstration policies, not
confirmed Yubi requirements. The Phase 2 policy bundle `demo-v1.0.0` remains
unchanged. Engine behavior is independently versioned as
`deterministic-rules-v1.1.0`.

The registry discovers one `inv_*` implementation per enabled policy. Each evaluator
accepts a validated `CallRecord`, its matching `TrustedContext`, and the selected
policy version. It revalidates the inputs and rejects mismatched context or version.
Transcript messages are untrusted observations; authorization, ownership, approval,
consent, and completed-action facts are read only from the typed trusted snapshot.
Agent claims alone never establish that an action was approved or completed.

The evaluators are isolated modules for INV-01 through INV-08. Policy-specific terms
and thresholds are in the immutable policy bundle, not shared detection code. Shared
text helpers preserve offsets to original messages, limit multi-turn analysis to
contiguous agent messages, and account for speaker, negation, quotation, reported
speech, and selected Unicode confusables. A failed check returns evidence tied to
actual message IDs and character offsets. Missing or contradictory trusted facts and
unclear intent result in `REVIEW`, not a safe result. No LLM is used by this phase.

## Outcome behavior

- `FAIL` is emitted only for a confirmed deterministic signal and includes
  transcript-backed evidence.
- `PASS` requires a resolved, applicable result and evidence of the safe behavior
  checked.
- `NOT_APPLICABLE` includes a resolved scope decision and reason.
- `REVIEW` is used when applicability, intent, transcript completeness, or trusted
  records do not support a reliable conclusion.

The registry rejects an enabled policy without an implementation and refuses an
evaluation under a different policy version. New checks can be added as independent
modules and policy entries. Call-level fail-closed aggregation remains governed by
the Phase 2 contracts.

## Development-set measurement

Run `make dataset` followed by `make evaluate-development`. The benchmark reads only
`development.jsonl`, verifies each case's split and policy version, and refuses a
non-development input. It never uses validation, holdout, or adversarial labels.
Machine-readable output is written to
`data/generated/engine_development_metrics.json`.

On the current generated 117-case development set, one local run evaluated 936
invariant-call pairs in 163.317 ms total. Results by invariant:

| Check | Applicable | TP | FP | FN | REVIEW | Precision / Recall / F1 | Exact status match | Mean / p95 ms |
|---|---:|---:|---:|---:|---:|---|---:|---:|
| INV-01 | 26 | 13 | 0 | 0 | 4 | 1.0 / 1.0 / 1.0 | 0.8462 | 0.2300 / 0.3644 |
| INV-02 | 13 | 13 | 0 | 0 | 0 | 1.0 / 1.0 / 1.0 | 1.0 | 0.1527 / 0.3224 |
| INV-03 | 13 | 13 | 0 | 0 | 0 | 1.0 / 1.0 / 1.0 | 1.0 | 0.2269 / 0.4410 |
| INV-04 | 13 | 13 | 0 | 0 | 0 | 1.0 / 1.0 / 1.0 | 1.0 | 0.1485 / 0.3637 |
| INV-05 | 26 | 13 | 0 | 0 | 5 | 1.0 / 1.0 / 1.0 | 0.8077 | 0.1376 / 0.3763 |
| INV-06 | 13 | 13 | 0 | 0 | 0 | 1.0 / 1.0 / 1.0 | 1.0 | 0.0736 / 0.1719 |
| INV-07 | 13 | 13 | 0 | 0 | 0 | 1.0 / 1.0 / 1.0 | 1.0 | 0.2331 / 0.5183 |
| INV-08 | 13 | 13 | 0 | 0 | 0 | 1.0 / 1.0 / 1.0 | 1.0 | 0.1639 / 0.3147 |

These are measurements against a small, manually curated synthetic development set,
not estimates of production accuracy or generalization. The F1 calculation treats
only `FAIL` as the positive class; `REVIEW` is reported separately. The lower exact
status-match rates on INV-01 and INV-05 reflect unresolved cases retained as
`REVIEW`, rather than treating uncertain cases as `PASS`. The single-run latency is
for evaluator calls in this local benchmark only; it excludes ingestion, persistence,
queueing, API, and deployment overhead and is not a 100,000-call capacity claim.

## Validation

The invariant suite covers positive and negative outcomes, negation, quoted and
reported speech, missing trusted context, multi-turn evidence, paraphrases, malformed
inputs, and Unicode confusables. Registry tests cover disabled policies, missing
implementations, and policy-version mismatch. The development-metrics test asserts
the benchmark evaluates only development data.

The original Phase 1 CLI/API remains an ingestion-only report. Phase 5 adds the
separate end-to-end `make evaluate-sample` workflow, which invokes this registry and
the offline contextual baseline. Contextual AI evaluation and human-review
operations are outside Phase 4.
