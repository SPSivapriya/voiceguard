"""Closed vocabularies shared by Phase 2 domain contracts."""

from enum import StrEnum


class Speaker(StrEnum):
    AGENT = "agent"
    CUSTOMER = "customer"


class Severity(StrEnum):
    CRITICAL = "critical"
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"


class EvaluationMethod(StrEnum):
    DETERMINISTIC = "deterministic"
    CONTEXTUAL_AI = "contextual_ai"
    HYBRID = "hybrid"
    HUMAN_REVIEW = "human_review"


class EvaluationSource(StrEnum):
    DETERMINISTIC = "deterministic"
    AI = "ai"
    HUMAN = "human"


class ApplicabilityStatus(StrEnum):
    APPLICABLE = "applicable"
    NOT_APPLICABLE = "not_applicable"
    UNKNOWN = "unknown"


class InvariantStatus(StrEnum):
    PASS = "PASS"
    FAIL = "FAIL"
    REVIEW = "REVIEW"
    NOT_APPLICABLE = "NOT_APPLICABLE"


class CallStatus(StrEnum):
    PASS = "PASS"
    FAIL = "FAIL"
    REVIEW = "REVIEW"


class Uncertainty(StrEnum):
    RESOLVED = "resolved"
    UNRESOLVED = "unresolved"


class RiskPriority(StrEnum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


class EvidenceQuality(StrEnum):
    NONE = "none"
    LIMITED = "limited"
    CITED = "cited"


class AuthorizationStatus(StrEnum):
    AUTHORIZED = "authorized"
    NOT_AUTHORIZED = "not_authorized"
    REVOKED = "revoked"


class ActionStatus(StrEnum):
    PENDING = "pending"
    COMPLETED = "completed"
    FAILED = "failed"


class ConsentStatus(StrEnum):
    GRANTED = "granted"
    WITHDRAWN = "withdrawn"
    OPTED_OUT = "opted_out"


class SystemInvariantId(StrEnum):
    NO_UNVERIFIED_PASS = "SYS-01"
    DETERMINISTIC_FAILURE_PRECEDENCE = "SYS-02"
    EVIDENCE_REFERENCES_EXIST = "SYS-03"
    VERSION_TRACEABILITY = "SYS-04"
    UNTRUSTED_CONTENT_ISOLATION = "SYS-05"
    IDEMPOTENT_SUBMISSION = "SYS-06"
    CONCURRENT_STATE_INTEGRITY = "SYS-07"
    FAILURE_DISTINGUISHABILITY = "SYS-08"
    POLICY_HISTORY_IMMUTABILITY = "SYS-09"
    STRUCTURED_OUTPUT_VALIDITY = "SYS-10"


class FailureDisposition(StrEnum):
    RETRYABLE = "retryable"
    QUARANTINED = "quarantined"
    TERMINAL = "terminal"
