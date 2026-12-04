import { useCallback, useEffect, useState } from "react";
import { Activity, Cpu, HardDrive, Server } from "lucide-react";
import { api, ApiError } from "../services/api";
import type { LatencyStats, MonitoringResponse } from "../types/api";
import { formatBytes, formatDateTime, formatMs, formatPercent } from "../utils/format";

function LatencyRow({ label, stats }: { label: string; stats: LatencyStats }) {
  return (
    <tr>
      <td style={{ fontWeight: 600 }}>{label}</td>
      <td className="mono">{stats.count}</td>
      <td className="mono">{formatMs(stats.mean_ms)}</td>
      <td className="mono">{formatMs(stats.p50_ms)}</td>
      <td className="mono">{formatMs(stats.p95_ms)}</td>
      <td className="mono">{formatMs(stats.p99_ms)}</td>
    </tr>
  );
}

export function PerformanceMonitoringPage({ refreshTick }: { refreshTick: number }) {
  const [data, setData] = useState<MonitoringResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    setError(null);
    try {
      const monitoring = await api.getMonitoring();
      setData(monitoring);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to load monitoring metrics");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load, refreshTick]);

  if (loading && !data) {
    return (
      <div className="card">
        <div className="empty-state">
          <p>Loading queue and worker performance metrics...</p>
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

      {data && (
        <>
          <section className="kpi-grid">
            <div className="kpi-card">
              <div className="kpi-label">
                <span>Observed Throughput</span>
                <Activity size={14} color="var(--accent-blue)" />
              </div>
              <div className="kpi-value">
                {data.throughput_calls_per_second !== null
                  ? `${data.throughput_calls_per_second.toFixed(2)} /s`
                  : "Unavailable"}
              </div>
              <div className="kpi-meta">
                Requires ≥ 2 completed queued jobs ({data.queue.completed_total} completed)
              </div>
            </div>

            <div className="kpi-card">
              <div className="kpi-label">
                <span>Queue Depth</span>
                <Server size={14} color="var(--accent-blue)" />
              </div>
              <div className="kpi-value">
                {data.queue.depth} / {data.queue.capacity}
              </div>
              <div className="kpi-meta">
                Processing: {data.queue.processing_jobs} · Delayed: {data.queue.delayed_jobs}
              </div>
            </div>

            <div className="kpi-card">
              <div className="kpi-label">Failure Rate &amp; Retries</div>
              <div className="kpi-value">{formatPercent(data.reliability.failure_rate_percent)}</div>
              <div className="kpi-meta">
                Failed: {data.reliability.failed_total} · Retries: {data.reliability.retry_count} ·
                Rejected: {data.reliability.rejected_total}
              </div>
            </div>

            <div className="kpi-card">
              <div className="kpi-label">
                <span>Process Resources</span>
                <HardDrive size={14} color="var(--accent-blue)" />
              </div>
              <div className="kpi-value">{formatBytes(data.system_resources.memory_rss_bytes)}</div>
              <div className="kpi-meta" style={{ display: "flex", alignItems: "center", gap: 4 }}>
                <Cpu size={12} />
                <span>
                  CPU:{" "}
                  {data.system_resources.cpu_percent !== null
                    ? formatPercent(data.system_resources.cpu_percent)
                    : "Unavailable"}
                </span>
              </div>
            </div>
          </section>

          <section className="card">
            <div className="card-header">
              <div>
                <h2 className="card-title">Latency Percentiles (P50 / P95 / P99)</h2>
                <p className="card-subtitle">
                  Nearest-rank percentiles from persisted SQLite queue timings. Missing sample sets
                  explicitly show Unavailable rather than 0 ms.
                </p>
              </div>
            </div>
            <div className="table-wrap">
              <table className="data-table">
                <thead>
                  <tr>
                    <th>Stage</th>
                    <th>Samples</th>
                    <th>Mean</th>
                    <th>P50</th>
                    <th>P95</th>
                    <th>P99</th>
                  </tr>
                </thead>
                <tbody>
                  <LatencyRow label="API Ingestion" stats={data.latency.api_ingestion_ms} />
                  <LatencyRow label="Queue Wait" stats={data.latency.queue_wait_ms} />
                  <LatencyRow label="Audit Processing" stats={data.latency.audit_processing_ms} />
                  <LatencyRow label="End-to-End" stats={data.latency.end_to_end_ms} />
                </tbody>
              </table>
            </div>
          </section>

          <section className="card">
            <div className="card-header">
              <div>
                <h2 className="card-title">Worker Pool &amp; Active Leases</h2>
                <p className="card-subtitle">{data.workers.observation_note}</p>
              </div>
              <span className={`badge ${data.workers.running ? "badge-pass" : "badge-fail"}`}>
                {data.workers.running ? "WORKERS RUNNING" : "WORKERS STOPPED"} ·{" "}
                {data.workers.configured_concurrency} configured
              </span>
            </div>

            {data.workers.active_leases.length === 0 ? (
              <div style={{ fontSize: 13, color: "var(--text-muted)" }}>
                Active leased workers: <strong>0</strong> (workers are idle; no unexpired job leases).
              </div>
            ) : (
              <div className="table-wrap">
                <table className="data-table">
                  <thead>
                    <tr>
                      <th>Worker ID</th>
                      <th>Active Jobs</th>
                      <th>Earliest Lease Expiry</th>
                    </tr>
                  </thead>
                  <tbody>
                    {data.workers.active_leases.map((lease) => (
                      <tr key={lease.worker_id}>
                        <td className="mono">{lease.worker_id}</td>
                        <td>{lease.active_jobs}</td>
                        <td>{formatDateTime(lease.earliest_lease_expiry)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </section>

          <div className="banner banner-info">
            <span>{data.system_resources.cpu_note}</span>
          </div>
        </>
      )}
    </>
  );
}
