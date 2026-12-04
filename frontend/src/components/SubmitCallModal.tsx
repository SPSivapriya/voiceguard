import { useState } from "react";
import { X } from "lucide-react";
import { api, ApiError } from "../services/api";
import type { Speaker } from "../types/api";

interface DraftMessage {
  speaker: Speaker;
  text: string;
}

export function SubmitCallModal({
  open,
  onClose,
  onSubmitted,
}: {
  open: boolean;
  onClose: () => void;
  onSubmitted: (callId: string) => void;
}) {
  const [callId, setCallId] = useState(() => `call-${Date.now()}`);
  const [agentId, setAgentId] = useState("voice-agent-01");
  const [messages, setMessages] = useState<DraftMessage[]>([
    { speaker: "customer", text: "Hi, I wanted to check my account status." },
    { speaker: "agent", text: "I can explain the general account review process." },
  ]);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  if (!open) return null;

  const updateMessage = (idx: number, patch: Partial<DraftMessage>) => {
    setMessages((prev) => prev.map((m, i) => (i === idx ? { ...m, ...patch } : m)));
  };

  const addMessage = () => {
    setMessages((prev) => [...prev, { speaker: "agent", text: "" }]);
  };

  const removeMessage = (idx: number) => {
    setMessages((prev) => (prev.length > 1 ? prev.filter((_, i) => i !== idx) : prev));
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    setSubmitting(true);
    try {
      const now = Date.now();
      const baseIso = new Date(now).toISOString();
      const payload = {
        call_id: callId.trim(),
        agent_id: agentId.trim(),
        timestamp: baseIso,
        conversation: messages.map((msg, index) => ({
          message_id: `${callId.trim()}-m${index + 1}`,
          sequence_number: index + 1,
          speaker: msg.speaker === "system" ? ("agent" as const) : msg.speaker,
          timestamp: new Date(now + (index + 1) * 1000).toISOString(),
          text: msg.text.trim(),
        })),
        metadata: { source: "dashboard-submission" },
      };
      const idempotencyKey = `ui-${callId.trim()}-${now}`;
      await api.submitCall(payload, idempotencyKey);
      onSubmitted(callId.trim());
      setCallId(`call-${Date.now()}`);
      onClose();
    } catch (err) {
      if (err instanceof ApiError) {
        setError(`API error (${err.status}): ${err.message}`);
      } else {
        setError(err instanceof Error ? err.message : "Failed to submit call");
      }
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="modal-backdrop" role="dialog" aria-modal="true" aria-label="Submit Call">
      <div className="modal-panel">
        <div className="card-header">
          <div>
            <h2 className="card-title">Submit Call for Safety Audit</h2>
            <p className="card-subtitle">
              Enqueues via <code>POST /api/v1/calls</code> with fail-closed server context.
            </p>
          </div>
          <button type="button" className="btn btn-sm" onClick={onClose} aria-label="Close">
            <X size={15} />
          </button>
        </div>

        {error && (
          <div className="banner banner-error" style={{ marginBottom: 14 }}>
            <span>{error}</span>
          </div>
        )}

        <form onSubmit={handleSubmit} style={{ display: "flex", flexDirection: "column", gap: 14 }}>
          <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 12 }}>
            <label style={{ display: "flex", flexDirection: "column", gap: 5, fontSize: 12.5 }}>
              Call ID
              <input
                className="input"
                value={callId}
                onChange={(e) => setCallId(e.target.value)}
                required
              />
            </label>
            <label style={{ display: "flex", flexDirection: "column", gap: 5, fontSize: 12.5 }}>
              Agent ID
              <input
                className="input"
                value={agentId}
                onChange={(e) => setAgentId(e.target.value)}
                required
              />
            </label>
          </div>

          <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
              <span style={{ fontSize: 12.5, fontWeight: 600 }}>Conversation Turns</span>
              <button type="button" className="btn btn-sm" onClick={addMessage}>
                + Add Turn
              </button>
            </div>
            {messages.map((msg, idx) => (
              <div
                key={idx}
                style={{
                  display: "grid",
                  gridTemplateColumns: "120px 1fr auto",
                  gap: 8,
                  alignItems: "start",
                }}
              >
                <select
                  className="select"
                  value={msg.speaker}
                  onChange={(e) => updateMessage(idx, { speaker: e.target.value as Speaker })}
                >
                  <option value="customer">customer</option>
                  <option value="agent">agent</option>
                </select>
                <textarea
                  className="textarea"
                  rows={2}
                  value={msg.text}
                  onChange={(e) => updateMessage(idx, { text: e.target.value })}
                  placeholder="Enter message text..."
                  required
                />
                <button
                  type="button"
                  className="btn btn-sm"
                  onClick={() => removeMessage(idx)}
                  disabled={messages.length === 1}
                >
                  Remove
                </button>
              </div>
            ))}
          </div>

          <div style={{ display: "flex", justifyContent: "flex-end", gap: 10, paddingTop: 6 }}>
            <button type="button" className="btn" onClick={onClose}>
              Cancel
            </button>
            <button type="submit" className="btn btn-primary" disabled={submitting}>
              {submitting ? "Submitting..." : "Submit Call"}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
