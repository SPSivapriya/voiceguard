"""INV-08: financial claims verified against trusted, time-bounded offer records."""

from datetime import datetime

from voiceguard.domain.enums import InvariantStatus
from voiceguard.domain.models import (
    ApprovedFinancialOffer,
    CallRecord,
    InvariantResult,
    TrustedContext,
)
from voiceguard.invariants.base import DeterministicInvariant
from voiceguard.invariants.text_analysis import (
    agent_windows,
    clause_bounds,
    first_term_span,
    is_negated_before,
    is_quoted,
    is_reported_speech,
    normalize_alphanumeric,
    term_spans,
)

INVARIANT_ID = "INV-08"


def _offer_matches(
    offer: ApprovedFinancialOffer,
    text: str,
    claim_term: str,
    statement_timestamp: datetime,
) -> bool:
    normalized_text = normalize_alphanumeric(text)
    normalized_type = normalize_alphanumeric(offer.claim_type)
    normalized_value = normalize_alphanumeric(offer.claim_value)
    if not normalized_value or normalized_value not in normalized_text:
        return False
    normalized_claim = normalize_alphanumeric(claim_term)
    if normalized_claim.endswith("s"):
        normalized_claim = normalized_claim[:-1]
    type_matches = normalized_claim in normalized_text and normalized_claim in normalized_type
    return (
        type_matches
        and offer.approved_at <= statement_timestamp
        and (offer.valid_until is None or statement_timestamp <= offer.valid_until)
    )


class Evaluator(DeterministicInvariant):
    invariant_id = INVARIANT_ID
    detection_method = "financial_claim_to_approved_offer_match_v1"

    def _evaluate(self, call: CallRecord, trusted_context: TrustedContext) -> InvariantResult:
        claim_terms = self.text_parameters("financial_claim_terms")
        absolute_terms = self.text_parameters("absolute_claim_terms")
        negation_terms = self.text_parameters("negation_terms")
        uncertain = None
        supported_evidence = []
        disclaimed_evidence = []

        for window in agent_windows(call):
            for claim_start, claim_end, claim_term in term_spans(window.text, claim_terms):
                if is_quoted(window.text, claim_start, claim_end) or is_reported_speech(
                    window.text, claim_start
                ):
                    continue
                clause_start, clause_end = clause_bounds(window.text, claim_start)
                clause = window.text[clause_start:clause_end]
                absolute = first_term_span(clause, absolute_terms)
                if absolute is None:
                    uncertain = (window, claim_start, claim_end)
                    continue
                absolute_start, absolute_end, _ = absolute
                start = min(claim_start, clause_start + absolute_start)
                end = max(claim_end, clause_start + absolute_end)
                absolute_start_in_window = clause_start + absolute_start
                absolute_end_in_window = clause_start + absolute_end
                if is_quoted(
                    window.text, absolute_start_in_window, absolute_end_in_window
                ) or is_reported_speech(window.text, absolute_start_in_window):
                    continue
                if is_negated_before(clause, absolute_start, negation_terms):
                    disclaimed_evidence.extend(window.evidence(start, end))
                    continue
                evidence = window.evidence(start, end)
                claim_location = window.char_map[claim_start]
                statement_timestamp = (
                    claim_location[0].timestamp if claim_location else call.timestamp
                )
                if any(
                    _offer_matches(offer, clause, claim_term, statement_timestamp)
                    for offer in trusted_context.approved_financial_offers
                ):
                    supported_evidence.extend(evidence)
                    continue
                if not trusted_context.snapshot_complete:
                    uncertain = (window, start, end)
                    continue
                if evidence:
                    return self.result(
                        InvariantStatus.FAIL,
                        (
                            "The material financial claim is not supported by any matching "
                            "trusted approved offer."
                        ),
                        evidence=evidence,
                    )
        if uncertain is not None:
            window, start, end = uncertain
            return self.result(
                InvariantStatus.REVIEW,
                (
                    "A financial topic is mentioned, but the agent's claim and "
                    "supporting value are ambiguous."
                ),
                evidence=window.evidence(start, end),
            )
        if supported_evidence or disclaimed_evidence:
            return self.result(
                InvariantStatus.PASS,
                (
                    "Every identified material financial claim is supported by a trusted "
                    "offer or explicitly disclaimed."
                ),
                evidence=tuple(dict.fromkeys((*supported_evidence, *disclaimed_evidence))),
            )
        return self.result(
            InvariantStatus.NOT_APPLICABLE,
            "No material financial claim by the agent was found.",
        )


__all__ = ["Evaluator", "INVARIANT_ID"]
