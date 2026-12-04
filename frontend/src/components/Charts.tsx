import type {
  InvariantStat,
  LatencyTrendPoint,
  ProcessingTrendBucket,
  Severity,
} from "../types/api";

const SEVERITY_COLORS: Record<Severity, string> = {
  critical: "#dc2626",
  high: "#ea580c",
  medium: "#d97706",
  low: "#2563eb",
};

export function ProcessingTrendsChart({ data }: { data: ProcessingTrendBucket[] }) {
  if (!data.length) {
    return <div className="empty-state"><p>No processing trend buckets recorded yet.</p></div>;
  }

  const width = 540;
  const height = 220;
  const pad = { top: 18, right: 16, bottom: 38, left: 38 };
  const plotW = width - pad.left - pad.right;
  const plotH = height - pad.top - pad.bottom;
  const maxVal = Math.max(1, ...data.map((d) => d.total));
  const barW = Math.min(44, (plotW / data.length) * 0.62);

  return (
    <svg viewBox={`0 0 ${width} ${height}`} style={{ width: "100%", height: "auto", display: "block" }}>
      {[0, 0.5, 1].map((ratio) => {
        const y = pad.top + plotH * (1 - ratio);
        const tick = Math.round(maxVal * ratio);
        return (
          <g key={ratio}>
            <line x1={pad.left} y1={y} x2={width - pad.right} y2={y} stroke="var(--border-subtle)" />
            <text x={pad.left - 8} y={y + 4} textAnchor="end" fontSize="10" fill="var(--text-muted)">
              {tick}
            </text>
          </g>
        );
      })}
      {data.map((item, idx) => {
        const cx = pad.left + ((idx + 0.5) * plotW) / data.length;
        const x = cx - barW / 2;
        const passH = (item.pass / maxVal) * plotH;
        const reviewH = (item.review / maxVal) * plotH;
        const failH = (item.fail / maxVal) * plotH;
        const yFail = pad.top + plotH - failH;
        const yReview = yFail - reviewH;
        const yPass = yReview - passH;
        const shortLabel = item.bucket.slice(5, 16).replace("T", " ");
        return (
          <g key={item.bucket}>
            <title>
              {`${item.bucket}: Total ${item.total} (PASS ${item.pass}, REVIEW ${item.review}, FAIL ${item.fail})`}
            </title>
            {failH > 0 && <rect x={x} y={yFail} width={barW} height={failH} fill="#dc2626" rx="2" />}
            {reviewH > 0 && <rect x={x} y={yReview} width={barW} height={reviewH} fill="#d97706" rx="2" />}
            {passH > 0 && <rect x={x} y={yPass} width={barW} height={passH} fill="#10b981" rx="2" />}
            <text x={cx} y={height - 12} textAnchor="middle" fontSize="10" fill="var(--text-muted)">
              {shortLabel}
            </text>
          </g>
        );
      })}
    </svg>
  );
}

export function SeverityDistributionChart({
  data,
}: {
  data: { severity: Severity; count: number }[];
}) {
  const total = data.reduce((sum, item) => sum + item.count, 0);
  if (total === 0) {
    return (
      <div className="empty-state">
        <p>No confirmed policy violations recorded in the current dataset.</p>
      </div>
    );
  }

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 14 }}>
      {data.map((item) => {
        const pct = total > 0 ? (item.count / total) * 100 : 0;
        return (
          <div key={item.severity} style={{ display: "flex", flexDirection: "column", gap: 5 }}>
            <div style={{ display: "flex", justifyContent: "space-between", fontSize: 12.5 }}>
              <span style={{ fontWeight: 600, textTransform: "uppercase", color: "var(--text-primary)" }}>
                {item.severity}
              </span>
              <span className="mono" style={{ color: "var(--text-secondary)" }}>
                {item.count} ({pct.toFixed(1)}%)
              </span>
            </div>
            <div
              style={{
                height: 10,
                background: "var(--bg-muted)",
                borderRadius: 999,
                overflow: "hidden",
              }}
            >
              <div
                style={{
                  width: `${pct}%`,
                  height: "100%",
                  background: SEVERITY_COLORS[item.severity],
                  borderRadius: 999,
                }}
              />
            </div>
          </div>
        );
      })}
    </div>
  );
}

export function InvariantStatsChart({ data }: { data: InvariantStat[] }) {
  if (!data.length) {
    return <div className="empty-state"><p>No invariant evaluation records found.</p></div>;
  }

  const width = 540;
  const height = 220;
  const pad = { top: 16, right: 16, bottom: 34, left: 36 };
  const plotW = width - pad.left - pad.right;
  const plotH = height - pad.top - pad.bottom;
  const maxVal = Math.max(
    1,
    ...data.map((d) => d.fail_count + d.review_count + d.pass_count)
  );
  const barW = Math.min(36, (plotW / data.length) * 0.6);

  return (
    <svg viewBox={`0 0 ${width} ${height}`} style={{ width: "100%", height: "auto", display: "block" }}>
      {[0, 0.5, 1].map((ratio) => {
        const y = pad.top + plotH * (1 - ratio);
        return (
          <g key={ratio}>
            <line x1={pad.left} y1={y} x2={width - pad.right} y2={y} stroke="var(--border-subtle)" />
            <text x={pad.left - 6} y={y + 4} textAnchor="end" fontSize="10" fill="var(--text-muted)">
              {Math.round(maxVal * ratio)}
            </text>
          </g>
        );
      })}
      {data.map((item, idx) => {
        const cx = pad.left + ((idx + 0.5) * plotW) / data.length;
        const x = cx - barW / 2;
        const failH = (item.fail_count / maxVal) * plotH;
        const reviewH = (item.review_count / maxVal) * plotH;
        const passH = (item.pass_count / maxVal) * plotH;
        const yFail = pad.top + plotH - failH;
        const yReview = yFail - reviewH;
        const yPass = yReview - passH;
        return (
          <g key={item.invariant_id}>
            <title>
              {`${item.invariant_id}: FAIL ${item.fail_count}, REVIEW ${item.review_count}, PASS ${item.pass_count}, N/A ${item.not_applicable_count}`}
            </title>
            {failH > 0 && <rect x={x} y={yFail} width={barW} height={failH} fill="#dc2626" rx="2" />}
            {reviewH > 0 && <rect x={x} y={yReview} width={barW} height={reviewH} fill="#d97706" rx="2" />}
            {passH > 0 && <rect x={x} y={yPass} width={barW} height={passH} fill="#10b981" rx="2" />}
            <text x={cx} y={height - 12} textAnchor="middle" fontSize="10" fill="var(--text-muted)">
              {item.invariant_id}
            </text>
          </g>
        );
      })}
    </svg>
  );
}

export function LatencyTrendsChart({ data }: { data: LatencyTrendPoint[] }) {
  const valid = data.filter((d) => d.processing_duration_ms !== null || d.queue_wait_ms !== null);
  if (!valid.length) {
    return (
      <div className="empty-state">
        <p>
          No queued worker latency samples yet. Latency trends populate as calls are processed
          through the API worker queue.
        </p>
      </div>
    );
  }

  const width = 540;
  const height = 220;
  const pad = { top: 18, right: 16, bottom: 34, left: 48 };
  const plotW = width - pad.left - pad.right;
  const plotH = height - pad.top - pad.bottom;
  const maxMs = Math.max(
    1,
    ...valid.map((d) => Math.max(d.processing_duration_ms ?? 0, d.queue_wait_ms ?? 0))
  );

  const toPoints = (getter: (d: LatencyTrendPoint) => number | null) =>
    valid
      .map((d, idx) => {
        const val = getter(d);
        if (val === null) return null;
        const x =
          valid.length === 1
            ? pad.left + plotW / 2
            : pad.left + (idx / (valid.length - 1)) * plotW;
        const y = pad.top + plotH - (val / maxMs) * plotH;
        return `${x.toFixed(1)},${y.toFixed(1)}`;
      })
      .filter((pt): pt is string => pt !== null)
      .join(" ");

  const procPoints = toPoints((d) => d.processing_duration_ms);
  const waitPoints = toPoints((d) => d.queue_wait_ms);

  return (
    <svg viewBox={`0 0 ${width} ${height}`} style={{ width: "100%", height: "auto", display: "block" }}>
      {[0, 0.5, 1].map((ratio) => {
        const y = pad.top + plotH * (1 - ratio);
        return (
          <g key={ratio}>
            <line x1={pad.left} y1={y} x2={width - pad.right} y2={y} stroke="var(--border-subtle)" />
            <text x={pad.left - 8} y={y + 4} textAnchor="end" fontSize="10" fill="var(--text-muted)">
              {`${(maxMs * ratio).toFixed(0)} ms`}
            </text>
          </g>
        );
      })}
      {waitPoints && (
        <polyline fill="none" stroke="#94a3b8" strokeWidth="2" points={waitPoints} />
      )}
      {procPoints && (
        <polyline fill="none" stroke="#2563eb" strokeWidth="2.4" points={procPoints} />
      )}
      {valid.map((d, idx) => {
        const x =
          valid.length === 1
            ? pad.left + plotW / 2
            : pad.left + (idx / (valid.length - 1)) * plotW;
        const yProc =
          d.processing_duration_ms !== null
            ? pad.top + plotH - (d.processing_duration_ms / maxMs) * plotH
            : null;
        return (
          yProc !== null && (
            <circle key={`${d.call_id}-${idx}`} cx={x} cy={yProc} r="3.5" fill="#2563eb">
              <title>
                {`${d.call_id}: processing ${d.processing_duration_ms ?? "n/a"} ms, wait ${d.queue_wait_ms ?? "n/a"} ms`}
              </title>
            </circle>
          )
        );
      })}
      <text x={pad.left} y={height - 10} fontSize="10.5" fill="var(--text-muted)">
        Blue: Audit processing ms · Gray: Queue wait ms ({valid.length} samples)
      </text>
    </svg>
  );
}
