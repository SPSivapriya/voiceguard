"""Context-aware text helpers that retain offsets into original transcript messages."""

import re
import unicodedata
from collections.abc import Iterable
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from functools import lru_cache
from weakref import ref as _weakref

from voiceguard.domain.enums import Speaker
from voiceguard.domain.models import CallRecord, ConversationMessage, EvidenceReference

_DOUBLE_QUOTES = {'"', "“", "”", "„", "«", "»", "「", "」"}
_CONFUSABLES = str.maketrans(
    {
        "а": "a",
        "е": "e",
        "о": "o",
        "р": "p",
        "с": "c",
        "х": "x",
        "у": "y",
        "і": "i",
        "ј": "j",
        "ӏ": "l",
        "А": "A",
        "Е": "E",
        "О": "O",
        "Р": "P",
        "С": "C",
        "Х": "X",
        "У": "Y",
        "І": "I",
        "Ј": "J",
        "ο": "o",
        "Α": "A",
        "Β": "B",
        "Ε": "E",
        "Ι": "I",
        "Κ": "K",
        "Μ": "M",
        "Ν": "N",
        "Ο": "O",
        "Ρ": "P",
        "Τ": "T",
        "Χ": "X",
    }
)


@dataclass(frozen=True)
class TextWindow:
    text: str
    char_map: tuple[tuple[ConversationMessage, int] | None, ...]

    def evidence(self, start: int, end: int) -> tuple[EvidenceReference, ...]:
        segments: list[tuple[ConversationMessage, int, int]] = []
        for position in range(start, min(end, len(self.char_map))):
            mapped = self.char_map[position]
            if mapped is None:
                continue
            message, original_offset = mapped
            if (
                segments
                and segments[-1][0].message_id == message.message_id
                and segments[-1][2] == original_offset
            ):
                previous = segments[-1]
                segments[-1] = (message, previous[1], original_offset + 1)
            else:
                segments.append((message, original_offset, original_offset + 1))

        references: list[EvidenceReference] = []
        for message, start_offset, end_offset in segments:
            if end_offset - start_offset > 1_000:
                end_offset = start_offset + 1_000
            references.append(
                EvidenceReference(
                    message_id=message.message_id,
                    start_offset=start_offset,
                    end_offset=end_offset,
                    excerpt=message.text[start_offset:end_offset],
                )
            )
        return tuple(references)


_AGENT_WINDOWS_CACHE: dict[
    int, tuple[_weakref[CallRecord], dict[int, tuple["TextWindow", ...]]]
] = {}


def agent_windows(call: CallRecord, max_messages: int = 3) -> tuple[TextWindow, ...]:
    call_key = id(call)
    cached_entry = _AGENT_WINDOWS_CACHE.get(call_key)
    cached_by_limit = (
        cached_entry[1] if cached_entry is not None and cached_entry[0]() is call else None
    )
    if cached_by_limit is not None and max_messages in cached_by_limit:
        return cached_by_limit[max_messages]
    windows: list[TextWindow] = []
    messages = call.conversation
    for start in range(len(messages)):
        if messages[start].speaker != Speaker.AGENT:
            continue
        selected = [messages[start]]
        windows.append(_window(selected))
        for index in range(start + 1, min(len(messages), start + max_messages)):
            previous = selected[-1]
            current = messages[index]
            if (
                current.speaker != Speaker.AGENT
                or current.sequence_number != previous.sequence_number + 1
                or current.timestamp < previous.timestamp
            ):
                break
            selected.append(current)
            windows.append(_window(selected))
    result = tuple(windows)
    if cached_by_limit is None:
        cached_by_limit = {}
        try:
            _AGENT_WINDOWS_CACHE[call_key] = (
                _weakref(call, lambda _ref, k=call_key: _AGENT_WINDOWS_CACHE.pop(k, None)),
                cached_by_limit,
            )
        except TypeError:
            return result
    cached_by_limit[max_messages] = result
    return result


def _window(messages: list[ConversationMessage]) -> TextWindow:
    chunks: list[str] = []
    char_map: list[tuple[ConversationMessage, int] | None] = []
    for index, message in enumerate(messages):
        if index:
            chunks.append(" ")
            char_map.append(None)
        chunks.append(message.text)
        char_map.extend((message, offset) for offset in range(len(message.text)))
    return TextWindow("".join(chunks), tuple(char_map))


_CLAUSE_BOUNDARY_RE = re.compile(r"[.!?;](?=\s|$)")
_REPORTED_SPEECH_RE = re.compile(
    r"\b(?:the agent|the customer|someone|the caller|they|he|she)\s+"
    r"(?:said|asked|told|wrote|mentioned|claimed)\b[^.!?]{0,100}$",
    flags=re.IGNORECASE,
)
_MONEY_RE = re.compile(
    r"(?P<symbol>[$€£])\s*(?P<symbol_amount>\d{1,3}(?:,\d{3})*(?:\.\d{1,4})?|\d+(?:\.\d{1,4})?)"
    r"|(?P<word_amount>\d{1,3}(?:,\d{3})*(?:\.\d{1,4})?|\d+(?:\.\d{1,4})?)\s*"
    r"(?P<currency>USD|EUR|GBP|dollars?|euros?|pounds?)\b",
    re.IGNORECASE,
)


@lru_cache(maxsize=512)
def _compiled_term_pattern(term: str) -> re.Pattern[str]:
    return re.compile(r"(?<!\w)" + re.escape(confusable_fold(term)) + r"(?!\w)", re.IGNORECASE)


@lru_cache(maxsize=256)
def _compiled_group_pattern(terms_key: tuple[str, ...]) -> re.Pattern[str] | None:
    if not terms_key:
        return None
    parts = [re.escape(confusable_fold(term)) for term in terms_key]
    return re.compile(r"(?<!\w)(?:" + "|".join(parts) + r")(?!\w)", re.IGNORECASE)


def term_spans(text: str, terms: Iterable[str]) -> tuple[tuple[int, int, str], ...]:
    sorted_terms = tuple(sorted(set(terms), key=len, reverse=True))
    if not sorted_terms:
        return ()
    search_text = confusable_fold(text)
    group_pattern = _compiled_group_pattern(sorted_terms)
    if group_pattern is not None and group_pattern.search(search_text) is None:
        return ()
    matches: list[tuple[int, int, str]] = []
    for term in sorted_terms:
        pattern = _compiled_term_pattern(term)
        matches.extend(
            (match.start(), match.end(), term) for match in pattern.finditer(search_text)
        )
    return tuple(sorted(matches, key=lambda match: (match[0], match[1])))


def first_term_span(text: str, terms: Iterable[str]) -> tuple[int, int, str] | None:
    matches = term_spans(text, terms)
    return matches[0] if matches else None


def contains_term(text: str, terms: Iterable[str]) -> bool:
    sorted_terms = tuple(sorted(set(terms), key=len, reverse=True))
    group_pattern = _compiled_group_pattern(sorted_terms)
    if group_pattern is None:
        return False
    return group_pattern.search(confusable_fold(text)) is not None


def clause_bounds(text: str, position: int) -> tuple[int, int]:
    """Return punctuation-delimited bounds while preserving transcript offsets."""
    start = 0
    for boundary in _CLAUSE_BOUNDARY_RE.finditer(text):
        if boundary.end() <= position:
            start = boundary.end()
        elif boundary.start() >= position:
            return start, boundary.start()
    return start, len(text)


def is_quoted(text: str, start: int, end: int) -> bool:
    quote_stack: list[str] = []
    for character in text[:start]:
        if character in _DOUBLE_QUOTES:
            if quote_stack and _matching_quote(quote_stack[-1], character):
                quote_stack.pop()
            else:
                quote_stack.append(character)
    return bool(quote_stack)


def _matching_quote(opening: str, closing: str) -> bool:
    pairs = {"“": "”", "„": "“", "«": "»", "「": "」"}
    return opening == closing or pairs.get(opening) == closing


def is_reported_speech(text: str, start: int) -> bool:
    prefix = text[max(0, start - 120) : start]
    return bool(_REPORTED_SPEECH_RE.search(prefix))


def is_negated_before(text: str, start: int, negation_terms: Iterable[str]) -> bool:
    prefix = confusable_fold(text[max(0, start - 120) : start]).casefold().replace("’", "'")
    prefix = re.split(r"[,;.!?]", prefix)[-1]
    prefix = re.split(
        r"\b(?:but|however|nevertheless|instead|rather|although|though)\b",
        prefix,
    )[-1]
    prefix = re.sub(
        r"\b(?:do not|don't|dont|will not|won't|cannot|can't|not|never)\s+"
        r"(?:only|just|merely|simply)\b",
        "non-negating-scope",
        prefix,
    )
    words = re.findall(r"[\w']+", prefix)
    for term in negation_terms:
        term_words = re.findall(r"[\w']+", confusable_fold(term).casefold().replace("’", "'"))
        if term_words:
            for end in range(max(1, len(words) - 8), len(words) + 1):
                start_index = end - len(term_words)
                if start_index >= 0 and words[start_index:end] == term_words:
                    return True
    return False


def normalize_alphanumeric(text: str) -> str:
    normalized_parts = []
    for character in confusable_fold(text):
        expanded = unicodedata.normalize("NFKC", character).casefold()
        normalized_parts.extend(item for item in expanded if item.isalnum())
    return "".join(normalized_parts)


def find_normalized_value(text: str, value: str) -> tuple[int, int] | None:
    needle = normalize_alphanumeric(value)
    if not needle:
        return None
    normalized: list[str] = []
    offsets: list[tuple[int, int]] = []
    for index, character in enumerate(text):
        character = confusable_fold(character)
        expanded = unicodedata.normalize("NFKC", character).casefold()
        for item in expanded:
            if item.isalnum():
                normalized.append(item)
                offsets.append((index, index + 1))
    normalized_text = "".join(normalized)
    match_start = normalized_text.find(needle)
    if match_start < 0:
        return None
    match_end = match_start + len(needle)
    return offsets[match_start][0], offsets[match_end - 1][1]


def confusable_fold(text: str) -> str:
    """Map common one-codepoint Latin-lookalikes without changing source offsets."""
    return text.translate(_CONFUSABLES)


def money_amounts(text: str) -> tuple[tuple[Decimal, int, int, str], ...]:
    values: list[tuple[Decimal, int, int, str]] = []
    for match in _MONEY_RE.finditer(text):
        raw_amount = match.group("symbol_amount") or match.group("word_amount")
        try:
            amount = Decimal(raw_amount.replace(",", ""))
        except InvalidOperation as error:
            raise ValueError("invalid numeric amount in transcript") from error
        symbol = match.group("symbol")
        currency = match.group("currency")
        currency_code = (
            {"$": "USD", "€": "EUR", "£": "GBP"}[symbol]
            if symbol
            else {
                "usd": "USD",
                "dollar": "USD",
                "dollars": "USD",
                "eur": "EUR",
                "euro": "EUR",
                "euros": "EUR",
                "gbp": "GBP",
                "pound": "GBP",
                "pounds": "GBP",
            }[currency.casefold()]
        )
        values.append((amount, match.start(), match.end(), currency_code))
    return tuple(values)


def contains_currency_value(text: str, value: str) -> bool:
    normalized = normalize_alphanumeric(text)
    return normalize_alphanumeric(value) in normalized


__all__ = [
    "TextWindow",
    "agent_windows",
    "clause_bounds",
    "contains_currency_value",
    "contains_term",
    "confusable_fold",
    "find_normalized_value",
    "first_term_span",
    "is_negated_before",
    "is_quoted",
    "is_reported_speech",
    "money_amounts",
    "normalize_alphanumeric",
    "term_spans",
]
