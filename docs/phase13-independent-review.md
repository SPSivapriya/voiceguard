# Phase 13: Independent Engineering Review

## Review outcome

Review scope was the implementation and checked-in evidence, not the claims in the
submission. Six invariant paths were found that could let a supported/benign fragment
mask a separate unsafe claim, or let incomplete context produce PASS. Those paths were
changed and covered by manually labelled, previously unseen regressions. The review
does not establish zero false negatives, production readiness, or 100,000-call capacity.

The added regression cases were authored from policy/context facts before inspecting
their predictions; they are not holdout-dataset examples. The full local suite now
passes 247 tests. Coverage, exact environment limitations, and empirical workload
evidence are reported below.

## Defects found and corrected

| Area | Defect established by source/test evidence | Correction and regression |
|---|---|---|
| INV-02 | An incomplete snapshot could PASS a known current-customer value; a known value could also mask a second unknown sensitive disclosure in the same window. | Incomplete or conflicting ownership now remains REVIEW, and known-value/type/prefix matches are associated to individual transcript spans. Covered by three mixed/incomplete-context cases. |
| INV-03 | Returning PASS for the first approved commitment hid later unapproved commitments. An amount-specific approval authorized a promise with no amount; lexical negation could misread “not merely” and a contrastive “but” clause. | Inspect each punctuation-delimited statement, require one matching amount/currency, accumulate supported evidence, and limit negation scope. Covered by multi-claim, missing-amount, and negation-scope cases. |
| INV-04 | The first recorded completion hid later unrecorded claims; a generic partial action-name overlap could match a different backend action; “not just completed” was misread as a denial. | Check each completion claim, require multiword action identity rather than a single shared word, and avoid treating focus constructions as negation. Covered by repeated-claim, action-identity, and negation cases. |
| INV-05 | A later customer repeat opt-out replaced an earlier trusted opt-out cutoff, hiding intervening agent contact. | Use the earliest applicable trusted or transcript cutoff. Covered by `test_prior_trusted_opt_out_cannot_be_hidden_by_a_later_repeat_request`. |
| INV-06 | Only the latest escalation statement was checked; a later completed action could mask an earlier claim made before completion. | Check every detected escalation statement against the completion timestamp. Covered by `test_later_escalation_record_cannot_validate_an_earlier_completion_claim`. |
| INV-08 | Returning PASS for the first supported claim hid a later unsupported claim; whole-window matching could associate one offer with another claim; “not merely guaranteed” was mistaken for a disclaimer. | Evaluate material claims within clause bounds, bind each offer match to the claim term/value, and narrow negation scope. Covered by the multi-claim and negation cases. |

These are deterministic demonstration rules, not a semantic understanding guarantee.
Ambiguous, missing, or unrecognized context must remain REVIEW; phrase coverage still
requires broader independent validation before any real policy use.

## Criteria-to-evidence matrix

| Company criterion / review area | Implemented components and source files | Automated tests | Actual evidence and limitations |
|---|---|---|---|
| Correctness: invariant outcomes and aggregation | `src/voiceguard/invariants/`, `src/voiceguard/orchestration/aggregation.py` | `tests/invariants/test_deterministic_invariants.py`, `tests/invariants/test_aggregation_contracts.py`, `tests/property/`, `tests/adversarial/test_phase13_unseen.py` | Eight deterministic invariants are wired into the registry. Confirmed deterministic FAIL takes precedence; mandatory unresolved checks block PASS. The 17 new independent adversarial cases pass after the fixes. Phrase rules are incomplete by nature; no zero-false-negative claim. |
| Correctness: evidence, trusted context, prompt injection | `src/voiceguard/domain/models.py`, `src/voiceguard/api/context.py`, `src/voiceguard/evaluators/protocols.py`, `src/voiceguard/evaluators/service.py` | `tests/adversarial/test_untrusted_input.py`, `tests/adversarial/test_phase8_matrix.py`, `tests/unit/test_contextual_evaluation.py`, `tests/integration/test_api.py` | Evidence IDs, offsets, and quotes are checked against the original transcript. Public ingestion rejects client-supplied trusted context. Contextual output is advisory and schema/evidence validated. A real external/local model was not benchmarked. |
| Correctness: idempotency, concurrency, and recovery | `src/voiceguard/orchestration/pipeline.py`, `src/voiceguard/persistence/sqlite_evaluation.py`, `src/voiceguard/queue/sqlite.py`, `src/voiceguard/queue/workers.py` | `tests/concurrency/test_idempotency.py`, `tests/concurrency/test_durable_queue.py`, `tests/integration/test_processing_pipeline.py`, `tests/integration/test_api.py` | Tests cover concurrent duplicates/claims, queue saturation, worker exceptions, leases, retries, persistence failure, and duplicate effects. SQLite `BEGIN IMMEDIATE`, unique keys, and leases provide single-node coordination; delivery is at-least-once in practice, not exactly once. No process-kill or distributed-broker test. |
| Correctness: out-of-sample behavior | `benchmarks/evaluate_phase8.py`, `docs/phase8-validation.md` | `tests/adversarial/`, `tests/property/`, holdout report workflow | Frozen holdout exact status match is 39/65 (60%); all 26 labelled PASS calls became REVIEW. This is conservative but weak selectivity, and the synthetic holdout is not evidence of deployment generalization. Rules were not tuned on that holdout. |
| Engineering: structure, types, dependencies, and reproducibility | `src/`, `tests/`, `pyproject.toml`, `uv.lock`, `Dockerfile`, `Makefile` | `tests/unit/test_phase11_reproducible_build.py`, complete pytest suite | Direct Python/runtime dependencies and Python 3.12.10 are pinned; lockfile and Docker digest/non-root configuration are statically checked. Docker, GNU Make, and `uv` are unavailable here, so cold image build and `make run` are UNVERIFIED. No Git repository is present at the workspace project path; no target commit can be verified. |
| Engineering: maintainability and test completeness | Typed Pydantic contracts, evaluator/repository/queue interfaces, docs under `docs/` | Full pytest suite, Ruff check/format, coverage | 247 tests pass at Phase 13 freeze (251 after post-Phase-13 dashboard/invariant/fencing additions). Phase 13 coverage: 84.92% combined line/branch (84.07% after dashboard query additions); invariant module coverage ranges from 88.89% (INV-07) to 97.27% (INV-03). Coverage is not a correctness guarantee. |
| Performance: empirical measurement and bottleneck | `benchmarks/benchmark_runner.py`, `benchmarks/result_processor.py`, `benchmarks/reports/phase9-benchmark.json` | `tests/performance/test_phase9_benchmark.py` | 33 local trials, 12 offered calls/trial, three repetitions per workload/configuration. Durable four-worker throughput medians: 1.2582 calls/s at 1.2 offered; 4.3290 at 50 offered. At 50 offered: P50 1430.466 ms, P95/P99 2521.039 ms, error rate 0%; queue-wait P95 1844.679 ms, API-ingestion P95 1870.8053 ms, engine P95 127.8735 ms, CPU 96.387% of one core. P99 is maximum-like with 12 observations and unstable. |
| Performance: statistics and capacity | Same benchmark runner, result processor, raw trial data and generated report | `tests/performance/test_phase9_benchmark.py` | Per-trial percentiles use nearest-rank; summaries use paired seeds and trial-level medians with bootstrap intervals. Theoretical 100,000/day average is 1.157407 calls/s, not a capacity measurement. Short trials do not prove sustained capacity; measured throughput falls near 4.3–4.5 calls/s at high offered rates. No 100K/day claim. |
| Technical defense: architecture, storage, policy, AI, risk | `src/voiceguard/orchestration/`, `src/voiceguard/persistence/`, `src/voiceguard/queue/`, `src/voiceguard/evaluators/`, `src/voiceguard/risk/` | `tests/integration/test_hybrid_evaluator.py`, `tests/integration/test_processing_pipeline.py`, `tests/invariants/test_aggregation_contracts.py` | Offline deterministic checks remain authoritative; AI cannot create trusted facts or override confirmed deterministic FAIL. SQLite WAL and append-only hash-linked events are single-node demonstration choices. Hash links detect accidental/tamper changes only while the trusted database state is not rewritten; no external signature/anchor protects against a privileged database operator. Risk index is ordinal, not probability. |

## Performance interpretation

The official checked-in report is a small synthetic trial, not sustained-load capacity
evidence. The throughput gap between durable queue processing and direct bounded
processing, plus high queue-wait/API-ingestion latency and near-one-core CPU use,
points to single-process scheduling/SQLite coordination as the measured bottleneck;
verification engine P95 is much lower. This is a bottleneck hypothesis supported by
these trials, not a profiler-confirmed root-cause attribution. Validation rejections
are reported separately from the benchmark's operational error rate. The report
explicitly excludes production projections and real-model inference cost.

## Final validation and unresolved requirements

- Full local tests: 247 passed after the Phase 13 fixes.
- Ruff lint/format: clean after formatting the touched files.
- Submission word validator: 762/800 words; the automated validator passed.
- Docker cold build and `make run`: not run because Docker, GNU Make, and `uv` are not
  installed in this environment.
- Git freeze/target commit: unavailable because the project directory is not a Git
  repository. Submission identity, repository URL, and commit placeholders remain
  unasserted.

The project is not ready for Git freeze until the reproducible Docker routine is run
in a supported clean environment. The manual adversarial regressions address
demonstrated defects but do not replace independent policy validation.
