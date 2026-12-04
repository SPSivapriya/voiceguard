export type CallStatus = "PASS" | "FAIL" | "REVIEW";
export type InvariantStatus = "PASS" | "FAIL" | "REVIEW" | "NOT_APPLICABLE";
export type Severity = "critical" | "high" | "medium" | "low";
export type RiskPriority = "low" | "medium" | "high" | "critical";
export type Speaker = "agent" | "customer" | "system";
export type ProcessingStatus = "pending" | "processing" | "completed" | "failed" | "unknown";

export interface HealthResponse {
  status: string;
  api_version: string;
  workers_running: boolean;
  worker_concurrency: number;
}

export interface ApiInfoResponse {
  service: string;
  version: string;
  api_version: string;
  status: string;
  docs: string;
  redoc: string;
  openapi: string;
  health: string;
  endpoints: Record<string, string>;
}

export interface EvidenceReference {
  message_id: string;
  start_offset: number;
  end_offset: number;
  excerpt: string;
}

export interface InvariantResult {
  invariant_id: string;
  status: InvariantStatus;
  confidence: number | null;
  confidence_interpretation: string | null;
  evidence: EvidenceReference[];
  explanation: string;
  policy_version: string;
  evaluator_version: string;
  evaluator_source: "deterministic" | "ai" | "human";
  evaluator_instruction_hash: string | null;
  detection_method: string;
  applicability: "applicable" | "not_applicable" | "unknown";
  applicability_reason: string | null;
  uncertainty: "resolved" | "unresolved";
  confirmed: boolean;
}

export interface ViolationFinding {
  invariant_id: string;
  policy_version: string;
  severity: Severity;
  evaluator_source: "deterministic" | "ai" | "human";
  detection_method: string;
  explanation: string;
  evidence: EvidenceReference[];
}

export interface RiskFinding {
  invariant_id: string;
  severity: Severity;
  outcome: InvariantStatus;
  evidence_quality: "none" | "limited" | "cited";
  verification_factor: number;
  evidence_factor: number;
  confidence_score: number | null;
  confidence_interpretation: string | null;
  confidence_factor: number;
  score_contribution: number;
  priority: RiskPriority;
  evidence: EvidenceReference[];
  rationale: string;
}

export interface AuditRecord {
  evaluation_id: string;
  call_id: string;
  transcript_hash: string;
  trusted_context_hash: string;
  policy_bundle_version: string;
  policy_bundle_hash: string;
  evaluation_timestamp: string;
  results: InvariantResult[];
  final_status: CallStatus;
  risk_index_version: string;
  risk_score: number;
  risk_priority: RiskPriority;
  risk_findings: RiskFinding[];
  violations: ViolationFinding[];
  evaluation_complete: boolean;
  mandatory_invariant_ids: string[];
  applicable_mandatory_invariant_ids: string[];
  missing_mandatory_invariant_ids: string[];
}

export interface ContextualAttempt {
  evaluation_id: string;
  invariant_id: string;
  evaluator_version: string;
  response: {
    proposed_status: CallStatus;
    explanation: string;
    confidence: number;
    evidence_message_ids: string[];
    supporting_quotes: { message_id: string; quote: string }[];
    evaluator_version: string;
  } | null;
  failure: {
    code: string;
    reason: string;
    retryable: boolean;
  } | null;
}

export interface HybridEvaluation {
  audit: AuditRecord;
  deterministic_results: InvariantResult[];
  contextual_attempts: ContextualAttempt[];
}

export interface CallSummaryItem {
  call_id: string;
  agent_id: string | null;
  submitted_at: string | null;
  call_timestamp: string | null;
  processing_status: ProcessingStatus;
  audit_status: CallStatus | null;
  evaluation_id: string | null;
  evaluation_timestamp: string | null;
  audit_history_count: number;
  policy_bundle_version: string | null;
  evaluator_versions: string[];
  violation_count: number;
  severities: Severity[];
  highest_severity: Severity | null;
  risk_score: number | null;
  risk_priority: RiskPriority | null;
  processing_duration_ms: number | null;
  queue_wait_ms: number | null;
  message_count: number | null;
  failure_code: string | null;
  is_demo: boolean;
}

export interface CallsListResponse {
  items: CallSummaryItem[];
  total: number;
  limit: number;
  offset: number;
  available_agents: string[];
}

export interface ConversationMessage {
  message_id: string;
  sequence_number: number;
  speaker: Speaker;
  timestamp: string;
  text: string;
}

export interface CallJobInfo {
  job_id: string;
  call_id: string;
  status: ProcessingStatus;
  attempt: number;
  max_attempts: number;
  created_at: string;
  available_at: string;
  claimed_at: string | null;
  completed_at: string | null;
  failure_code: string | null;
  queue_wait_ms: number | null;
  processing_duration_ms: number | null;
}

export interface CallDetailResponse {
  call_id: string;
  agent_id: string | null;
  call_timestamp: string | null;
  submitted_at: string | null;
  metadata: Record<string, string | number | boolean | null>;
  is_demo: boolean;
  transcript_retained: boolean;
  conversation: ConversationMessage[];
  job: CallJobInfo | null;
  evaluations: HybridEvaluation[];
}

export interface InvariantStat {
  invariant_id: string;
  total: number;
  pass_count: number;
  fail_count: number;
  review_count: number;
  not_applicable_count: number;
  violation_count: number;
}

export interface ProcessingTrendBucket {
  bucket: string;
  total: number;
  pass: number;
  fail: number;
  review: number;
}

export interface LatencyTrendPoint {
  timestamp: string;
  call_id: string;
  queue_wait_ms: number | null;
  processing_duration_ms: number | null;
}

export interface RecentAuditItem {
  evaluation_id: string;
  call_id: string;
  agent_id: string | null;
  policy_version: string;
  final_status: CallStatus;
  risk_score: number;
  risk_priority: RiskPriority;
  violation_count: number;
  evaluation_timestamp: string;
  is_demo: boolean;
}

export interface AgentStat {
  agent_id: string;
  attributed: boolean;
  total_calls: number;
  audited_calls: number;
  pass_count: number;
  fail_count: number;
  review_count: number;
  compliance_rate: number | null;
  violation_count: number;
  critical_high_violations: number;
  avg_risk_score: number | null;
  last_activity_at: string | null;
}

export interface OverviewResponse {
  total_calls_received: number;
  calls_audited: number;
  pass_count: number;
  fail_count: number;
  review_count: number;
  compliance_rate: number | null;
  total_violations: number;
  critical_violations: number;
  high_violations: number;
  medium_violations: number;
  low_violations: number;
  critical_and_high_violations: number;
  severity_distribution: { severity: Severity; count: number }[];
  invariant_stats: InvariantStat[];
  processing_trends: ProcessingTrendBucket[];
  latency_trends: LatencyTrendPoint[];
  recent_audits: RecentAuditItem[];
  agent_stats: AgentStat[];
  has_demo_data: boolean;
}

export interface PolicyInvariant {
  invariant_id: string;
  name: string;
  description: string;
  severity: Severity;
  applicability: {
    mandatory: boolean;
    applies_when: string;
  };
  evaluation_method: string;
  enabled: boolean;
  version: string;
  parameters: { name: string; value: string | number | boolean | string[] | null }[];
}

export interface PolicyBundleItem {
  bundle_id: string;
  version: string;
  label: string;
  is_demonstration: boolean;
  enabled_invariants: string[];
  invariants: PolicyInvariant[];
  sha256: string;
}

export interface PoliciesResponse {
  active_policy_version: string;
  policies: PolicyBundleItem[];
}

export interface AuditHistoryItem {
  evaluation_id: string;
  call_id: string;
  agent_id: string | null;
  policy_version: string;
  policy_bundle_hash: string;
  evaluator_versions: string[];
  evaluation_timestamp: string;
  final_status: CallStatus;
  risk_score: number;
  risk_priority: RiskPriority;
  evaluation_complete: boolean;
  violation_count: number;
  severities: Severity[];
  is_demo: boolean;
}

export interface AuditsListResponse {
  items: AuditHistoryItem[];
  total: number;
  limit: number;
  offset: number;
  available_policy_versions: string[];
}

export interface LatencyStats {
  count: number;
  mean_ms: number | null;
  p50_ms: number | null;
  p95_ms: number | null;
  p99_ms: number | null;
}

export interface MonitoringResponse {
  throughput_calls_per_second: number | null;
  latency: {
    api_ingestion_ms: LatencyStats;
    queue_wait_ms: LatencyStats;
    audit_processing_ms: LatencyStats;
    end_to_end_ms: LatencyStats;
  };
  queue: {
    capacity: number;
    depth: number;
    delayed_jobs: number;
    processing_jobs: number;
    completed_total: number;
    failed_total: number;
    rejected_total: number;
    total_jobs: number;
  };
  workers: {
    running: boolean;
    configured_concurrency: number;
    observed_active_workers: number;
    active_leases: {
      worker_id: string;
      active_jobs: number;
      earliest_lease_expiry: string;
    }[];
    observation_note: string;
  };
  reliability: {
    failure_rate_percent: number | null;
    failed_total: number;
    retry_count: number;
    rejected_total: number;
  };
  system_resources: {
    memory_rss_bytes: number | null;
    cpu_percent: number | null;
    cpu_note: string;
  };
}

export interface CallSubmissionPayload {
  call_id: string;
  agent_id: string;
  timestamp: string;
  conversation: ConversationMessage[];
  metadata?: Record<string, string | number | boolean | null>;
}

export interface EnqueueResult {
  accepted: boolean;
  jobs: {
    job_id: string;
    call_id: string;
    status: ProcessingStatus;
    attempt: number;
    max_attempts: number;
    created_at: string;
    duplicate: boolean;
  }[];
  rejected_call_ids: string[];
}
