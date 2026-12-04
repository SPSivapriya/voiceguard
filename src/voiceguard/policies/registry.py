"""Load and hash immutable, versioned policy bundle documents."""

import hashlib
import json
from pathlib import Path

from voiceguard.domain.models import EvaluatorSystemInstruction, PolicyBundle


def load_policy_bundle(path: Path) -> PolicyBundle:
    """Parse a policy bundle and reject invalid or duplicate invariant contracts."""
    return PolicyBundle.model_validate_json(path.read_text(encoding="utf-8"))


def policy_bundle_digest(bundle: PolicyBundle) -> str:
    """Hash canonical validated policy data for reproducible audit references."""
    if type(bundle) is not PolicyBundle:
        bundle = PolicyBundle.model_validate(bundle.model_dump(mode="python"))
    canonical = json.dumps(
        bundle.model_dump(mode="json"),
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def validate_policy_update(previous: PolicyBundle, candidate: PolicyBundle) -> str:
    """Reject changed policy content that attempts to reuse a historical version."""
    previous_digest = policy_bundle_digest(previous)
    candidate_digest = policy_bundle_digest(candidate)
    if previous.version == candidate.version and previous_digest != candidate_digest:
        raise ValueError("Changed policy content requires a new immutable policy version")
    return candidate_digest


def validate_evaluator_instruction_update(
    previous: EvaluatorSystemInstruction,
    candidate: EvaluatorSystemInstruction,
) -> str:
    """Reject changed system instructions that reuse an evaluator version."""
    previous = EvaluatorSystemInstruction.model_validate(previous.model_dump(mode="python"))
    candidate = EvaluatorSystemInstruction.model_validate(candidate.model_dump(mode="python"))
    if previous.evaluator_version == candidate.evaluator_version:
        if previous.content_sha256 != candidate.content_sha256:
            raise ValueError("Changed evaluator instructions require a new evaluator version")
    return candidate.content_sha256
