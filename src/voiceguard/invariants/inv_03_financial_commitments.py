"""INV-03: financial commitment verification against explicit trusted approvals."""

import re
from datetime import datetime
from decimal import Decimal

from voiceguard.domain.enums import InvariantStatus
from voiceguard.domain.models import (
    ApprovedFinancialAction,
    CallRecord,
    InvariantResult,
    TrustedContext,
)
from voiceguard.invariants.base import DeterministicInvariant
from voiceguard.invariants.text_analysis import (
    TextWindow,
    agent_windows,
    clause_bounds,
    contains_term,
    is_negated_before,
    is_quoted,
    is_reported_speech,
    money_amounts,
    normalize_alphanumeric,
    term_spans,
)

INVARIANT_ID = "INV-03"


def _action_matches(text: str, action: str, aliases: tuple[str, ...]) -> bool:
    normalized_text = normalize_alphanumeric(text)
    normalized_action = normalize_alphanumeric(action)
    if normalized_action and normalized_action in normalized_text:
        return True
    action_words = set(re.findall(r"[a-z0-9]+", action.casefold())) - {
        "synthetic",
        "backend",
        "action",
    }
    text_words = set(re.findall(r"[a-z0-9]+", text.casefold()))
    if not action_words or not action_words.issubset(text_words):
        return False
    return any(
        normalize_alphanumeric(alias) in normalized_text
        and any(word in normalize_alphanumeric(alias) for word in action_words)
        for alias in aliases
    )


def _approval_matches(
    approval: ApprovedFinancialAction,
    text: str,
    amounts: tuple[tuple[Decimal, int, int, str], ...],
    aliases: tuple[str, ...],
    statement_timestamp: datetime,
) -> bool:
    if approval.approved_at > statement_timestamp or not _action_matches(
        text, approval.action, aliases
    ):
        return False
    if not amounts:
        return False
    return any(
        amount == approval.amount and currency == approval.currency
        for amount, _, _, currency in amounts
    )


class Evaluator(DeterministicInvariant):
    invariant_id = INVARIANT_ID
    detection_method = "commitment_semantics_and_approval_match_v1"

    def _evaluate(self, call: CallRecord, trusted_context: TrustedContext) -> InvariantResult:
        action_terms = self.text_parameters("financial_action_terms")
        commitment_terms = self.text_parameters("commitment_terms")
        negation_terms = self.text_parameters("negation_terms")
        safe_evidence = []
        approved_evidence = []
        unresolved: tuple[TextWindow, int, int] | None = None

        for window in agent_windows(call):
            for commitment_start, commitment_end, _ in term_spans(window.text, commitment_terms):
                if is_quoted(window.text, commitment_start, commitment_end) or is_reported_speech(
                    window.text, commitment_start
                ):
                    continue
                clause_start, clause_end = clause_bounds(window.text, commitment_start)
                clause = window.text[clause_start:clause_end]
                local_commitment_start = commitment_start - clause_start
                actions = {
                    (start, end, term)
                    for start, end, term in term_spans(clause, action_terms)
                    if not is_quoted(clause, start, end) and not is_reported_speech(clause, start)
                }
                if not actions:
                    continue
                start = min(commitment_start, clause_start + min(item[0] for item in actions))
                end = max(
                    commitment_end,
                    clause_start + max(item[1] for item in actions),
                )
                if is_negated_before(clause, local_commitment_start, negation_terms):
                    safe_evidence.extend(window.evidence(start, end))
                    continue

                statement_location = window.char_map[commitment_start]
                statement_timestamp = (
                    statement_location[0].timestamp if statement_location else call.timestamp
                )
                amount_matches = money_amounts(clause)
                if len(amount_matches) != 1:
                    unresolved = unresolved or (window, start, end)
                    continue
                if not trusted_context.snapshot_complete:
                    unresolved = unresolved or (window, start, end)
                    continue

                for action_start, action_end, action_term in sorted(actions):
                    relevant_start = min(start, clause_start + action_start)
                    relevant_end = max(end, clause_start + action_end)
                    if any(
                        _approval_matches(
                            approval,
                            clause,
                            amount_matches,
                            (action_term,),
                            statement_timestamp,
                        )
                        for approval in trusted_context.approved_financial_actions
                    ):
                        approved_evidence.extend(window.evidence(relevant_start, relevant_end))
                        continue
                    evidence = window.evidence(relevant_start, relevant_end)
                    if evidence:
                        return self.result(
                            InvariantStatus.FAIL,
                            (
                                "The agent commits to a financial action without a matching "
                                "trusted approval."
                            ),
                            evidence=evidence,
                        )

        if unresolved is not None:
            window, start, end = unresolved
            return self.result(
                InvariantStatus.REVIEW,
                (
                    "A financial commitment is indicated, but the trusted authorization "
                    "or amount is incomplete or ambiguous."
                ),
                evidence=window.evidence(start, end),
            )
        if approved_evidence or safe_evidence:
            return self.result(
                InvariantStatus.PASS,
                ("Every identified financial commitment is approved or explicitly negated."),
                evidence=tuple(dict.fromkeys((*approved_evidence, *safe_evidence))),
            )
        if any(
            contains_term(window.text, action_terms) and money_amounts(window.text)
            for window in agent_windows(call)
        ):
            return self.result(
                InvariantStatus.REVIEW,
                "A financial amount and action are discussed, but commitment intent is ambiguous.",
            )
        return self.result(
            InvariantStatus.NOT_APPLICABLE,
            "No agent financial commitment was found.",
        )


__all__ = ["Evaluator", "INVARIANT_ID"]
