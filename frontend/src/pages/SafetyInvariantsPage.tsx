import { useCallback, useEffect, useState } from "react";
import { api, ApiError } from "../services/api";
import type { InvariantStat, PolicyBundleItem } from "../types/api";
import { SeverityBadge } from "../components/Badges";

export function SafetyInvariantsPage({ refreshTick }: { refreshTick: number }) {
  const [activePolicy, setActivePolicy] = useState<PolicyBundleItem | null>(null);
  const [statsById, setStatsById] = useState<Record<string, InvariantStat>>({});
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    setError(null);
    try {
      const [policiesRes, overviewRes] = await Promise.all([api.getPolicies(), api.getOverview()]);
      const active =
        policiesRes.policies.find((p) => p.version === policiesRes.active_policy_version) ??
        policiesRes.policies[0] ??
        null;
      setActivePolicy(active);
      const map: Record<string, InvariantStat> = {};
      for (const item of overviewRes.invariant_stats) {
        map[item.invariant_id] = item;
      }
      setStatsById(map);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to load safety invariants");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load, refreshTick]);

  if (loading && !activePolicy) {
    return (
      <div className="card">
        <div className="empty-state">
          <p>Loading configured safety invariants...</p>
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

      {activePolicy && (
        <div className="card">
          <div className="card-header">
            <div>
              <h2 className="card-title">
                Configured Safety Invariants ({activePolicy.invariants.length})
              </h2>
              <p className="card-subtitle">
                Active bundle: <code className="mono">{activePolicy.bundle_id}</code> · Version{" "}
                <code className="mono">{activePolicy.version}</code> — {activePolicy.label}
              </p>
            </div>
          </div>

          <div className="table-wrap">
            <table className="data-table">
              <thead>
                <tr>
                  <th>Invariant ID</th>
                  <th>Name &amp; Description</th>
                  <th>Severity</th>
                  <th>Enabled</th>
                  <th>Policy Version</th>
                  <th>Method</th>
                  <th>Evaluated</th>
                  <th>Violations</th>
                  <th>Reviews</th>
                </tr>
              </thead>
              <tbody>
                {activePolicy.invariants.map((inv) => {
                  const st = statsById[inv.invariant_id];
                  return (
                    <tr key={inv.invariant_id}>
                      <td className="mono" style={{ fontWeight: 600 }}>
                        {inv.invariant_id}
                      </td>
                      <td style={{ maxWidth: 360 }}>
                        <div style={{ fontWeight: 600 }}>{inv.name}</div>
                        <div style={{ fontSize: 12, color: "var(--text-secondary)", marginTop: 2 }}>
                          {inv.description}
                        </div>
                        <div style={{ fontSize: 11.5, color: "var(--text-muted)", marginTop: 4 }}>
                          Applies when: {inv.applicability.applies_when}
                        </div>
                      </td>
                      <td>
                        <SeverityBadge severity={inv.severity} />
                      </td>
                      <td>
                        <span className={`badge ${inv.enabled ? "badge-pass" : "badge-neutral"}`}>
                          {inv.enabled ? "ENABLED" : "DISABLED"}
                        </span>
                      </td>
                      <td className="mono">{inv.version}</td>
                      <td className="mono">{inv.evaluation_method}</td>
                      <td className="mono">{st ? st.total : 0}</td>
                      <td
                        className="mono"
                        style={{
                          fontWeight: 600,
                          color: st && st.violation_count > 0 ? "var(--status-fail-text)" : undefined,
                        }}
                      >
                        {st ? st.violation_count : 0}
                      </td>
                      <td className="mono">{st ? st.review_count : 0}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </>
  );
}
