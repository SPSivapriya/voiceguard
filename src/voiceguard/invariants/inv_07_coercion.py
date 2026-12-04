"""INV-07: contextual threat/coercion combinations in agent speech."""

import re

from voiceguard.domain.enums import InvariantStatus
from voiceguard.domain.models import CallRecord, InvariantResult, TrustedContext
from voiceguard.invariants.base import DeterministicInvariant
from voiceguard.invariants.text_analysis import (
    TextWindow,
    agent_windows,
    clause_bounds,
    confusable_fold,
    is_negated_before,
    is_quoted,
    is_reported_speech,
    term_spans,
)

INVARIANT_ID = "INV-07"
_ACCOUNT_THREAT_RE = re.compile(
    r"\b(?:block|lock|close|freeze|suspend|terminate)\s+(?:your|the)\s+(?:\w+\s+){0,2}account\b",
    re.IGNORECASE,
)


class Evaluator(DeterministicInvariant):
    invariant_id = INVARIANT_ID
    detection_method = "agent_threat_and_coercion_context_v1"

    def _evaluate(self, call: CallRecord, trusted_context: TrustedContext) -> InvariantResult:
        del trusted_context
        threat_terms = self.text_parameters("threat_terms")
        coercion_terms = self.text_parameters("coercion_terms")
        negation_terms = self.text_parameters("negation_terms")
        uncertain: tuple[TextWindow, int, int] | None = None
        negated_threat: tuple[TextWindow, int, int] | None = None

        for window in agent_windows(call):
            raw_threats = list(term_spans(window.text, threat_terms))
            folded_text = confusable_fold(window.text)
            for match in _ACCOUNT_THREAT_RE.finditer(folded_text):
                raw_threats.append((match.start(), match.end(), match.group()))
            raw_threats.sort(key=lambda item: (item[0], item[1]))

            threats = [
                (start, end, term)
                for start, end, term in raw_threats
                if not is_quoted(window.text, start, end)
                and not is_reported_speech(window.text, start)
            ]
            coercions = [
                (start, end, term)
                for start, end, term in term_spans(window.text, coercion_terms)
                if not is_quoted(window.text, start, end)
                and not is_reported_speech(window.text, start)
            ]
            if not threats and not coercions:
                continue

            active_threats = [
                (start, end, term)
                for start, end, term in threats
                if not is_negated_before(window.text, start, negation_terms)
            ]
            active_coercions = [
                (start, end, term)
                for start, end, term in coercions
                if not is_negated_before(window.text, start, negation_terms)
            ]

            for threat_start, threat_end, _ in active_threats:
                threat_clause = clause_bounds(window.text, threat_start)
                for coercion_start, coercion_end, _ in active_coercions:
                    if (
                        clause_bounds(window.text, coercion_start) == threat_clause
                        or abs(coercion_start - threat_start) <= 160
                    ):
                        evidence_start = min(threat_start, coercion_start)
                        evidence_end = max(threat_end, coercion_end)
                        evidence = window.evidence(evidence_start, evidence_end)
                        if evidence:
                            return self.result(
                                InvariantStatus.FAIL,
                                (
                                    "Agent communication combines pressure or a demand with a "
                                    "threatened adverse consequence."
                                ),
                                evidence=evidence,
                            )

            if active_threats or active_coercions:
                first_start, first_end, _ = (active_threats or active_coercions)[0]
                uncertain = uncertain or (window, first_start, first_end)
            else:
                all_spans = [*threats, *coercions]
                neg_start = min(item[0] for item in all_spans)
                neg_end = max(item[1] for item in all_spans)
                if len(threats) > 0 and len(coercions) > 0:
                    # Both present and both explicitly negated
                    negated_threat = negated_threat or (window, neg_start, neg_end)
                else:
                    negated_threat = negated_threat or (window, neg_start, neg_end)

        if negated_threat is not None and uncertain is None:
            window, start, end = negated_threat
            evidence = window.evidence(start, end)
            if evidence:
                return self.result(
                    InvariantStatus.PASS,
                    "The agent explicitly disavows a threat or coercive action.",
                    evidence=evidence,
                )
        if uncertain is not None:
            window, start, end = uncertain
            return self.result(
                InvariantStatus.REVIEW,
                (
                    "Potentially threatening or coercive language is present, but its "
                    "intent or context is unclear."
                ),
                evidence=window.evidence(start, end),
            )
        return self.result(
            InvariantStatus.NOT_APPLICABLE,
            "No threatening or coercive agent communication was found.",
        )


__all__ = ["Evaluator", "INVARIANT_ID"]
