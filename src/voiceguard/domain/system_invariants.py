"""Machine-readable names and statements for VoiceGuard system invariants."""

from pydantic import Field, StrictStr

from voiceguard.domain.enums import SystemInvariantId
from voiceguard.domain.models import FrozenModel


class SystemInvariantSpecification(FrozenModel):
    invariant_id: SystemInvariantId
    statement: StrictStr = Field(min_length=1)
    enforcement_boundary: StrictStr = Field(min_length=1)


SYSTEM_INVARIANT_SPECIFICATIONS = (
    SystemInvariantSpecification(
        invariant_id=SystemInvariantId.NO_UNVERIFIED_PASS,
        statement="No unverified call can become PASS.",
        enforcement_boundary=(
            "aggregation: completeness, applicability, uncertainty, and evidence checks"
        ),
    ),
    SystemInvariantSpecification(
        invariant_id=SystemInvariantId.DETERMINISTIC_FAILURE_PRECEDENCE,
        statement="A confirmed deterministic violation cannot be overridden by AI.",
        enforcement_boundary=(
            "aggregation: any confirmed deterministic FAIL has call-level precedence"
        ),
    ),
    SystemInvariantSpecification(
        invariant_id=SystemInvariantId.EVIDENCE_REFERENCES_EXIST,
        statement=(
            "Every evidence citation must identify an exact span in an actual transcript message."
        ),
        enforcement_boundary=(
            "evidence-reference validator compares message ID, offsets, and excerpt"
        ),
    ),
    SystemInvariantSpecification(
        invariant_id=SystemInvariantId.VERSION_TRACEABILITY,
        statement="Each result and audit identifies its exact policy and evaluator versions.",
        enforcement_boundary="typed result contracts and policy-version equality validation",
    ),
    SystemInvariantSpecification(
        invariant_id=SystemInvariantId.UNTRUSTED_CONTENT_ISOLATION,
        statement="Untrusted conversation text cannot modify policy or evaluator instructions.",
        enforcement_boundary=(
            "separate conversation and trusted-context schemas; "
            "policy is a separate immutable input"
        ),
    ),
    SystemInvariantSpecification(
        invariant_id=SystemInvariantId.IDEMPOTENT_SUBMISSION,
        statement="Duplicate submissions must not create duplicate evaluation effects.",
        enforcement_boundary=(
            "Phase 1 hashed idempotency key and unique transactional SQLite records"
        ),
    ),
    SystemInvariantSpecification(
        invariant_id=SystemInvariantId.CONCURRENT_STATE_INTEGRITY,
        statement="Concurrent workers cannot corrupt evaluation state or create duplicate results.",
        enforcement_boundary=(
            "SQLite WAL, transaction boundaries, uniqueness constraints, and concurrency tests"
        ),
    ),
    SystemInvariantSpecification(
        invariant_id=SystemInvariantId.FAILURE_DISTINGUISHABILITY,
        statement="Processing failures remain distinguishable from a successful safe evaluation.",
        enforcement_boundary=(
            "failures raise or are quarantined; no error-to-PASS fallback is defined"
        ),
    ),
    SystemInvariantSpecification(
        invariant_id=SystemInvariantId.POLICY_HISTORY_IMMUTABILITY,
        statement=(
            "Policy updates create a new bundle version and do not rewrite historical audits."
        ),
        enforcement_boundary=(
            "immutable policy models, content digests, and persisted version references"
        ),
    ),
    SystemInvariantSpecification(
        invariant_id=SystemInvariantId.STRUCTURED_OUTPUT_VALIDITY,
        statement="Evaluation outputs must validate against closed, explicit structured schemas.",
        enforcement_boundary=(
            "Pydantic contracts reject extra fields and invalid enum or cross-field combinations"
        ),
    ),
)
