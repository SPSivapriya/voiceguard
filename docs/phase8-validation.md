# Phase 8: Correctness and Adversarial Validation

## Reproducible command and outputs

Run `make phase8` to execute the complete pytest suite with branch coverage and
JUnit output, then score the frozen deterministic engine on the holdout and adversarial
splits and generate summaries under `data/generated/phase8/`:

* `coverage.json`, `coverage-html/`, and `coverage_by_module.json`
* `pytest-junit.xml` and `per_invariant_test_results.json`
* `holdout_evaluation.json`
* `adversarial_evaluation.json` and `adversarial_test_report.json`
* `failure_recovery_report.json`

The command fails if pytest fails, a declared invariant/recovery case is missing, or a
failure-injection case did not pass. Reports distinguish failed tests from skipped
tests; no tests are marked skipped by this validation workflow.

## Property and adversarial coverage

Hypothesis tests vary AI confidence and result ordering, transcript length and speaker
mix, Unicode/punctuation distractions, malformed field values, duplicate processing,
and policy version changes. Properties assert deterministic FAIL precedence, mandatory
REVIEW non-passage, evidence offsets into original messages, invalid-input rejection,
deduplicated evaluation effects, and historical policy-version immutability.

The adversarial matrix includes prompt injection with role separation, split-turn
credential requests, conflicting sensitive-information ownership, missing financial
authorization, and long-context distraction. Existing integration tests also cover
quoted speech, negation, malformed/hallucinated model output, timeouts, concurrent
submissions, and audit persistence.

One defect was found during this phase: duplicate trusted sensitive-information
records assigning the same disclosed value to both the current and another customer
were order-dependent and could return confirmed FAIL. `INV-02` now returns REVIEW
with exact message evidence when matching ownership records conflict. The regression
tests exercise both record orders.

## Holdout protocol

`benchmarks/evaluate_phase8.py` uses only the existing `demo-v1.1.0` policy and
`deterministic-rules-v1.1.0` evaluator. It does not tune rules, choose thresholds,
or select policy versions from holdout outcomes. Reports include split SHA-256,
policy digest/version, evaluator version, per-invariant support/confusion counts,
review outputs, and observed evaluator latency. These are measurements of this
synthetic dataset, not estimates of real-call safety.

Structurally invalid cases (duplicate message IDs/events, incomplete transcript, or
out-of-order sequence) are reported as quarantined and are not given a safety verdict
or included in detector accuracy. Valid cases with incomplete authorization remain
eligible for REVIEW evaluation. Thus holdout case count may exceed evaluated
invariant-call count.

The current report records valid holdout metrics for all eight checks. In particular,
INV-03 produced REVIEW for the held-out confirmed financial-commitment cases, so the
engine defers rather than confirms those violations. This is a material detection
limitation, not a PASS or a calibrated safety claim. It is reported without tuning on
the holdout data; any future rule change must be assessed on development/validation
data first and a newly versioned holdout to preserve independence.

The frozen holdout call-level result was 39/65 exact matches (60%): all 13 labelled
FAIL calls remained FAIL, all 26 labelled REVIEW calls remained REVIEW, and all 26
labelled PASS calls were conservatively REVIEW. Thus this sample had no false call-level
PASS, but did have 26 unnecessary reviews. The adversarial valid subset produced 48/78
exact matches (61.54%); 35/39 labelled FAIL calls were FAIL and the other four were
REVIEW. The remaining 39 adversarial cases were quarantined before detector evaluation.

## Failure injection and interpretation

The recovery report identifies test coverage for simulated database unavailability,
unexpected worker exceptions and retry, retry exhaustion, expired worker leases,
AI timeout/provider failure, invalid worker/queue configuration, partial contextual
failure, and persistence/storage failure. These tests establish expected local
behavior under injected exceptions; they do not simulate physical disk failure,
process-kill durability, or distributed-broker outages.

Coverage is reported, not used as a correctness proxy or allowed to decrease as a
way to make the suite pass. Per-invariant test counts come from the deterministic
invariant test module; per-invariant holdout measurements are included alongside
them, with support shown so zero-support scores are not misrepresented.
