from __future__ import annotations

import base64
import json
import shlex
from typing import Any

from app.sandbox.manager import SandboxManager

# OpenAI / LiteLLM compatible JSON Schema definitions for the agent's tools.
TOOL_SCHEMAS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "list_files",
            "description": "List files and directories inside /workspace (skips .git and __pycache__).",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {
                        "type": "string",
                        "description": "Relative path inside /workspace. Defaults to '.'",
                    }
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "search_files",
            "description": "Search for text or regex pattern across files in /workspace using ripgrep.",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "Text or regex to search for."},
                    "path": {
                        "type": "string",
                        "description": "Relative directory or file path to search in. Defaults to '.'",
                    },
                },
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "read_file",
            "description": "Read a slice of lines from a file inside /workspace (1-indexed).",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "Relative file path inside /workspace."},
                    "start_line": {"type": "integer", "description": "First line to read (default 1)."},
                    "end_line": {"type": "integer", "description": "Last line to read (default 200)."},
                },
                "required": ["path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "edit_file",
            "description": "Replace one exact occurrence of old_text with new_text in a file inside /workspace.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "Relative file path inside /workspace."},
                    "old_text": {"type": "string", "description": "Exact existing text to replace (must match once)."},
                    "new_text": {"type": "string", "description": "Replacement text."},
                },
                "required": ["path", "old_text", "new_text"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "write_file",
            "description": "Create or overwrite a file inside /workspace (creates parent folders automatically).",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "Relative file path inside /workspace."},
                    "content": {"type": "string", "description": "Full text content to write."},
                },
                "required": ["path", "content"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "run_command",
            "description": "Execute a shell command inside /workspace in the Docker sandbox.",
            "parameters": {
                "type": "object",
                "properties": {
                    "command": {"type": "string", "description": "Shell command to run."},
                    "timeout_sec": {
                        "type": "integer",
                        "description": "Optional timeout in seconds (defaults to sandbox setting).",
                    },
                },
                "required": ["command"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "git_diff",
            "description": "Show git status and diff of all changes made inside /workspace.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
]

# Executed inside the container so symlink/path checks happen strictly inside /workspace.
_CONTAINER_FILE_HELPER = r"""
import base64, json, os, sys, tempfile

ROOT = os.path.realpath("/workspace")
payload = json.loads(base64.b64decode(sys.argv[1]).decode("utf-8"))
op = payload["op"]

def safe_path(rel):
    target = os.path.realpath(os.path.join(ROOT, rel or "."))
    if target != ROOT and not target.startswith(ROOT + os.sep):
        raise ValueError(f"Path escapes /workspace: {rel}")
    return target

if op == "list":
    base = safe_path(payload.get("path", "."))
    if not os.path.exists(base):
        print(f"ERROR: path does not exist: {payload.get('path', '.')}")
        sys.exit(1)
    entries = []
    for cur, dirs, files in os.walk(base):
        dirs[:] = sorted(d for d in dirs if d not in {".git", "__pycache__", "node_modules", ".pytest_cache"})
        for name in sorted(files):
            rel = os.path.relpath(os.path.join(cur, name), ROOT)
            entries.append(rel)
            if len(entries) >= 300:
                entries.append("... (truncated at 300 files)")
                print("\n".join(entries))
                sys.exit(0)
    print("\n".join(entries) if entries else "(empty directory)")

elif op == "read":
    target = safe_path(payload["path"])
    if not os.path.isfile(target):
        print(f"ERROR: file not found: {payload['path']}")
        sys.exit(1)
    start = max(1, int(payload.get("start_line") or 1))
    end = max(start, int(payload.get("end_line") or 200))
    with open(target, "r", encoding="utf-8", errors="replace") as f:
        lines = f.readlines()
    total = len(lines)
    slice_lines = lines[start - 1 : end]
    out = [f"{i}: {line.rstrip()}" for i, line in enumerate(slice_lines, start=start)]
    header = f"[{payload['path']} lines {start}-{min(end, total)} of {total}]"
    print(header + "\n" + "\n".join(out))

elif op == "edit":
    target = safe_path(payload["path"])
    if not os.path.isfile(target):
        print(f"ERROR: file not found: {payload['path']}")
        sys.exit(1)
    old_text = payload["old_text"]
    new_text = payload["new_text"]
    with open(target, "r", encoding="utf-8") as f:
        content = f.read()
    count = content.count(old_text)
    if count == 0:
        print("ERROR: old_text not found in file. Read the file first and match exact text.")
        sys.exit(1)
    if count > 1:
        print(f"ERROR: old_text matched {count} times. Provide more surrounding lines so it is unique.")
        sys.exit(1)
    updated = content.replace(old_text, new_text, 1)
    parent = os.path.dirname(target)
    fd, tmp_path = tempfile.mkstemp(dir=parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as tmp:
            tmp.write(updated)
        os.replace(tmp_path, target)
    finally:
        if os.path.exists(tmp_path):
            os.remove(tmp_path)
    print(f"OK: updated {payload['path']}")

elif op == "write":
    target = safe_path(payload["path"])
    parent = os.path.dirname(target)
    os.makedirs(parent, exist_ok=True)
    fd, tmp_path = tempfile.mkstemp(dir=parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as tmp:
            tmp.write(payload["content"])
        os.replace(tmp_path, target)
    finally:
        if os.path.exists(tmp_path):
            os.remove(tmp_path)
    print(f"OK: wrote {payload['path']} ({len(payload['content'])} chars)")
"""


class ToolExecutor:
    """Executes agent tool calls safely inside a running sandbox."""

    def __init__(
        self,
        sandbox: SandboxManager,
        sandbox_id: str,
        default_timeout_sec: int = 60,
    ) -> None:
        self.sandbox = sandbox
        self.sandbox_id = sandbox_id
        self.default_timeout_sec = default_timeout_sec

    def _run_file_op(self, payload: dict[str, Any]) -> tuple[str, int, int]:
        encoded = base64.b64encode(json.dumps(payload).encode("utf-8")).decode("ascii")
        if len(encoded) > 90_000:
            return "ERROR: payload too large (>90 KB encoded). Write smaller chunks.", 1, 0
        cmd = f"python3 -c {shlex.quote(_CONTAINER_FILE_HELPER)} {shlex.quote(encoded)}"
        res = self.sandbox.exec_command(self.sandbox_id, cmd, timeout_sec=15)
        output = (res.stdout + ("\n" + res.stderr if res.stderr else "")).strip()
        return output or "(no output)", res.exit_code, res.duration_ms

    def execute(self, name: str, args: dict[str, Any]) -> tuple[str, int, int]:
        """Return (result_text, exit_code, duration_ms)."""
        if name == "list_files":
            return self._run_file_op({"op": "list", "path": args.get("path", ".")})

        if name == "read_file":
            return self._run_file_op(
                {
                    "op": "read",
                    "path": args.get("path", ""),
                    "start_line": args.get("start_line", 1),
                    "end_line": args.get("end_line", 200),
                }
            )

        if name == "edit_file":
            return self._run_file_op(
                {
                    "op": "edit",
                    "path": args.get("path", ""),
                    "old_text": args.get("old_text", ""),
                    "new_text": args.get("new_text", ""),
                }
            )

        if name == "write_file":
            return self._run_file_op(
                {
                    "op": "write",
                    "path": args.get("path", ""),
                    "content": args.get("content", ""),
                }
            )

        if name == "search_files":
            query = str(args.get("query", ""))
            path = str(args.get("path", "."))
            cmd = (
                "rg --line-number --no-heading --glob '!.git' --glob '!node_modules' "
                f"-- {shlex.quote(query)} {shlex.quote(path)}"
            )
            res = self.sandbox.exec_command(self.sandbox_id, cmd, timeout_sec=15)
            # ripgrep exits 1 when there are simply no matches (not an error)
            if res.exit_code == 1 and not res.stderr.strip():
                return "(no matches)", 0, res.duration_ms
            output = (res.stdout + ("\n" + res.stderr if res.stderr else "")).strip()
            return output or "(no output)", res.exit_code, res.duration_ms

        if name == "run_command":
            command = str(args.get("command", ""))
            timeout_sec = int(args.get("timeout_sec") or self.default_timeout_sec)
            res = self.sandbox.exec_command(self.sandbox_id, command, timeout_sec=timeout_sec)
            parts = [f"exit_code: {res.exit_code}"]
            if res.stdout:
                parts.append(f"stdout:\n{res.stdout}")
            if res.stderr:
                parts.append(f"stderr:\n{res.stderr}")
            return "\n".join(parts), res.exit_code, res.duration_ms

        if name == "git_diff":
            diff = self.sandbox.git_diff(self.sandbox_id)
            return diff, 0, 0

        return f"ERROR: unknown tool '{name}'", 1, 0
