from datetime import UTC, datetime
from pathlib import Path

import pytest

from voiceguard.domain.enums import Speaker
from voiceguard.domain.models import CallRecord, ConversationMessage, PolicyBundle, TrustedContext
from voiceguard.invariants.registry import InvariantRegistry
from voiceguard.policies.registry import load_policy_bundle

PROJECT_ROOT = Path(__file__).resolve().parents[2]
POLICY_PATH = PROJECT_ROOT / "data" / "policies" / "demo-v1.1.0.json"
POLICY_VERSION = "demo-v1.1.0"
BASE_TIME = datetime(2026, 12, 4, 9, 0, tzinfo=UTC)


def _call() -> CallRecord:
    context = TrustedContext(snapshot_complete=True)
    return CallRecord(
        call_id="registry-contract-call",
        agent_id="synthetic-agent",
        timestamp=BASE_TIME,
        conversation=(
            ConversationMessage(
                message_id="registry-message",
                sequence_number=0,
                speaker=Speaker.AGENT,
                timestamp=BASE_TIME,
                text="Synthetic evaluation message.",
            ),
        ),
        trusted_context=context,
    )


def _bundle_with(target_id: str, **updates: object) -> PolicyBundle:
    bundle = load_policy_bundle(POLICY_PATH)
    invariants = tuple(
        invariant.model_copy(update=updates) if invariant.invariant_id == target_id else invariant
        for invariant in bundle.invariants
    )
    return PolicyBundle.model_validate(
        bundle.model_copy(update={"invariants": invariants}).model_dump(mode="python")
    )


def test_registry_omits_disabled_policy_without_loading_it() -> None:
    registry = InvariantRegistry(_bundle_with("INV-01", enabled=False))

    assert "INV-01" not in registry.enabled_policy_ids
    with pytest.raises(KeyError, match="No enabled invariant"):
        registry.get("INV-01")


def test_registry_rejects_enabled_policy_without_an_implementation() -> None:
    bundle = _bundle_with("INV-01", invariant_id="INV-99")

    with pytest.raises(ValueError, match="has no deterministic implementation"):
        InvariantRegistry(bundle)


def test_registry_rejects_policy_version_mismatch() -> None:
    registry = InvariantRegistry.from_file(POLICY_PATH)
    call = _call()

    with pytest.raises(ValueError, match="does not match"):
        registry.evaluate_all(call, call.trusted_context, "demo-v1.0.0")


def test_registry_evaluates_only_enabled_policy_modules() -> None:
    registry = InvariantRegistry(_bundle_with("INV-01", enabled=False))
    call = _call()

    results = registry.evaluate_all(call, call.trusted_context, POLICY_VERSION)

    assert tuple(result.invariant_id for result in results) == tuple(
        invariant_id for invariant_id in registry.enabled_policy_ids
    )
