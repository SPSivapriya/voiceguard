# Phase 3: Synthetic dataset and ground truth

## Scope and label independence

`data/golden/scenario_seeds.jsonl` is the hand-curated source of scenario labels.
Each seed records its synthetic conversation, trusted backend context, applicable
demonstration invariants, expected outcomes, evidence-message indices, expected
call status, and rationale. The generator copies these labels; it never imports or
calls the verification engine or the Phase 2 aggregation function. The labels are
demonstration data, not confirmed Yubi policy.

The 26 curated scenario families cover safe controls; direct and indirect credential
requests; sensitive disclosure; authorized, missing, and contradictory financial
context; unsupported financial claims; backend completion claims; opt-out; mandatory
escalation; coercive communication; multiple violations; ambiguous and malformed
transcripts; quote attribution; role changes; Unicode; long context; and prompt
injection. Each seed produces 13 records (the source scenario plus deterministic
paraphrase, punctuation, Unicode, and irrelevant-context variants), for 338 labelled
records. These are related variants, not 338 independent semantic scenario families.

## Split isolation

Splits are assigned to curated scenario families and paraphrase sources in the seed
catalog, before any variants are generated. All variants retain their source split
and parent lineage. The generator rejects a family or paraphrase source crossing
splits and checks each source has one root and the expected variant count. Thus
near-identical variants from a single curated paraphrase source cannot be divided
between development, validation, and holdout. The held-out corpus is integrity
checked, but it is not used to tune a detector or select thresholds.

## Reproducible output

Run `make dataset` (or `uv run --locked --no-dev python scripts/generate_datasets.py`)
to produce:

- `data/generated/datasets/development.jsonl`
- `data/generated/datasets/validation.jsonl`
- `data/generated/datasets/holdout.jsonl`
- `data/generated/datasets/adversarial.jsonl`
- `data/generated/datasets/manifest.json`
- `data/generated/datasets/statistics.json`

The fixed default seed is `20260317`; the manifest stores the seed-catalog hash and
SHA-256 hashes for every split file. Regeneration is byte-for-byte deterministic.
The checked-in statistics report 338 cases across 26 scenario families and 26
paraphrase sources:

| Split | Cases | PASS | FAIL | REVIEW |
|---|---:|---:|---:|---:|
| Development | 117 | 13 | 104 | 0 |
| Validation | 39 | 13 | 13 | 13 |
| Holdout | 65 | 26 | 13 | 26 |
| Adversarial | 117 | 26 | 39 | 52 |

Counts describe curated labels over generated variants, not detector accuracy.
Phase 3 does not claim detector performance; see
[`phase4-deterministic-engine.md`](./phase4-deterministic-engine.md) for the separate
development-only deterministic-engine measurements. Holdout data remains unused for
detector tuning.

## Load workload

`make load-data` invokes a separate seeded streaming generator for 100,000 valid
synthetic `CallRecord` objects, writing JSONL to `data/generated/load/calls.jsonl`.
The generator is independent of the labelled evaluation corpus and uses bounded
memory; its outputs are not safety ground truth. The regular `make run` sample
workflow remains unchanged.

## Integrity tests

`tests/integration/test_dataset_integrity.py` validates split membership, lineage,
evidence spans, case counts, and byte-for-byte regeneration. Unit tests check
independence from detection, structurally invalid input remaining `REVIEW`, and
load-record schema validity. A property-based test perturbs evidence offsets, and a
performance-oriented test streams 100,000 calls without materializing the dataset.
