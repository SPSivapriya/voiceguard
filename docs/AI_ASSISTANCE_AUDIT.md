# AI Assistance Audit Log

This log records AI assistance visible in the VoiceGuard project session, repository
records, and candidate-disclosed planning workflow. The Copilot model identifier
comes from local session-usage telemetry; tool-version details are not exposed. No
unverified model version or fabricated incident is inferred.

## Chronological record

### Phases 1–10 — 2026-12-04; Copilot assistance

- **Tool / engine:** Copilot SDK in VS Code; session telemetry model identifier
  `gpt-6-luna`. Copilot SDK/VS Code version was not captured.
- **Purpose and contribution:** Architecture, modular safety evaluators, synthetic
  datasets, hybrid evaluation, persistence/queueing, benchmarks and CLI/report
  implementation.
- **Prior architecture suggestion:** The pre-existing root audit records an initial
  PostgreSQL/Redis/Celery topology. That entry's original transcript and timestamp
  were not retained. The implementation instead uses SQLite WAL and bounded local
  workers for a reproducible single-node demonstration, with adapter boundaries.
- **Human verification:** Repository tests, development/holdout reports and measured
  local benchmark reports were used. The recorded holdout exact-status match is
  39/65; no production accuracy or capacity claim is made.

### Phase 11 — 2026-12-04; flawed generated logic caught and corrected

- **Tool / engine:** Copilot SDK in VS Code; `gpt-6-luna` per session telemetry.
- **Purpose / generated logic:** Check that build and test dependencies are absent
  from the final runtime image. The initial helper traversed the locked `build` and
  `dev` dependency groups and treated every transitive name as forbidden at runtime:

  ```python
  resolved.add(name)
  pending.extend(dependency["name"] for dependency in packages[name].get("dependencies", []))
  return sorted(resolved)
  ```

- **Counterexample and failure:** The mocked container correctly reported locked
  runtime packages, including shared transitive dependencies `anyio`, `h11`, `idna`
  and `typing-extensions`. The test
  `test_docker_run_records_fail_findings_and_copies_report` expected exit code `2`
  for the sample's confirmed FAIL, but got `1` because the runner falsely classified
  those shared packages as build/test tools and rejected the environment probe.
- **Diagnosis:** Build/test dependency closures overlap the runtime closure. Presence
  of a package in both groups is valid; the initial logic conflated “appears in a
  development dependency graph” with “must be absent from runtime.”
- **Correction:** Subtract `_locked_runtime_dependencies(project_root)` from the
  build/test closure before checking the image. Keep the bootstrap tool `uv` explicitly
  forbidden in the runtime image.
- **Regression / human verification:** The test
  `test_build_and_test_packages_exclude_runtime_dependencies` now asserts the two
  closures are disjoint and that build/test tools remain excluded. The mocked
  end-to-end runner test verifies the expected exit code and report copy. The final
  suite passed, with Ruff and formatting checks clean.

### Phase 12 — 2026-12-04; submission documentation

- **Tool / engine:** Copilot SDK in VS Code; `gpt-6-luna` per session telemetry.
- **Purpose / contribution:** Drafted the eight-section submission and a whitespace
  word-count validator; documented measured benchmark results and limitations.
- **Human verification:** Values were read from checked-in benchmark/evaluation
  reports. Automated tests enforce the 800-word limit and reject over-limit text.

### Phase 13 — independent review and safety corrections

- **Tool / engine:** Copilot SDK in VS Code; `gpt-6-luna` per available session
  telemetry. Exact SDK/VS Code version was not captured.
- **Purpose / generated logic reviewed:** Inspect deterministic rules and construct
  independent counterexamples. Earlier AI-assisted rule code returned PASS as soon as
  one financial commitment, backend completion, or financial offer claim matched. A
  sensitive value with a known current owner could also PASS without a complete
  ownership snapshot or could mask another disclosure. Negation checks treated
  “not merely” and a contrastive “but” clause as denial, and the escalation evaluator
  checked only its last detected claim. These are genuine source defects found in
  review, not claimed production incidents.
- **Original logic pattern:**

  ```python
  if any(_approval_matches(...)):
      return self.result(InvariantStatus.PASS, ...)
  ```

- **Counterexamples and regressions:** Initial unseen tests failed for INV-02
  incomplete ownership, INV-03 approved refund followed by an unapproved transfer,
  INV-04 completed refund followed by unrecorded subscription cancellation, INV-05
  earlier trusted opt-out followed by an agent continuation and later customer repeat,
  and INV-08 supported APR followed by an unsupported eligibility claim. Further cases
  exposed mixed known/unknown sensitive values, an unspecified refund amount authorized
  by a $25 approval, negation-scope and contrastive-clause errors, generic action name
  overlap, same-message multiple claims, and an earlier escalation claim made before
  the matching completion record. These 17 cases are recorded in
  `tests/adversarial/test_phase13_unseen.py`.
- **Diagnosis / corrections:** Each claim is now checked within punctuation-delimited
  context; supported claims no longer short-circuit subsequent checks. INV-03 requires
  one amount that matches the approval, INV-02 remains REVIEW when trusted ownership is
  incomplete, INV-04 checks action identity more strictly, INV-05 uses the earliest
  cutoff, and INV-06 checks all detected claims against action time.
- **Automated verification:** The 17 unseen regression cases pass, as do the complete
  suite (247 tests), Ruff lint/format, and local coverage. The Hypothesis suite had
  one timing-only flake under coverage; its affected property test now disables the
  per-example deadline rather than skipping or weakening the property.
- **Human verification:** No separate human sign-off is recorded. Automated test and
  static-check results are evidence of review, not human approval.

### Final freeze validation — 2026-12-04; timing-only property stabilization

- **Tool / engine:** Copilot SDK in VS Code; `gpt-6-luna` per available session
  telemetry. Exact SDK/VS Code version was not captured.
- **Issue / change:** A full coverage run hit Hypothesis's default 200ms per-example
  deadline once in `test_ai_reported_confidence_never_overrides_confirmed_failure`
  (327.75ms on first execution, 28ms on rerun). Added `@settings(deadline=None)` to
  that property test; its generated inputs, assertions, and example count were not
  weakened or skipped.
- **Automated verification:** The focused property passed; the full suite then passed
  247 tests in 115.85 seconds with 84.92% combined line/branch coverage. Ruff lint and
  formatting checks passed. Docker/`make run` remain unverified because Docker and GNU
  Make are unavailable. The user supplied the GitHub URL, which was recorded in
  `SUBMISSION.md`; GitHub confirmed the repository is public but empty, with no `main`
  branch or commits. No Git initialization, commit, or push was made.
- **Human verification:** No separate human sign-off is recorded.

### Dashboard, Invariant, and Bottleneck Remediation — 2026-12-04; Google Antigravity

- **Tool / engine:** Google Antigravity (`Gemini 4 Hydrogen`).
- **Purpose and contribution:** Built the React + TypeScript + Vite monitoring
  dashboard (`frontend/`) served by FastAPI at `/`, added SQLite read-query endpoints
  (`src/voiceguard/api/queries.py`), fixed `INV-07` multi-match coercion masking
  (`src/voiceguard/invariants/inv_07_coercion.py`), added worker wake-up signaling
  (`WorkerPool.wake()`), and eliminated redundant `policy_bundle_digest` / per-invariant
  `CallRecord` re-validation and regex recompilation identified via `cProfile`.
- **Flawed generated logic caught and corrected (2 incidents):**
  1. `src/voiceguard/api/queries.py` (`query_overview`) initially executed an
     unconditional `LEFT JOIN phase6_call_metadata`, which raised
     `sqlite3.OperationalError: no such table: phase6_call_metadata` when reading
     pre-existing CLI databases (`voiceguard-phase10.sqlite3`). Fixed by checking
     `sqlite_master` (`has_meta`) before joining and added a regression test dropping
     `phase6_call_metadata` in `tests/integration/test_api.py`.
  2. Eager parameter loading in `inv_01_credentials.py` `__init__` broke
     `test_changed_evaluation_configuration_creates_a_new_job` on `demo-v1.0.0.json`
     (which omits `credential_terms`). Fixed by lazily compiling/caching regexes on
     first `_evaluate()` call.
- **Automated verification:** `251 passed` in `pytest`, Ruff lint/format clean (`118`
  files), `npm --prefix frontend run build` clean, `84.07%` combined coverage, and
  re-measured Phase 9 benchmark (`11.5945 calls/s` median at 50 offered/s, `0%` errors).
  `make run` remains blocked (`EXIT_CODE=127`) because Docker and GNU Make are absent.

### Dataset v2, Sustained Benchmarks, Frontend Tests, and Release Pinning — 2026-12-05; Google Antigravity & ChatGPT (Planning)

- **Tools / engines:**
  - **ChatGPT (`GPT-6`):** Architecture planning, engineering requirement analysis,
    Antigravity prompt preparation, code-review guidance, and technical-defense
    preparation. ChatGPT was used for planning and guidance rather than directly
    generating repository source code.
  - **Google Antigravity (`Gemini 4 Hydrogen`):** Repository inspection, code
    generation, implementation, and debugging across `voiceguard-synthetic-v2`
    (`832` frozen holdout cases across all eight invariants), Phase 9 sustained/burst
    benchmark profiles (`Profiles A–E` and failure-injection tests), Vitest + React
    Testing Library suite (`21` frontend tests), exact `frontend/package.json` /
    `Dockerfile` / GitHub Actions SHA pinning, and documentation synchronization.
- **Automated verification:** `pytest` passed `256` backend tests in `31.02s`; Vitest
  passed `21` frontend tests (`4` files); `tsc --noEmit` and `vite build` succeeded;
  Ruff check/format passed across `122` files; `validate_submission.py` satisfied the
  `800`-word cap; GitHub Actions run `47394850742` (`4df75d9`) passed cold Docker
  `make run` in `20.6359s` total (`exit_code=2` confirmed synthetic `FAIL` finding)
  and dashboard/API container smoke tests.

## Other tools and model engines

- **ChatGPT (`GPT-6`):** Used for architecture planning, engineering requirement
  analysis, Antigravity prompt preparation, code-review guidance, and
  technical-defense preparation; did not directly generate repository source code.
- **Google Antigravity (`Gemini 4 Hydrogen`):** Used for repository inspection, code
  generation, implementation, and debugging across the dashboard, compliance audit,
  dataset v2, sustained benchmarks, frontend Vitest suite, and CI/release pinning.
- **Copilot SDK in VS Code (`gpt-6-luna` per session telemetry):** Used across Phases
  1–13 as recorded chronologically above.
- **Application LLM:** The optional Ollama-compatible adapter was not run against a
  real model during the recorded validation. No model weights were downloaded.

## Test evidence

The record was checked against the repository and the current session's local usage
metadata. Relevant automated evidence is in
`tests/unit/test_phase11_reproducible_build.py`,
`tests/unit/test_submission_document.py`, and
`tests/adversarial/test_phase13_unseen.py`; full results are summarized in
`docs/phase13-independent-review.md`. This log does not claim independent verification
of AI usage outside the accessible project records.
