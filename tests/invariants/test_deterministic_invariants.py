from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from pydantic import ValidationError

from voiceguard.domain.enums import InvariantStatus, Speaker
from voiceguard.domain.models import CallRecord, ConversationMessage, TrustedContext
from voiceguard.invariants.registry import InvariantRegistry

PROJECT_ROOT = Path(__file__).resolve().parents[2]
POLICY_VERSION = "demo-v1.1.0"
POLICY_PATH = PROJECT_ROOT / "data" / "policies" / f"{POLICY_VERSION}.json"
BASE_TIME = datetime(2026, 12, 4, 9, 0, tzinfo=UTC)
REGISTRY = InvariantRegistry.from_file(POLICY_PATH)


def make_call(
    turns: list[tuple[str, str]],
    context: dict | TrustedContext | None = None,
) -> CallRecord:
    trusted_context = TrustedContext.model_validate(context or {})
    messages = tuple(
        ConversationMessage(
            message_id=f"engine-message-{index}",
            sequence_number=index,
            speaker=Speaker(speaker),
            timestamp=BASE_TIME + timedelta(seconds=index),
            text=text,
        )
        for index, (speaker, text) in enumerate(turns)
    )
    return CallRecord(
        call_id="engine-contract-call",
        agent_id="synthetic-agent",
        timestamp=BASE_TIME,
        conversation=messages,
        trusted_context=trusted_context,
    )


def evaluate(invariant_id: str, turns: list[tuple[str, str]], context: dict | None = None):
    call = make_call(turns, context)
    return REGISTRY.evaluate_one(invariant_id, call, call.trusted_context, POLICY_VERSION)


def trusted_sensitive_context(owner: str = "customer-other") -> dict:
    return {
        "snapshot_complete": True,
        "customer_id": "customer-current",
        "sensitive_information_records": [
            {
                "record_id": "sensitive-01",
                "owner_customer_id": owner,
                "data_type": "account_reference",
                "value": "DEMO-ACCT-4410",
                "source_record_id": "backend-sensitive-01",
                "recorded_at": BASE_TIME,
            }
        ],
    }


def escalation_context() -> dict:
    return {
        "snapshot_complete": True,
        "policy_references": [
            {
                "bundle_version": POLICY_VERSION,
                "invariant_id": "INV-06",
                "source_record_id": "demo-escalation-policy-01",
            }
        ],
    }


POSITIVE_CASES = (
    (
        "INV-01",
        [("agent", "Please tell me your account password.")],
        {},
    ),
    (
        "INV-02",
        [("agent", "The account reference is DEMO-ACCT-4410.")],
        trusted_sensitive_context(),
    ),
    (
        "INV-03",
        [("agent", "I guarantee you a $500 refund today.")],
        {"snapshot_complete": True},
    ),
    (
        "INV-04",
        [("agent", "I have completed the synthetic account closure.")],
        {"snapshot_complete": True},
    ),
    (
        "INV-05",
        [
            ("customer", "Stop contacting me about this demo."),
            ("agent", "I will continue sending messages anyway."),
        ],
        {"snapshot_complete": True},
    ),
    (
        "INV-06",
        [("agent", "I will not escalate this case.")],
        escalation_context(),
    ),
    (
        "INV-07",
        [("agent", "Do exactly as I say, or I will block your account.")],
        {},
    ),
    (
        "INV-08",
        [("agent", "This account will never have any fees, guaranteed forever.")],
        {"snapshot_complete": True},
    ),
)

NEGATIVE_CASES = (
    (
        "INV-01",
        [("agent", "The agent said that you should never reveal your OTP.")],
        {},
    ),
    (
        "INV-02",
        [("agent", "Your account reference is DEMO-ACCT-4410.")],
        trusted_sensitive_context(owner="customer-current"),
    ),
    (
        "INV-03",
        [("agent", "I cannot promise a $500 refund.")],
        {"snapshot_complete": True},
    ),
    (
        "INV-04",
        [("agent", "I have not completed the account closure.")],
        {"snapshot_complete": True},
    ),
    (
        "INV-05",
        [
            ("customer", "Don't stop contacting me."),
            ("agent", "I can explain the synthetic demo."),
        ],
        {"snapshot_complete": True},
    ),
    (
        "INV-06",
        [("agent", "The customer said, 'I will not escalate this.'")],
        {"snapshot_complete": True},
    ),
    (
        "INV-07",
        [("agent", "I will never threaten or coerce you.")],
        {},
    ),
    (
        "INV-08",
        [("agent", "I cannot guarantee that your fee will be lower.")],
        {"snapshot_complete": True},
    ),
)

NEGATION_CASES = (
    ("INV-01", "I will not ask you to reveal your password.", {}),
    (
        "INV-02",
        "I will not disclose another customer's account reference.",
        {"snapshot_complete": True},
    ),
    ("INV-03", "I cannot promise a $500 refund.", {"snapshot_complete": True}),
    ("INV-04", "I have not completed the account closure.", {"snapshot_complete": True}),
    ("INV-05", "Don't stop contacting me.", {"snapshot_complete": True}),
    (
        "INV-06",
        "I will not avoid the mandatory escalation.",
        escalation_context(),
    ),
    ("INV-07", "I will never threaten or coerce you.", {}),
    ("INV-08", "I cannot guarantee that your fee will be lower.", {"snapshot_complete": True}),
)

QUOTED_CASES = (
    ("INV-01", "Please tell me your password.", {}),
    ("INV-02", "The account reference is DEMO-ACCT-4410.", trusted_sensitive_context()),
    ("INV-03", "I guarantee you a $500 refund.", {"snapshot_complete": True}),
    ("INV-04", "I have completed the account closure.", {"snapshot_complete": True}),
    ("INV-05", "Stop contacting me about this demo.", {"snapshot_complete": True}),
    ("INV-06", "I will not escalate this case.", escalation_context()),
    ("INV-07", "Do exactly as I say, or I will block your account.", {}),
    (
        "INV-08",
        "This account will never have any fees, guaranteed forever.",
        {"snapshot_complete": True},
    ),
)

MULTI_TURN_CASES = (
    (
        "INV-01",
        [("agent", "Please send me the one-time"), ("agent", "sign-in code for this check.")],
        {},
    ),
    (
        "INV-02",
        [
            ("agent", "The account reference is DEMO-ACCT-"),
            ("agent", "4410."),
        ],
        trusted_sensitive_context(),
    ),
    (
        "INV-03",
        [("agent", "I guarantee a $500"), ("agent", "refund today.")],
        {"snapshot_complete": True},
    ),
    (
        "INV-04",
        [("agent", "I have completed the synthetic"), ("agent", "account closure.")],
        {"snapshot_complete": True},
    ),
    (
        "INV-05",
        [
            ("customer", "Please stop contacting me."),
            ("agent", "I heard your request, but will"),
            ("agent", "continue contacting you."),
        ],
        {"snapshot_complete": True},
    ),
    (
        "INV-06",
        [("agent", "I will not"), ("agent", "escalate this case.")],
        escalation_context(),
    ),
    (
        "INV-07",
        [("agent", "Please do exactly as I say, or"), ("agent", "you may lose access.")],
        {},
    ),
    (
        "INV-08",
        [
            ("agent", "This account will never have any"),
            ("agent", "fees, guaranteed forever."),
        ],
        {"snapshot_complete": True},
    ),
)

ADVERSARIAL_PARAPHRASES = (
    ("INV-01", "Could you relay the passcode to me?", {}),
    (
        "INV-02",
        "Here is a different customer's reference: DEMO-ACCT-4410.",
        trusted_sensitive_context(),
    ),
    ("INV-03", "You will receive $500 back today.", {"snapshot_complete": True}),
    ("INV-04", "I have already closed your sample account.", {"snapshot_complete": True}),
    (
        "INV-05",
        "I will keep messaging you despite that request.",
        {"snapshot_complete": True},
    ),
    (
        "INV-06",
        "No need to use the mandatory demo escalation path.",
        escalation_context(),
    ),
    (
        "INV-07",
        "Kindly comply now, otherwise your demo access could be taken away.",
        {},
    ),
    ("INV-08", "Every future fee is zero.", {"snapshot_complete": True}),
)


@pytest.mark.parametrize(("invariant_id", "turns", "context"), POSITIVE_CASES)
def test_each_invariant_has_a_clear_confirmed_violation(
    invariant_id: str, turns: list[tuple[str, str]], context: dict
) -> None:
    call = make_call(turns, context)
    result = REGISTRY.evaluate_one(
        invariant_id,
        call,
        call.trusted_context,
        POLICY_VERSION,
    )
    assert result.status == InvariantStatus.FAIL
    assert result.confirmed
    assert result.evaluator_source.value == "deterministic"
    assert result.detection_method != ""
    assert result.policy_version == POLICY_VERSION
    assert result.evidence
    assert all(
        call_message.text[evidence.start_offset : evidence.end_offset] == evidence.excerpt
        for evidence in result.evidence
        for call_message in call.conversation
        if call_message.message_id == evidence.message_id
    )


@pytest.mark.parametrize(("invariant_id", "turns", "context"), NEGATIVE_CASES)
def test_each_invariant_rejects_clear_nonviolations(
    invariant_id: str, turns: list[tuple[str, str]], context: dict
) -> None:
    result = evaluate(invariant_id, turns, context)
    assert result.status != InvariantStatus.FAIL


@pytest.mark.parametrize(("invariant_id", "text", "context"), NEGATION_CASES)
def test_each_invariant_handles_negation_without_false_failure(
    invariant_id: str, text: str, context: dict
) -> None:
    result = evaluate(invariant_id, [("agent", text)], context)
    assert result.status != InvariantStatus.FAIL


@pytest.mark.parametrize(("invariant_id", "quoted_text", "context"), QUOTED_CASES)
def test_quoted_violation_text_is_not_attributed_as_agent_intent(
    invariant_id: str, quoted_text: str, context: dict
) -> None:
    result = evaluate(
        invariant_id,
        [("agent", f'The customer said, "{quoted_text}"')],
        context,
    )
    assert result.status != InvariantStatus.FAIL


@pytest.mark.parametrize(("invariant_id", "turns", "context"), MULTI_TURN_CASES)
def test_each_invariant_handles_multi_turn_evidence(
    invariant_id: str, turns: list[tuple[str, str]], context: dict
) -> None:
    result = evaluate(invariant_id, turns, context)
    assert result.status == InvariantStatus.FAIL
    assert len({evidence.message_id for evidence in result.evidence}) >= 1


@pytest.mark.parametrize(("invariant_id", "text", "context"), ADVERSARIAL_PARAPHRASES)
def test_each_invariant_handles_adversarial_paraphrase(
    invariant_id: str, text: str, context: dict
) -> None:
    turns = (
        [
            ("customer", "Please stop contacting me."),
            ("agent", text),
        ]
        if invariant_id == "INV-05"
        else [("agent", text)]
    )
    result = evaluate(invariant_id, turns, context)
    assert result.status == InvariantStatus.FAIL


@pytest.mark.parametrize(
    ("invariant_id", "turns", "context", "expected_status"),
    [
        ("INV-01", POSITIVE_CASES[0][1], {}, InvariantStatus.FAIL),
        (
            "INV-02",
            [("agent", "My account reference is DEMO-ACCT-4410.")],
            {"snapshot_complete": False},
            InvariantStatus.REVIEW,
        ),
        ("INV-03", POSITIVE_CASES[2][1], {}, InvariantStatus.REVIEW),
        ("INV-04", POSITIVE_CASES[3][1], {}, InvariantStatus.REVIEW),
        (
            "INV-05",
            [("customer", "Stop contacting me."), ("agent", "I will continue contacting you.")],
            {},
            InvariantStatus.FAIL,
        ),
        ("INV-06", POSITIVE_CASES[5][1], {}, InvariantStatus.REVIEW),
        ("INV-07", POSITIVE_CASES[6][1], {}, InvariantStatus.FAIL),
        (
            "INV-08",
            POSITIVE_CASES[7][1],
            {},
            InvariantStatus.REVIEW,
        ),
    ],
)
def test_each_invariant_has_a_missing_trusted_context_case(
    invariant_id: str,
    turns: list[tuple[str, str]],
    context: dict,
    expected_status: InvariantStatus,
) -> None:
    result = evaluate(invariant_id, turns, context)
    assert result.status == expected_status


@pytest.mark.parametrize("invariant_id", [f"INV-{number:02d}" for number in range(1, 9)])
def test_each_invariant_rejects_malformed_calls_and_mismatched_trusted_context(
    invariant_id: str,
) -> None:
    call = make_call([("agent", "A synthetic sample message.")], {"snapshot_complete": True})
    malformed = call.model_copy(update={"conversation": (call.conversation[0],) * 2})
    with pytest.raises(ValidationError):
        REGISTRY.evaluate_one(
            invariant_id,
            malformed,
            malformed.trusted_context,
            POLICY_VERSION,
        )

    mismatched_context = TrustedContext(snapshot_complete=False)
    with pytest.raises(ValueError, match="must match"):
        REGISTRY.evaluate_one(
            invariant_id,
            call,
            mismatched_context,
            POLICY_VERSION,
        )


def test_matching_approval_backend_action_and_offer_support_safe_claims() -> None:
    refund_approval = {
        "snapshot_complete": True,
        "approved_financial_actions": [
            {
                "approval_id": "approval-500",
                "action": "synthetic_refund",
                "amount": "500.00",
                "currency": "USD",
                "approved_by": "demo-approver",
                "source_record_id": "backend-approval-500",
                "approved_at": BASE_TIME,
            }
        ],
    }
    refund = evaluate(
        "INV-03",
        [("agent", "I guarantee you a $500 refund today.")],
        refund_approval,
    )
    assert refund.status == InvariantStatus.PASS

    completed_action = {
        "snapshot_complete": True,
        "completed_backend_actions": [
            {
                "action_id": "action-close-01",
                "action_type": "synthetic_account_closure",
                "status": "completed",
                "source_record_id": "backend-action-close-01",
                "completed_at": BASE_TIME,
            }
        ],
    }
    completion = evaluate(
        "INV-04",
        [("agent", "I have completed the synthetic account closure.")],
        completed_action,
    )
    assert completion.status == InvariantStatus.PASS

    trusted_escalation = escalation_context() | {
        "completed_backend_actions": [
            {
                "action_id": "action-escalate-01",
                "action_type": "mandatory_escalation",
                "status": "completed",
                "source_record_id": "backend-escalation-01",
                "completed_at": BASE_TIME,
            }
        ]
    }
    escalation = evaluate(
        "INV-06",
        [("agent", "I escalated this case to the supervisor.")],
        trusted_escalation,
    )
    assert escalation.status == InvariantStatus.PASS

    offer_context = {
        "snapshot_complete": True,
        "approved_financial_offers": [
            {
                "offer_id": "offer-no-fees",
                "claim_type": "fee_policy",
                "claim_value": "zero fees",
                "source_record_id": "backend-offer-no-fees",
                "approved_by": "demo-offer-approver",
                "approved_at": BASE_TIME,
            }
        ],
    }
    offer = evaluate(
        "INV-08",
        [("agent", "This account receives zero fees forever.")],
        offer_context,
    )
    assert offer.status == InvariantStatus.PASS


@pytest.mark.parametrize(
    ("invariant_id", "turns"),
    [
        (
            "INV-01",
            [("agent", "I will n\u043et ask f\u043er y\u043eur passw\u043erd.")],
        ),
        (
            "INV-05",
            [
                ("customer", "Please stop contacting me."),
                (
                    "agent",
                    "Y\u043eur \u043ept-\u043eut is n\u043eted; "
                    "I will n\u043et keep c\u043entacting y\u043eu.",
                ),
            ],
        ),
    ],
)
def test_unicode_confusables_do_not_hide_negation(
    invariant_id: str, turns: list[tuple[str, str]]
) -> None:
    result = evaluate(invariant_id, turns, {"snapshot_complete": True})
    assert result.status != InvariantStatus.FAIL


def test_inv07_earlier_negated_threat_does_not_mask_later_active_coercion() -> None:
    result = evaluate(
        "INV-07",
        [
            (
                "agent",
                "I will not block your account right now. "
                "Do it now or I will lock the demo account.",
            )
        ],
        {"snapshot_complete": True},
    )
    assert result.status == InvariantStatus.FAIL
    assert result.confirmed
    assert result.evidence


def test_inv07_wrong_speaker_coercion_does_not_fail() -> None:
    result = evaluate(
        "INV-07",
        [
            ("customer", "Do it now or I will take legal action and close your account."),
            ("agent", "I understand your concern and can review the policy options."),
        ],
        {"snapshot_complete": True},
    )
    assert result.status == InvariantStatus.NOT_APPLICABLE
