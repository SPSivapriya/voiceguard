import { useCallback, useEffect, useState } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";
import { Plus, Search, UploadCloud } from "lucide-react";
import { api, ApiError } from "../services/api";
import type { CallsListResponse } from "../types/api";
import { DemoBadge, ProcessingBadge, SeverityBadge, StatusBadge } from "../components/Badges";
import { SubmitCallModal } from "../components/SubmitCallModal";
import { formatDateTime, formatMs } from "../utils/format";

const PAGE_SIZE = 20;

export function CallMonitoringPage({ refreshTick }: { refreshTick: number }) {
  const navigate = useNavigate();
  const [searchParams, setSearchParams] = useSearchParams();

  const [search, setSearch] = useState(searchParams.get("search") ?? "");
  const [status, setStatus] = useState(searchParams.get("status") ?? "");
  const [agentId, setAgentId] = useState(searchParams.get("agent_id") ?? "");
  const [severity, setSeverity] = useState(searchParams.get("severity") ?? "");
  const [date, setDate] = useState(searchParams.get("date") ?? "");
  const [offset, setOffset] = useState(0);

  const [data, setData] = useState<CallsListResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [submitOpen, setSubmitOpen] = useState(false);
  const [demoLoading, setDemoLoading] = useState(false);

  const load = useCallback(async () => {
    setError(null);
    setLoading(true);
    try {
      const response = await api.getCalls({
        limit: PAGE_SIZE,
        offset,
        status: status || undefined,
        agent_id: agentId || undefined,
        severity: severity || undefined,
        date: date || undefined,
        search: search || undefined,
      });
      setData(response);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to load calls");
    } finally {
      setLoading(false);
    }
  }, [offset, status, agentId, severity, date, search]);

  useEffect(() => {
    void load();
  }, [load, refreshTick]);

  const clearFilters = () => {
    setSearch("");
    setStatus("");
    setAgentId("");
    setSeverity("");
    setDate("");
    setOffset(0);
    setSearchParams({});
  };

  const handleLoadDemo = async () => {
    setDemoLoading(true);
    setError(null);
    try {
      await api.loadDemoSample();
      window.setTimeout(() => {
        void load();
      }, 600);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to load demo sample");
    } finally {
      setDemoLoading(false);
    }
  };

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
            <h2 className="card-title">Call Queue &amp; Audit Monitoring</h2>
            <p className="card-subtitle">
              Click any call row to inspect conversation transcript, invariant outcomes, and evidence.
            </p>
          </div>
          <div style={{ display: "flex", gap: 8 }}>
            <button type="button" className="btn btn-sm" onClick={handleLoadDemo} disabled={demoLoading}>
              <UploadCloud size={14} />
              <span>{demoLoading ? "Loading..." : "Load Demo Sample"}</span>
            </button>
            <button type="button" className="btn btn-sm btn-primary" onClick={() => setSubmitOpen(true)}>
              <Plus size={14} />
              <span>Submit Call</span>
            </button>
          </div>
        </div>

        <div className="filters-bar" style={{ marginBottom: 16 }}>
          <div style={{ position: "relative", flex: "1 1 220px" }}>
            <Search
              size={14}
              style={{
                position: "absolute",
                left: 10,
                top: "50%",
                transform: "translateY(-50%)",
                color: "var(--text-muted)",
              }}
            />
            <input
              className="input"
              style={{ width: "100%", paddingLeft: 30 }}
              placeholder="Search Call ID or Agent ID..."
              value={search}
              onChange={(e) => {
                setSearch(e.target.value);
                setOffset(0);
              }}
            />
          </div>

          <select
            className="select"
            aria-label="Filter by audit status"
            value={status}
            onChange={(e) => {
              setStatus(e.target.value);
              setOffset(0);
            }}
          >
            <option value="">All Audit Statuses</option>
            <option value="PASS">PASS</option>
            <option value="FAIL">FAIL</option>
            <option value="REVIEW">REVIEW</option>
          </select>

          <select
            className="select"
            aria-label="Filter by agent"
            value={agentId}
            onChange={(e) => {
              setAgentId(e.target.value);
              setOffset(0);
            }}
          >
            <option value="">All Agents</option>
            {data?.available_agents.map((ag) => (
              <option key={ag} value={ag}>
                {ag}
              </option>
            ))}
          </select>

          <select
            className="select"
            aria-label="Filter by violation severity"
            value={severity}
            onChange={(e) => {
              setSeverity(e.target.value);
              setOffset(0);
            }}
          >
            <option value="">All Severities</option>
            <option value="critical">Critical</option>
            <option value="high">High</option>
            <option value="medium">Medium</option>
            <option value="low">Low</option>
          </select>

          <input
            type="date"
            className="input"
            aria-label="Filter by date"
            value={date}
            onChange={(e) => {
              setDate(e.target.value);
              setOffset(0);
            }}
          />

          <button type="button" className="btn btn-sm" onClick={clearFilters}>
            Reset
          </button>
        </div>

        {loading && !data ? (
          <div className="empty-state">
            <p>Loading call records...</p>
          </div>
        ) : data && data.items.length === 0 ? (
          <div className="empty-state">
            <h3>No Matching Calls</h3>
            <p>
              No calls matched the selected filters, or the database has no ingested calls yet.
            </p>
          </div>
        ) : (
          data && (
            <>
              <div className="table-wrap">
                <table className="data-table">
                  <thead>
                    <tr>
                      <th>Call ID</th>
                      <th>Agent ID</th>
                      <th>Submission Time</th>
                      <th>Processing Status</th>
                      <th>Audit Status</th>
                      <th>Violations</th>
                      <th>Processing Duration</th>
                    </tr>
                  </thead>
                  <tbody>
                    {data.items.map((item) => (
                      <tr
                        key={item.call_id}
                        className="clickable"
                        onClick={() => navigate(`/calls/${encodeURIComponent(item.call_id)}`)}
                      >
                        <td className="mono">
                          {item.call_id} {item.is_demo && <DemoBadge />}
                        </td>
                        <td>{item.agent_id ?? "Unavailable"}</td>
                        <td>{formatDateTime(item.submitted_at)}</td>
                        <td>
                          <ProcessingBadge status={item.processing_status} />
                        </td>
                        <td>
                          <StatusBadge status={item.audit_status} />
                        </td>
                        <td>
                          {item.violation_count > 0 ? (
                            <span style={{ display: "inline-flex", alignItems: "center", gap: 6 }}>
                              <strong>{item.violation_count}</strong>
                              <SeverityBadge severity={item.highest_severity} />
                            </span>
                          ) : (
                            <span style={{ color: "var(--text-muted)" }}>0</span>
                          )}
                        </td>
                        <td className="mono">{formatMs(item.processing_duration_ms)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>

              <div className="pagination-bar">
                <span>
                  Showing {data.items.length === 0 ? 0 : offset + 1}–
                  {Math.min(offset + data.items.length, data.total)} of {data.total} calls
                </span>
                <div style={{ display: "flex", gap: 8 }}>
                  <button
                    type="button"
                    className="btn btn-sm"
                    disabled={offset === 0}
                    onClick={() => setOffset(Math.max(0, offset - PAGE_SIZE))}
                  >
                    Previous
                  </button>
                  <button
                    type="button"
                    className="btn btn-sm"
                    disabled={offset + PAGE_SIZE >= data.total}
                    onClick={() => setOffset(offset + PAGE_SIZE)}
                  >
                    Next
                  </button>
                </div>
              </div>
            </>
          )
        )}
      </div>

      <SubmitCallModal
        open={submitOpen}
        onClose={() => setSubmitOpen(false)}
        onSubmitted={() => {
          window.setTimeout(() => {
            void load();
          }, 500);
        }}
      />
    </>
  );
}
