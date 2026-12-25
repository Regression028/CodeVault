import type {
  AgentEvent,
  CreateSessionInput,
  HealthInfo,
  SessionDetail,
  SessionSummary,
  WorkspaceFile,
} from "../types";

async function request<T>(url: string, options?: RequestInit): Promise<T> {
  const res = await fetch(url, {
    headers: { "Content-Type": "application/json" },
    ...options,
  });
  if (!res.ok) {
    let detail = `Request failed (${res.status})`;
    try {
      const body = await res.json();
      if (body?.detail) detail = String(body.detail);
    } catch {
      // keep fallback detail
    }
    throw new Error(detail);
  }
  return res.json() as Promise<T>;
}

export const api = {
  health(): Promise<HealthInfo> {
    return request<HealthInfo>("/api/health");
  },

  listSessions(): Promise<SessionSummary[]> {
    return request<SessionSummary[]>("/api/sessions");
  },

  createSession(input: CreateSessionInput): Promise<SessionSummary> {
    return request<SessionSummary>("/api/sessions", {
      method: "POST",
      body: JSON.stringify(input),
    });
  },

  getSession(sessionId: string): Promise<SessionDetail> {
    return request<SessionDetail>(`/api/sessions/${sessionId}`);
  },

  runPrompt(sessionId: string, prompt: string): Promise<{ status: string; session_id: string }> {
    return request(`/api/sessions/${sessionId}/run`, {
      method: "POST",
      body: JSON.stringify({ prompt }),
    });
  },

  cancelSession(sessionId: string): Promise<{ status: string; session_id: string }> {
    return request(`/api/sessions/${sessionId}/cancel`, { method: "POST" });
  },

  getDiff(sessionId: string): Promise<{ diff: string }> {
    return request<{ diff: string }>(`/api/sessions/${sessionId}/diff`);
  },

  listFiles(sessionId: string): Promise<{ files: WorkspaceFile[]; truncated: boolean }> {
    return request(`/api/sessions/${sessionId}/files`);
  },

  readFile(
    sessionId: string,
    path: string
  ): Promise<{ path: string; size: number; content: string }> {
    return request(`/api/sessions/${sessionId}/file?path=${encodeURIComponent(path)}`);
  },

  downloadUrl(sessionId: string): string {
    return `/api/sessions/${sessionId}/download`;
  },

  deleteSession(sessionId: string): Promise<{ deleted: boolean; session_id: string }> {
    return request(`/api/sessions/${sessionId}`, { method: "DELETE" });
  },
};

export function subscribeToSession(
  sessionId: string,
  onEvent: (event: AgentEvent) => void,
  onError?: () => void
): () => void {
  const source = new EventSource(`/api/sessions/${sessionId}/stream`);
  source.onmessage = (msg) => {
    try {
      const parsed = JSON.parse(msg.data) as AgentEvent;
      onEvent(parsed);
    } catch {
      // ignore malformed keep-alives
    }
  };
  source.onerror = () => {
    if (onError) onError();
  };
  return () => source.close();
}
