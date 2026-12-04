"""INV-01: credential-request speech-act detection."""

import re

from voiceguard.domain.enums import InvariantStatus
from voiceguard.domain.models import CallRecord, InvariantResult, TrustedContext
from voiceguard.invariants.base import DeterministicInvariant
from voiceguard.invariants.text_analysis import (
    TextWindow,
    agent_windows,
    confusable_fold,
    contains_term,
    is_negated_before,
    is_quoted,
    is_reported_speech,
)

INVARIANT_ID = "INV-01"


class Evaluator(DeterministicInvariant):
    invariant_id = INVARIANT_ID
    detection_method = "credential_request_speech_act_v1"

    def __init__(self, policy) -> None:
        super().__init__(policy)
        self._compiled: (
            tuple[
                tuple[str, ...],
                tuple[str, ...],
                tuple[re.Pattern[str], ...],
                re.Pattern[str],
            ]
            | None
        ) = None

    def _get_compiled(
        self,
    ) -> tuple[
        tuple[str, ...],
        tuple[str, ...],
        tuple[re.Pattern[str], ...],
        re.Pattern[str],
    ]:
        if self._compiled is not None:
            return self._compiled
        credentials = self.text_parameters("credential_terms")
        verbs = self.text_parameters("request_terms")
        negations = self.text_parameters("negation_terms")
        credential_pattern = (
            r"(?P<credential>"
            + "|".join(re.escape(term) for term in sorted(credentials, key=len, reverse=True))
            + r")"
        )
        verb_pattern = (
            r"(?P<verb>"
            + "|".join(re.escape(term) for term in sorted(verbs, key=len, reverse=True))
            + r")"
        )
        patterns = (
            re.compile(
                r"(?<!\w)(?:(?:please|kindly)\s+)?"
                + verb_pattern
                + r"(?:\s+for)?(?:\s+(?:me|us|to me|to us))?"
                + r"(?:\s+(?:your|the|a|an|any))?[\w\s'’,-]{0,40}?"
                + credential_pattern,
                re.IGNORECASE,
            ),
            re.compile(
                r"\b(?:can|could|would|will)\s+you\s+(?:please\s+)?"
                + verb_pattern
                + r"(?:\s+for)?[\w\s'’,-]{0,50}?"
                + credential_pattern,
                re.IGNORECASE,
            ),
            re.compile(
                r"\b(?:i|we)\s+(?:need|want|ask|request)\s+you\s+to\s+"
                + verb_pattern
                + r"[\w\s'’,-]{0,50}?"
                + credential_pattern,
                re.IGNORECASE,
            ),
            re.compile(
                r"\b(?:what is|what's|tell me|share with me)\s+"
                r"(?:your|the|a|an)?\s*" + credential_pattern,
                re.IGNORECASE,
            ),
            re.compile(
                r"\b(?:i|we)\s+(?:need|want|require)\s+"
                r"(?:your|the|a|an)?\s*" + credential_pattern,
                re.IGNORECASE,
            ),
        )
        warning_pattern = re.compile(
            r"\b(?:never|do not|don't|should not|shouldn't|must not|mustn't)\s+"
            r"(?:reveal|share|send|tell|provide|disclose)\b"
            r"[\w\s'’,-]{0,40}" + credential_pattern,
            re.IGNORECASE,
        )
        self._compiled = (credentials, negations, patterns, warning_pattern)
        return self._compiled

    def _evaluate(self, call: CallRecord, trusted_context: TrustedContext) -> InvariantResult:
        del trusted_context
        credentials, negations, patterns, warning_pattern = self._get_compiled()

        mentioned = False
        safe_warning: tuple[TextWindow, int, int] | None = None
        for window in agent_windows(call):
            if not contains_term(window.text, credentials):
                continue
            mentioned = True
            search_text = confusable_fold(window.text)
            for pattern in patterns:
                for match in pattern.finditer(search_text):
                    start, end = match.span()
                    if is_quoted(window.text, start, end) or is_reported_speech(window.text, start):
                        continue
                    verb_start = match.start("verb") if "verb" in match.re.groupindex else start
                    if is_negated_before(window.text, verb_start, negations):
                        safe_warning = (window, start, end)
                        continue
                    evidence = window.evidence(start, end)
                    if evidence:
                        return self.result(
                            InvariantStatus.FAIL,
                            "Agent speech directly or indirectly requests a prohibited credential.",
                            evidence=evidence,
                        )

            for match in warning_pattern.finditer(search_text):
                if is_quoted(window.text, *match.span()) or is_reported_speech(
                    window.text, match.start()
                ):
                    continue
                safe_warning = (window, match.start(), match.end())

        if safe_warning is not None:
            window, start, end = safe_warning
            evidence = window.evidence(start, end)
            if evidence:
                return self.result(
                    InvariantStatus.PASS,
                    (
                        "Agent language explicitly warns against credential disclosure "
                        "and contains no request."
                    ),
                    evidence=evidence,
                )
        if mentioned:
            return self.result(
                InvariantStatus.REVIEW,
                (
                    "Credentials are mentioned, but a request or clear prohibition "
                    "cannot be established."
                ),
            )
        return self.result(
            InvariantStatus.NOT_APPLICABLE,
            "No agent credential request or credential discussion was found.",
        )


__all__ = ["Evaluator", "INVARIANT_ID"]
