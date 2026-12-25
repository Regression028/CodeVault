import { useState } from "react";
import {
  AlertTriangle,
  Bot,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  Terminal,
  User,
  Wrench,
} from "lucide-react";
import type { AgentEvent } from "../types";

interface EventTimelineProps {
  events: AgentEvent[];
}

function formatArgs(args: unknown): string {
  if (typeof args === "string") return args;
  try {
    return JSON.stringify(args, null, 2);
  } catch {
    return String(args);
  }
}

function summarizeArgs(args: unknown): string {
  if (!args || typeof args !== "object") return String(args ?? "");
  const rec = args as Record<string, unknown>;
  if (typeof rec.command === "string") return rec.command;
  if (typeof rec.path === "string") return rec.path;
  if (typeof rec.query === "string") return `"${rec.query}"`;
  return "";
}

function ToolResultCard({ event }: { event: AgentEvent }) {
  const exitCode = Number(event.payload.exit_code ?? 0);
  const ok = exitCode === 0;
  const [open, setOpen] = useState(!ok);
  const tool = String(event.payload.tool ?? "tool");
  const durationMs = Number(event.payload.duration_ms ?? 0);
  const output = String(event.payload.output ?? "");

  return (
    <div className={`event-card tool-result ${ok ? "is-ok" : "is-fail"}`}>
      <button className="tool-toggle" onClick={() => setOpen((v) => !v)}>
        {open ? <ChevronDown size={14} /> : <ChevronRight size={14} />}
        <Terminal size={13} />
        <span className="mono tool-name">{tool}</span>
        <span className={`pill ${ok ? "pill-ok" : "pill-err"}`}>
          exit {exitCode}
        </span>
        <span className="meta-time">{durationMs}ms</span>
      </button>
      {open && <pre className="code-output">{output || "(no output)"}</pre>}
    </div>
  );
}

function ToolCallCard({ event }: { event: AgentEvent }) {
  const [open, setOpen] = useState(false);
  const tool = String(event.payload.tool ?? "tool");
  const summary = summarizeArgs(event.payload.args);

  return (
    <div className="event-card tool-call">
      <button className="tool-toggle" onClick={() => setOpen((v) => !v)}>
        {open ? <ChevronDown size={14} /> : <ChevronRight size={14} />}
        <Wrench size={13} />
        <span className="mono tool-name">{tool}</span>
        {summary && <span className="mono tool-summary">{summary}</span>}
      </button>
      {open && (
        <pre className="code-output">{formatArgs(event.payload.args)}</pre>
      )}
    </div>
  );
}

export function EventTimeline({ events }: EventTimelineProps) {
  if (events.length === 0) {
    return (
      <div className="timeline-empty">
        <Bot size={28} />
        <h3>Ready to code inside a Docker sandbox</h3>
        <p>
          Describe a task below. The agent will inspect files, edit code, run
          tests, and self-correct (up to 3 retries) safely inside{" "}
          <code>/workspace</code>.
        </p>
      </div>
    );
  }

  return (
    <div className="timeline">
      {events.map((ev) => {
        if (ev.type === "diff") return null;

        if (ev.type === "user") {
          return (
            <div key={ev.id} className="event-card user-card">
              <div className="card-header">
                <User size={14} />
                <span>You</span>
              </div>
              <div className="card-text">{String(ev.payload.content ?? "")}</div>
            </div>
          );
        }

        if (ev.type === "assistant") {
          return (
            <div key={ev.id} className="event-card assistant-card">
              <div className="card-header">
                <Bot size={14} />
                <span>Agent</span>
                {ev.payload.step != null && (
                  <span className="meta-step">step {String(ev.payload.step)}</span>
                )}
              </div>
              <div className="card-text">{String(ev.payload.content ?? "")}</div>
            </div>
          );
        }

        if (ev.type === "status") {
          const msg = String(ev.payload.message ?? "");
          const isRetry = msg.toLowerCase().includes("retry") || msg.toLowerCase().includes("failed");
          return (
            <div
              key={ev.id}
              className={`status-line ${isRetry ? "status-warn" : ""}`}
            >
              {isRetry ? <AlertTriangle size={13} /> : <span className="dot-mini" />}
              <span>{msg}</span>
            </div>
          );
        }

        if (ev.type === "tool_call") {
          return <ToolCallCard key={ev.id} event={ev} />;
        }

        if (ev.type === "tool_result") {
          return <ToolResultCard key={ev.id} event={ev} />;
        }

        if (ev.type === "error") {
          return (
            <div key={ev.id} className="event-card error-card">
              <div className="card-header">
                <AlertTriangle size={14} />
                <span>Error</span>
              </div>
              <pre className="code-output">{String(ev.payload.error ?? "")}</pre>
            </div>
          );
        }

        if (ev.type === "done") {
          const status = String(ev.payload.status ?? "completed");
          const ok = status === "completed";
          return (
            <div
              key={ev.id}
              className={`done-banner ${ok ? "done-ok" : "done-warn"}`}
            >
              {ok ? <CheckCircle2 size={15} /> : <AlertTriangle size={15} />}
              <span>
                <strong>{status.replace(/_/g, " ")}</strong>
                {ev.payload.message ? ` — ${String(ev.payload.message)}` : ""}
              </span>
              {ev.payload.steps != null && (
                <span className="done-meta">
                  {String(ev.payload.steps)} steps
                </span>
              )}
            </div>
          );
        }

        return null;
      })}
    </div>
  );
}
