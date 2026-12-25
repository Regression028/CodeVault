import { useEffect, useState } from "react";
import { Check, Copy, Download, FileCode, RefreshCw } from "lucide-react";
import { api } from "../api/client";
import type { WorkspaceFile } from "../types";

interface FilesPanelProps {
  sessionId: string;
  refreshSignal: number;
}

function formatSize(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  return `${(bytes / 1024).toFixed(1)} KB`;
}

export function FilesPanel({ sessionId, refreshSignal }: FilesPanelProps) {
  const [files, setFiles] = useState<WorkspaceFile[]>([]);
  const [selectedPath, setSelectedPath] = useState<string | null>(null);
  const [content, setContent] = useState<string>("");
  const [loadingList, setLoadingList] = useState(false);
  const [loadingFile, setLoadingFile] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [copied, setCopied] = useState(false);

  async function loadFiles() {
    setLoadingList(true);
    setError(null);
    try {
      const res = await api.listFiles(sessionId);
      setFiles(res.files);
      if (res.files.length === 0) {
        setSelectedPath(null);
        setContent("");
      } else if (!selectedPath || !res.files.some((f) => f.path === selectedPath)) {
        setSelectedPath(res.files[0].path);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load files");
    } finally {
      setLoadingList(false);
    }
  }

  useEffect(() => {
    void loadFiles();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [sessionId, refreshSignal]);

  useEffect(() => {
    if (!selectedPath) {
      setContent("");
      return;
    }
    let cancelled = false;
    setLoadingFile(true);
    setError(null);
    api
      .readFile(sessionId, selectedPath)
      .then((res) => {
        if (!cancelled) setContent(res.content);
      })
      .catch((err) => {
        if (!cancelled) {
          setContent("");
          setError(err instanceof Error ? err.message : "Could not read file");
        }
      })
      .finally(() => {
        if (!cancelled) setLoadingFile(false);
      });
    return () => {
      cancelled = true;
    };
  }, [sessionId, selectedPath, refreshSignal]);

  async function handleCopy() {
    try {
      await navigator.clipboard.writeText(content);
      setCopied(true);
      setTimeout(() => setCopied(false), 1500);
    } catch {
      // clipboard blocked
    }
  }

  const lines = content.split("\n");

  return (
    <div className="files-panel">
      <div className="files-toolbar">
        <span className="files-count">
          {files.length} {files.length === 1 ? "file" : "files"}
        </span>
        <div className="diff-actions">
          <button
            className="icon-btn"
            title="Refresh files"
            onClick={() => void loadFiles()}
            disabled={loadingList}
          >
            <RefreshCw size={14} className={loadingList ? "spin" : ""} />
          </button>
          <a
            className="btn-ghost zip-btn"
            href={api.downloadUrl(sessionId)}
            download
            title="Download workspace as ZIP"
          >
            <Download size={13} />
            ZIP
          </a>
        </div>
      </div>

      {files.length === 0 ? (
        <div className="files-empty">No files in workspace yet.</div>
      ) : (
        <>
          <div className="files-list">
            {files.map((f) => (
              <button
                key={f.path}
                className={`file-row ${f.path === selectedPath ? "active" : ""}`}
                onClick={() => setSelectedPath(f.path)}
              >
                <FileCode size={13} />
                <span className="mono file-row-path">{f.path}</span>
                <span className="file-row-size">{formatSize(f.size)}</span>
              </button>
            ))}
          </div>

          {selectedPath && (
            <div className="file-preview">
              <div className="file-preview-header">
                <span className="mono file-preview-name">{selectedPath}</span>
                <button
                  className="icon-btn"
                  title="Copy file content"
                  onClick={() => void handleCopy()}
                >
                  {copied ? <Check size={13} /> : <Copy size={13} />}
                </button>
              </div>
              {error ? (
                <div className="files-empty error-text">{error}</div>
              ) : loadingFile ? (
                <div className="files-empty">Loading file...</div>
              ) : (
                <div className="file-code">
                  {lines.map((line, i) => (
                    <div key={i} className="file-code-line">
                      <span className="line-num">{i + 1}</span>
                      <span className="line-text">{line || " "}</span>
                    </div>
                  ))}
                </div>
              )}
            </div>
          )}
        </>
      )}
    </div>
  );
}
