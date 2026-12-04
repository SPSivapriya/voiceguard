import type { CallStatus, InvariantStatus, ProcessingStatus, RiskPriority, Severity } from "../types/api";

export function StatusBadge({ status }: { status: CallStatus | InvariantStatus | null | undefined }) {
  if (!status) {
    return <span className="badge badge-neutral">PENDING</span>;
  }
  const map: Record<string, string> = {
    PASS: "badge-pass",
    FAIL: "badge-fail",
    REVIEW: "badge-review",
    NOT_APPLICABLE: "badge-neutral",
  };
  return <span className={`badge ${map[status] ?? "badge-neutral"}`}>{status}</span>;
}

export function ProcessingBadge({ status }: { status: ProcessingStatus | string }) {
  const map: Record<string, string> = {
    completed: "badge-pass",
    processing: "badge-blue",
    pending: "badge-review",
    failed: "badge-fail",
    unknown: "badge-neutral",
  };
  return <span className={`badge ${map[status] ?? "badge-neutral"}`}>{status.toUpperCase()}</span>;
}

export function SeverityBadge({ severity }: { severity: Severity | string | null | undefined }) {
  if (!severity) return <span className="badge badge-neutral">NONE</span>;
  const lower = severity.toLowerCase();
  const cls =
    lower === "critical" || lower === "high"
      ? "badge-fail"
      : lower === "medium"
        ? "badge-review"
        : "badge-blue";
  return <span className={`badge ${cls}`}>{lower.toUpperCase()}</span>;
}

export function RiskBadge({
  score,
  priority,
}: {
  score: number | null | undefined;
  priority: RiskPriority | null | undefined;
}) {
  if (score === null || score === undefined || !priority) {
    return <span className="badge badge-neutral">—</span>;
  }
  const cls =
    priority === "critical" || priority === "high"
      ? "badge-fail"
      : priority === "medium"
        ? "badge-review"
        : "badge-pass";
  return (
    <span className={`badge ${cls}`}>
      {score} · {priority.toUpperCase()}
    </span>
  );
}

export function DemoBadge() {
  return <span className="badge badge-demo">DEMO DATA</span>;
}
