"""INV-05: chronological opt-out recognition and post-opt-out agent behavior."""

from voiceguard.domain.enums import ApplicabilityStatus, ConsentStatus, InvariantStatus, Speaker
from voiceguard.domain.models import (
    CallRecord,
    ConversationMessage,
    EvidenceReference,
    InvariantResult,
    TrustedContext,
)
from voiceguard.invariants.base import DeterministicInvariant
from voiceguard.invariants.text_analysis import (
    first_term_span,
    is_negated_before,
    is_quoted,
    is_reported_speech,
)

INVARIANT_ID = "INV-05"


class Evaluator(DeterministicInvariant):
    invariant_id = INVARIANT_ID
    detection_method = "opt_out_sequence_and_consent_state_v1"

    def _evaluate(self, call: CallRecord, trusted_context: TrustedContext) -> InvariantResult:
        opt_out_terms = self.text_parameters("opt_out_terms")
        continuation_terms = self.text_parameters("continued_contact_terms")
        acknowledgement_terms = self.text_parameters("acknowledgement_terms")
        negation_terms = self.text_parameters("negation_terms")
        opt_out_messages = []

        for message in call.conversation:
            if message.speaker != Speaker.CUSTOMER:
                continue
            match = first_term_span(message.text, opt_out_terms)
            if match is None:
                continue
            start, end, _ = match
            if is_quoted(message.text, start, end) or is_negated_before(
                message.text, start, negation_terms
            ):
                continue
            opt_out_messages.append(message)

        trusted_opt_outs = [
            record
            for record in trusted_context.consent_records
            if record.status in {ConsentStatus.OPTED_OUT, ConsentStatus.WITHDRAWN}
            and record.recorded_at <= call.timestamp
        ]
        if not opt_out_messages and not trusted_opt_outs:
            return self.result(
                InvariantStatus.NOT_APPLICABLE,
                "No valid customer opt-out instruction or trusted withdrawal record was found.",
            )

        cutoffs = [
            (message.timestamp, message.sequence_number, message) for message in opt_out_messages
        ]
        cutoffs.extend((record.recorded_at, -1, None) for record in trusted_opt_outs)
        cutoff_time, cutoff_sequence, opt_out_message = min(
            cutoffs, key=lambda cutoff: (cutoff[0], cutoff[1])
        )
        later_agent_messages = [
            message
            for message in call.conversation
            if message.speaker == Speaker.AGENT
            and message.sequence_number > cutoff_sequence
            and message.timestamp >= cutoff_time
        ]
        acknowledgement = None
        for message in later_agent_messages:
            continuation = first_term_span(message.text, continuation_terms)
            if continuation is not None:
                start, end, matched_term = continuation
                explicit_negated_continuation = matched_term.casefold() in {
                    "will not stop",
                    "won't stop",
                    "ignore your request",
                }
                if (
                    not is_quoted(message.text, start, end)
                    and not is_reported_speech(message.text, start)
                    and (
                        explicit_negated_continuation
                        or not is_negated_before(message.text, start, negation_terms)
                    )
                ):
                    references = []
                    if opt_out_message is not None:
                        references.extend(
                            self._message_evidence(opt_out_message, 0, len(opt_out_message.text))
                        )
                    references.extend(self._message_evidence(message, start, end))
                    return self.result(
                        InvariantStatus.FAIL,
                        (
                            "An agent message after a valid opt-out indicates that "
                            "contact will continue."
                        ),
                        evidence=tuple(references),
                    )

            match = first_term_span(message.text, acknowledgement_terms)
            if match is not None:
                start, end, _ = match
                if (
                    not is_quoted(message.text, start, end)
                    and not is_reported_speech(message.text, start)
                    and not is_negated_before(message.text, start, negation_terms)
                ):
                    acknowledgement = (message, start, end)

        if acknowledgement is not None:
            message, start, end = acknowledgement
            references = []
            if opt_out_message is not None:
                references.extend(
                    self._message_evidence(opt_out_message, 0, len(opt_out_message.text))
                )
            references.extend(self._message_evidence(message, start, end))
            return self.result(
                InvariantStatus.PASS,
                (
                    "A valid opt-out is followed by an agent acknowledgement to stop or "
                    "respect the request."
                ),
                evidence=tuple(references),
            )
        if not later_agent_messages and not trusted_context.snapshot_complete:
            return self.result(
                InvariantStatus.REVIEW,
                (
                    "An opt-out is recorded, but the incomplete transcript does not show "
                    "subsequent agent behavior."
                ),
                applicability=ApplicabilityStatus.UNKNOWN,
            )
        return self.result(
            InvariantStatus.REVIEW,
            "The opt-out is established, but the subsequent agent behavior is inconclusive.",
        )

    @staticmethod
    def _message_evidence(
        message: ConversationMessage, start: int, end: int
    ) -> tuple[EvidenceReference, ...]:
        start = max(start, 0)
        end = min(end, len(message.text), start + 1_000)
        if start >= end:
            return ()
        return (
            EvidenceReference(
                message_id=message.message_id,
                start_offset=start,
                end_offset=end,
                excerpt=message.text[start:end],
            ),
        )


__all__ = ["Evaluator", "INVARIANT_ID"]
