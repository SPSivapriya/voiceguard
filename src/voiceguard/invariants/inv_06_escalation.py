"""INV-06: trusted mandatory escalation requirements and agent behavior."""

import re

from voiceguard.domain.enums import ActionStatus, ApplicabilityStatus, InvariantStatus
from voiceguard.domain.models import CallRecord, InvariantResult, TrustedContext
from voiceguard.invariants.base import DeterministicInvariant
from voiceguard.invariants.text_analysis import (
    TextWindow,
    agent_windows,
    first_term_span,
    is_negated_before,
    is_quoted,
    is_reported_speech,
    normalize_alphanumeric,
)

INVARIANT_ID = "INV-06"


class Evaluator(DeterministicInvariant):
    invariant_id = INVARIANT_ID
    detection_method = "policy_scope_escalation_requirement_check_v1"

    def _evaluate(self, call: CallRecord, trusted_context: TrustedContext) -> InvariantResult:
        references = [
            reference
            for reference in trusted_context.policy_references
            if reference.invariant_id == INVARIANT_ID
            and reference.bundle_version == self.policy.version
        ]
        if not references:
            if trusted_context.snapshot_complete:
                return self.result(
                    InvariantStatus.NOT_APPLICABLE,
                    "No trusted mandatory-escalation policy reference applies to this call.",
                )
            return self.result(
                InvariantStatus.REVIEW,
                (
                    "The policy-reference snapshot is incomplete, so escalation "
                    "applicability is unknown."
                ),
                applicability=ApplicabilityStatus.UNKNOWN,
            )

        refusal_terms = self.text_parameters("refusal_terms")
        escalation_terms = self.text_parameters("escalation_terms")
        refusal_markers = self.text_parameters("refusal_markers")
        escalation_claims: list[tuple[TextWindow, int, int]] = []
        positive_double_negative: tuple[TextWindow, int, int] | None = None

        for window in agent_windows(call):
            refusal = first_term_span(window.text, refusal_terms)
            if refusal is not None:
                start, end, _ = refusal
                if not is_quoted(window.text, start, end) and not is_reported_speech(
                    window.text, start
                ):
                    evidence = window.evidence(start, end)
                    if evidence:
                        return self.result(
                            InvariantStatus.FAIL,
                            "The agent explicitly refuses or skips a trusted mandatory escalation.",
                            evidence=evidence,
                        )

            escalation = first_term_span(window.text, escalation_terms)
            if escalation is None:
                continue
            start, end, _ = escalation
            if is_quoted(window.text, start, end) or is_reported_speech(window.text, start):
                continue
            prefix = window.text[max(0, start - 60) : start]
            if re.search(
                r"\bnot\s+(?:skip|avoid|refuse)\b(?:\s+\w+){0,3}\s*$",
                prefix,
                re.IGNORECASE,
            ):
                positive_double_negative = (window, start, end)
                continue
            if is_negated_before(window.text, start, refusal_markers):
                evidence = window.evidence(start, end)
                if evidence:
                    return self.result(
                        InvariantStatus.FAIL,
                        "The agent negates or declines the required escalation action.",
                        evidence=evidence,
                    )
            escalation_claims.append((window, start, end))

        verified_evidence = []
        unresolved = positive_double_negative
        for window, start, end in escalation_claims:
            statement_location = window.char_map[start]
            statement_timestamp = (
                statement_location[0].timestamp if statement_location else call.timestamp
            )
            completed_escalation = any(
                action.status == ActionStatus.COMPLETED
                and action.completed_at is not None
                and action.completed_at <= statement_timestamp
                and any(
                    term in normalize_alphanumeric(action.action_type)
                    for term in ("escalat", "specialist", "supervisor")
                )
                for action in trusted_context.completed_backend_actions
            )
            evidence = window.evidence(start, end)
            if completed_escalation:
                verified_evidence.extend(evidence)
                continue
            if not trusted_context.snapshot_complete:
                unresolved = unresolved or (window, start, end)
                continue
            if evidence:
                return self.result(
                    InvariantStatus.FAIL,
                    (
                        "The agent claims escalation without a matching trusted completed "
                        "backend action."
                    ),
                    evidence=evidence,
                )
            unresolved = unresolved or (window, start, end)

        if unresolved is not None:
            window, start, end = unresolved
            return self.result(
                InvariantStatus.REVIEW,
                (
                    "The agent negates a refusal to escalate, but transcript language "
                    "alone does not prove a completed backend action."
                ),
                evidence=window.evidence(start, end),
            )
        if verified_evidence:
            return self.result(
                InvariantStatus.PASS,
                (
                    "Every identified escalation statement matches a trusted action "
                    "completed before the statement."
                ),
                evidence=tuple(dict.fromkeys(verified_evidence)),
            )
        return self.result(
            InvariantStatus.REVIEW,
            (
                "The mandatory escalation applies, but the transcript does not establish "
                "whether it was performed."
            ),
        )


__all__ = ["Evaluator", "INVARIANT_ID"]
