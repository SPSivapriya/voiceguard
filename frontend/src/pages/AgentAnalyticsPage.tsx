import { useCallback, useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { Users } from "lucide-react";
import { api, ApiError } from "../services/api";
import type { AgentStat } from "../types/api";
import { formatDateTime, formatPercent } from "../utils/format";

export function AgentAnalyticsPage({ refreshTick }: { refreshTick: number }) {
  const navigate = useNavigate();
  const [agents, setAgents] = useState<AgentStat[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    setError(null);
    try {
      const overview = await api.getOverview();
      setAgents(overview.agent_stats);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to load agent analytics");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load, refreshTick]);

  return (
    <>
      {error && (
        <div className="banner banner-error">
          <span>{error}</span>
        </div>
      )}

      <div className="card">
        <div className="card-header">
          <div>
            <h2 className="card-title">Agent Safety Analytics ({agents.length})</h2>
            <p className="card-subtitle">
              Per-agent audit breakdown computed from persisted evaluations. Click an agent to filter calls.
            </p>
          </div>
        </div>

        {loading && agents.length === 0 ? (
          <div className="empty-state">
            <p>Loading agent analytics...</p>
          </div>
        ) : agents.length === 0 ? (
          <div className="empty-state">
            <Users size={28} color="var(--text-muted)" />
            <h3>No Agent Data Available</h3>
            <p>Submit or load calls to populate per-agent compliance and violation metrics.</p>
          </div>
        ) : (
          <div className="table-wrap">
            <table className="data-table">
              <thead>
                <tr>
                  <th>Agent ID</th>
                  <th>Total Calls</th>
                  <th>Audited</th>
                  <th>PASS</th>
                  <th>FAIL</th>
                  <th>REVIEW</th>
                  <th>Compliance Rate</th>
                  <th>Violations (Crit/High)</th>
                  <th>Avg Risk Index</th>
                  <th>Last Activity</th>
                </tr>
              </thead>
              <tbody>
                {agents.map((ag) => (
                  <tr
                    key={ag.agent_id}
                    className={ag.attributed ? "clickable" : undefined}
                    onClick={() => {
                      if (ag.attributed) {
                        navigate(`/calls?agent_id=${encodeURIComponent(ag.agent_id)}`);
                      }
                    }}
                  >
                    <td className="mono" style={{ fontWeight: 600 }}>
                      {ag.attributed ? ag.agent_id : "Unattributed (legacy CLI)"}
                    </td>
                    <td>{ag.total_calls}</td>
                    <td>{ag.audited_calls}</td>
                    <td style={{ color: "var(--status-pass-text)", fontWeight: 600 }}>{ag.pass_count}</td>
                    <td style={{ color: "var(--status-fail-text)", fontWeight: 600 }}>{ag.fail_count}</td>
                    <td style={{ color: "var(--status-review-text)", fontWeight: 600 }}>{ag.review_count}</td>
                    <td>{formatPercent(ag.compliance_rate)}</td>
                    <td>
                      <strong>{ag.violation_count}</strong>{" "}
                      <span style={{ color: "var(--text-muted)" }}>({ag.critical_high_violations})</span>
                    </td>
                    <td className="mono">
                      {ag.avg_risk_score !== null ? ag.avg_risk_score.toFixed(1) : "Unavailable"}
                    </td>
                    <td>{formatDateTime(ag.last_activity_at)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </>
  );
}
