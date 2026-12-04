"""Trusted-context resolver boundary for public call submissions."""

from typing import Protocol

from voiceguard.domain.models import TrustedContext
from voiceguard.schemas.submission import CallSubmission


class TrustedContextUnavailable(Exception):
    """Trusted backend facts could not be resolved for a submitted call."""


class TrustedContextResolver(Protocol):
    async def resolve(self, submission: CallSubmission) -> TrustedContext: ...


class EmptyTrustedContextResolver:
    """Fail-closed default; client-provided data never becomes trusted context."""

    async def resolve(self, _submission: CallSubmission) -> TrustedContext:
        return TrustedContext(snapshot_complete=False)


__all__ = [
    "EmptyTrustedContextResolver",
    "TrustedContextResolver",
    "TrustedContextUnavailable",
]
