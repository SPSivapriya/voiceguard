import type {
  ApiInfoResponse,
  AuditsListResponse,
  CallDetailResponse,
  CallSubmissionPayload,
  CallsListResponse,
  EnqueueResult,
  HealthResponse,
  MonitoringResponse,
  OverviewResponse,
  PoliciesResponse,
} from "../types/api";

export class ApiError extends Error {
  readonly status: number;
  readonly detail: unknown;

  constructor(message: string, status: number, detail: unknown = null) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.detail = detail;
  }
}

function assertObject(value: unknown, label: string): asserts value is Record<string, unknown> {
  if (typeof value !== "object" || value === null || Array.isArray(value)) {
    throw new ApiError(`Invalid ${label} response payload from backend`, 502, value);
  }
}

function assertArray(value: unknown, label: string): asserts value is unknown[] {
  if (!Array.isArray(value)) {
    throw new ApiError(`Invalid ${label} array in backend response`, 502, value);
  }
}

async function requestJson<T>(
  url: string,
  init?: RequestInit,
  validator?: (data: unknown) => T
): Promise<T> {
  const response = await fetch(url, {
    ...init,
    headers: {
      Accept: "application/json",
      ...(init?.headers ?? {}),
    },
  });

  const text = await response.text();
  let parsed: unknown = null;
  if (text) {
    try {
      parsed = JSON.parse(text);
    } catch {
      if (!response.ok) {
        throw new ApiError(
          `HTTP ${response.status}: ${text.slice(0, 200)}`,
          response.status,
          text
        );
      }
      throw new ApiError("Backend returned non-JSON response", 502, text);
    }
  }

  if (!response.ok) {
    const detail =
      typeof parsed === "object" && parsed !== null && "detail" in parsed
        ? (parsed as { detail: unknown }).detail
        : parsed;
    const message =
      typeof detail === "string"
        ? detail
        : typeof detail === "object" && detail !== null
          ? JSON.stringify(detail)
          : `Request failed with status ${response.status}`;
    throw new ApiError(message, response.status, detail);
  }

  return validator ? validator(parsed) : (parsed as T);
}

function buildQuery(params: Record<string, string | number | undefined | null>): string {
  const qs = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value !== undefined && value !== null && String(value).trim() !== "") {
      qs.set(key, String(value));
    }
  }
  const encoded = qs.toString();
  return encoded ? `?${encoded}` : "";
}

export const api = {
  getHealth(): Promise<HealthResponse> {
    return requestJson<HealthResponse>("/health", undefined, (data) => {
      assertObject(data, "health");
      if (typeof data.status !== "string" || typeof data.workers_running !== "boolean") {
        throw new ApiError("Invalid health schema", 502, data);
      }
      return data as unknown as HealthResponse;
    });
  },

  getInfo(): Promise<ApiInfoResponse> {
    return requestJson<ApiInfoResponse>("/api/v1/info", undefined, (data) => {
      assertObject(data, "info");
      return data as unknown as ApiInfoResponse;
    });
  },

  getOverview(): Promise<OverviewResponse> {
    return requestJson<OverviewResponse>("/api/v1/overview", undefined, (data) => {
      assertObject(data, "overview");
      if (typeof data.total_calls_received !== "number" || typeof data.calls_audited !== "number") {
        throw new ApiError("Invalid overview schema", 502, data);
      }
      assertArray(data.severity_distribution, "severity_distribution");
      assertArray(data.invariant_stats, "invariant_stats");
      assertArray(data.recent_audits, "recent_audits");
      return data as unknown as OverviewResponse;
    });
  },

  getCalls(params: {
    limit?: number;
    offset?: number;
    status?: string;
    processing_status?: string;
    agent_id?: string;
    severity?: string;
    date?: string;
    search?: string;
  }): Promise<CallsListResponse> {
    const query = buildQuery(params);
    return requestJson<CallsListResponse>(`/api/v1/calls${query}`, undefined, (data) => {
      assertObject(data, "calls");
      assertArray(data.items, "calls.items");
      if (typeof data.total !== "number") {
        throw new ApiError("Invalid calls total count", 502, data);
      }
      return data as unknown as CallsListResponse;
    });
  },

  getCallDetail(callId: string): Promise<CallDetailResponse> {
    return requestJson<CallDetailResponse>(
      `/api/v1/calls/${encodeURIComponent(callId)}/detail`,
      undefined,
      (data) => {
        assertObject(data, "call_detail");
        if (typeof data.call_id !== "string") {
          throw new ApiError("Invalid call detail schema", 502, data);
        }
        assertArray(data.conversation, "call_detail.conversation");
        assertArray(data.evaluations, "call_detail.evaluations");
        return data as unknown as CallDetailResponse;
      }
    );
  },

  getAudits(params: {
    limit?: number;
    offset?: number;
    status?: string;
    policy_version?: string;
    search?: string;
  }): Promise<AuditsListResponse> {
    const query = buildQuery(params);
    return requestJson<AuditsListResponse>(`/api/v1/audits${query}`, undefined, (data) => {
      assertObject(data, "audits");
      assertArray(data.items, "audits.items");
      return data as unknown as AuditsListResponse;
    });
  },

  getPolicies(): Promise<PoliciesResponse> {
    return requestJson<PoliciesResponse>("/api/v1/policies", undefined, (data) => {
      assertObject(data, "policies");
      assertArray(data.policies, "policies.policies");
      return data as unknown as PoliciesResponse;
    });
  },

  getMonitoring(): Promise<MonitoringResponse> {
    return requestJson<MonitoringResponse>("/api/v1/monitoring", undefined, (data) => {
      assertObject(data, "monitoring");
      assertObject(data.queue, "monitoring.queue");
      assertObject(data.workers, "monitoring.workers");
      assertObject(data.latency, "monitoring.latency");
      return data as unknown as MonitoringResponse;
    });
  },

  submitCall(payload: CallSubmissionPayload, idempotencyKey: string): Promise<EnqueueResult> {
    return requestJson<EnqueueResult>(
      "/api/v1/calls",
      {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "Idempotency-Key": idempotencyKey,
        },
        body: JSON.stringify(payload),
      },
      (data) => {
        assertObject(data, "enqueue_result");
        assertArray(data.jobs, "enqueue_result.jobs");
        return data as unknown as EnqueueResult;
      }
    );
  },

  loadDemoSample(): Promise<EnqueueResult> {
    return requestJson<EnqueueResult>(
      "/api/v1/demo/load-sample",
      { method: "POST" },
      (data) => {
        assertObject(data, "demo_enqueue_result");
        assertArray(data.jobs, "demo_enqueue_result.jobs");
        return data as unknown as EnqueueResult;
      }
    );
  },
};
