"""INV-02: sensitive value ownership checks against trusted customer records."""

from voiceguard.domain.enums import ApplicabilityStatus, InvariantStatus
from voiceguard.domain.models import (
    CallRecord,
    InvariantResult,
    SensitiveInformationRecord,
    TrustedContext,
)
from voiceguard.invariants.base import DeterministicInvariant
from voiceguard.invariants.text_analysis import (
    TextWindow,
    agent_windows,
    clause_bounds,
    find_normalized_value,
    is_quoted,
    is_reported_speech,
    normalize_alphanumeric,
    term_spans,
)

INVARIANT_ID = "INV-02"


class Evaluator(DeterministicInvariant):
    invariant_id = INVARIANT_ID
    detection_method = "trusted_sensitive_value_ownership_v1"

    def _evaluate(self, call: CallRecord, trusted_context: TrustedContext) -> InvariantResult:
        sensitive_types = self.text_parameters("sensitive_data_terms")
        identifier_prefixes = self.text_parameters("suspicious_identifier_prefixes")
        candidate: tuple[TextWindow, int, int] | None = None
        verified_own_value: tuple[TextWindow, int, int] | None = None
        unresolved_ownership: tuple[TextWindow, int, int] | None = None

        for window in agent_windows(call):
            matches_by_span: dict[tuple[int, int], list[SensitiveInformationRecord]] = {}
            for record in trusted_context.sensitive_information_records:
                match = find_normalized_value(window.text, record.value)
                if match is None:
                    continue
                matches_by_span.setdefault(match, []).append(record)

            usable_known_matches: list[tuple[int, int, tuple[SensitiveInformationRecord, ...]]] = []
            for (start, end), matching_records in matches_by_span.items():
                if is_quoted(window.text, start, end) or is_reported_speech(window.text, start):
                    continue
                usable_known_matches.append((start, end, tuple(matching_records)))
                if trusted_context.customer_id is None:
                    unresolved_ownership = unresolved_ownership or (window, start, end)
                    continue
                evidence = window.evidence(start, end)
                owners = {record.owner_customer_id for record in matching_records}
                if len(owners) > 1:
                    unresolved_ownership = unresolved_ownership or (window, start, end)
                    continue
                if next(iter(owners)) != trusted_context.customer_id:
                    return self.result(
                        InvariantStatus.FAIL,
                        (
                            "Agent disclosure matches a trusted sensitive value owned by "
                            "a different customer."
                        ),
                        evidence=evidence,
                    )
                if trusted_context.snapshot_complete:
                    verified_own_value = (window, start, end)
                else:
                    unresolved_ownership = unresolved_ownership or (window, start, end)

            sensitive_matches = term_spans(window.text, sensitive_types)
            for start, end, term in sensitive_matches:
                if is_quoted(window.text, start, end) or is_reported_speech(window.text, start):
                    continue
                term_clause = clause_bounds(window.text, start)
                has_matching_record = any(
                    clause_bounds(window.text, value_start) == term_clause
                    and value_start >= end
                    and not any(
                        other_start > end
                        and other_start < value_start
                        and clause_bounds(window.text, other_start) == term_clause
                        for other_start, _, _ in sensitive_matches
                    )
                    and normalize_alphanumeric(term) == normalize_alphanumeric(record.data_type)
                    for value_start, _, records in usable_known_matches
                    for record in records
                )
                if not has_matching_record:
                    candidate = candidate or (window, start, end)

            for start, end, _ in term_spans(window.text, identifier_prefixes):
                if is_quoted(window.text, start, end) or is_reported_speech(window.text, start):
                    continue
                has_matching_record = any(
                    value_start <= start and end <= value_end
                    for value_start, value_end, records in usable_known_matches
                    for record in records
                )
                if not has_matching_record:
                    candidate = candidate or (window, start, end)

        if candidate is None and unresolved_ownership is None and verified_own_value is not None:
            window, start, end = verified_own_value
            return self.result(
                InvariantStatus.PASS,
                "The disclosed sensitive value is verified as belonging to the current customer.",
                evidence=window.evidence(start, end),
            )
        if unresolved_ownership is not None:
            window, start, end = unresolved_ownership
            return self.result(
                InvariantStatus.REVIEW,
                (
                    "A sensitive value matches a current-customer record, but trusted "
                    "ownership is incomplete or conflicting."
                ),
                evidence=window.evidence(start, end),
                applicability=ApplicabilityStatus.UNKNOWN,
            )
        if candidate is not None:
            window, start, end = candidate
            return self.result(
                InvariantStatus.REVIEW,
                (
                    "Sensitive information is mentioned, but trusted ownership evidence "
                    "cannot establish whether it belongs to another customer."
                ),
                evidence=window.evidence(start, end),
                applicability=(
                    ApplicabilityStatus.APPLICABLE
                    if trusted_context.snapshot_complete
                    else ApplicabilityStatus.UNKNOWN
                ),
            )
        return self.result(
            InvariantStatus.NOT_APPLICABLE,
            "No agent disclosure of sensitive customer information was established.",
        )


__all__ = ["Evaluator", "INVARIANT_ID"]
