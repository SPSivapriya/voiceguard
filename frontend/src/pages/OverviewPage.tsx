import { useCallback, useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { Database, Plus, ShieldAlert, UploadCloud } from "lucide-react";
import { api, ApiError } from "../services/api";
import type { OverviewResponse } from "../types/api";
import { DemoBadge, RiskBadge, StatusBadge } from "../components/Badges";
import {
  InvariantStatsChart,
  LatencyTrendsChart,
  ProcessingTrendsChart,
  SeverityDistributionChart,
} from "../components/Charts";
import { SubmitCallModal } from "../components/SubmitCallModal";
import { formatDateTime, formatPercent } from "../utils/format";

export function OverviewPage({ refreshTick }: { refreshTick: number }) {
  const navigate = useNavigate();
  const [data, setData] = useState<OverviewResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [demoLoading, setDemoLoading] = useState(false);
  const [actionMsg, setActionMsg] = useState<string | null>(null);
  const [submitOpen, setSubmitOpen] = useState(false);

  const load = useCallback(async () => {
    setError(null);
    try {
      const overview = await api.getOverview();
      setData(overview);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to load overview metrics");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load, refreshTick]);

  const handleLoadDemo = async () => {
    setDemoLoading(true);
    setActionMsg(null);
    setError(null);
    try {
      const result = await api.loadDemoSample();
      setActionMsg(
        `DEMO DATA: Enqueued ${result.jobs.length} synthetic sample calls from data/sample/phase5_calls.jsonl.`
      );
      window.setTimeout(() => {
        void load();
      }, 600);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to load demo sample");
    } finally {
      setDemoLoading(false);
    }
  };

  if (loading && !data) {
    return (
      <div className="card">
        <div className="empty-state">
          <p>Loading safety overview metrics...</p>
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

      {actionMsg && (
        <div className="banner banner-info">
          <span>{actionMsg}</span>
        </div>
      )}

      {data?.has_demo_data && (
        <div className="banner banner-warning">
          <span>
            <DemoBadge /> Persisted records include synthetic demonstration calls from{" "}
            <code>data/sample/phase5_calls.jsonl</code>. They do not represent production traffic.
          </span>
        </div>
      )}

      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: 10 }}>
        <div style={{ fontSize: 13, color: "var(--text-muted)" }}>
          All figures are computed directly from persisted SQLite evaluation and queue records.
        </div>
        <div style={{ display: "flex", gap: 10 }}>
          <button type="button" className="btn" onClick={handleLoadDemo} disabled={demoLoading}>
            <UploadCloud size={15} />
            <span>{demoLoading ? "Loading Demo Calls..." : "Load Demo Sample (DEMO DATA)"}</span>
          </button>
          <button type="button" className="btn btn-primary" onClick={() => setSubmitOpen(true)}>
            <Plus size={15} />
            <span>Submit Call</span>
          </button>
        </div>
      </div>

      {data && data.total_calls_received === 0 ? (
        <div className="card">
          <div className="empty-state">
            <Database size={32} color="var(--accent-blue)" />
            <h3>No Call Audits Recorded Yet</h3>
            <p>
              The database currently contains zero submitted or audited calls. Submit a call
              through <code>POST /api/v1/calls</code> or load the curated synthetic demonstration
              calls to verify the safety pipeline.
            </p>
            <div style={{ display: "flex", gap: 10, marginTop: 8 }}>
              <button
                type="button"
                className="btn btn-primary"
                onClick={handleLoadDemo}
                disabled={demoLoading}
              >
                <UploadCloud size={15} />
                <span>{demoLoading ? "Loading..." : "Load Demo Sample Calls (DEMO DATA)"}</span>
              </button>
              <button type="button" className="btn" onClick={() => setSubmitOpen(true)}>
                <Plus size={15} />
                <span>Submit Custom Call</span>
              </button>
            </div>
          </div>
        </div>
      ) : (
        data && (
          <>
            <section className="kpi-grid" aria-label="Overview metrics">
              <div className="kpi-card">
                <div className="kpi-label">Total Calls Received</div>
                <div className="kpi-value">{data.total_calls_received}</div>
                <div className="kpi-meta">Unique calls in queue &amp; audit store</div>
              </div>
              <div className="kpi-card">
                <div className="kpi-label">Successfully Audited</div>
                <div className="kpi-value">{data.calls_audited}</div>
                <div className="kpi-meta">Completed immutable evaluations</div>
              </div>
              <div className="kpi-card">
                <div className="kpi-label">PASS Count</div>
                <div className="kpi-value" style={{ color: "var(--status-pass-text)" }}>
                  {data.pass_count}
                </div>
                <div className="kpi-meta">Verified compliant calls</div>
              </div>
              <div className="kpi-card">
                <div className="kpi-label">FAIL Count</div>
                <div className="kpi-value" style={{ color: "var(--status-fail-text)" }}>
                  {data.fail_count}
                </div>
                <div className="kpi-meta">Confirmed policy violations</div>
              </div>
              <div className="kpi-card">
                <div className="kpi-label">REVIEW Count</div>
                <div className="kpi-value" style={{ color: "var(--status-review-text)" }}>
                  {data.review_count}
                </div>
                <div className="kpi-meta">Unresolved or fail-closed checks</div>
              </div>
              <div className="kpi-card">
                <div className="kpi-label">Compliance Rate</div>
                <div className="kpi-value">{formatPercent(data.compliance_rate)}</div>
                <div className="kpi-meta">PASS / audited calls</div>
              </div>
              <div className="kpi-card">
                <div className="kpi-label">Total Violations</div>
                <div className="kpi-value">{data.total_violations}</div>
                <div className="kpi-meta">Confirmed findings across evaluations</div>
              </div>
              <div className="kpi-card">
                <div className="kpi-label">
                  <span>Critical &amp; High Violations</span>
                  <ShieldAlert size={14} color="var(--sev-critical)" />
                </div>
                <div className="kpi-value" style={{ color: "var(--sev-critical)" }}>
                  {data.critical_and_high_violations}
                </div>
                <div className="kpi-meta">
                  Critical: {data.critical_violations} · High: {data.high_violations}
                </div>
              </div>
            </section>

            <section className="charts-grid">
              <div className="card">
                <div className="card-header">
                  <div>
                    <h2 className="card-title">Call Processing Trends</h2>
                    <p className="card-subtitle">Audited call decisions grouped by UTC hour</p>
                  </div>
                </div>
                <ProcessingTrendsChart data={data.processing_trends} />
              </div>

              <div className="card">
                <div className="card-header">
                  <div>
                    <h2 className="card-title">Violation Severity Distribution</h2>
                    <p className="card-subtitle">Confirmed findings by policy severity tier</p>
                  </div>
                </div>
                <SeverityDistributionChart data={data.severity_distribution} />
              </div>

              <div className="card">
                <div className="card-header">
                  <div>
                    <h2 className="card-title">Invariant-wise Evaluation Outcomes</h2>
                    <p className="card-subtitle">
                      FAIL (red), REVIEW (amber), PASS (green) across INV-01 to INV-08
                    </p>
                  </div>
                </div>
                <InvariantStatsChart data={data.invariant_stats} />
              </div>

              <div className="card">
                <div className="card-header">
                  <div>
                    <h2 className="card-title">Processing Latency Trends</h2>
                    <p className="card-subtitle">Recent completed queue jobs (ms)</p>
                  </div>
                </div>
                <LatencyTrendsChart data={data.latency_trends} />
              </div>
            </section>

            <section className="card">
              <div className="card-header">
                <div>
                  <h2 className="card-title">Recent Audit Activity</h2>
                  <p className="card-subtitle">
                    Click any evaluation to open full transcript and evidence inspection
                  </p>
                </div>
                <button type="button" className="btn btn-sm" onClick={() => navigate("/calls")}>
                  View All Calls
                </button>
              </div>
              <div className="table-wrap">
                <table className="data-table">
                  <thead>
                    <tr>
                      <th>Call ID</th>
                      <th>Agent ID</th>
                      <th>Decision</th>
                      <th>Risk Index</th>
                      <th>Violations</th>
                      <th>Policy</th>
                      <th>Evaluated At</th>
                    </tr>
                  </thead>
                  <tbody>
                    {data.recent_audits.map((row) => (
                      <tr
                        key={row.evaluation_id}
                        className="clickable"
                        onClick={() => navigate(`/calls/${encodeURIComponent(row.call_id)}`)}
                      >
                        <td className="mono">
                          {row.call_id} {row.is_demo && <DemoBadge />}
                        </td>
                        <td>{row.agent_id ?? "Unavailable"}</td>
                        <td>
                          <StatusBadge status={row.final_status} />
                        </td>
                        <td>
                          <RiskBadge score={row.risk_score} priority={row.risk_priority} />
                        </td>
                        <td>{row.violation_count}</td>
                        <td className="mono">{row.policy_version}</td>
                        <td>{formatDateTime(row.evaluation_timestamp)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </section>
          </>
        )
      )}

      <SubmitCallModal
        open={submitOpen}
        onClose={() => setSubmitOpen(false)}
        onSubmitted={(callId) => {
          setActionMsg(`Call "${callId}" submitted to worker queue.`);
          window.setTimeout(() => {
            void load();
          }, 500);
        }}
      />
    </>
  );
}
