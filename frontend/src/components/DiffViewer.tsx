import { useState } from "react";
import { Check, Copy, GitCompare, RefreshCw } from "lucide-react";

interface DiffViewerProps {
  diff: string;
  onRefresh: () => void;
  loading?: boolean;
}

function classifyLine(line: string): string {
  if (line.startsWith("### ")) return "diff-section";
  if (line.startsWith("diff --git")) return "diff-file";
  if (line.startsWith("@@")) return "diff-hunk";
  if (line.startsWith("+++") || line.startsWith("---")) return "diff-meta";
  if (line.startsWith("+")) return "diff-add";
  if (line.startsWith("-")) return "diff-del";
  return "";
}

export function DiffViewer({ diff, onRefresh, loading }: DiffViewerProps) {
  const [copied, setCopied] = useState(false);

  async function handleCopy() {
    try {
      await navigator.clipboard.writeText(diff);
      setCopied(true);
      setTimeout(() => setCopied(false), 1500);
    } catch {
      // clipboard blocked
    }
  }

  const lines = diff.split("\n");

  return (
    <section className="diff-pane">
      <div className="diff-header">
        <div className="diff-title">
          <GitCompare size={15} />
          <span>Workspace Diff</span>
        </div>
        <div className="diff-actions">
          <button
            className="icon-btn"
            title="Copy diff"
            onClick={() => void handleCopy()}
          >
            {copied ? <Check size={14} /> : <Copy size={14} />}
          </button>
          <button
            className="icon-btn"
            title="Refresh diff"
            onClick={onRefresh}
            disabled={loading}
          >
            <RefreshCw size={14} className={loading ? "spin" : ""} />
          </button>
        </div>
      </div>

      <div className="diff-body">
        {lines.map((line, i) => (
          <div key={i} className={`diff-line ${classifyLine(line)}`}>
            {line || " "}
          </div>
        ))}
      </div>
    </section>
  );
}
