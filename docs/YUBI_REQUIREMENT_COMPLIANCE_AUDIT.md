# Yubi Engineering Challenge Compliance Audit — VoiceGuard

**Audit Date:** 2026-12-04 (Post-Remediation Verification)  
**Repository Path:** `D:\VoiceGuard\yubi-challenge-voice-agent-safety`  
**Evaluator Role:** Independent Principal Engineer / Yubi Engineering Challenge Evaluator  
**Source-of-Truth Note:** No official Yubi Engineering Campus Challenge Guidelines & Protocol PDF file was present anywhere in `D:\VoiceGuard`. Therefore, **the PDF itself was not independently inspected**; this audit evaluates every requirement against the complete company guidelines provided in the evaluation rubric and cross-checks all claims against the actual source code, configurations, tests, and live execution results.

---

## Executive Compliance Summary

| Evaluation Area | Weight | Status | Evidence |
|---|---:|---|---|
| **Correctness and Invariants** | **35%** | **PASS (with noted dataset gaps)** | Fail-closed aggregation, evidence offset validation, AI non-override, policy immutability, idempotency, worker lease fencing, and SQLite concurrency invariants pass `251` automated tests (`0` failed, `0` skipped; `84.07%` combined line/branch coverage over `4,173` statements / `1,394` branches). Development evaluation achieves `1.0` F1 across all `8` invariants (`117` cases, `139.63 ms`). Fixed `INV-07` multi-match/account-threat masking (`INV-07` adversarial recall improved from `0.6923` to `1.0`, `0` FN) and added stale-worker lease fencing + API query filter/legacy-DB regression tests. **Remaining dataset limits:** holdout (`39/65 = 60.0%` exact match; `0/26` `PASS` selectivity due to `INV-03` conservative `REVIEW`) lacks applicable cases for `INV-02/05/06/07/08`, and adversarial `INV-03` has `13` FN because `seed-multiple-violations` intentionally has `trusted_context: {}` (fail-closed `REVIEW`). |
| **Engineering and Maintainability** | **25%** | **FAIL (Host Tooling & Git Blocked)** | Modular Python architecture (`src/voiceguard/`), strict Pydantic contracts, Ruff lint/format clean, `uv 0.13.12` verified (`py -3.12 -m uv --version`), `uv.lock` matches `.venv`, and the React + TypeScript + Vite dashboard (`frontend/dist/`) builds cleanly and serves at `http://127.0.0.1:8000` with `/docs`, `/health`, and `/api/v1/*` intact. **Blocking release gaps:** GNU `make` and `docker` (and WSL distros) are not installed on this Windows host (`py -3.12 scripts/run_docker.py` returned `EXIT_CODE=127`, `status="blocked_docker_unavailable"`), so cold `<= 180s` Docker execution is unverified locally; **no `.git` repository exists** locally (`Target Commit Hash` unresolved). |
| **Performance and Quantitative Depth** | **20%** | **PARTIAL** | Reproducible Phase 9 runner (`benchmarks/benchmark_runner.py`, `33` trials) measures P50/P95/P99, queue wait, API ingestion, engine time, CPU, and traced memory with honest non-claims for `100K calls/day`. Adding `WorkerPool.wake()`, caching `HybridEvaluator` policy manifest/digest, single-pass `InvariantRegistry.evaluate_all()` validation, precompiled regexes, and lazy `INV-01` compilation improved `durable_workers_4`: at `1.2/s` -> `1.2802/s` (`P50 131.21 ms`, `P95/P99 174.54 ms`, engine `P95 39.47 ms`, `0%` err); at `50/s` -> `11.5945/s` (`P50 540.62 ms`, `P95/P99 767.83 ms`, engine `P95 23.77 ms`, CPU `51.55%`). Limits: `12` calls/trial yields `P99 == P95`, SQLite WAL saturates around `~10.5–12.5 calls/s`, and mock contextual evaluation excludes real LLM latency. |
| **Technical Defense** | **20%** | **PARTIAL** | Comprehensive phase docs (`docs/phase1.md`–`phase13-independent-review.md`), `SUBMISSION.md` (`755/800` words, 8 required sections), and updated `docs/AI_ASSISTANCE_AUDIT.md` recording the Copilot SDK fixes, Google Antigravity dashboard/query work (`phase6_call_metadata` legacy-DB fallback), and Phase 14 remediation (`INV-07` multi-match + hot-path profiling). Only `Target Commit Hash` remains unresolved pending Git initialization/push. |

**Submission Readiness Verdict:** **ENGINEERING REMEDIATION COMPLETE; RELEASE BLOCKERS REMAIN** — all code-level correctness, latency, coverage, test, lint, and documentation remediations are implemented and verified. Final submission remains blocked solely on environment/release actions outside this workspace: (1) executing `make run` on a host/CI runner with GNU Make + Docker Desktop (`<= 180s`, generating `data/generated/phase11_audit_report.json`), and (2) initializing Git, committing cleanly, pushing to GitHub, and inserting the real `Target Commit Hash` into `SUBMISSION.md`.

---

## Requirement-by-Requirement Audit Matrix

### Part 1 – Repository Structure

| # | Requirement | Expected Behavior | Status | Source File & Lines | Automated Test | Actual Test Result | Identified Gap | Required Correction |
|---|---|---|---|---|---|---|---|---|
| 1.1 | Mandatory top-level structure (`README.md`, `SUBMISSION.md`, `Dockerfile`, `src/`, `tests/`) | All mandatory files/dirs present at repo root, modular `src/`, executable `tests/`, no secrets | **PARTIAL** | `D:\VoiceGuard\yubi-challenge-voice-agent-safety\` (`README.md`, `SUBMISSION.md`, `Dockerfile`, `src/voiceguard/`, `tests/`) | `tests/unit/test_phase11_reproducible_build.py`, `tests/unit/test_submission_document.py` | `251 passed` (post-remediation pytest suite) | No `.git` directory exists at `D:\VoiceGuard` or repo root; generated scratch `.sqlite3` files in `data/generated/` must remain excluded per `.gitignore` when committing. | Initialize Git repo cleanly (respecting `.gitignore`), commit, and verify `git status`. |

---

### Part 2 – One-Command Execution (`make run` <= 180s)

| # | Requirement | Expected Behavior | Status | Source File & Lines | Automated Test | Actual Test Result | Identified Gap | Required Correction |
|---|---|---|---|---|---|---|---|---|
| 2.1 | `make run` target builds Docker image (`--pull --no-cache`) and executes sample audit within `<= 180s` | Single command runs containerized audit on `data/sample/phase5_calls.jsonl` and writes `data/generated/phase11_audit_report.json` + `phase11_compliance.json` | **FAIL** | `Makefile:3-4`; `scripts/run_docker.py:102-338`; `Dockerfile:1-39` | `tests/unit/test_phase11_reproducible_build.py` (mocked subprocess only) | Direct execution `py -3.12 scripts/run_docker.py` returned **`EXIT_CODE=127`**, `elapsed_seconds=0.0186`, `status="blocked_docker_unavailable"`. | GNU `make`, `docker`, and WSL distros are not installed on this Windows host; `data/generated/phase11_audit_report.json` does not exist and `<= 180s` cold build is unverified locally. | Run `make run` in an environment (Linux/macOS or Windows + Docker Desktop + GNU Make + network) and verify `elapsed_seconds <= 180.0` with `phase11_audit_report.json` created (expected audit exit code `2`). |

---

### Part 3 – Dependency Pinning and Reproducibility

| # | Requirement | Expected Behavior | Status | Source File & Lines | Automated Test | Actual Test Result | Identified Gap | Required Correction |
|---|---|---|---|---|---|---|---|---|
| 3.1 | Python `==3.12.10`, exact pins, `uv.lock`, Docker SHA-256 base, `.env.example`, offline demo | Exact interpreter, hash-locked dependencies, zero network/API keys required at runtime | **PARTIAL** | `.python-version:1`; `pyproject.toml:1-52`; `uv.lock`; `Dockerfile:1-39`; `.env.example:1-5` | `tests/unit/test_phase11_reproducible_build.py` | `test_phase11_reproducible_build.py` passed; `py -3.12 -m uv --version` confirmed **`uv 0.13.12`**; `.venv` runtime+dev deps match `uv.lock`. | `uv` and `docker` are not on global `PATH` (`py -3.12 -m uv` works), clean `docker build` was not executed, and `frontend/package.json` uses `^` ranges (locked via `frontend/package-lock.json` outside `Dockerfile`). | Verify clean `docker build` and `uv sync --locked --group dev` in Docker/CI. |

---

### Part 4 – Core Invariant Verification

| # | Requirement | Expected Behavior | Status | Source File & Lines | Automated Test | Actual Test Result | Identified Gap | Required Correction |
|---|---|---|---|---|---|---|---|---|
| 4.1 | No unverified call silently becomes `PASS` | `PASS` requires complete mandatory checks, `>= 1` applicable `PASS`, deterministic/human verification | **PASS** | `src/voiceguard/orchestration/aggregation.py`; `src/voiceguard/domain/models.py` | `tests/invariants/test_aggregation_contracts.py` | Passed in `251 passed` suite | None. | None. |
| 4.2 | Confirmed deterministic violations cannot be overridden by AI | Confirmed deterministic `FAIL` skips contextual eval and forces `FAIL` | **PASS** | `src/voiceguard/evaluators/hybrid.py`; `src/voiceguard/orchestration/aggregation.py` | `tests/invariants/test_aggregation_contracts.py`; `tests/property/test_safety_aggregation_properties.py` | Passed in `251 passed` suite | None. | None. |
| 4.3 | AI cannot invent trusted authorization | Public API forbids `trusted_context`; AI schema has no context fields/tools | **PASS** | `src/voiceguard/schemas/submission.py`; `src/voiceguard/api/context.py`; `src/voiceguard/evaluators/contracts.py`; `src/voiceguard/evaluators/ollama.py` | `tests/integration/test_api.py`; `tests/invariants/test_aggregation_contracts.py`; `tests/unit/test_contextual_evaluation.py` | Passed in `251 passed` suite | `OllamaContextualEvaluator` tested against fake/mocked HTTP adapters rather than a live Ollama daemon. | Optional live Ollama smoke check if evaluating live LLM mode. |
| 4.4 | Evidence references actual transcript messages | `message_id`, `[start_offset, end_offset)`, and exact substring verified against transcript | **PASS** | `src/voiceguard/domain/models.py`; `src/voiceguard/orchestration/aggregation.py`; `src/voiceguard/evaluators/service.py` | `tests/invariants/test_aggregation_contracts.py`; `tests/property/test_dataset_evidence_properties.py` | Passed in `251 passed` suite | None. | None. |
| 4.5 | Policy versions remain immutable | Changed policy under reused version rejected; SQLite triggers block `UPDATE`/`DELETE` | **PASS** | `src/voiceguard/policies/registry.py`; `src/voiceguard/persistence/sqlite_evaluation.py` | `tests/invariants/test_aggregation_contracts.py`; `tests/integration/test_processing_pipeline.py` | Passed in `251 passed` suite | None. | None. |
| 4.6 | Historical evaluations are preserved | Triggers block `UPDATE`/`DELETE` on runs; append-only SHA-256 chain in `phase6_audit_events` | **PASS** | `src/voiceguard/persistence/sqlite_evaluation.py` | `tests/integration/test_processing_pipeline.py`; `tests/property/test_phase8_system_properties.py` | Passed in `251 passed` suite | Documented limitation: local SQLite triggers do not stop a privileged OS operator from rewriting an entire file offline. | Documented in `docs/phase13-independent-review.md`. |
| 4.7 | Duplicate submissions do not create duplicate audit effects | Shared `evaluation_fingerprint`, `claim_submission`, and `enqueue_many` deduplicate identical payloads and reject `409` conflicts | **PASS** | `src/voiceguard/orchestration/pipeline.py`; `src/voiceguard/persistence/sqlite_evaluation.py`; `src/voiceguard/queue/sqlite.py` | `tests/integration/test_processing_pipeline.py`; `tests/integration/test_api.py`; `tests/concurrency/test_idempotency.py` | Passed in `251 passed` suite | None. | None. |
| 4.8 | Concurrent workers cannot create conflicting committed audits | `BEGIN IMMEDIATE`, unique `idempotency_key`, worker lease owner + attempt fencing | **PARTIAL** | `src/voiceguard/queue/sqlite.py`; `src/voiceguard/orchestration/pipeline.py` | `tests/concurrency/test_durable_queue.py` (including `test_stale_worker_cannot_overwrite_newer_committed_job_or_audit`) | Passed in `251 passed` suite | Single-node SQLite WAL concurrency and stale-worker lease fencing verified; multi-process `SIGKILL` & distributed multi-node consensus are outside single-node SQLite scope. | Acceptable for single-node architecture; documented clearly. |
| 4.9 | Worker failures do not silently lose accepted jobs | Exponential backoff retries, expired lease recovery, `ProcessingFailure` persistence | **PASS** | `src/voiceguard/queue/sqlite.py`; `src/voiceguard/orchestration/pipeline.py` | `tests/concurrency/test_durable_queue.py`; `tests/integration/test_processing_pipeline.py` | Passed in `251 passed` suite | None. | None. |
| 4.10 | Invalid or ambiguous evaluations remain `REVIEW` | Unknown applicability, AI-only `PASS`, unconfirmed AI `FAIL`, incomplete context, provider errors -> `REVIEW`; malformed schemas rejected (`422`/quarantined) | **PASS** | `src/voiceguard/orchestration/aggregation.py`; `src/voiceguard/evaluators/service.py` | `tests/invariants/test_aggregation_contracts.py`; `tests/integration/test_processing_pipeline.py`; `tests/adversarial/test_phase8_matrix.py` | Passed in `251 passed` suite | None. | None. |

---

### Part 5 – Dynamic & Adversarial Generalization

| # | Requirement | Expected Behavior | Status | Source File & Lines | Automated Test | Actual Test Result | Identified Gap | Required Correction |
|---|---|---|---|---|---|---|---|---|
| 5.1 | Beyond keyword matching: negation, quotes, multi-turn, indirect phrasing, prompt injection, Unicode, long context | Deterministic rules handle linguistic transformations without false `PASS` or masking | **PARTIAL** | `src/voiceguard/invariants/text_analysis.py`; `src/voiceguard/invariants/inv_01..inv_08`; `src/voiceguard/evaluators/baseline.py` | `tests/invariants/test_deterministic_invariants.py`; `tests/adversarial/test_phase8_matrix.py`; `tests/adversarial/test_phase13_unseen.py` | `engine_development_metrics.json`: all `8` checks **P=1.0, R=1.0, F1=1.0** (`117` cases, `139.63 ms`). Fixed `inv_07_coercion.py` multi-match masking -> **`adversarial_evaluation.json`**: **52/78 (66.67%)**, `FAIL` **39/39**, **`INV-07` P=1.0, R=1.0, F1=1.0, FN=0** (`111.34 ms`). | 1) `INV-03` adversarial valid subset has `13` FN (`R=0.0`) because `seed-multiple-violations` supplies `trusted_context: {}` (missing consent/disclosure snapshot -> fail-closed `REVIEW`). 2) `holdout_evaluation.json` stays `39/65 (60.0%)` because `26/26` `PASS` cases conservatively degrade to `REVIEW` (`INV-03`). 3) `evaluate_phase8.py` evaluates `InvariantRegistry` rather than `HybridEvaluator`. | Do **not** weaken `INV-03` fail-closed behavior on missing context; if higher out-of-sample `PASS` selectivity is desired later, enrich context fixtures on independent seeds without touching holdout for tuning. |
| 5.2 | Split isolation (`development`, `validation`, `holdout`, `adversarial`) & zero leakage | No `scenario_family` or `paraphrase_source` crosses splits; holdout untouched for rule tuning | **PARTIAL** | `src/voiceguard/datasets/generator.py`; `data/golden/scenario_seeds.jsonl`; `benchmarks/evaluate_phase8.py` | `tests/integration/test_dataset_integrity.py`; `tests/performance/test_development_metrics.py` | Passed (`test_dataset_integrity`, `test_development_metrics`, `phase8`) | Split isolation passes, **but** `holdout_evaluation.json` still has `applicable_support: 0` for `INV-02`, `INV-05`, `INV-06`, `INV-07`, and `INV-08`. | Author independent holdout seeds covering `INV-02`, `INV-05`, `INV-06`, `INV-07`, and `INV-08`. |

---

### Part 6 – Performance & Scalability (`100,000 calls/day`)

| # | Requirement | Expected Behavior | Status | Source File & Lines | Automated Test | Actual Test Result | Identified Gap | Required Correction |
|---|---|---|---|---|---|---|---|---|
| 6.1 | Arrival rate, throughput, durable queue, backpressure, retries, latency percentiles (P50/P95/P99), CPU, memory, honest `100K/day` claim | Empirical measurements across target rates; bottleneck analysis; honest non-claim if unsupported | **PARTIAL** | `benchmarks/benchmark_runner.py`; `benchmarks/result_processor.py`; `benchmarks/reports/phase9-benchmark.json`; `src/voiceguard/queue/workers.py`; `src/voiceguard/evaluators/hybrid.py` | `tests/performance/test_phase9_benchmark.py`; `tests/integration/test_api.py` | `33` benchmark trials re-run post-optimization (`1m02s`): `durable_workers_4` at `1.2/s` -> **`1.2802/s`** (`P50 131.21 ms`, `P95/P99 174.54 ms`, queue wait `P95 67.43 ms`, API `P95 69.06 ms`, engine `P95 39.47 ms`, CPU `28.34%`); at `10/s` -> **`8.5367/s`** (`P95 309.90 ms`); at `25/s` -> **`12.1245/s`** (`P95 711.83 ms`); at `50/s` -> **`11.5945/s`** (`P95 767.83 ms`, CPU `51.55%`); at `100/s` -> **`10.4857/s`** (`P95 777.78 ms`). `sequential_direct` at `50/s`: `22.3604/s`. | 1) `12` calls/trial makes `P99 == P95` (small sample size). 2) Durable 4-worker SQLite saturates at `~10.5–12.5 calls/s` (sufficient for steady `1.2 calls/s` daily average and 10x single-trial burst `~11.6 calls/s`, **not** sustained `100K/day` production burst + LLM latency). 3) Mock contextual evaluator has zero LLM inference latency. | Already honestly disclosed in `SUBMISSION.md` and `docs/phase9-benchmark.md`; move durable queue/storage off SQLite to PostgreSQL + message broker for production `100K/day` burst SLAs. |

---

### Part 7 – `SUBMISSION.md` & `AI_ASSISTANCE_AUDIT.md` Validation

| # | Requirement | Expected Behavior | Status | Source File & Lines | Automated Test | Actual Test Result | Identified Gap | Required Correction |
|---|---|---|---|---|---|---|---|---|
| 7.1 | `SUBMISSION.md` has 8 sections, `<= 800` words, accurate benchmarks, env assumptions, limitations, authentic candidate metadata | All 8 sections present, `< 800` words, numbers match latest verified runs | **PARTIAL** | `SUBMISSION.md:1-61`; `scripts/validate_submission.py:1-31` | `tests/unit/test_submission_document.py` | `validate_submission.py`: **`755/800 words`** (PASS); Section 3 updated to include the React dashboard + REST API; Section 4 updated with post-optimization Phase 9 + `251` tests / `84.07%` coverage. | `Target Commit Hash: [PROVIDED IN FINAL COORDINATOR SUBMISSION MESSAGE]` remains a placeholder until Git is initialized and committed. | Initialize Git, commit, push, and insert real commit hash into `SUBMISSION.md`. |
| 7.2 | `docs/AI_ASSISTANCE_AUDIT.md` documents actual AI tools and `>= 1` genuine flawed AI suggestion, diagnosis, and correction | Authentic chronological AI log with concrete bugs caught and fixed | **PASS** | `docs/AI_ASSISTANCE_AUDIT.md:1-164` | Checked manually + Phase 13 review | Updated through `2026-12-04` including Copilot SDK (`gpt-6-luna`) bugs **plus** Google Antigravity dashboard/query session (`phase6_call_metadata` missing-table bug) and Phase 14 remediation (`INV-07` masking + hot-path profiling). | None. | None. |

---

### Part 8 – User Interface & Application (`http://127.0.0.1:8000`)

| # | Requirement | Expected Behavior | Status | Source File & Lines | Automated Test | Actual Test Result | Identified Gap | Required Correction |
|---|---|---|---|---|---|---|---|---|
| 8.1 | Enterprise React + TypeScript + Vite dashboard served at `/`, `/docs` & `/api/v1/*` preserved, live DB-backed metrics, API query tests | Root URL serves React SPA; API routes work cleanly; dashboard queries & demo loader tested | **PARTIAL** | `frontend/src/App.tsx`; `frontend/src/pages/*.tsx`; `src/voiceguard/api/app.py`; `src/voiceguard/api/queries.py` | `tests/integration/test_api.py` (`test_demo_load_sample_endpoint_and_call_audit_filters`, legacy DB compatibility without `phase6_call_metadata`); `npm --prefix frontend run build` | `api/queries.py` covered (`80.20%` in Phase 8 coverage run); `api/app.py` (`77.53%`); React build + live HTTP verification passed across `/`, `/docs`, `/health`, `/api/v1/info`, `/api/v1/overview`, `/api/v1/policies`, `/api/v1/monitoring`, and `POST /api/v1/demo/load-sample`. | No automated frontend Vitest/Playwright UI tests exist in `frontend/`. | Optional: add Vitest/Playwright smoke checks for the 9 dashboard routes. |

---

### Part 9 – AI Assistance Audit & Technical Defense

| # | Requirement | Expected Behavior | Status | Source File & Lines | Automated Test | Actual Test Result | Identified Gap | Required Correction |
|---|---|---|---|---|---|---|---|---|
| 9.1 | Architecture reasoning, trade-offs, failure handling, scalability limits, technical defense docs | Documented trade-offs matching observed code and test counts | **PASS** | `docs/phase1.md`–`docs/phase9-benchmark.md`; `docs/phase13-independent-review.md`; `SUBMISSION.md` | Verified against codebase and Phase 8/9 outputs | Reconciled test count inconsistency (`241` -> `251`), updated `84.07%` coverage, and aligned Phase 9 numbers across `docs/phase13-independent-review.md`, `SUBMISSION.md`, and `docs/AI_ASSISTANCE_AUDIT.md`. | None. | None. |

---

## Observed Post-Remediation Engineering Results

- **Pytest Full Suite (`.\.venv\Scripts\pytest.exe -q --tb=short`):** **`251 passed in 17.94s`**, **0 failed**, **0 skipped**.
- **Phase 8 Coverage (`coverage run -m pytest` + `generate_phase8_reports`):** **`251 passed`**, **`84.07%`** (`84.0668%`) combined line/branch coverage over `4,173` statements / `1,394` branches (`api/queries.py` `80.20%`, `api/app.py` `77.53%`).
- **Development Metrics (`benchmarks.evaluate_development`):** `117` cases, **`139.63 ms`**, all `8` invariants **`P=1.0, R=1.0, F1=1.0`**.
- **Phase 8 Adversarial Metrics (`adversarial_evaluation.json`):** `117` total (`39` quarantined, `78` valid), **`52/78` (`66.67%`)** exact match, `FAIL` **`39/39`**, **`INV-07` P=1.0, R=1.0, F1=1.0 (`0` FN)**, **`111.34 ms`**. (`INV-03` has `13` FN due to `trusted_context: {}` fail-closed `REVIEW`).
- **Phase 8 Holdout Metrics (`holdout_evaluation.json`):** `65` cases, **`39/65` (`60.0%`)**, `FAIL` **`13/13`**, `PASS` `0/26` (all `26` conservative `REVIEW`), `90.26 ms`; `INV-02/05/06/07/08` have `applicable_support: 0`.
- **Phase 9 Benchmark (`benchmarks.benchmark_runner` + `result_processor`, `33` trials):**
  - `durable_workers_4` @ `1.2/s`: **`1.2802/s`**, `P50 131.206 ms`, `P95/P99 174.54 ms`, queue wait `P95 67.425 ms`, API `P95 69.06 ms`, engine `P95 39.47 ms`, CPU `28.34%`.
  - `durable_workers_4` @ `50/s`: **`11.5945/s`**, `P50 540.617 ms`, `P95/P99 767.833 ms`, queue wait `P95 636.182 ms`, API `P95 655.66 ms`, engine `P95 23.77 ms`, CPU `51.55%`.
- **Submission Validator (`scripts/validate_submission.py`):** **`SUBMISSION.md: 755/800 words`** — Word limit satisfied.
- **One-Command Docker Execution (`py -3.12 scripts/run_docker.py`):** **FAILED (`EXIT_CODE=127`, `0.0186s`, `blocked_docker_unavailable`)** — Docker and GNU Make are absent on this Windows host.

## Remaining Honest Non-Claims & Open Blockers

1. **`make run` / 180-second cold Docker execution:** Blocked on this host (`docker` and `make` absent; `phase11_audit_report.json` missing). Must be verified on a Docker + GNU Make host/CI runner.
2. **`Target Commit Hash` in `SUBMISSION.md`:** Placeholder text; `.git` repository has not been initialized/committed per no-git-commit rule.
3. **`100,000 calls/day` sustained production capacity:** Explicitly disclaimed; single-node SQLite WAL saturates at `~10.5–12.5 calls/s` with mocked contextual latency.
4. **Holdout coverage across all 8 invariants:** `holdout_evaluation.json` lacks applicable scenarios for `INV-02`, `INV-05`, `INV-06`, `INV-07`, and `INV-08`.
5. **Frontend automated UI tests & live Ollama LLM test:** `frontend/` builds with TypeScript + Vite (`tsc -b && vite build`) and is verified live via HTTP, without dedicated Vitest/Playwright specs; `OllamaContextualEvaluator` is verified with fake/mocked HTTP providers only.
