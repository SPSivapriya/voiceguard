import { useCallback, useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { AlertTriangle } from "lucide-react";
import { api, ApiError } from "../services/api";
import type { CallDetailResponse, CallSummaryItem } from "../types/api";
import { DemoBadge, RiskBadge, SeverityBadge, StatusBadge } from "../components/Badges";
import { formatDateTime } from "../utils/format";

export function ViolationsPage({ refreshTick }: { refreshTick: number }) {
  const navigate = useNavigate();
  const [severity, setSeverity] = useState("");
  const [search, setSearch] = useState("");
  const [calls, setCalls] = useState<CallSummaryItem[]>([]);
  const [detailsByCall, setDetailsByCall] = useState<Record<string, CallDetailResponse>>({});
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    setError(null);
    setLoading(true);
    try {
      const response = await api.getCalls({
        status: "FAIL",
        severity: severity || undefined,
        search: search || undefined,
        limit: 100,
      });
      setCalls(response.items);
      const entries = await Promise.all(
        response.items.slice(0, 25).map(async (item) => {
          const detail = await api.getCallDetail(item.call_id);
          return [item.call_id, detail] as const;
        })
      );
      setDetailsByCall(Object.fromEntries(entries));
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to load violations");
    } finally {
      setLoading(false);
    }
  }, [severity, search]);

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
            <h2 className="card-title">Confirmed Safety Violations</h2>
            <p className="card-subtitle">
              Calls with confirmed deterministic invariant failures and supporting transcript evidence
            </p>
          </div>
        </div>

        <div className="filters-bar" style={{ marginBottom: 16 }}>
          <input
            className="input"
            style={{ flex: "1 1 240px" }}
            placeholder="Filter by Call ID or Agent ID..."
            value={search}
            onChange={(e) => setSearch(e.target.value)}
          />
          <select
            className="select"
            value={severity}
            onChange={(e) => setSeverity(e.target.value)}
          >
            <option value="">All Severities</option>
            <option value="critical">Critical</option>
            <option value="high">High</option>
            <option value="medium">Medium</option>
            <option value="low">Low</option>
          </select>
        </div>

        {loading && calls.length === 0 ? (
          <div className="empty-state">
            <p>Loading violation findings...</p>
          </div>
        ) : calls.length === 0 ? (
          <div className="empty-state">
            <AlertTriangle size={28} color="var(--text-muted)" />
            <h3>No Confirmed Violations</h3>
            <p>No audited calls currently have confirmed policy violations matching these filters.</p>
          </div>
        ) : (
          <div style={{ display: "flex", flexDirection: "column", gap: 12 }}>
            {calls.map((call) => {
              const detail = detailsByCall[call.call_id];
              const latestAudit = detail?.evaluations.at(-1)?.audit;
              return (
                <div
                  key={call.call_id}
                  style={{
                    border: "1px solid var(--border-subtle)",
                    borderLeft: "4px solid var(--sev-critical)",
                    borderRadius: 8,
                    padding: 16,
                    background: "var(--bg-subtle)",
                    cursor: "pointer",
                  }}
                  onClick={() => navigate(`/calls/${encodeURIComponent(call.call_id)}`)}
                >
                  <div
                    style={{
                      display: "flex",
                      justifyContent: "space-between",
                      alignItems: "center",
                      flexWrap: "wrap",
                      gap: 8,
                      marginBottom: 8,
                    }}
                  >
                    <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
                      <strong className="mono">{call.call_id}</strong>
                      {call.is_demo && <DemoBadge />}
                      <StatusBadge status={call.audit_status} />
                      <RiskBadge score={call.risk_score} priority={call.risk_priority} />
                    </div>
                    <span style={{ fontSize: 12, color: "var(--text-muted)" }}>
                      Agent: {call.agent_id ?? "Unavailable"} ·{" "}
                      {formatDateTime(call.evaluation_timestamp)}
                    </span>
                  </div>

                  {latestAudit?.violations.map((v, i) => (
                    <div
                      key={`${v.invariant_id}-${i}`}
                      style={{
                        background: "var(--bg-surface)",
                        border: "1px solid var(--border-subtle)",
                        borderRadius: 6,
                        padding: "10px 12px",
                        marginTop: 8,
                      }}
                    >
                      <div style={{ display: "flex", alignItems: "center", gap: 8, marginBottom: 4 }}>
                        <code className="mono" style={{ fontWeight: 600 }}>
                          {v.invariant_id}
                        </code>
                        <SeverityBadge severity={v.severity} />
                        <span style={{ fontSize: 12.5 }}>{v.explanation}</span>
                      </div>
                      {v.evidence.map((ev, eIdx) => (
                        <div key={eIdx} className="mono" style={{ fontSize: 12, color: "var(--text-secondary)" }}>
                          {ev.message_id}[{ev.start_offset}:{ev.end_offset}]: "{ev.excerpt}"
                        </div>
                      ))}
                    </div>
                  ))}
                </div>
              );
            })}
          </div>
        )}
      </div>
    </>
  );
}
