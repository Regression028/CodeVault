import { useCallback, useEffect, useRef, useState } from "react";
import { Download, FolderCode, GitCompare, Play, Square } from "lucide-react";
import { api, subscribeToSession } from "./api/client";
import { DiffViewer } from "./components/DiffViewer";
import { EventTimeline } from "./components/EventTimeline";
import { FilesPanel } from "./components/FilesPanel";
import { Sidebar } from "./components/Sidebar";
import type {
  AgentEvent,
  CreateSessionInput,
  HealthInfo,
  SessionDetail,
  SessionSummary,
} from "./types";

export function App() {
  const [health, setHealth] = useState<HealthInfo | null>(null);
  const [sessions, setSessions] = useState<SessionSummary[]>([]);
  const [activeId, setActiveId] = useState<string | null>(null);
  const [activeSession, setActiveSession] = useState<SessionDetail | null>(null);
  const [events, setEvents] = useState<AgentEvent[]>([]);
  const [diff, setDiff] = useState<string>("(no changes)");
  const [showInspector, setShowInspector] = useState(true);
  const [inspectorTab, setInspectorTab] = useState<"diff" | "files">("diff");
  const [filesRefreshSignal, setFilesRefreshSignal] = useState(0);
  const [diffLoading, setDiffLoading] = useState(false);
  const [prompt, setPrompt] = useState("");
  const [error, setError] = useState<string | null>(null);

  const bottomRef = useRef<HTMLDivElement | null>(null);

  const refreshSessions = useCallback(async () => {
    const list = await api.listSessions();
    setSessions(list);
    return list;
  }, []);

  const refreshDiff = useCallback(async (id: string) => {
    setDiffLoading(true);
    try {
      const res = await api.getDiff(id);
      setDiff(res.diff);
    } catch {
      // ignore transient diff errors
    } finally {
      setDiffLoading(false);
    }
  }, []);

  // Initial load
  useEffect(() => {
    api.health().then(setHealth).catch(() => setHealth(null));
    refreshSessions()
      .then((list) => {
        if (list.length > 0) setActiveId(list[0].id);
      })
      .catch((err) => setError(err instanceof Error ? err.message : "Backend unreachable"));
  }, [refreshSessions]);

  // Load selected session + subscribe to live SSE stream
  useEffect(() => {
    if (!activeId) {
      setActiveSession(null);
      setEvents([]);
      setDiff("(no changes)");
      return;
    }

    let cancelled = false;
    api
      .getSession(activeId)
      .then((detail) => {
        if (cancelled) return;
        setActiveSession(detail);
        setEvents(detail.events);
        const lastDiff = [...detail.events].reverse().find((e) => e.type === "diff");
        if (lastDiff?.payload?.diff) {
          setDiff(String(lastDiff.payload.diff));
        } else {
          void refreshDiff(activeId);
        }
      })
      .catch((err) => {
        if (!cancelled) setError(err instanceof Error ? err.message : "Failed to load session");
      });

    const unsubscribe = subscribeToSession(activeId, (ev) => {
      setEvents((prev) => (prev.some((e) => e.id === ev.id) ? prev : [...prev, ev]));
      if (ev.type === "diff" && typeof ev.payload.diff === "string") {
        setDiff(ev.payload.diff);
      }
      if (ev.type === "tool_result" && (ev.payload.tool === "write_file" || ev.payload.tool === "edit_file")) {
        setFilesRefreshSignal((n) => n + 1);
      }
      if (ev.type === "done") {
        setFilesRefreshSignal((n) => n + 1);
        void refreshSessions();
        void api.getSession(activeId).then((detail) => {
          if (!cancelled) setActiveSession(detail);
        });
      }
    });

    return () => {
      cancelled = true;
      unsubscribe();
    };
  }, [activeId, refreshDiff, refreshSessions]);

  // Auto-scroll timeline on new events
  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [events.length]);

  async function handleCreate(input: CreateSessionInput) {
    const created = await api.createSession(input);
    await refreshSessions();
    setActiveId(created.id);
    setError(null);
  }

  async function handleDelete(id: string) {
    await api.deleteSession(id);
    const list = await refreshSessions();
    if (activeId === id) {
      setActiveId(list[0]?.id ?? null);
    }
  }

  async function handleRun() {
    if (!prompt.trim()) return;
    setError(null);
    let targetId = activeId;
    try {
      if (!targetId) {
        const created = await api.createSession({
          title: prompt.trim().slice(0, 48),
        });
        await refreshSessions();
        targetId = created.id;
        setActiveId(targetId);
      }
      const text = prompt.trim();
      setPrompt("");
      setActiveSession((prev) => (prev ? { ...prev, status: "running" } : prev));
      await api.runPrompt(targetId, text);
      void refreshSessions();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to start agent");
    }
  }

  async function handleCancel() {
    if (!activeId) return;
    try {
      await api.cancelSession(activeId);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to cancel run");
    }
  }

  const isRunning = activeSession?.status === "running";

  return (
    <div className="app-shell">
      <Sidebar
        health={health}
        sessions={sessions}
        activeId={activeId}
        onSelect={setActiveId}
        onCreate={handleCreate}
        onDelete={handleDelete}
      />

      <main className="main-pane">
        <header className="topbar">
          <div className="topbar-left">
            <span className="topbar-title">
              {activeSession ? activeSession.title : "CodeVault Workspace"}
            </span>
            {activeSession && (
              <span
                className={`pill ${
                  activeSession.status === "completed"
                    ? "pill-ok"
                    : activeSession.status === "error"
                    ? "pill-err"
                    : activeSession.status === "running"
                    ? "pill-warn"
                    : "pill-ok"
                }`}
              >
                {activeSession.status.replace(/_/g, " ")}
              </span>
            )}
          </div>

          <div className="topbar-right">
            {activeSession && (
              <span className="model-chip">{activeSession.model}</span>
            )}
            <button
              className="btn-ghost"
              onClick={() => setShowInspector((v) => !v)}
            >
              <FolderCode size={14} />
              {showInspector ? "Hide Panel" : "Show Panel"}
            </button>
          </div>
        </header>

        <div className="timeline-scroll">
          <EventTimeline events={events} />
          <div ref={bottomRef} />
        </div>

        <div className="composer-wrap">
          <div className="composer">
            <textarea
              placeholder="Ask the agent to build, fix, or refactor code inside /workspace... (Cmd/Ctrl + Enter to run)"
              value={prompt}
              onChange={(e) => setPrompt(e.target.value)}
              onKeyDown={(e) => {
                if ((e.metaKey || e.ctrlKey) && e.key === "Enter" && !isRunning) {
                  e.preventDefault();
                  void handleRun();
                }
              }}
              disabled={isRunning}
            />
            {isRunning ? (
              <button className="btn-danger" onClick={() => void handleCancel()}>
                <Square size={14} />
                Stop
              </button>
            ) : (
              <button
                className="btn-accent"
                onClick={() => void handleRun()}
                disabled={!prompt.trim()}
              >
                <Play size={14} />
                Run
              </button>
            )}
          </div>
          {error && <div className="composer-error">{error}</div>}
        </div>
      </main>

      {showInspector && activeId && (
        <aside className="inspector-pane">
          <div className="inspector-tabs">
            <button
              className={`inspector-tab ${inspectorTab === "diff" ? "active" : ""}`}
              onClick={() => setInspectorTab("diff")}
            >
              <GitCompare size={14} />
              Diff
            </button>
            <button
              className={`inspector-tab ${inspectorTab === "files" ? "active" : ""}`}
              onClick={() => setInspectorTab("files")}
            >
              <FolderCode size={14} />
              Files
            </button>
            <a
              className="btn-ghost zip-btn inspector-zip"
              href={api.downloadUrl(activeId)}
              download
              title="Download workspace as ZIP"
            >
              <Download size={13} />
              ZIP
            </a>
          </div>
          {inspectorTab === "diff" ? (
            <DiffViewer
              diff={diff}
              onRefresh={() => void refreshDiff(activeId)}
              loading={diffLoading}
            />
          ) : (
            <FilesPanel
              sessionId={activeId}
              refreshSignal={filesRefreshSignal}
            />
          )}
        </aside>
      )}
    </div>
  );
}

export default App;
