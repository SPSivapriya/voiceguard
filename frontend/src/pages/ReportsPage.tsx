import { useCallback, useEffect, useState } from "react";
import { Download, FileBarChart2 } from "lucide-react";
import { api, ApiError } from "../services/api";
import type {
  AuditsListResponse,
  MonitoringResponse,
  OverviewResponse,
  PoliciesResponse,
} from "../types/api";
import { DemoBadge } from "../components/Badges";
import { formatDateTime, formatPercent } from "../utils/format";

function downloadText(filename: string, content: string, mime: string) {
  const blob = new Blob([content], { type: mime });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  a.click();
  URL.revokeObjectURL(url);
}

export function ReportsPage({ refreshTick }: { refreshTick: number }) {
  const [overview, setOverview] = useState<OverviewResponse | null>(null);
  const [audits, setAudits] = useState<AuditsListResponse | null>(null);
  const [policies, setPolicies] = useState<PoliciesResponse | null>(null);
  const [monitoring, setMonitoring] = useState<MonitoringResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    setError(null);
    try {
      const [ov, au, po, mo] = await Promise.all([
        api.getOverview(),
        api.getAudits({ limit: 200, offset: 0 }),
        api.getPolicies(),
        api.getMonitoring(),
      ]);
      setOverview(ov);
      setAudits(au);
      setPolicies(po);
      setMonitoring(mo);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to load report data");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load, refreshTick]);

  const handleExportJson = () => {
    if (!overview || !audits || !policies || !monitoring) return;
    const payload = {
      generated_at: new Date().toISOString(),
      active_policy_version: policies.active_policy_version,
      includes_demo_data: overview.has_demo_data,
      summary: {
        total_calls_received: overview.total_calls_received,
        calls_audited: overview.calls_audited,
        pass_count: overview.pass_count,
        fail_count: overview.fail_count,
        review_count: overview.review_count,
        compliance_rate_percent: overview.compliance_rate,
        total_violations: overview.total_violations,
        critical_and_high_violations: overview.critical_and_high_violations,
      },
      invariant_stats: overview.invariant_stats,
      monitoring_snapshot: monitoring,
      evaluations: audits.items,
    };
    downloadText(
      `voiceguard-audit-report-${new Date().toISOString().slice(0, 10)}.json`,
      JSON.stringify(payload, null, 2),
      "application/json"
    );
  };

  const handleExportCsv = () => {
    if (!audits) return;
    const header = [
      "evaluation_id",
      "call_id",
      "agent_id",
      "policy_version",
      "evaluator_versions",
      "final_status",
      "risk_score",
      "risk_priority",
      "violation_count",
      "evaluation_timestamp",
      "is_demo",
    ].join(",");
    const rows = audits.items.map((item) =>
      [
        item.evaluation_id,
        item.call_id,
        item.agent_id ?? "",
        item.policy_version,
        `"${item.evaluator_versions.join(";")}"`,
        item.final_status,
        item.risk_score,
        item.risk_priority,
        item.violation_count,
        item.evaluation_timestamp,
        item.is_demo,
      ].join(",")
    );
    downloadText(
      `voiceguard-evaluations-${new Date().toISOString().slice(0, 10)}.csv`,
      [header, ...rows].join("\n"),
      "text/csv"
    );
  };

  if (loading && !overview) {
    return (
      <div className="card">
        <div className="empty-state">
          <p>Preparing compliance summary report...</p>
        </div>
      </div>
    );
  }

  return (
    <>
      {error && (
        <div className="banner banner-error">
          <span>{error}</span>
        </div>
      )}

      {overview && (
        <div className="card">
          <div className="card-header">
            <div>
              <h2 className="card-title">
                Safety Compliance Report {overview.has_demo_data && <DemoBadge />}
              </h2>
              <p className="card-subtitle">
                Assembled live from persisted SQLite evaluation records and active policy metadata
              </p>
            </div>
            <div style={{ display: "flex", gap: 8 }}>
              <button
                type="button"
                className="btn btn-sm"
                onClick={handleExportCsv}
                disabled={!audits?.items.length}
              >
                <Download size={14} />
                <span>Export CSV</span>
              </button>
              <button
                type="button"
                className="btn btn-sm btn-primary"
                onClick={handleExportJson}
                disabled={overview.calls_audited === 0}
              >
                <Download size={14} />
                <span>Export JSON Report</span>
              </button>
            </div>
          </div>

          {overview.calls_audited === 0 ? (
            <div className="empty-state">
              <FileBarChart2 size={28} color="var(--text-muted)" />
              <h3>No Audited Evaluations to Report</h3>
              <p>Run or submit calls first to generate downloadable compliance reports.</p>
            </div>
          ) : (
            <div className="grid-3" style={{ fontSize: 13 }}>
              <div style={{ padding: 14, background: "var(--bg-subtle)", borderRadius: 8 }}>
                <div style={{ color: "var(--text-muted)", marginBottom: 6 }}>Audit Totals</div>
                <div>Calls Received: <strong>{overview.total_calls_received}</strong></div>
                <div>Evaluations Completed: <strong>{overview.calls_audited}</strong></div>
                <div>Compliance Rate: <strong>{formatPercent(overview.compliance_rate)}</strong></div>
              </div>
              <div style={{ padding: 14, background: "var(--bg-subtle)", borderRadius: 8 }}>
                <div style={{ color: "var(--text-muted)", marginBottom: 6 }}>Decision Breakdown</div>
                <div>PASS: <strong>{overview.pass_count}</strong></div>
                <div>FAIL: <strong>{overview.fail_count}</strong></div>
                <div>REVIEW: <strong>{overview.review_count}</strong></div>
              </div>
              <div style={{ padding: 14, background: "var(--bg-subtle)", borderRadius: 8 }}>
                <div style={{ color: "var(--text-muted)", marginBottom: 6 }}>Policy &amp; Violations</div>
                <div>Active Policy: <code className="mono">{policies?.active_policy_version}</code></div>
                <div>Total Violations: <strong>{overview.total_violations}</strong></div>
                <div>Latest Audit: {formatDateTime(audits?.items[0]?.evaluation_timestamp)}</div>
              </div>
            </div>
          )}
        </div>
      )}
    </>
  );
}
