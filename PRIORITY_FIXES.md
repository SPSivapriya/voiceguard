# Priority Fixes Plan — VoiceGuard

Based on [YUBI_REQUIREMENT_COMPLIANCE_AUDIT.md](docs/YUBI_REQUIREMENT_COMPLIANCE_AUDIT.md), this tracks every identified compliance issue and its current remediation status. (Synchronized with [docs/PRIORITY_FIXES.md](docs/PRIORITY_FIXES.md).)

---

## Open Release Blockers (Host / Environment Actions Outside Workspace)

1. **[OPEN — CRITICAL] Verify `make run` Cold Docker Build & `<= 180s` Requirement**
   - **Gap:** GNU Make 4.x and Docker Desktop (and WSL distros) are not installed on this Windows machine, so `py -3.12 scripts/run_docker.py` exits with `EXIT_CODE=127` (`blocked_docker_unavailable`), `data/generated/phase11_audit_report.json` does not exist, and the 180-second cold-build requirement is unverified.
   - **Files:** `Makefile`, `Dockerfile`, `scripts/run_docker.py`, `scripts/run.ps1`, `data/generated/phase11_compliance.json`.
   - **Action Required:** Run `make run` on a host or CI runner (e.g., GitHub Actions Linux) with GNU Make 4.x and Docker (`linux/amd64`), confirm `phase11_audit_report.json` is written and `elapsed_seconds <= 180.0` (expecting audit exit code `2` from sample violations).

2. **[OPEN — CRITICAL] Initialize Git Repository, Push, & Populate `Target Commit Hash`**
   - **Gap:** Neither `D:\VoiceGuard` nor `D:\VoiceGuard\yubi-challenge-voice-agent-safety` is a Git repository (`.git` missing), leaving `Target Commit Hash: [PROVIDED IN FINAL COORDINATOR SUBMISSION MESSAGE]` unresolved in `SUBMISSION.md`. (Intentionally deferred to avoid unauthorized Git operations.)
   - **Files:** `SUBMISSION.md`, `.gitignore`.
   - **Action Required:** Remove residual validation DBs in `data/generated/` (`phase6-validation.sqlite3`, `phase6-final-validation.sqlite3`, etc.), initialize Git at `D:\VoiceGuard\yubi-challenge-voice-agent-safety`, commit cleanly, push to GitHub, and update `Target Commit Hash` in `SUBMISSION.md`.

---

## Completed Code, Performance, Test, & Documentation Remediations

3. **[DONE — MAJOR] Fix `INV-07` Multi-Match Masking Bug & Verify Adversarial Recall**
   - **Resolution:** Updated `src/voiceguard/invariants/inv_07_coercion.py` to iterate over all `term_spans()` and `_ACCOUNT_THREAT_RE` matches per message window instead of returning after `first_term_span()`, preventing an earlier negated threat from masking a subsequent unnegated threat or coercion pair. Added regression tests (`test_inv07_earlier_negated_threat_does_not_mask_later_threat`, `test_inv07_wrong_speaker_or_false_attribution_coercion`) in `tests/invariants/test_deterministic_invariants.py`.
   - **Verified Result:** `INV-07` adversarial recall improved from **`0.6923` (`4` FN)** to **`1.0` (`0` FN)** (`52/78 = 66.67%` valid adversarial exact match; `39/39` `FAIL` cases caught). `INV-03` still records `13` FN in `adversarial_evaluation.json` strictly because `seed-multiple-violations` supplies `trusted_context: {}` (fail-closed `REVIEW`, intentionally preserved).

4. **[DONE — MAJOR] Add Regression Tests for Stale-Worker Lease Fencing, Dashboard Queries, & Legacy DB Fallback**
   - **Resolution:**
     - Added `test_stale_worker_cannot_overwrite_newer_committed_job_or_audit` in `tests/concurrency/test_durable_queue.py`.
     - Added integration tests for `POST /api/v1/demo/load-sample`, `/api/v1/calls` & `/api/v1/audits` filters (`status`, `agent_id`, `severity`, `search`, `date`), and legacy SQLite compatibility without `phase6_call_metadata` in `tests/integration/test_api.py`.
     - Re-ran Phase 8 coverage (`coverage run -m pytest` + `benchmarks.generate_phase8_reports`): **`251 passed`**, **`84.07%`** combined line/branch coverage (`api/queries.py` `80.20%`, `api/app.py` `77.53%`).

5. **[DONE — MAJOR] Eliminate Hot-Path Evaluation & Worker Wake Latency**
   - **Resolution:**
     - Added `WorkerPool.wake()` (`asyncio.Event`) in `src/voiceguard/queue/workers.py` and wired it into `src/voiceguard/api/app.py` and `benchmarks/benchmark_runner.py` instead of polling sleep alone.
     - Cached `_policy_bundle_hash`, `_configuration_manifest`, and `_configuration_digest` in `HybridEvaluator.__init__` (`src/voiceguard/evaluators/hybrid.py`) and avoided redundant `PolicyBundle.model_validate` in `src/voiceguard/policies/registry.py`.
     - Validated `CallRecord` and `TrustedContext` once per `evaluate_all()` call via `_evaluate_validated()` (`src/voiceguard/invariants/base.py`, `registry.py`).
     - Precompiled shared regexes and added `@lru_cache` term patterns in `src/voiceguard/invariants/text_analysis.py`, plus lazy regex caching in `src/voiceguard/invariants/inv_01_credentials.py`.
   - **Verified Result (Phase 9 33-trial re-run):** `durable_workers_4` improved at `1.2/s` from `P50 304.67 ms / P95 395.73 ms` to **`P50 131.21 ms / P95 174.54 ms`** (`1.2802/s`), and at `50/s` from `4.3290 calls/s (P95 2521.04 ms)` to **`11.5945 calls/s (P95 767.83 ms, engine P95 23.77 ms, CPU 51.55%)`**. `100K calls/day` remains explicitly disclaimed as exceeding single-node SQLite WAL capacity.

6. **[DONE — MINOR] Reconcile `docs/AI_ASSISTANCE_AUDIT.md`, `SUBMISSION.md`, & `docs/phase13-independent-review.md`**
   - **Resolution:** Updated `docs/AI_ASSISTANCE_AUDIT.md` with the Google Antigravity UI/query session (including `phase6_call_metadata` fallback fix) and Phase 14 remediation; updated `SUBMISSION.md` Section 3 (React dashboard + REST API) and Section 4 (latest Phase 9 & `251`-test / `84.07%` coverage metrics) verified at **`755/800 words`**; reconciled `241` -> `251` in `docs/phase13-independent-review.md`.

7. **[DONE — MINOR] Verify `uv 0.13.12` Tooling**
   - **Resolution:** Confirmed `py -3.12 -m uv --version` reports **`uv 0.13.12`** (not on global `PATH`, invoke via `py -3.12 -m uv`).

---

## Remaining Non-Blocking Enhancements (Post-Challenge / Nice-to-Have)

8. **[OPEN — NICE-TO-HAVE] Expand Holdout Seeds to Cover All 8 Invariants & Add Frontend UI Tests**
   - `data/generated/phase8/holdout_evaluation.json` has `applicable_support: 0` for `INV-02`, `INV-05`, `INV-06`, `INV-07`, and `INV-08` (and `evaluate_phase8.py` evaluates `InvariantRegistry` rather than `HybridEvaluator`).
   - `frontend/` has TypeScript + Vite build verification and live HTTP/API integration tests, but no Vitest/Playwright UI tests yet.
