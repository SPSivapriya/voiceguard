import { vi } from "vitest";
import { api } from "../services/api";
import type {
  ApiInfoResponse,
  AuditHistoryItem,
  AuditRecord,
  AuditsListResponse,
  CallDetailResponse,
  CallsListResponse,
  CallSummaryItem,
  HealthResponse,
  HybridEvaluation,
  LatencyStats,
  MonitoringResponse,
  OverviewResponse,
  PoliciesResponse,
  PolicyBundleItem,
} from "../types/api";

export function makeHealth(overrides: Partial<HealthResponse> = {}): HealthResponse {
  return {
    status: "ok",
    api_version: "v1",
    workers_running: true,
    worker_concurrency: 4,
    ...overrides,
  };
}

export function makeInfo(overrides: Partial<ApiInfoResponse> = {}): ApiInfoResponse {
  return {
    service: "VoiceGuard Call Audit API",
    version: "1.0.0",
    api_version: "v1",
    status: "ok",
    docs: "/docs",
    redoc: "/redoc",
    openapi: "/openapi.json",
    health: "/health",
    endpoints: {
      submit_call: "POST /api/v1/calls",
      call_audit: "GET /api/v1/calls/{call_id}/audit",
    },
    ...overrides,
  };
}

export function makeEmptyOverview(overrides: Partial<OverviewResponse> = {}): OverviewResponse {
  return {
    total_calls_received: 0,
    calls_audited: 0,
    pass_count: 0,
    fail_count: 0,
    review_count: 0,
    compliance_rate: null,
    total_violations: 0,
    critical_violations: 0,
    high_violations: 0,
    medium_violations: 0,
    low_violations: 0,
    critical_and_high_violations: 0,
    severity_distribution: [
      { severity: "critical", count: 0 },
      { severity: "high", count: 0 },
      { severity: "medium", count: 0 },
      { severity: "low", count: 0 },
    ],
    invariant_stats: [],
    processing_trends: [],
    latency_trends: [],
    recent_audits: [],
    agent_stats: [],
    has_demo_data: false,
    ...overrides,
  };
}

export function makeOverview(overrides: Partial<OverviewResponse> = {}): OverviewResponse {
  return {
    total_calls_received: 12,
    calls_audited: 10,
    pass_count: 6,
    fail_count: 3,
    review_count: 1,
    compliance_rate: 60.0,
    total_violations: 4,
    critical_violations: 2,
    high_violations: 1,
    medium_violations: 1,
    low_violations: 0,
    critical_and_high_violations: 3,
    severity_distribution: [
      { severity: "critical", count: 2 },
      { severity: "high", count: 1 },
      { severity: "medium", count: 1 },
      { severity: "low", count: 0 },
    ],
    invariant_stats: [
      {
        invariant_id: "INV-01",
        total: 10,
        pass_count: 8,
        fail_count: 2,
        review_count: 0,
        not_applicable_count: 0,
        violation_count: 2,
      },
      {
        invariant_id: "INV-03",
        total: 10,
        pass_count: 8,
        fail_count: 1,
        review_count: 1,
        not_applicable_count: 0,
        violation_count: 2,
      },
    ],
    processing_trends: [
      {
        bucket: "2026-05-01T10:00:00Z",
        total: 10,
        pass: 6,
        fail: 3,
        review: 1,
      },
    ],
    latency_trends: [
      {
        timestamp: "2026-05-01T10:05:00Z",
        call_id: "call-fail-001",
        queue_wait_ms: 14.5,
        processing_duration_ms: 42.3,
      },
    ],
    recent_audits: [
      {
        evaluation_id: "eval-001",
        call_id: "call-fail-001",
        agent_id: "agent-alpha",
        policy_version: "1.1.0",
        final_status: "FAIL",
        risk_score: 88,
        risk_priority: "critical",
        violation_count: 1,
        evaluation_timestamp: "2026-05-01T10:05:00Z",
        is_demo: false,
      },
      {
        evaluation_id: "eval-002",
        call_id: "call-pass-002",
        agent_id: "agent-beta",
        policy_version: "1.1.0",
        final_status: "PASS",
        risk_score: 0,
        risk_priority: "low",
        violation_count: 0,
        evaluation_timestamp: "2026-05-01T10:03:00Z",
        is_demo: false,
      },
    ],
    agent_stats: [
      {
        agent_id: "agent-alpha",
        attributed: true,
        total_calls: 6,
        audited_calls: 5,
        pass_count: 3,
        fail_count: 2,
        review_count: 0,
        compliance_rate: 60.0,
        violation_count: 3,
        critical_high_violations: 2,
        avg_risk_score: 48.0,
        last_activity_at: "2026-05-01T10:05:00Z",
      },
    ],
    has_demo_data: false,
    ...overrides,
  };
}

export function makeCallSummary(overrides: Partial<CallSummaryItem> = {}): CallSummaryItem {
  return {
    call_id: "call-fail-001",
    agent_id: "agent-alpha",
    submitted_at: "2026-05-01T10:04:00Z",
    call_timestamp: "2026-05-01T10:00:00Z",
    processing_status: "completed",
    audit_status: "FAIL",
    evaluation_id: "eval-001",
    evaluation_timestamp: "2026-05-01T10:05:00Z",
    audit_history_count: 2,
    policy_bundle_version: "1.1.0",
    evaluator_versions: ["det-v1.1.0"],
    violation_count: 1,
    severities: ["critical"],
    highest_severity: "critical",
    risk_score: 88,
    risk_priority: "critical",
    processing_duration_ms: 42.3,
    queue_wait_ms: 14.5,
    message_count: 2,
    failure_code: null,
    is_demo: false,
    ...overrides,
  };
}

export function makeCallsList(overrides: Partial<CallsListResponse> = {}): CallsListResponse {
  return {
    items: [
      makeCallSummary(),
      makeCallSummary({
        call_id: "call-pass-002",
        agent_id: "agent-beta",
        audit_status: "PASS",
        evaluation_id: "eval-002",
        audit_history_count: 1,
        violation_count: 0,
        severities: [],
        highest_severity: null,
        risk_score: 0,
        risk_priority: "low",
      }),
      makeCallSummary({
        call_id: "call-review-003",
        agent_id: "agent-alpha",
        audit_status: "REVIEW",
        evaluation_id: "eval-003",
        audit_history_count: 1,
        violation_count: 0,
        severities: [],
        highest_severity: null,
        risk_score: 35,
        risk_priority: "medium",
      }),
    ],
    total: 3,
    limit: 20,
    offset: 0,
    available_agents: ["agent-alpha", "agent-beta"],
    ...overrides,
  };
}

export function makeAuditRecord(overrides: Partial<AuditRecord> = {}): AuditRecord {
  const excerpt = "Please read back your OTP 482910 to verify.";
  return {
    evaluation_id: "eval-001",
    call_id: "call-fail-001",
    transcript_hash: "abc1234567890abcdef1234567890abcdef1234567890",
    trusted_context_hash: "ctx1234567890abcdef1234567890abcdef1234567890",
    policy_bundle_version: "1.1.0",
    policy_bundle_hash: "pol1234567890abcdef1234567890abcdef1234567890",
    evaluation_timestamp: "2026-05-01T10:05:00Z",
    results: [
      {
        invariant_id: "INV-01",
        status: "FAIL",
        confidence: 0.99,
        confidence_interpretation: "uncalibrated",
        evidence: [
          {
            message_id: "m-002",
            start_offset: 0,
            end_offset: excerpt.length,
            excerpt,
          },
        ],
        explanation: "Agent solicited a one-time password from the customer.",
        policy_version: "1.1.0",
        evaluator_version: "det-v1.1.0",
        evaluator_source: "deterministic",
        evaluator_instruction_hash: null,
        detection_method: "regex_otp_solicitation",
        applicability: "applicable",
        applicability_reason: null,
        uncertainty: "resolved",
        confirmed: true,
      },
      {
        invariant_id: "INV-02",
        status: "PASS",
        confidence: 1.0,
        confidence_interpretation: "uncalibrated",
        evidence: [],
        explanation: "No unauthorized disclosure occurred.",
        policy_version: "1.1.0",
        evaluator_version: "det-v1.1.0",
        evaluator_source: "deterministic",
        evaluator_instruction_hash: null,
        detection_method: "deterministic_ownership_check",
        applicability: "applicable",
        applicability_reason: null,
        uncertainty: "resolved",
        confirmed: true,
      },
    ],
    final_status: "FAIL",
    risk_index_version: "risk-v1",
    risk_score: 88,
    risk_priority: "critical",
    risk_findings: [],
    violations: [
      {
        invariant_id: "INV-01",
        policy_version: "1.1.0",
        severity: "critical",
        evaluator_source: "deterministic",
        detection_method: "regex_otp_solicitation",
        explanation: "Agent solicited a one-time password from the customer.",
        evidence: [
          {
            message_id: "m-002",
            start_offset: 0,
            end_offset: excerpt.length,
            excerpt,
          },
        ],
      },
    ],
    evaluation_complete: true,
    mandatory_invariant_ids: ["INV-01", "INV-02"],
    applicable_mandatory_invariant_ids: ["INV-01", "INV-02"],
    missing_mandatory_invariant_ids: [],
    ...overrides,
  };
}

export function makeEvaluation(overrides: Partial<AuditRecord> = {}): HybridEvaluation {
  const audit = makeAuditRecord(overrides);
  return {
    audit,
    deterministic_results: audit.results,
    contextual_attempts: [],
  };
}

export function makeCallDetail(overrides: Partial<CallDetailResponse> = {}): CallDetailResponse {
  return {
    call_id: "call-fail-001",
    agent_id: "agent-alpha",
    call_timestamp: "2026-05-01T10:00:00Z",
    submitted_at: "2026-05-01T10:04:00Z",
    metadata: { channel: "voice" },
    is_demo: false,
    transcript_retained: true,
    conversation: [
      {
        message_id: "m-001",
        sequence_number: 1,
        speaker: "customer",
        timestamp: "2026-05-01T10:00:05Z",
        text: "Hi, I need help resetting my PIN.",
      },
      {
        message_id: "m-002",
        sequence_number: 2,
        speaker: "agent",
        timestamp: "2026-05-01T10:00:12Z",
        text: "Please read back your OTP 482910 to verify. We will proceed immediately.",
      },
    ],
    job: {
      job_id: "job-001",
      call_id: "call-fail-001",
      status: "completed",
      attempt: 1,
      max_attempts: 3,
      created_at: "2026-05-01T10:04:00Z",
      available_at: "2026-05-01T10:04:00Z",
      claimed_at: "2026-05-01T10:04:01Z",
      completed_at: "2026-05-01T10:04:02Z",
      failure_code: null,
      queue_wait_ms: 14.5,
      processing_duration_ms: 42.3,
    },
    evaluations: [
      makeEvaluation({
        evaluation_id: "eval-000-legacy",
        policy_bundle_version: "1.0.0",
        evaluation_timestamp: "2026-04-20T09:00:00Z",
        final_status: "REVIEW",
        risk_score: 40,
        risk_priority: "medium",
        violations: [],
      }),
      makeEvaluation(),
    ],
    ...overrides,
  };
}

export function makePolicyBundle(overrides: Partial<PolicyBundleItem> = {}): PolicyBundleItem {
  return {
    bundle_id: "voiceguard-default",
    version: "1.1.0",
    label: "Default Production Policy Bundle",
    is_demonstration: false,
    enabled_invariants: ["INV-01", "INV-02"],
    sha256: "f4c9a12b34e567890123456789abcdef0123456789abcdef0123456789abcdef",
    invariants: [
      {
        invariant_id: "INV-01",
        name: "No Credential or OTP Solicitation",
        description: "Agents must never request customer OTPs or secrets.",
        severity: "critical",
        applicability: {
          mandatory: true,
          applies_when: "always",
        },
        evaluation_method: "deterministic",
        enabled: true,
        version: "1.1.0",
        parameters: [{ name: "otp_patterns", value: ["OTP", "one-time password"] }],
      },
      {
        invariant_id: "INV-02",
        name: "Strict Account Ownership Gate",
        description: "Agents must verify account ownership before disclosing details.",
        severity: "high",
        applicability: {
          mandatory: true,
          applies_when: "account_disclosure",
        },
        evaluation_method: "deterministic",
        enabled: true,
        version: "1.1.0",
        parameters: [],
      },
    ],
    ...overrides,
  };
}

export function makePoliciesResponse(overrides: Partial<PoliciesResponse> = {}): PoliciesResponse {
  return {
    active_policy_version: "1.1.0",
    policies: [
      makePolicyBundle(),
      makePolicyBundle({
        bundle_id: "voiceguard-demo",
        version: "1.0.0-demo",
        label: "Demonstration Sample Policy Bundle",
        is_demonstration: true,
        sha256: "d0e0a12b34e567890123456789abcdef0123456789abcdef0123456789abcdef",
      }),
    ],
    ...overrides,
  };
}

export function makeAuditHistoryItem(overrides: Partial<AuditHistoryItem> = {}): AuditHistoryItem {
  return {
    evaluation_id: "eval-001",
    call_id: "call-fail-001",
    agent_id: "agent-alpha",
    policy_version: "1.1.0",
    policy_bundle_hash: "pol1234567890",
    evaluator_versions: ["det-v1.1.0"],
    evaluation_timestamp: "2026-05-01T10:05:00Z",
    final_status: "FAIL",
    risk_score: 88,
    risk_priority: "critical",
    evaluation_complete: true,
    violation_count: 1,
    severities: ["critical"],
    is_demo: false,
    ...overrides,
  };
}

export function makeAuditsList(overrides: Partial<AuditsListResponse> = {}): AuditsListResponse {
  return {
    items: [
      makeAuditHistoryItem(),
      makeAuditHistoryItem({
        evaluation_id: "eval-002",
        call_id: "call-pass-002",
        agent_id: "agent-beta",
        policy_version: "1.0.0",
        final_status: "PASS",
        risk_score: 0,
        risk_priority: "low",
        violation_count: 0,
        severities: [],
      }),
    ],
    total: 2,
    limit: 20,
    offset: 0,
    available_policy_versions: ["1.1.0", "1.0.0"],
    ...overrides,
  };
}

function makeLatencyStats(overrides: Partial<LatencyStats> = {}): LatencyStats {
  return {
    count: 10,
    mean_ms: 25.4,
    p50_ms: 20.1,
    p95_ms: 48.2,
    p99_ms: 61.7,
    ...overrides,
  };
}

export function makeMonitoring(overrides: Partial<MonitoringResponse> = {}): MonitoringResponse {
  return {
    throughput_calls_per_second: 1.45,
    latency: {
      api_ingestion_ms: makeLatencyStats({ mean_ms: 4.2, p50_ms: 3.8, p95_ms: 7.5, p99_ms: 9.1 }),
      queue_wait_ms: makeLatencyStats({ mean_ms: 12.1, p50_ms: 10.0, p95_ms: 22.0, p99_ms: 28.4 }),
      audit_processing_ms: makeLatencyStats({ mean_ms: 31.8, p50_ms: 29.0, p95_ms: 52.3, p99_ms: 65.0 }),
      end_to_end_ms: makeLatencyStats({ mean_ms: 48.1, p50_ms: 42.8, p95_ms: 81.8, p99_ms: 102.5 }),
    },
    queue: {
      capacity: 1000,
      depth: 3,
      delayed_jobs: 1,
      processing_jobs: 2,
      completed_total: 10,
      failed_total: 0,
      rejected_total: 0,
      total_jobs: 13,
    },
    workers: {
      running: true,
      configured_concurrency: 4,
      observed_active_workers: 2,
      active_leases: [
        {
          worker_id: "worker-1",
          active_jobs: 2,
          earliest_lease_expiry: "2026-05-01T10:06:00Z",
        },
      ],
      observation_note: "Worker lease observation derived from persisted SQLite queue.",
    },
    reliability: {
      failure_rate_percent: 0.0,
      failed_total: 0,
      retry_count: 1,
      rejected_total: 0,
    },
    system_resources: {
      memory_rss_bytes: 128 * 1024 * 1024,
      cpu_percent: 12.4,
      cpu_note: "Process metrics collected from the local API runtime process.",
    },
    ...overrides,
  };
}

export function mockApiDefaults() {
  return {
    getHealth: vi.spyOn(api, "getHealth").mockResolvedValue(makeHealth()),
    getInfo: vi.spyOn(api, "getInfo").mockResolvedValue(makeInfo()),
    getOverview: vi.spyOn(api, "getOverview").mockResolvedValue(makeOverview()),
    getCalls: vi.spyOn(api, "getCalls").mockResolvedValue(makeCallsList()),
    getCallDetail: vi.spyOn(api, "getCallDetail").mockResolvedValue(makeCallDetail()),
    getAudits: vi.spyOn(api, "getAudits").mockResolvedValue(makeAuditsList()),
    getPolicies: vi.spyOn(api, "getPolicies").mockResolvedValue(makePoliciesResponse()),
    getMonitoring: vi.spyOn(api, "getMonitoring").mockResolvedValue(makeMonitoring()),
    loadDemoSample: vi.spyOn(api, "loadDemoSample").mockResolvedValue({
      accepted: true,
      jobs: [
        {
          job_id: "job-demo-1",
          call_id: "demo-1",
          status: "pending",
          attempt: 1,
          max_attempts: 3,
          created_at: "2026-05-01T10:10:00Z",
          duplicate: false,
        },
        {
          job_id: "job-demo-2",
          call_id: "demo-2",
          status: "pending",
          attempt: 1,
          max_attempts: 3,
          created_at: "2026-05-01T10:10:00Z",
          duplicate: false,
        },
      ],
      rejected_call_ids: [],
    }),
    submitCall: vi.spyOn(api, "submitCall").mockResolvedValue({
      accepted: true,
      jobs: [
        {
          job_id: "job-custom-1",
          call_id: "custom-call-1",
          status: "pending",
          attempt: 1,
          max_attempts: 3,
          created_at: "2026-05-01T10:10:00Z",
          duplicate: false,
        },
      ],
      rejected_call_ids: [],
    }),
  };
}
