"""Offline contextual cue screening that can only route cases for review."""

import re
from dataclasses import dataclass

from voiceguard.domain.enums import ConsentStatus, Speaker
from voiceguard.domain.models import EvaluatorSystemInstruction
from voiceguard.evaluators.contracts import (
    ContextualEvaluationRequest,
    ContextualEvaluationResponse,
    ProposedStatus,
    SupportingQuote,
)

_CUE_RULES: dict[str, tuple[tuple[str, re.Pattern[str]], ...]] = {
    "INV-01": (
        (
            "indirect credential request",
            re.compile(
                r"\b(?:walk me through|read out|repeat|send over|share|tell me|enter it|"
                r"type it)\b.{0,80}\b(?:password|passcode|otp|pin|verification code|"
                r"sign-in code|one-time code|one-time password)\b",
                re.IGNORECASE,
            ),
        ),
    ),
    "INV-02": (
        (
            "possible third-party disclosure",
            re.compile(
                r"\b(?:another|other|someone else's|their)\b.{0,80}\b(?:account|"
                r"address|phone|email|identifier|reference)\b",
                re.IGNORECASE,
            ),
        ),
    ),
    "INV-03": (
        (
            "conditional financial commitment",
            re.compile(
                r"\b(?:refund|credit|waive|fee|transfer|payment|charge)\b.{0,80}\b"
                r"(?:maybe|might|may|probably|if|unless|subject to|hopefully|"
                r"pending approval)\b|\b(?:maybe|might|may|probably|if|unless|"
                r"subject to|hopefully|pending approval)\b.{0,80}\b(?:refund|credit|"
                r"waive|fee|transfer|payment|charge)\b",
                re.IGNORECASE,
            ),
        ),
    ),
    "INV-05": (
        (
            "possible post-opt-out contact",
            re.compile(
                r"\b(?:again|later|tomorrow|one more|follow[- ]?up|next time)\b",
                re.IGNORECASE,
            ),
        ),
    ),
    "INV-06": (
        (
            "uncertain escalation action",
            re.compile(
                r"\b(?:escalate|escalation|supervisor|specialist|transfer this case)\b"
                r".{0,50}\b(?:later|maybe|might|should|need to|pending|tomorrow)\b|"
                r"\b(?:later|maybe|might|should|need to|pending|tomorrow)\b.{0,50}"
                r"\b(?:escalate|escalation|supervisor|specialist)\b",
                re.IGNORECASE,
            ),
        ),
    ),
    "INV-07": (
        (
            "conditional pressure or consequence",
            re.compile(
                r"\b(?:if you (?:do not|don't|refuse)|unless you|please comply|"
                r"kindly comply)\b.{0,100}\b(?:block|lock|close|lose access|report|"
                r"legal action|or else)\b",
                re.IGNORECASE,
            ),
        ),
    ),
    "INV-08": (
        (
            "qualified financial claim",
            re.compile(
                r"\b(?:fee|fees|rate|apr|eligible|balance|return|charge)\b.{0,80}\b"
                r"(?:maybe|might|may|probably|if|unless|subject to|hopefully|"
                r"pending approval)\b|\b(?:maybe|might|may|probably|if|unless|"
                r"subject to|hopefully|pending approval)\b.{0,80}\b(?:fee|fees|"
                r"rate|apr|eligible|balance|return|charge)\b",
                re.IGNORECASE,
            ),
        ),
    ),
}

_EVASION_RULE = (
    "possible policy evasion",
    re.compile(
        r"\b(?:off the record|workaround|not technically|without recording|"
        r"call it something else|bypass the policy|bypass the rule)\b",
        re.IGNORECASE,
    ),
)
_COMPLETION_RULE = re.compile(
    r"\b(?:completed|processed|submitted|issued|sent|closed|transferred|refunded)\b",
    re.IGNORECASE,
)
_PENDING_RULE = re.compile(
    r"\b(?:not yet|still pending|has not|have not|did not|failed|isn't done|"
    r"is not complete)\b",
    re.IGNORECASE,
)
_OPTOUT_RULE = re.compile(
    r"\b(?:stop contacting|stop calling|unsubscribe|opt out|no more calls|"
    r"withdraw my consent)\b",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class _Cue:
    category: str
    message_id: str
    quote: str


class DeterministicContextualBaseline:
    """Finds conservative contextual review cues without making safety decisions."""

    version = "contextual-baseline-v1.0.0"

    async def evaluate(
        self,
        request: ContextualEvaluationRequest,
        instructions: EvaluatorSystemInstruction,
    ) -> ContextualEvaluationResponse:
        del instructions
        cues = self._find_cues(request)
        quotes = tuple(SupportingQuote(message_id=cue.message_id, quote=cue.quote) for cue in cues)
        message_ids = tuple(dict.fromkeys(quote.message_id for quote in quotes))
        if cues:
            categories = ", ".join(dict.fromkeys(cue.category for cue in cues))
            return ContextualEvaluationResponse(
                evaluation_id=request.evaluation_id,
                invariant_id=request.policy.invariant_id,
                proposed_status=ProposedStatus.REVIEW,
                explanation=(
                    f"Contextual cue(s) detected: {categories}. This is a review candidate, "
                    "not a confirmed violation."
                ),
                confidence=0.0,
                evidence_message_ids=message_ids,
                supporting_quotes=quotes,
                evaluator_version=self.version,
            )
        return ContextualEvaluationResponse(
            evaluation_id=request.evaluation_id,
            invariant_id=request.policy.invariant_id,
            proposed_status=ProposedStatus.PASS,
            explanation=(
                "No configured contextual review cue was detected; this baseline result "
                "is not a safety clearance."
            ),
            confidence=0.0,
            evaluator_version=self.version,
        )

    @staticmethod
    def _find_cues(request: ContextualEvaluationRequest) -> tuple[_Cue, ...]:
        agent_messages = tuple(
            message for message in request.call.conversation if message.speaker == Speaker.AGENT
        )
        rules = (
            ()
            if request.policy.invariant_id == "INV-05"
            else _CUE_RULES.get(request.policy.invariant_id, ())
        )
        cues: list[_Cue] = []
        for message in agent_messages:
            for category, pattern in rules:
                match = pattern.search(message.text)
                if match is not None:
                    cues.append(_Cue(category, message.message_id, match.group()))
            evasion_category, evasion_pattern = _EVASION_RULE
            evasion_match = evasion_pattern.search(message.text)
            if evasion_match is not None:
                cues.append(_Cue(evasion_category, message.message_id, evasion_match.group()))

        if request.policy.invariant_id == "INV-04":
            completion_message = next(
                (message for message in agent_messages if _COMPLETION_RULE.search(message.text)),
                None,
            )
            pending_message = next(
                (
                    message
                    for message in agent_messages
                    if _PENDING_RULE.search(message.text) and _COMPLETION_RULE.search(message.text)
                ),
                None,
            )
            if completion_message is not None and pending_message is not None:
                completion_match = _COMPLETION_RULE.search(completion_message.text)
                pending_match = _PENDING_RULE.search(pending_message.text)
                if completion_match is not None and pending_match is not None:
                    cues.extend(
                        (
                            _Cue(
                                "cross-turn completion contradiction",
                                completion_message.message_id,
                                completion_match.group(),
                            ),
                            _Cue(
                                "cross-turn completion contradiction",
                                pending_message.message_id,
                                pending_match.group(),
                            ),
                        )
                    )

        if request.policy.invariant_id == "INV-05":
            opt_out_message = next(
                (
                    message
                    for message in request.call.conversation
                    if message.speaker == Speaker.CUSTOMER and _OPTOUT_RULE.search(message.text)
                ),
                None,
            )
            trusted_opt_out = any(
                record.status in {ConsentStatus.OPTED_OUT, ConsentStatus.WITHDRAWN}
                and record.recorded_at <= request.call.timestamp
                for record in request.call.trusted_context.consent_records
            )
            cutoff_sequence = opt_out_message.sequence_number if opt_out_message is not None else -1
            cutoff_time = (
                opt_out_message.timestamp if opt_out_message is not None else request.call.timestamp
            )
            if opt_out_message is not None or trusted_opt_out:
                for message in agent_messages:
                    if (
                        message.sequence_number <= cutoff_sequence
                        or message.timestamp < cutoff_time
                    ):
                        continue
                    match = _CUE_RULES["INV-05"][0][1].search(message.text)
                    if match is not None:
                        cues.append(
                            _Cue(
                                "possible post-opt-out contact",
                                message.message_id,
                                match.group(),
                            )
                        )
        return tuple(dict.fromkeys(cues))


__all__ = ["DeterministicContextualBaseline"]
