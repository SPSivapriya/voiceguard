import { useCallback, useEffect, useState } from "react";
import { Lock, ShieldCheck } from "lucide-react";
import { api, ApiError } from "../services/api";
import type { PoliciesResponse } from "../types/api";
import { DemoBadge, SeverityBadge } from "../components/Badges";

export function PolicyManagementPage({ refreshTick }: { refreshTick: number }) {
  const [data, setData] = useState<PoliciesResponse | null>(null);
  const [selectedVersion, setSelectedVersion] = useState<string>("");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    setError(null);
    try {
      const res = await api.getPolicies();
      setData(res);
      setSelectedVersion((prev) => prev || res.active_policy_version);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to load policies");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load, refreshTick]);

  const selectedPolicy =
    data?.policies.find((p) => p.version === selectedVersion) ?? data?.policies[0] ?? null;

  return (
    <>
      {error && (
        <div className="banner banner-error">
          <span>{error}</span>
        </div>
      )}

      <div className="banner banner-info">
        <span style={{ display: "inline-flex", alignItems: "center", gap: 8 }}>
          <Lock size={15} />
          <span>
            Policy bundles are immutable, SHA-256 verified JSON artifacts served read-only via{" "}
            <code>GET /api/v1/policies</code>. The backend does not expose policy mutation endpoints.
          </span>
        </span>
      </div>

      {loading && !data ? (
        <div className="card">
          <div className="empty-state">
            <p>Loading policy bundles...</p>
          </div>
        </div>
      ) : (
        data && (
          <>
            <div className="card">
              <div className="card-header">
                <div>
                  <h2 className="card-title">Registered Policy Bundles ({data.policies.length})</h2>
                  <p className="card-subtitle">
                    Active runtime bundle: <code className="mono">{data.active_policy_version}</code>
                  </p>
                </div>
              </div>
              <div className="table-wrap">
                <table className="data-table">
                  <thead>
                    <tr>
                      <th>Bundle ID</th>
                      <th>Version</th>
                      <th>Type</th>
                      <th>Enabled Invariants</th>
                      <th>SHA-256 Digest</th>
                      <th>Inspect</th>
                    </tr>
                  </thead>
                  <tbody>
                    {data.policies.map((policy) => {
                      const isActive = policy.version === data.active_policy_version;
                      return (
                        <tr key={`${policy.bundle_id}-${policy.version}`}>
                          <td className="mono">{policy.bundle_id}</td>
                          <td className="mono" style={{ fontWeight: 600 }}>
                            {policy.version}{" "}
                            {isActive && <span className="badge badge-pass">ACTIVE</span>}
                          </td>
                          <td>
                            {policy.is_demonstration ? (
                              <DemoBadge />
                            ) : (
                              <span className="badge badge-blue">CONFIGURED</span>
                            )}
                          </td>
                          <td className="mono">{policy.enabled_invariants.join(", ")}</td>
                          <td className="mono" style={{ fontSize: 11.5 }}>
                            {policy.sha256.slice(0, 20)}...
                          </td>
                          <td>
                            <button
                              type="button"
                              className={`btn btn-sm ${
                                selectedPolicy?.version === policy.version ? "btn-primary" : ""
                              }`}
                              onClick={() => setSelectedVersion(policy.version)}
                            >
                              <ShieldCheck size={13} />
                              <span>Inspect</span>
                            </button>
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            </div>

            {selectedPolicy && (
              <div className="card">
                <div className="card-header">
                  <div>
                    <h2 className="card-title">
                      Policy Bundle: <span className="mono">{selectedPolicy.version}</span>
                    </h2>
                    <p className="card-subtitle">
                      {selectedPolicy.label} · SHA-256:{" "}
                      <code className="mono">{selectedPolicy.sha256}</code>
                    </p>
                  </div>
                </div>
                <div className="table-wrap">
                  <table className="data-table">
                    <thead>
                      <tr>
                        <th>Invariant</th>
                        <th>Name</th>
                        <th>Severity</th>
                        <th>Mandatory</th>
                        <th>Enabled</th>
                        <th>Parameters</th>
                      </tr>
                    </thead>
                    <tbody>
                      {selectedPolicy.invariants.map((inv) => (
                        <tr key={inv.invariant_id}>
                          <td className="mono" style={{ fontWeight: 600 }}>
                            {inv.invariant_id}
                          </td>
                          <td>{inv.name}</td>
                          <td>
                            <SeverityBadge severity={inv.severity} />
                          </td>
                          <td>{inv.applicability.mandatory ? "Yes" : "No"}</td>
                          <td>{inv.enabled ? "Yes" : "No"}</td>
                          <td className="mono" style={{ fontSize: 11.5 }}>
                            {inv.parameters.map((p) => p.name).join(", ") || "—"}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </div>
            )}
          </>
        )
      )}
    </>
  );
}
