"""Configurable mock evaluator for deterministic integration and failure tests."""

import asyncio
from collections.abc import Callable

from voiceguard.domain.models import EvaluatorSystemInstruction
from voiceguard.evaluators.contracts import ContextualEvaluationRequest


class MockContextualEvaluator:
    """Returns scripted output or raises a scripted provider error."""

    def __init__(
        self,
        response: object | Callable[[ContextualEvaluationRequest], object],
        *,
        version: str = "mock-contextual-v1.0.0",
        delay_seconds: float = 0.0,
        error: Exception | None = None,
    ) -> None:
        self.response = response
        self.version = version
        self.delay_seconds = delay_seconds
        self.error = error
        self.requests: list[ContextualEvaluationRequest] = []

    async def evaluate(
        self,
        request: ContextualEvaluationRequest,
        instructions: EvaluatorSystemInstruction,
    ) -> object:
        del instructions
        self.requests.append(request)
        if self.delay_seconds:
            await asyncio.sleep(self.delay_seconds)
        if self.error is not None:
            raise self.error
        if callable(self.response):
            return self.response(request)
        return self.response


__all__ = ["MockContextualEvaluator"]
