import { useState, type FormEvent } from "react";
import { Plus, Shield, Trash2, X } from "lucide-react";
import type { CreateSessionInput, HealthInfo, SessionSummary } from "../types";

interface SidebarProps {
  health: HealthInfo | null;
  sessions: SessionSummary[];
  activeId: string | null;
  onSelect: (id: string) => void;
  onCreate: (input: CreateSessionInput) => Promise<void>;
  onDelete: (id: string) => Promise<void>;
}

const STATUS_DOT: Record<string, string> = {
  running: "dot-running",
  completed: "dot-ok",
  retry_limit_reached: "dot-warn",
  max_steps_reached: "dot-warn",
  canceled: "dot-muted",
  interrupted: "dot-warn",
  error: "dot-err",
  idle: "dot-muted",
};

export function Sidebar({
  health,
  sessions,
  activeId,
  onSelect,
  onCreate,
  onDelete,
}: SidebarProps) {
  const [creating, setCreating] = useState(false);
  const [title, setTitle] = useState("");
  const [repoPath, setRepoPath] = useState("");
  const [model, setModel] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [formError, setFormError] = useState<string | null>(null);

  async function handleSubmit(e: FormEvent) {
    e.preventDefault();
    setFormError(null);
    setSubmitting(true);
    try {
      await onCreate({
        title: title.trim() || "New task",
        source_repo_path: repoPath.trim() || undefined,
        model: model.trim() || undefined,
      });
      setTitle("");
      setRepoPath("");
      setModel("");
      setCreating(false);
    } catch (err) {
      setFormError(err instanceof Error ? err.message : "Could not create session");
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <aside className="sidebar">
      <div className="brand">
        <div className="brand-icon">
          <Shield size={18} />
        </div>
        <div>
          <div className="brand-name">CodeVault</div>
          <div className="brand-sub">Sandboxed Coding Agent</div>
        </div>
      </div>

      <div className="health-card">
        <div className="health-row">
          <span
            className={`status-dot ${health?.docker_available ? "dot-ok" : "dot-err"}`}
          />
          <span className="health-label">
            {health
              ? health.docker_available
                ? "Docker ready"
                : "Docker offline"
              : "Connecting..."}
          </span>
        </div>
        {health && (
          <div className="health-meta">
            <span>Retries: {health.max_retries}</span>
            <span>Net: {health.network_mode}</span>
          </div>
        )}
      </div>

      <button
        className="btn-primary new-session-btn"
        onClick={() => setCreating((v) => !v)}
      >
        {creating ? <X size={15} /> : <Plus size={15} />}
        {creating ? "Cancel" : "New Session"}
      </button>

      {creating && (
        <form className="new-session-form" onSubmit={handleSubmit}>
          <input
            type="text"
            placeholder="Task title (e.g. Fix login tests)"
            value={title}
            onChange={(e) => setTitle(e.target.value)}
            autoFocus
          />
          <input
            type="text"
            placeholder="Local repo path (optional)"
            value={repoPath}
            onChange={(e) => setRepoPath(e.target.value)}
          />
          <input
            type="text"
            placeholder={health?.default_model || "Model override (optional)"}
            value={model}
            onChange={(e) => setModel(e.target.value)}
          />
          {formError && <div className="form-error">{formError}</div>}
          <button className="btn-accent" type="submit" disabled={submitting}>
            {submitting ? "Creating..." : "Create Sandbox Session"}
          </button>
        </form>
      )}

      <div className="session-list-label">Sessions</div>
      <div className="session-list">
        {sessions.length === 0 ? (
          <div className="sidebar-empty">No sessions yet. Create one to start.</div>
        ) : (
          sessions.map((s) => (
            <div
              key={s.id}
              className={`session-item ${s.id === activeId ? "active" : ""}`}
              onClick={() => onSelect(s.id)}
            >
              <span className={`status-dot ${STATUS_DOT[s.status] || "dot-muted"}`} />
              <div className="session-item-body">
                <div className="session-item-title">{s.title}</div>
                <div className="session-item-meta">
                  {s.steps_taken} steps · {s.total_tokens.toLocaleString()} tok
                </div>
              </div>
              <button
                className="icon-btn delete-btn"
                title="Delete session and container"
                onClick={(e) => {
                  e.stopPropagation();
                  void onDelete(s.id);
                }}
              >
                <Trash2 size={14} />
              </button>
            </div>
          ))
        )}
      </div>
    </aside>
  );
}
