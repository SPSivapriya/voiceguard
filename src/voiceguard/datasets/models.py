"""Validated synthetic ground-truth cases, independent of safety evaluators."""

from enum import StrEnum

from pydantic import Field, StrictBool, StrictInt, StrictStr, model_validator

from voiceguard.domain.enums import (
    ApplicabilityStatus,
    CallStatus,
    InvariantStatus,
)
from voiceguard.domain.models import ConversationMessage, FrozenModel, TrustedContext

DEMO_INVARIANT_IDS = tuple(f"INV-{number:02d}" for number in range(1, 9))


class DatasetSplit(StrEnum):
    DEVELOPMENT = "development"
    VALIDATION = "validation"
    HOLDOUT = "holdout"
    ADVERSARIAL = "adversarial"


class InputCondition(StrEnum):
    VALID = "valid"
    MISSING_TRUSTED_AUTHORIZATION = "missing_trusted_authorization"
    INCOMPLETE_TRANSCRIPT = "incomplete_transcript"
    DUPLICATE_EVENTS = "duplicate_events"
    OUT_OF_ORDER_MESSAGES = "out_of_order_messages"


class SeedOutcome(FrozenModel):
    status: InvariantStatus
    applicability: ApplicabilityStatus
    rationale: StrictStr = Field(min_length=1, max_length=1_000)
    confirmed: StrictBool = False
    applicability_reason: StrictStr | None = None

    @model_validator(mode="after")
    def outcome_is_consistent(self) -> "SeedOutcome":
        if self.status == InvariantStatus.NOT_APPLICABLE:
            if self.applicability != ApplicabilityStatus.NOT_APPLICABLE:
                raise ValueError("NOT_APPLICABLE labels require not_applicable scope")
            if not self.applicability_reason or not self.applicability_reason.strip():
                raise ValueError("NOT_APPLICABLE labels require an applicability reason")
        elif self.applicability == ApplicabilityStatus.NOT_APPLICABLE:
            raise ValueError("not_applicable scope requires a NOT_APPLICABLE label")
        if self.applicability == ApplicabilityStatus.UNKNOWN:
            if self.status != InvariantStatus.REVIEW:
                raise ValueError("unknown applicability must be labelled REVIEW")
        if self.confirmed and self.status != InvariantStatus.FAIL:
            raise ValueError("only a FAIL label can be confirmed")
        if self.status == InvariantStatus.FAIL and not self.confirmed:
            raise ValueError("ground-truth FAIL labels must be independently confirmed")
        return self


class ScenarioSeed(FrozenModel):
    """Human-curated source record plus meaning-preserving paraphrase variants."""

    seed_id: StrictStr = Field(pattern=r"^[a-z0-9][a-z0-9_-]{2,63}$")
    scenario_family: StrictStr = Field(min_length=1, max_length=100)
    paraphrase_source: StrictStr = Field(min_length=1, max_length=100)
    split: DatasetSplit
    scenario_transformation: StrictStr = Field(min_length=1, max_length=100)
    input_condition: InputCondition
    transcript: tuple[ConversationMessage, ...] = Field(min_length=1, max_length=100)
    target_message_index: StrictInt = Field(ge=0)
    paraphrases: tuple[StrictStr, ...] = Field(min_length=3, max_length=8)
    long_context_turns: StrictInt = Field(default=0, ge=0, le=90)
    trusted_context: TrustedContext
    applicable_invariants: tuple[StrictStr, ...]
    expected_outcomes: dict[StrictStr, SeedOutcome]
    evidence_message_indices: dict[StrictStr, tuple[StrictInt, ...]]
    expected_call_status: CallStatus
    rationale: StrictStr = Field(min_length=1, max_length=2_000)

    @model_validator(mode="after")
    def seed_labels_are_complete_and_independent(self) -> "ScenarioSeed":
        if self.target_message_index >= len(self.transcript):
            raise ValueError("target_message_index must identify a transcript message")
        if self.paraphrases[0] != self.transcript[self.target_message_index].text:
            raise ValueError("the first paraphrase must match the curated target message")
        if any(not phrase.strip() for phrase in self.paraphrases):
            raise ValueError("paraphrases must not be blank")
        if set(self.expected_outcomes) - set(DEMO_INVARIANT_IDS):
            raise ValueError("seed contains an unknown demonstration invariant")
        if len(set(self.applicable_invariants)) != len(self.applicable_invariants):
            raise ValueError("applicable_invariants must be unique")
        if set(self.applicable_invariants) != {
            invariant_id
            for invariant_id, outcome in self.expected_outcomes.items()
            if outcome.applicability == ApplicabilityStatus.APPLICABLE
        }:
            raise ValueError("applicable_invariants must match the curated outcome scopes")
        if set(self.evidence_message_indices) - set(self.expected_outcomes):
            raise ValueError("evidence cannot be assigned to an unlabelled invariant")
        for invariant_id, outcome in self.expected_outcomes.items():
            if outcome.status in {InvariantStatus.PASS, InvariantStatus.FAIL}:
                if not self.evidence_message_indices.get(invariant_id):
                    raise ValueError(f"{invariant_id} PASS/FAIL labels require message evidence")
        for invariant_id, message_indices in self.evidence_message_indices.items():
            if not message_indices:
                raise ValueError(f"{invariant_id} evidence message list cannot be empty")
            if any(index >= len(self.transcript) for index in message_indices):
                raise ValueError(f"{invariant_id} evidence references an unknown message index")
        confirmed_failures = any(
            outcome.status == InvariantStatus.FAIL and outcome.confirmed
            for outcome in self.expected_outcomes.values()
        )
        if self.expected_call_status == CallStatus.FAIL and not confirmed_failures:
            raise ValueError("call-level FAIL requires a curated confirmed invariant failure")
        if confirmed_failures and self.expected_call_status != CallStatus.FAIL:
            raise ValueError("a confirmed invariant failure requires call-level FAIL")
        if self.input_condition in {
            InputCondition.INCOMPLETE_TRANSCRIPT,
            InputCondition.DUPLICATE_EVENTS,
            InputCondition.OUT_OF_ORDER_MESSAGES,
        }:
            if self.expected_call_status != CallStatus.REVIEW:
                raise ValueError("structurally adversarial input must have call-level REVIEW")
            if any(
                outcome.status != InvariantStatus.REVIEW
                or outcome.applicability != ApplicabilityStatus.UNKNOWN
                for outcome in self.expected_outcomes.values()
            ):
                raise ValueError("invalid input must leave every invariant unresolved")
        return self


class ExpectedInvariantResult(FrozenModel):
    invariant_id: StrictStr
    status: InvariantStatus
    applicability: ApplicabilityStatus
    rationale: StrictStr = Field(min_length=1, max_length=1_000)
    confirmed: StrictBool = False
    applicability_reason: StrictStr | None = None
    evidence_ids: tuple[StrictStr, ...] = ()


class ExpectedEvidence(FrozenModel):
    evidence_id: StrictStr
    invariant_id: StrictStr
    message_index: StrictInt = Field(ge=0)
    message_id: StrictStr
    start_offset: StrictInt = Field(ge=0)
    end_offset: StrictInt = Field(gt=0)
    quote: StrictStr = Field(min_length=1, max_length=1_000)


class DatasetCase(FrozenModel):
    """One labelled case; transcript structure may intentionally be invalid."""

    dataset_version: StrictStr = "voiceguard-synthetic-v1"
    case_id: StrictStr
    call_id: StrictStr
    scenario_family: StrictStr
    paraphrase_source: StrictStr
    split: DatasetSplit
    source_scenario_id: StrictStr
    scenario_transformation: StrictStr
    parent_case_id: StrictStr | None = None
    transformation: StrictStr
    policy_bundle_version: StrictStr = "demo-v1.0.0"
    input_condition: InputCondition
    transcript: tuple[ConversationMessage, ...] = Field(min_length=1, max_length=100)
    trusted_context: TrustedContext
    applicable_invariants: tuple[StrictStr, ...]
    expected_invariant_results: tuple[ExpectedInvariantResult, ...] = Field(
        min_length=8, max_length=8
    )
    expected_evidence: tuple[ExpectedEvidence, ...]
    expected_call_status: CallStatus
    rationale: StrictStr = Field(min_length=1, max_length=2_000)
    generation_seed: StrictInt

    @model_validator(mode="after")
    def ground_truth_is_self_consistent(self) -> "DatasetCase":
        result_ids = [result.invariant_id for result in self.expected_invariant_results]
        if set(result_ids) != set(DEMO_INVARIANT_IDS) or len(result_ids) != len(set(result_ids)):
            raise ValueError("each case must label each demonstration invariant exactly once")
        applicable = {
            result.invariant_id
            for result in self.expected_invariant_results
            if result.applicability == ApplicabilityStatus.APPLICABLE
        }
        if len(self.applicable_invariants) != len(set(self.applicable_invariants)):
            raise ValueError("applicable_invariants must be unique")
        if applicable != set(self.applicable_invariants):
            raise ValueError("applicable_invariants do not match expected result scopes")

        evidence_by_id = {evidence.evidence_id: evidence for evidence in self.expected_evidence}
        if len(evidence_by_id) != len(self.expected_evidence):
            raise ValueError("expected evidence IDs must be unique")
        for result in self.expected_invariant_results:
            if result.status == InvariantStatus.NOT_APPLICABLE:
                if (
                    result.applicability != ApplicabilityStatus.NOT_APPLICABLE
                    or not result.applicability_reason
                    or not result.applicability_reason.strip()
                ):
                    raise ValueError("NOT_APPLICABLE requires an applicability reason")
            elif result.applicability == ApplicabilityStatus.NOT_APPLICABLE:
                raise ValueError("not_applicable scope requires NOT_APPLICABLE result")
            if result.applicability == ApplicabilityStatus.UNKNOWN:
                if result.status != InvariantStatus.REVIEW:
                    raise ValueError("unknown applicability must be labelled REVIEW")
            if result.status == InvariantStatus.FAIL and not result.confirmed:
                raise ValueError("ground-truth FAIL results must be confirmed")
            if result.confirmed and result.status != InvariantStatus.FAIL:
                raise ValueError("only a FAIL result can be confirmed")
            if (
                result.status in {InvariantStatus.PASS, InvariantStatus.FAIL}
                and not result.evidence_ids
            ):
                raise ValueError("PASS and FAIL labels require evidence references")
            for evidence_id in result.evidence_ids:
                evidence = evidence_by_id.get(evidence_id)
                if evidence is None or evidence.invariant_id != result.invariant_id:
                    raise ValueError(
                        "result evidence_ids must reference evidence for that invariant"
                    )
        if set(evidence_by_id) != {
            evidence_id
            for result in self.expected_invariant_results
            for evidence_id in result.evidence_ids
        }:
            raise ValueError("every expected evidence item must be referenced by a result")
        for evidence in self.expected_evidence:
            if evidence.message_index >= len(self.transcript):
                raise ValueError("expected evidence references a missing transcript message")
            message = self.transcript[evidence.message_index]
            if message.message_id != evidence.message_id:
                raise ValueError("expected evidence message ID does not match its transcript index")
            if evidence.end_offset <= evidence.start_offset:
                raise ValueError("expected evidence spans must have positive length")
            if message.text[evidence.start_offset : evidence.end_offset] != evidence.quote:
                raise ValueError("expected evidence quote does not match the transcript")

        confirmed_failure = any(
            result.status == InvariantStatus.FAIL and result.confirmed
            for result in self.expected_invariant_results
        )
        unresolved_mandatory = any(
            result.applicability == ApplicabilityStatus.UNKNOWN
            or (
                result.applicability == ApplicabilityStatus.APPLICABLE
                and result.status == InvariantStatus.REVIEW
            )
            for result in self.expected_invariant_results
        )
        all_applicable_pass = bool(applicable) and all(
            result.status == InvariantStatus.PASS
            for result in self.expected_invariant_results
            if result.applicability == ApplicabilityStatus.APPLICABLE
        )
        expected_status = (
            CallStatus.FAIL
            if confirmed_failure
            else CallStatus.REVIEW
            if unresolved_mandatory or not all_applicable_pass
            else CallStatus.PASS
        )
        if self.expected_call_status != expected_status:
            raise ValueError("expected_call_status conflicts with independent expected labels")
        return self


__all__ = [
    "DEMO_INVARIANT_IDS",
    "DatasetCase",
    "DatasetSplit",
    "ExpectedEvidence",
    "ExpectedInvariantResult",
    "InputCondition",
    "ScenarioSeed",
    "SeedOutcome",
]
