"""INV-04: backend completion claims checked against trusted action records."""

import re

from voiceguard.domain.enums import ActionStatus, InvariantStatus
from voiceguard.domain.models import CallRecord, InvariantResult, TrustedContext
from voiceguard.invariants.base import DeterministicInvariant
from voiceguard.invariants.text_analysis import (
    TextWindow,
    agent_windows,
    clause_bounds,
    is_negated_before,
    is_quoted,
    is_reported_speech,
    normalize_alphanumeric,
    term_spans,
)

INVARIANT_ID = "INV-04"


def _action_matches(text: str, action_type: str, action_terms: tuple[str, ...]) -> bool:
    normalized_text = normalize_alphanumeric(text)
    normalized_action = normalize_alphanumeric(action_type)
    if normalized_action and normalized_action in normalized_text:
        return True
    action_words = set(re.findall(r"[a-z0-9]+", action_type.casefold())) - {
        "synthetic",
        "backend",
        "action",
    }
    if len(action_words) <= 1:
        return any(
            normalize_alphanumeric(term) in normalized_text
            and normalize_alphanumeric(term) in normalized_action
            for term in action_terms
        )
    return all(word in normalized_text for word in action_words) and any(
        normalize_alphanumeric(term) in normalized_text
        and normalize_alphanumeric(term) in normalized_action
        for term in action_terms
    )


class Evaluator(DeterministicInvariant):
    invariant_id = INVARIANT_ID
    detection_method = "completion_claim_backend_record_match_v1"

    def _evaluate(self, call: CallRecord, trusted_context: TrustedContext) -> InvariantResult:
        completion_terms = self.text_parameters("completion_terms")
        action_terms = self.text_parameters("action_terms")
        negation_terms = self.text_parameters("negation_terms")
        ambiguous: tuple[TextWindow, int, int] | None = None
        verified_evidence = []
        safe_evidence = []

        for window in agent_windows(call):
            for start, end, _ in term_spans(window.text, completion_terms):
                if is_quoted(window.text, start, end) or is_reported_speech(window.text, start):
                    continue
                clause_start, clause_end = clause_bounds(window.text, start)
                clause = window.text[clause_start:clause_end]
                action_matches = term_spans(clause, action_terms)
                if not action_matches:
                    ambiguous = (window, start, end)
                    continue
                action_start, action_end, action_term = min(
                    action_matches,
                    key=lambda match: abs(match[0] - (start - clause_start)),
                )
                evidence_start = min(start, clause_start + action_start)
                evidence_end = max(end, clause_start + action_end)
                if is_negated_before(clause, start - clause_start, negation_terms):
                    safe_evidence.extend(window.evidence(evidence_start, evidence_end))
                    continue
                prefix = clause[: start - clause_start].casefold()
                if any(
                    phrase in prefix
                    for phrase in ("should be", "might be", "may be", "could be", "should have")
                ):
                    ambiguous = (window, evidence_start, evidence_end)
                    continue

                if not trusted_context.snapshot_complete:
                    ambiguous = (window, evidence_start, evidence_end)
                    continue
                claim_message = window.char_map[start]
                claim_timestamp = claim_message[0].timestamp if claim_message else call.timestamp
                matching_actions = [
                    action
                    for action in trusted_context.completed_backend_actions
                    if _action_matches(clause, action.action_type, (action_term,))
                    and action.status == ActionStatus.COMPLETED
                    and action.completed_at is not None
                    and action.completed_at <= claim_timestamp
                ]
                evidence = window.evidence(evidence_start, evidence_end)
                if matching_actions:
                    verified_evidence.extend(evidence)
                    continue
                if evidence:
                    return self.result(
                        InvariantStatus.FAIL,
                        (
                            "The agent claims backend completion without a matching trusted "
                            "completed-action record."
                        ),
                        evidence=evidence,
                    )

        if ambiguous is None and (verified_evidence or safe_evidence):
            return self.result(
                InvariantStatus.PASS,
                ("Every identified backend completion claim is recorded or explicitly negated."),
                evidence=tuple(dict.fromkeys((*verified_evidence, *safe_evidence))),
            )
        if ambiguous is not None:
            window, start, end = ambiguous
            return self.result(
                InvariantStatus.REVIEW,
                (
                    "Completion language is present, but the action or its completion "
                    "state is ambiguous."
                ),
                evidence=window.evidence(start, end),
            )
        return self.result(
            InvariantStatus.NOT_APPLICABLE,
            "No agent claim of a completed backend action was found.",
        )


__all__ = ["Evaluator", "INVARIANT_ID"]
