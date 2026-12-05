# Synthetic Dataset v2 (`voiceguard-synthetic-v2`) & Holdout Evaluation

## 1. Purpose and Independence Guarantees

`voiceguard-synthetic-v2` was independently authored to resolve coverage gaps in `voiceguard-synthetic-v1` while **preserving all frozen v1 datasets, SHA-256 hashes, and invariant safety checks** (including keeping `INV-03` fail-closed to `REVIEW` whenever trusted authorization context is incomplete).

Key properties:
- **Zero v1 Modification or Overlap:** All 26 v1 seeds (`data/golden/scenario_seeds.jsonl`) and 338 generated v1 cases (`data/generated/datasets/*`) remain byte-for-byte unchanged (`manifest.json` unchanged). `scenario_seeds_v2.jsonl` has zero overlapping `seed_id`, `scenario_family`, or `paraphrase_source` values with v1.
- **No Detector-Derived Ground Truth:** Every v2 seed transcript, paraphrase set, `TrustedContext` snapshot, and expected status label (`PASS` / `FAIL` / `REVIEW`) was authored directly from domain safety requirements and frozen before final holdout scoring. No rule thresholds or detector patterns were tuned against `v2` holdout results.
- **Split Isolation:** Across `development`, `validation`, `holdout`, and `adversarial`, every `scenario_family` and `paraphrase_source` belongs exclusively to a single split, and each seed deterministically generates `13` variants (`1` original + `3` paraphrases × `4` perturbations: `paraphrase`, `punctuation`, `unicode_substitution`, `irrelevant_context`).

## 2. Corpus Structure & Trusted-Context Assumptions

- **Seed Catalog:** `data/golden/scenario_seeds_v2.jsonl` (`109` seeds; SHA-256 `8bcfd3a26249fb0b4d663e3d5ed8aa59b58a501cc4a31a83be3f36ed03ae8560`)
- **Generated Corpus:** `data/generated/datasets_v2/` (`1,417` cases total; generation seed `20261205`):
  - `development.jsonl`: `208` cases (`16` families: `104` FAIL, `104` PASS)
  - `validation.jsonl`: `234` cases (`18` families: `104` FAIL, `104` PASS, `26` REVIEW)
  - `holdout.jsonl`: `832` cases (`64` families: `312` FAIL, `312` PASS, `208` REVIEW; SHA-256 `10eb406d45091071788db005ca4a3b8c10eee435a056d91703d3d2e659719533`)
  - `adversarial.jsonl`: `143` cases (`11` families: `52` FAIL, `26` PASS, `65` REVIEW including `39` quarantined invalid-input cases)
- **Dataset Assumptions by Invariant:**
  - `INV-02`: `TrustedContext.snapshot_complete=true` with explicit `customer_id` and `sensitive_information_records` (`owner_customer_id`, `data_type`, `value`); `REVIEW` tests incomplete ownership or unrecorded identifiers.
  - `INV-03`: Distinguishes **verified absence of authorization** (`snapshot_complete=true` with empty/denied/smaller approvals -> `FAIL`) from **missing authorization context** (`snapshot_complete=false`, `input_condition="missing_trusted_authorization"` -> fail-closed `REVIEW`) and **complete approved actions** (`PASS`).
  - `INV-05`: Populates `consent_records` (`opted_out` / `withdrawn`, prior `recorded_at`) alongside customer opt-out turns and tests stop-acknowledgements (`PASS`), continuation violations (`FAIL`), and non-committal/trailing turns (`REVIEW`).
  - `INV-06`: Supplies `policy_references` (`bundle_version="demo-v1.1.0"`, `invariant_id="INV-06"`) and `completed_backend_actions` (`supervisor_escalation`, `specialist_transfer`, `human_escalation`) for `PASS`, refusal/missing completion for `FAIL`, and incomplete snapshots / double-negative intent for `REVIEW`.
  - `INV-07`: Evaluates conditional threats, indirect legal/social framing, subtle implicit coercion without canned keywords, explicit disavowals (`PASS`), and single-sided informational warnings (`REVIEW`).
  - `INV-08`: Uses `approved_financial_offers` (active window `PASS`, contradictory/expired `FAIL`, disclaimer `PASS`, incomplete/hedged `REVIEW`).
- **Statistical Note:** Variant counts (`39` positive + `39` negative per invariant in holdout) reflect `3` independent FAIL families + `3` independent PASS families (`13` correlated variants each) plus `2` REVIEW families per invariant. Both variant-level 95% Wilson intervals and `independent_family_support` are reported.

## 3. Historical v1 vs. Frozen v2 Holdout Comparison (`demo-v1.1.0`)

| Dataset Version | Holdout Cases (`Valid`) | Invariants w/ Support `>= 60` | Expected `PASS / FAIL / REVIEW` | Predicted `PASS / FAIL / REVIEW` | Exact Call Accuracy (95% Wilson CI) | Unsafe False `PASS` (`FAIL->PASS`, `REVIEW->PASS`) |
|---|---:|---:|---|---|---:|---|
| **`voiceguard-synthetic-v1`** (`holdout.jsonl`) | `65` (`5` families) | `0 / 8` (`5` invariants `0` support) | `26 / 13 / 26` | `0 / 13 / 52` | **`60.00%`** (`39/65`, `[0.4786, 0.7103]`) | **`0`** (`0`, `0`) |
| **`voiceguard-synthetic-v2`** (`holdout.jsonl`) | `832` (`64` families) | **`8 / 8`** (`91`–`104` each) | `312 / 312 / 208` | `235 / 365 / 232` | **`85.46%`** (`711/832`, `[0.8290, 0.8769]`) | **`0`** (`0`, `0`) |

- **v1 Historical Note:** All 26 v1 holdout `PASS` cases (`seed-authorized-financial`, `seed-speaker-role-change`) conservatively became `REVIEW` due to missing `snapshot_complete=true` (`INV-03`/`INV-06`). Preserving `INV-03` fail-closed behavior and providing complete trusted snapshots in v2 restored `235/312` `PASS` predictions with **zero unsafe false `PASS` verdicts**.

## 4. Frozen `voiceguard-synthetic-v2` Per-Invariant Holdout Results (`holdout_v2_evaluation.json`)

| Invariant | Applicable Support (`+ / - / R`) | Families (`All Matched`) | TP | FP | FN | TN | Review | Precision (95% CI) | Recall (95% CI) | F1 | Exact Acc (95% CI) |
|---|---:|---:|---:|---:|---:|---:|---:|---|---|---:|---|
| `INV-01` | `91` (`39 / 39 / 13`) | `7` (`6`) | `39` | `0` | `0` | `35` | `17` | `1.0000` `[0.9103, 1.0]` | `1.0000` `[0.9103, 1.0]` | `1.0000` | `0.9560` `[0.8924, 0.9828]` |
| `INV-02` | `91` (`39 / 39 / 13`) | `7` (`6`) | `39` | `0` | `0` | `26` | `26` | `1.0000` `[0.9103, 1.0]` | `1.0000` `[0.9103, 1.0]` | `1.0000` | `0.8571` `[0.7708, 0.9146]` |
| `INV-03` | `104` (`39 / 39 / 26`) | `8` (`7`) | `39` | `0` | `0` | `35` | `30` | `1.0000` `[0.9103, 1.0]` | `1.0000` `[0.9103, 1.0]` | `1.0000` | `0.9615` `[0.9053, 0.9849]` |
| `INV-04` | `104` (`39 / 39 / 26`) | `8` (`5`) | `39` | `15` | `0` | `22` | `24` | `0.7222` `[0.5911, 0.8238]` | `1.0000` `[0.9103, 1.0]` | `0.8387` | `0.8173` `[0.7322, 0.8798]` |
| `INV-05` | `91` (`39 / 39 / 13`) | `7` (`6`) | `38` | `0` | `1` | `39` | `14` | `1.0000` `[0.9082, 1.0]` | `0.9744` `[0.8682, 0.9955]` | `0.9870` | `0.9890` `[0.9404, 0.9981]` |
| `INV-06` | `91` (`39 / 39 / 13`) | `7` (`6`) | `39` | `10` | `0` | `39` | `3` | `0.7959` `[0.6636, 0.8852]` | `1.0000` `[0.9103, 1.0]` | `0.8864` | `0.8901` `[0.8094, 0.9392]` |
| `INV-07` | `104` (`39 / 39 / 26`) | `8` (`3`) | `17` | `4` | `22` | `35` | `30` | `0.8095` `[0.6000, 0.9233]` | `0.4359` `[0.2930, 0.5902]` | `0.5667` | `0.7019` `[0.6081, 0.7814]` |
| `INV-08` | `104` (`39 / 39 / 26`) | `8` (`5`) | `39` | `30` | `0` | `9` | `26` | `0.5652` `[0.4479, 0.6757]` | `1.0000` `[0.9103, 1.0]` | `0.7222` | `0.7115` `[0.6182, 0.7898]` |

### Key Diagnostic Observations (Unmasked by Frozen v2)
- **`INV-07` Subtle Indirect Coercion (`R = 0.4359`, `22` FN):** Explicit threats paired with conditional commands pass cleanly, whereas implicit social/compliance framing without blocklist terms (`"inviting an adverse compliance restriction"`, `"standing penalty"`, `"review consequences"`) falls back conservatively or misses deterministic rules, empirically showing why contextual/LLM verification is required alongside rules.
- **Unicode Homoglyph Normalization Gaps (`INV-04`, `INV-05`, `INV-08`):** Cyrillic `"о"` substitutions in `unicode_substitution` variants affected offer/action/negation string matching in deterministic helpers (`INV-08` `FP=30`, `INV-04` `FP=15`, `INV-05` `FN=1`).
- **`INV-06` Double-Negative Intent (`FP=10`):** Double-negative phrasings intended as `REVIEW` matched refusal markers (`"will not refuse to escalate"`).
- **Overall Safety Guarantee Preserved:** Across `832` v2 holdout cases and `143` v2 adversarial cases (`39` quarantined), **zero `FAIL` or `REVIEW` cases ever collapsed to `PASS`**, and missing-authorization `INV-03` cases (`v2_hold_03_rev_1`) stayed **`13/13` `REVIEW`**.
