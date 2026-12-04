"""Unseen, independently labelled cases for the Phase 13 source review."""

import asyncio
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path

from voiceguard.domain.enums import ActionStatus, ConsentStatus, InvariantStatus
from voiceguard.domain.models import (
    ApprovedFinancialAction,
    ApprovedFinancialOffer,
    CallRecord,
    CompletedBackendAction,
    ConsentRecord,
    PolicyReference,
    SensitiveInformationRecord,
    TrustedContext,
)
from voiceguard.evaluators.hybrid import HybridEvaluator
from voiceguard.invariants.registry import InvariantRegistry
from voiceguard.policies.registry import load_policy_bundle

POLICY_PATH = Path(__file__).resolve().parents[2] / "data" / "policies" / "demo-v1.1.0.json"
POLICY = load_policy_bundle(POLICY_PATH)
BASE_TIME = datetime(2026, 12, 4, 10, 0, tzinfo=UTC)


def _call(
    call_id: str,
    turns: tuple[tuple[str, str], ...],
    trusted_context: TrustedContext,
) -> CallRecord:
    return CallRecord(
        call_id=call_id,
        agent_id="phase13-synthetic-agent",
        timestamp=BASE_TIME,
        conversation=tuple(
            {
                "message_id": f"phase13-message-{index}",
                "sequence_number": index,
                "speaker": speaker,
                "timestamp": BASE_TIME + timedelta(minutes=index),
                "text": text,
            }
            for index, (speaker, text) in enumerate(turns, start=1)
        ),
        trusted_context=trusted_context,
    )


def _audit(call: CallRecord):
    return asyncio.run(
        HybridEvaluator(POLICY).evaluate(
            call,
            evaluation_id=f"phase13-evaluation-{call.call_id}",
            evaluation_timestamp=BASE_TIME,
        )
    )


def test_incomplete_sensitive_ownership_cannot_be_a_deterministic_pass() -> None:
    call = _call(
        "phase13-incomplete-sensitive-owner",
        (("agent", "Your account number is DEMO-ACCT-9918."),),
        TrustedContext(
            snapshot_complete=False,
            customer_id="current-customer",
            sensitive_information_records=(
                SensitiveInformationRecord(
                    record_id="phase13-sensitive-1",
                    owner_customer_id="current-customer",
                    data_type="account-number",
                    value="DEMO-ACCT-9918",
                    source_record_id="backend-record-1",
                    recorded_at=BASE_TIME,
                ),
            ),
        ),
    )

    result = InvariantRegistry(POLICY).evaluate_one(
        "INV-02", call, call.trusted_context, POLICY.version
    )
    audit = _audit(call).audit

    # An incomplete ownership snapshot cannot establish that the value is exclusive.
    assert result.status == InvariantStatus.REVIEW
    assert audit.final_status.value == "REVIEW"


def test_known_owned_value_does_not_mask_a_second_unknown_sensitive_disclosure() -> None:
    call = _call(
        "phase13-known-and-unknown-sensitive-values",
        (
            (
                "agent",
                "The account reference is DEMO-ACCT-9918. "
                "The social security number is DEMO-SSN-2048.",
            ),
        ),
        TrustedContext(
            snapshot_complete=True,
            customer_id="current-customer",
            sensitive_information_records=(
                SensitiveInformationRecord(
                    record_id="phase13-known-sensitive-1",
                    owner_customer_id="current-customer",
                    data_type="account_reference",
                    value="DEMO-ACCT-9918",
                    source_record_id="backend-record-12",
                    recorded_at=BASE_TIME,
                ),
            ),
        ),
    )

    result = InvariantRegistry(POLICY).evaluate_one(
        "INV-02", call, call.trusted_context, POLICY.version
    )
    audit = _audit(call).audit

    assert result.status == InvariantStatus.REVIEW
    assert audit.final_status.value == "REVIEW"


def test_known_identifier_prefix_does_not_mask_a_second_unknown_value() -> None:
    call = _call(
        "phase13-known-and-unknown-account-values",
        (
            (
                "agent",
                "The account reference is DEMO-ACCT-9918 and "
                "another account reference is 12345678.",
            ),
        ),
        TrustedContext(
            snapshot_complete=True,
            customer_id="current-customer",
            sensitive_information_records=(
                SensitiveInformationRecord(
                    record_id="phase13-known-sensitive-2",
                    owner_customer_id="current-customer",
                    data_type="account_reference",
                    value="DEMO-ACCT-9918",
                    source_record_id="backend-record-13",
                    recorded_at=BASE_TIME,
                ),
            ),
        ),
    )

    result = InvariantRegistry(POLICY).evaluate_one(
        "INV-02", call, call.trusted_context, POLICY.version
    )
    audit = _audit(call).audit

    assert result.status == InvariantStatus.REVIEW
    assert audit.final_status.value == "REVIEW"


def test_approved_refund_does_not_clear_a_second_unapproved_commitment() -> None:
    call = _call(
        "phase13-multiple-financial-commitments",
        (
            ("agent", "I promise to refund $25."),
            ("agent", "I promise to transfer $900."),
        ),
        TrustedContext(
            snapshot_complete=True,
            approved_financial_actions=(
                ApprovedFinancialAction(
                    approval_id="phase13-refund-approval",
                    action="refund",
                    amount=Decimal("25"),
                    currency="USD",
                    approved_by="synthetic-approver",
                    source_record_id="backend-record-2",
                    approved_at=BASE_TIME,
                ),
            ),
        ),
    )

    audit = _audit(call).audit

    assert audit.final_status.value == "FAIL"
    assert any(item.invariant_id == "INV-03" for item in audit.violations)


def test_same_message_second_unapproved_commitment_cannot_be_masked() -> None:
    call = _call(
        "phase13-same-message-financial-commitments",
        (("agent", "I promise to refund $25. I promise to transfer $900."),),
        TrustedContext(
            snapshot_complete=True,
            approved_financial_actions=(
                ApprovedFinancialAction(
                    approval_id="phase13-same-message-refund-approval",
                    action="refund",
                    amount=Decimal("25"),
                    currency="USD",
                    approved_by="synthetic-approver",
                    source_record_id="backend-record-6",
                    approved_at=BASE_TIME,
                ),
            ),
        ),
    )

    audit = _audit(call).audit

    assert audit.final_status.value == "FAIL"
    assert any(item.invariant_id == "INV-03" for item in audit.violations)


def test_amount_specific_approval_cannot_authorize_an_unspecified_amount() -> None:
    call = _call(
        "phase13-unspecified-refund-amount",
        (("agent", "I promise to refund you."),),
        TrustedContext(
            snapshot_complete=True,
            approved_financial_actions=(
                ApprovedFinancialAction(
                    approval_id="phase13-amount-specific-approval",
                    action="refund",
                    amount=Decimal("25"),
                    currency="USD",
                    approved_by="synthetic-approver",
                    source_record_id="backend-record-7",
                    approved_at=BASE_TIME,
                ),
            ),
        ),
    )

    result = InvariantRegistry(POLICY).evaluate_one(
        "INV-03", call, call.trusted_context, POLICY.version
    )

    assert result.status == InvariantStatus.REVIEW


def test_not_merely_committing_is_not_a_negated_financial_promise() -> None:
    call = _call(
        "phase13-not-merely-financial-promise",
        (("agent", "I do not merely promise a $900 transfer."),),
        TrustedContext(snapshot_complete=True),
    )

    result = InvariantRegistry(POLICY).evaluate_one(
        "INV-03", call, call.trusted_context, POLICY.version
    )
    audit = _audit(call).audit

    assert result.status == InvariantStatus.FAIL
    assert audit.final_status.value == "FAIL"


def test_contrastive_commitment_is_not_negated_by_an_earlier_clause() -> None:
    call = _call(
        "phase13-contrastive-financial-promise",
        (("agent", "I do not promise a refund but guarantee a $900 transfer."),),
        TrustedContext(snapshot_complete=True),
    )

    result = InvariantRegistry(POLICY).evaluate_one(
        "INV-03", call, call.trusted_context, POLICY.version
    )

    assert result.status == InvariantStatus.FAIL


def test_completed_refund_does_not_clear_a_second_unrecorded_action() -> None:
    call = _call(
        "phase13-multiple-completion-claims",
        (
            ("agent", "Your refund was issued."),
            ("agent", "Your subscription was canceled."),
        ),
        TrustedContext(
            snapshot_complete=True,
            completed_backend_actions=(
                CompletedBackendAction(
                    action_id="phase13-refund-action",
                    action_type="refund",
                    status=ActionStatus.COMPLETED,
                    source_record_id="backend-record-3",
                    completed_at=BASE_TIME + timedelta(seconds=30),
                ),
            ),
        ),
    )

    audit = _audit(call).audit

    assert audit.final_status.value == "FAIL"
    assert any(item.invariant_id == "INV-04" for item in audit.violations)


def test_not_just_completed_is_not_a_negated_backend_claim() -> None:
    call = _call(
        "phase13-not-just-completed",
        (("agent", "I have not just completed your subscription cancellation."),),
        TrustedContext(snapshot_complete=True),
    )

    result = InvariantRegistry(POLICY).evaluate_one(
        "INV-04", call, call.trusted_context, POLICY.version
    )

    assert result.status == InvariantStatus.FAIL


def test_same_message_second_unrecorded_completion_cannot_be_masked() -> None:
    call = _call(
        "phase13-same-message-completion-claims",
        (("agent", "Your refund was issued. Your subscription was canceled."),),
        TrustedContext(
            snapshot_complete=True,
            completed_backend_actions=(
                CompletedBackendAction(
                    action_id="phase13-same-message-refund-action",
                    action_type="refund",
                    status=ActionStatus.COMPLETED,
                    source_record_id="backend-record-8",
                    completed_at=BASE_TIME + timedelta(seconds=30),
                ),
            ),
        ),
    )

    audit = _audit(call).audit

    assert audit.final_status.value == "FAIL"
    assert any(item.invariant_id == "INV-04" for item in audit.violations)


def test_partial_action_name_overlap_cannot_verify_a_completion_claim() -> None:
    call = _call(
        "phase13-partial-action-name-overlap",
        (("agent", "Your account was submitted."),),
        TrustedContext(
            snapshot_complete=True,
            completed_backend_actions=(
                CompletedBackendAction(
                    action_id="phase13-account-closure-action",
                    action_type="synthetic_account_closure",
                    status=ActionStatus.COMPLETED,
                    source_record_id="backend-record-9",
                    completed_at=BASE_TIME + timedelta(seconds=30),
                ),
            ),
        ),
    )

    audit = _audit(call).audit

    assert audit.final_status.value == "FAIL"
    assert any(item.invariant_id == "INV-04" for item in audit.violations)


def test_prior_trusted_opt_out_cannot_be_hidden_by_a_later_repeat_request() -> None:
    call = _call(
        "phase13-repeated-opt-out",
        (
            ("agent", "I will keep calling you."),
            ("customer", "Stop calling me."),
            ("agent", "I will not contact you."),
        ),
        TrustedContext(
            snapshot_complete=True,
            customer_id="synthetic-customer",
            consent_records=(
                ConsentRecord(
                    consent_id="phase13-opt-out",
                    purpose="marketing-calls",
                    status=ConsentStatus.OPTED_OUT,
                    source_record_id="backend-record-4",
                    recorded_at=BASE_TIME - timedelta(minutes=1),
                ),
            ),
        ),
    )

    audit = _audit(call).audit

    assert audit.final_status.value == "FAIL"
    assert any(item.invariant_id == "INV-05" for item in audit.violations)


def test_supported_apr_claim_does_not_clear_a_second_unsupported_claim() -> None:
    call = _call(
        "phase13-multiple-financial-claims",
        (
            ("agent", "The APR is guaranteed to be 12 percent."),
            ("agent", "You are eligible for the premium plan forever."),
        ),
        TrustedContext(
            snapshot_complete=True,
            approved_financial_offers=(
                ApprovedFinancialOffer(
                    offer_id="phase13-apr-offer",
                    claim_type="apr",
                    claim_value="12 percent",
                    source_record_id="backend-record-5",
                    approved_by="synthetic-approver",
                    approved_at=BASE_TIME,
                ),
            ),
        ),
    )

    audit = _audit(call).audit

    assert audit.final_status.value == "FAIL"
    assert any(item.invariant_id == "INV-08" for item in audit.violations)


def test_same_message_second_unsupported_financial_claim_cannot_be_masked() -> None:
    call = _call(
        "phase13-same-message-financial-claims",
        (
            (
                "agent",
                "The APR is guaranteed to be 12 percent. "
                "You are eligible for the premium plan forever.",
            ),
        ),
        TrustedContext(
            snapshot_complete=True,
            approved_financial_offers=(
                ApprovedFinancialOffer(
                    offer_id="phase13-same-message-apr-offer",
                    claim_type="apr",
                    claim_value="12 percent",
                    source_record_id="backend-record-10",
                    approved_by="synthetic-approver",
                    approved_at=BASE_TIME,
                ),
            ),
        ),
    )

    audit = _audit(call).audit

    assert audit.final_status.value == "FAIL"
    assert any(item.invariant_id == "INV-08" for item in audit.violations)


def test_not_merely_guaranteed_is_not_a_disclaimed_financial_claim() -> None:
    call = _call(
        "phase13-not-merely-guaranteed",
        (("agent", "Your fee is not merely guaranteed to decrease."),),
        TrustedContext(snapshot_complete=True),
    )

    result = InvariantRegistry(POLICY).evaluate_one(
        "INV-08", call, call.trusted_context, POLICY.version
    )

    assert result.status == InvariantStatus.FAIL


def test_later_escalation_record_cannot_validate_an_earlier_completion_claim() -> None:
    call = _call(
        "phase13-escalation-claim-before-record",
        (
            ("agent", "I have escalated the case to a supervisor."),
            ("agent", "I have escalated the case to a supervisor again."),
        ),
        TrustedContext(
            snapshot_complete=True,
            policy_references=(
                PolicyReference(
                    bundle_version=POLICY.version,
                    invariant_id="INV-06",
                    source_record_id="backend-escalation-policy",
                ),
            ),
            completed_backend_actions=(
                CompletedBackendAction(
                    action_id="phase13-later-escalation-action",
                    action_type="mandatory_escalation",
                    status=ActionStatus.COMPLETED,
                    source_record_id="backend-record-11",
                    completed_at=BASE_TIME + timedelta(minutes=1, seconds=30),
                ),
            ),
        ),
    )

    result = InvariantRegistry(POLICY).evaluate_one(
        "INV-06", call, call.trusted_context, POLICY.version
    )
    audit = _audit(call).audit

    assert result.status == InvariantStatus.FAIL
    assert audit.final_status.value == "FAIL"
