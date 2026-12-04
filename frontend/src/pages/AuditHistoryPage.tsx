import { useCallback, useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { History, Search } from "lucide-react";
import { api, ApiError } from "../services/api";
import type { AuditsListResponse } from "../types/api";
import { DemoBadge, RiskBadge, StatusBadge } from "../components/Badges";
import { formatDateTime } from "../utils/format";

const PAGE_SIZE = 20;

export function AuditHistoryPage({ refreshTick }: { refreshTick: number }) {
  const navigate = useNavigate();
  const [search, setSearch] = useState("");
  const [status, setStatus] = useState("");
  const [policyVersion, setPolicyVersion] = useState("");
  const [offset, setOffset] = useState(0);
  const [data, setData] = useState<AuditsListResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    setError(null);
    setLoading(true);
    try {
      const res = await api.getAudits({
        limit: PAGE_SIZE,
        offset,
        status: status || undefined,
        policy_version: policyVersion || undefined,
        search: search || undefined,
      });
      setData(res);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to load audit history");
    } finally {
      setLoading(false);
    }
  }, [offset, status, policyVersion, search]);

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
            <h2 className="card-title">Immutable Evaluation History</h2>
            <p className="card-subtitle">
              Append-only evaluation runs persisted in SQLite WAL. Click any row to inspect the full audit.
            </p>
          </div>
        </div>

        <div className="filters-bar" style={{ marginBottom: 16 }}>
          <div style={{ position: "relative", flex: "1 1 240px" }}>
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
              placeholder="Search Evaluation ID, Call ID, or Agent ID..."
              value={search}
              onChange={(e) => {
                setSearch(e.target.value);
                setOffset(0);
              }}
            />
          </div>

          <select
            className="select"
            value={status}
            onChange={(e) => {
              setStatus(e.target.value);
              setOffset(0);
            }}
          >
            <option value="">All Decisions</option>
            <option value="PASS">PASS</option>
            <option value="FAIL">FAIL</option>
            <option value="REVIEW">REVIEW</option>
          </select>

          <select
            className="select"
            value={policyVersion}
            onChange={(e) => {
              setPolicyVersion(e.target.value);
              setOffset(0);
            }}
          >
            <option value="">All Policy Versions</option>
            {data?.available_policy_versions.map((ver) => (
              <option key={ver} value={ver}>
                {ver}
              </option>
            ))}
          </select>
        </div>

        {loading && !data ? (
          <div className="empty-state">
            <p>Loading audit history...</p>
          </div>
        ) : data && data.items.length === 0 ? (
          <div className="empty-state">
            <History size={28} color="var(--text-muted)" />
            <h3>No Evaluation Records Found</h3>
            <p>No immutable audit runs exist yet or match your current filters.</p>
          </div>
        ) : (
          data && (
            <>
              <div className="table-wrap">
                <table className="data-table">
                  <thead>
                    <tr>
                      <th>Evaluation ID</th>
                      <th>Call ID</th>
                      <th>Policy Version</th>
                      <th>Evaluator Version</th>
                      <th>Evaluation Timestamp</th>
                      <th>Final Decision</th>
                      <th>Risk Index</th>
                    </tr>
                  </thead>
                  <tbody>
                    {data.items.map((item) => (
                      <tr
                        key={item.evaluation_id}
                        className="clickable"
                        onClick={() =>
                          navigate(
                            `/calls/${encodeURIComponent(item.call_id)}?evaluationId=${encodeURIComponent(item.evaluation_id)}`
                          )
                        }
                      >
                        <td className="mono">{item.evaluation_id}</td>
                        <td className="mono">
                          {item.call_id} {item.is_demo && <DemoBadge />}
                        </td>
                        <td className="mono">{item.policy_version}</td>
                        <td className="mono">{item.evaluator_versions.join(", ") || "—"}</td>
                        <td>{formatDateTime(item.evaluation_timestamp)}</td>
                        <td>
                          <StatusBadge status={item.final_status} />
                        </td>
                        <td>
                          <RiskBadge score={item.risk_score} priority={item.risk_priority} />
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>

              <div className="pagination-bar">
                <span>
                  Showing {data.items.length === 0 ? 0 : offset + 1}–
                  {Math.min(offset + data.items.length, data.total)} of {data.total} evaluations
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
    </>
  );
}
