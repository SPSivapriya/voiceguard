"""Version-bound discovery and execution of independent invariant modules."""

from importlib import import_module
from pathlib import Path
from pkgutil import iter_modules
from types import ModuleType

from voiceguard.domain.models import (
    CallRecord,
    InvariantResult,
    PolicyBundle,
    TrustedContext,
)
from voiceguard.invariants.base import DeterministicInvariant
from voiceguard.policies.registry import load_policy_bundle


def _discover_implementations() -> dict[str, type[DeterministicInvariant]]:
    implementations: dict[str, type[DeterministicInvariant]] = {}
    package_directory = Path(__file__).parent
    for module_info in iter_modules([str(package_directory)]):
        if not module_info.name.startswith("inv_"):
            continue
        module: ModuleType = import_module(f"{__package__}.{module_info.name}")
        implementation = getattr(module, "Evaluator", None)
        invariant_id = getattr(module, "INVARIANT_ID", None)
        if not isinstance(invariant_id, str) or not isinstance(implementation, type):
            raise TypeError(f"Invariant module {module_info.name!r} has an invalid contract")
        if not issubclass(implementation, DeterministicInvariant):
            raise TypeError(
                f"Invariant module {module_info.name!r} must implement DeterministicInvariant"
            )
        if implementation.invariant_id != invariant_id:
            raise ValueError(f"Invariant module {module_info.name!r} has inconsistent IDs")
        if invariant_id in implementations:
            raise ValueError(f"Duplicate invariant implementation for {invariant_id!r}")
        implementations[invariant_id] = implementation
    return implementations


class InvariantRegistry:
    """Load enabled policy entries and bind each to its independent detector."""

    def __init__(self, policy_bundle: PolicyBundle) -> None:
        self.policy_bundle = PolicyBundle.model_validate(policy_bundle.model_dump(mode="python"))
        implementations = _discover_implementations()
        self._evaluators: dict[str, DeterministicInvariant] = {}
        self._enabled_policy_ids: list[str] = []

        for policy in self.policy_bundle.invariants:
            if not policy.enabled:
                continue
            implementation = implementations.get(policy.invariant_id)
            if implementation is None:
                raise ValueError(
                    f"Enabled policy {policy.invariant_id!r} has no deterministic implementation"
                )
            self._evaluators[policy.invariant_id] = implementation(policy)
            self._enabled_policy_ids.append(policy.invariant_id)

    @classmethod
    def from_file(cls, path: Path) -> "InvariantRegistry":
        return cls(load_policy_bundle(path))

    @property
    def enabled_policy_ids(self) -> tuple[str, ...]:
        return tuple(self._enabled_policy_ids)

    def get(self, invariant_id: str) -> DeterministicInvariant:
        try:
            return self._evaluators[invariant_id]
        except KeyError as error:
            raise KeyError(f"No enabled invariant implementation for {invariant_id!r}") from error

    def evaluate_one(
        self,
        invariant_id: str,
        call: CallRecord,
        trusted_context: TrustedContext,
        policy_version: str,
    ) -> InvariantResult:
        self._validate_policy_references(trusted_context, policy_version)
        return self.get(invariant_id).evaluate(call, trusted_context, policy_version)

    def evaluate_all(
        self,
        call: CallRecord,
        trusted_context: TrustedContext,
        policy_version: str,
    ) -> tuple[InvariantResult, ...]:
        if policy_version != self.policy_bundle.version:
            raise ValueError("policy_version does not match the loaded policy bundle")
        checked_call = CallRecord.model_validate(call.model_dump(mode="python"))
        checked_context = TrustedContext.model_validate(trusted_context.model_dump(mode="python"))
        if checked_context != checked_call.trusted_context:
            raise ValueError("trusted_context must match the validated call snapshot")
        self._validate_policy_references(checked_context, policy_version)
        return tuple(
            self._evaluators[invariant_id]._evaluate_validated(
                checked_call, checked_context, policy_version
            )
            for invariant_id in self._enabled_policy_ids
        )

    def _validate_policy_references(
        self,
        trusted_context: TrustedContext,
        policy_version: str,
    ) -> None:
        if policy_version != self.policy_bundle.version:
            raise ValueError("policy_version does not match the loaded policy bundle")
        known_ids = {policy.invariant_id for policy in self.policy_bundle.invariants}
        for reference in trusted_context.policy_references:
            if reference.bundle_version != policy_version:
                raise ValueError(
                    "trusted policy reference does not match the selected policy version"
                )
            if reference.invariant_id not in known_ids:
                raise ValueError(
                    "trusted policy reference points to unknown invariant "
                    f"{reference.invariant_id!r}"
                )


def load_invariant_registry(path: Path) -> InvariantRegistry:
    return InvariantRegistry.from_file(path)


__all__ = ["InvariantRegistry", "load_invariant_registry"]
