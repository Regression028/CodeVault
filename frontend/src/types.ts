export type SessionStatus =
  | "idle"
  | "running"
  | "completed"
  | "retry_limit_reached"
  | "max_steps_reached"
  | "canceled"
  | "interrupted"
  | "error";

export interface HealthInfo {
  status: string;
  docker_available: boolean;
  docker_error: string | null;
  default_model: string;
  max_retries: number;
  max_steps: number;
  network_mode: string;
}

export interface SessionSummary {
  id: string;
  title: string;
  model: string;
  status: SessionStatus;
  has_source_repo: boolean;
  sandbox_id: string | null;
  steps_taken: number;
  total_tokens: number;
  created_at: string | null;
  updated_at: string | null;
}

export type EventType =
  | "user"
  | "status"
  | "assistant"
  | "tool_call"
  | "tool_result"
  | "diff"
  | "error"
  | "done";

export interface AgentEvent {
  id: number;
  session_id: string;
  type: EventType;
  payload: Record<string, unknown>;
  created_at: string | null;
}

export interface SessionDetail extends SessionSummary {
  events: AgentEvent[];
}

export interface CreateSessionInput {
  title: string;
  source_repo_path?: string;
  model?: string;
}

export interface WorkspaceFile {
  path: string;
  size: number;
}
