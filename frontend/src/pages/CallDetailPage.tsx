import { useCallback, useEffect, useMemo, useState } from "react";
import { Link, useParams, useSearchParams } from "react-router-dom";
import { ArrowLeft, AlertTriangle, CheckCircle2, Clock, Shield } from "lucide-react";
import { api, ApiError } from "../services/api";
import type { CallDetailResponse, EvidenceReference } from "../types/api";
import {
  DemoBadge,
  ProcessingBadge,
  RiskBadge,
  SeverityBadge,
  StatusBadge,
} from "../components/Badges";
import { formatDateTime, formatMs } from "../utils/format";

function renderHighlightedText(text: string, refs: EvidenceReference[]) {
  if (!refs.length) return text;
  const sorted = [...refs]
    .filter((r) => r.start_offset >= 0 && r.end_offset <= text.length && r.end_offset > r.start_offset)
    .sort((a, b) => a.start_offset - b.start_offset);
  if (!sorted.length) return text;

  const nodes: React.ReactNode[] = [];
  let cursor = 0;
  for (let i = 0; i < sorted.length; i++) {
    const ref = sorted[i];
    if (ref.start_offset < cursor) continue;
    if (ref.start_offset > cursor) {
      nodes.push(text.slice(cursor, ref.start_offset));
    }
    nodes.push(
      <mark key={`${ref.start_offset}-${i}`} className="evidence-highlight">
        {text.slice(ref.start_offset, ref.end_offset)}
      </mark>
    );
    cursor = ref.end_offset;
  }
  if (cursor < text.length) {
    nodes.push(text.slice(cursor));
  }
  return nodes;
}

export function CallDetailPage({ refreshTick }: { refreshTick: number }) {
  const { callId } = useParams<{ callId: string }>();
  const [searchParams] = useSearchParams();
  const requestedEvalId = searchParams.get("evaluationId");

  const [detail, setDetail] = useState<CallDetailResponse | null>(null);
  const [selectedEvalIndex, setSelectedEvalIndex] = useState<number>(0);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    if (!callId) return;
    setError(null);
    try {
      const response = await api.getCallDetail(callId);
      setDetail(response);
      if (response.evaluations.length > 0) {
        if (requestedEvalId) {
          const idx = response.evaluations.findIndex(
            (ev) => ev.audit.evaluation_id === requestedEvalId
          );
          setSelectedEvalIndex(idx >= 0 ? idx : response.evaluations.length - 1);
        } else {
          setSelectedEvalIndex(response.evaluations.length - 1);
        }
      }
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to load call detail");
    } finally {
      setLoading(false);
    }
  }, [callId, requestedEvalId]);

  useEffect(() => {
    void load();
  }, [load, refreshTick]);

  const activeEval = detail?.evaluations[selectedEvalIndex] ?? null;

  const evidenceByMessageId = useMemo(() => {
    const map = new Map<string, EvidenceReference[]>();
    if (!activeEval) return map;
    for (const res of activeEval.audit.results) {
      for (const ev of res.evidence) {
        const list = map.get(ev.message_id) ?? [];
        list.push(ev);
        map.set(ev.message_id, list);
      }
    }
    return map;
  }, [activeEval]);

  if (loading && !detail) {
    return (
      <div className="card">
        <div className="empty-state">
          <p>Loading call investigation details...</p>
        </div>
      </div>
    );
  }

  if (error || !detail) {
    return (
      <div className="card">
        <div className="banner banner-error" style={{ marginBottom: 14 }}>
          <span>{error ?? "Call not found"}</span>
        </div>
        <Link to="/calls" className="btn btn-sm">
          <ArrowLeft size={14} />
          <span>Back to Call Monitoring</span>
        </Link>
      </div>
    );
  }

  const audit = activeEval?.audit ?? null;
  const evaluatorVersions = audit
    ? Array.from(new Set(audit.results.map((r) => r.evaluator_version)))
    : [];

  return (
    <>
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: 10 }}>
        <Link to="/calls" className="btn btn-sm">
          <ArrowLeft size={14} />
          <span>Back to Call Monitoring</span>
        </Link>
        <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
          {detail.is_demo && <DemoBadge />}
          {detail.job && <ProcessingBadge status={detail.job.status} />}
          {audit && <StatusBadge status={audit.final_status} />}
          {audit && <RiskBadge score={audit.risk_score} priority={audit.risk_priority} />}
        </div>
      </div>

      {/* Metadata Summary */}
      <section className="card">
        <div className="card-header">
          <div>
            <h2 className="card-title mono">{detail.call_id}</h2>
            <p className="card-subtitle">
              Agent: <strong>{detail.agent_id ?? "Unavailable"}</strong> · Call Timestamp:{" "}
              {formatDateTime(detail.call_timestamp)} · Submitted:{" "}
              {formatDateTime(detail.submitted_at)}
            </p>
          </div>
          {audit && (
            <div style={{ textAlign: "right", fontSize: 12.5, color: "var(--text-secondary)" }}>
              <div>
                Policy: <code className="mono">{audit.policy_bundle_version}</code>
              </div>
              <div>
                Evaluators:{" "}
                <code className="mono">{evaluatorVersions.join(", ") || "Unavailable"}</code>
              </div>
            </div>
          )}
        </div>

        <div className="grid-3" style={{ fontSize: 12.5 }}>
          <div style={{ padding: 12, background: "var(--bg-subtle)", borderRadius: 8 }}>
            <div style={{ color: "var(--text-muted)", marginBottom: 4 }}>Processing Timestamps</div>
            <div>Claimed: {formatDateTime(detail.job?.claimed_at)}</div>
            <div>Completed: {formatDateTime(detail.job?.completed_at)}</div>
            <div>Evaluated: {formatDateTime(audit?.evaluation_timestamp)}</div>
          </div>
          <div style={{ padding: 12, background: "var(--bg-subtle)", borderRadius: 8 }}>
            <div style={{ color: "var(--text-muted)", marginBottom: 4 }}>Queue &amp; Engine Timing</div>
            <div>Queue Wait: {formatMs(detail.job?.queue_wait_ms)}</div>
            <div>Processing Duration: {formatMs(detail.job?.processing_duration_ms)}</div>
            <div>
              Attempt: {detail.job ? `${detail.job.attempt} / ${detail.job.max_attempts}` : "CLI / Direct"}
            </div>
          </div>
          <div style={{ padding: 12, background: "var(--bg-subtle)", borderRadius: 8 }}>
            <div style={{ color: "var(--text-muted)", marginBottom: 4 }}>Cryptographic Digests</div>
            <div className="mono" style={{ overflow: "hidden", textOverflow: "ellipsis" }}>
              Transcript: {audit ? audit.transcript_hash.slice(0, 18) + "..." : "Pending"}
            </div>
            <div className="mono" style={{ overflow: "hidden", textOverflow: "ellipsis" }}>
              Policy SHA: {audit ? audit.policy_bundle_hash.slice(0, 18) + "..." : "Pending"}
            </div>
            <div>Evaluation Complete: {audit ? (audit.evaluation_complete ? "Yes" : "No") : "Pending"}</div>
          </div>
        </div>
      </section>

      {/* Detected Violations */}
      {audit && (
        <section className="card">
          <div className="card-header">
            <div>
              <h2 className="card-title">
                Detected Violations ({audit.violations.length})
              </h2>
              <p className="card-subtitle">
                Confirmed deterministic policy violations with exact transcript evidence
              </p>
            </div>
          </div>
          {audit.violations.length === 0 ? (
            <div style={{ display: "flex", alignItems: "center", gap: 8, color: "var(--text-secondary)" }}>
              <CheckCircle2 size={16} color="var(--status-pass-text)" />
              <span>No confirmed violations recorded for this evaluation.</span>
            </div>
          ) : (
            <div style={{ display: "flex", flexDirection: "column", gap: 12 }}>
              {audit.violations.map((v, idx) => (
                <div
                  key={`${v.invariant_id}-${idx}`}
                  style={{
                    border: "1px solid var(--status-fail-border)",
                    background: "var(--status-fail-bg)",
                    borderRadius: 8,
                    padding: 14,
                  }}
                >
                  <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8, marginBottom: 6 }}>
                    <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
                      <AlertTriangle size={16} color="var(--status-fail-text)" />
                      <strong className="mono">{v.invariant_id}</strong>
                      <SeverityBadge severity={v.severity} />
                      <span className="badge badge-neutral">{v.evaluator_source}</span>
                    </div>
                    <code className="mono" style={{ fontSize: 11.5 }}>{v.detection_method}</code>
                  </div>
                  <p style={{ margin: "4px 0 10px", fontSize: 13.5 }}>{v.explanation}</p>
                  <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
                    {v.evidence.map((ev, eIdx) => (
                      <div
                        key={eIdx}
                        style={{
                          background: "var(--bg-surface)",
                          border: "1px solid var(--border-subtle)",
                          borderRadius: 6,
                          padding: "8px 10px",
                          fontSize: 12.5,
                        }}
                      >
                        <div style={{ color: "var(--text-muted)", marginBottom: 3 }}>
                          Message ID: <code className="mono">{ev.message_id}</code> · Span [
                          {ev.start_offset}:{ev.end_offset}]
                        </div>
                        <div className="mono">"{ev.excerpt}"</div>
                      </div>
                    ))}
                  </div>
                </div>
              ))}
            </div>
          )}
        </section>
      )}

      {/* Original Conversation Transcript */}
      <section className="card">
        <div className="card-header">
          <div>
            <h2 className="card-title">Conversation Transcript</h2>
            <p className="card-subtitle">
              Speaker-separated turns with inline evidence highlights
            </p>
          </div>
        </div>
        {detail.transcript_retained ? (
          <div className="transcript-list">
            {detail.conversation.map((msg) => {
              const speakerClass =
                msg.speaker === "customer"
                  ? "speaker-customer"
                  : msg.speaker === "system"
                    ? "speaker-system"
                    : "speaker-agent";
              const refs = evidenceByMessageId.get(msg.message_id) ?? [];
              return (
                <div key={msg.message_id} className={`message-card ${speakerClass}`}>
                  <div className="message-header">
                    <span style={{ display: "inline-flex", alignItems: "center", gap: 8 }}>
                      <strong style={{ textTransform: "uppercase", color: "var(--text-primary)" }}>
                        {msg.speaker}
                      </strong>
                      <code className="mono">{msg.message_id}</code>
                      <span>Turn #{msg.sequence_number}</span>
                    </span>
                    <span>{formatDateTime(msg.timestamp)}</span>
                  </div>
                  <div className="message-text">{renderHighlightedText(msg.text, refs)}</div>
                </div>
              );
            })}
          </div>
        ) : (
          <div className="banner banner-warning">
            <span>
              Full raw transcript text was not retained for this earlier persisted call. Cited
              evidence excerpts and message IDs remain visible in the invariant results above.
            </span>
          </div>
        )}
      </section>

      {/* Individual Invariant Evaluations */}
      {audit && (
        <section className="card">
          <div className="card-header">
            <div>
              <h2 className="card-title">Individual Invariant Evaluations</h2>
              <p className="card-subtitle">
                Per-invariant status, confidence (where applicable), evaluator version, and evidence IDs
              </p>
            </div>
          </div>
          <div className="table-wrap">
            <table className="data-table">
              <thead>
                <tr>
                  <th>Invariant</th>
                  <th>Status</th>
                  <th>Source / Method</th>
                  <th>Confidence</th>
                  <th>Evidence Message IDs</th>
                  <th>Explanation</th>
                </tr>
              </thead>
              <tbody>
                {audit.results.map((res, idx) => (
                  <tr key={`${res.invariant_id}-${res.evaluator_source}-${idx}`}>
                    <td className="mono" style={{ fontWeight: 600 }}>
                      {res.invariant_id}
                    </td>
                    <td>
                      <StatusBadge status={res.status} />
                    </td>
                    <td>
                      <div>{res.evaluator_source}</div>
                      <div className="mono" style={{ fontSize: 11, color: "var(--text-muted)" }}>
                        {res.evaluator_version}
                      </div>
                    </td>
                    <td className="mono">
                      {res.confidence !== null
                        ? `${(res.confidence * 100).toFixed(0)}% (uncalibrated)`
                        : "N/A"}
                    </td>
                    <td className="mono">
                      {res.evidence.length > 0
                        ? res.evidence.map((e) => e.message_id).join(", ")
                        : "—"}
                    </td>
                    <td style={{ maxWidth: 420 }}>{res.explanation}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      )}

      {/* Immutable Audit History for this Call */}
      <section className="card">
        <div className="card-header">
          <div>
            <h2 className="card-title">Call Audit History ({detail.evaluations.length})</h2>
            <p className="card-subtitle">
              Immutable historical evaluations bound to policy and evaluator versions
            </p>
          </div>
        </div>
        {detail.evaluations.length === 0 ? (
          <div style={{ display: "flex", alignItems: "center", gap: 8, color: "var(--text-muted)" }}>
            <Clock size={16} />
            <span>Evaluation pending in worker queue.</span>
          </div>
        ) : (
          <div className="table-wrap">
            <table className="data-table">
              <thead>
                <tr>
                  <th>Evaluation ID</th>
                  <th>Decision</th>
                  <th>Risk Score</th>
                  <th>Policy Version</th>
                  <th>Timestamp</th>
                  <th>Inspect</th>
                </tr>
              </thead>
              <tbody>
                {detail.evaluations.map((ev, idx) => (
                  <tr key={ev.audit.evaluation_id}>
                    <td className="mono">{ev.audit.evaluation_id}</td>
                    <td>
                      <StatusBadge status={ev.audit.final_status} />
                    </td>
                    <td>
                      <RiskBadge score={ev.audit.risk_score} priority={ev.audit.risk_priority} />
                    </td>
                    <td className="mono">{ev.audit.policy_bundle_version}</td>
                    <td>{formatDateTime(ev.audit.evaluation_timestamp)}</td>
                    <td>
                      <button
                        type="button"
                        className={`btn btn-sm ${idx === selectedEvalIndex ? "btn-primary" : ""}`}
                        onClick={() => setSelectedEvalIndex(idx)}
                      >
                        <Shield size={13} />
                        <span>{idx === selectedEvalIndex ? "Viewing" : "View"}</span>
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </>
  );
}
