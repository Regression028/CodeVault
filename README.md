# CodeVault

**An autonomous coding agent that reads, edits, tests, and self-corrects code inside an isolated Docker sandbox** — powered by **Python**, **FastAPI**, **SQLite**, **LiteLLM (Gemini default)**, and **React**.

Instead of only pasting snippets in chat, CodeVault gives an LLM a disposable, locked-down Linux environment (`/workspace`) where it runs real commands, fixes failing tests, respects a strict **3-retry guardrail**, streams every step live to the browser, and hands you a reviewable diff and downloadable ZIP—without touching your original project files or exposing your API keys.

---

## Key Features

- **Isolated Docker Sandbox (`SandboxManager`)** — Every session runs inside its own non-root container (`sandbox`) with `network_mode="none"`, dropped Linux capabilities (`cap_drop=["ALL"]`), `no-new-privileges`, `512m` RAM, `1` CPU, `128` PID limit, and hard command timeouts (`timeout -k 5`). Designed behind a clean `SandboxManager` abstraction so microVMs (e.g., Docker Sandboxes / Firecracker) can be plugged in later.
- **Single-Agent ReAct Loop with 3-Retry Guardrail** — Uses 7 sandboxed tools (`list_files`, `search_files`, `read_file`, `edit_file`, `write_file`, `run_command`, `git_diff`). Tracks consecutive tool errors and failed command loops (up to `MAX_RETRIES=3`), detects repeated calls, truncates oversized logs, and supports cooperative cancellation (**Stop** button).
- **Provider-Agnostic LLM Layer** — Built on **LiteLLM**, defaulting to **Google Gemini** (`gemini/gemini-3.5-flash-lite`). Swap to OpenAI, Anthropic, Groq, or OpenRouter with a single `.env` change.
- **Real-Time Web UI (React + TypeScript + SSE)** — Create sessions from scratch or from a copy of a local repository, watch live collapsible tool calls and exit codes stream over **Server-Sent Events**, inspect colorized unified **diffs** (including brand-new untracked files), browse generated code in the **Files** tab, and export the workspace with **Download ZIP**.
- **Persistent Session History (SQLite + WAL)** — Saves all sessions, steps, token counts, and event timelines in SQLite with WAL mode for concurrent reads while the agent executes.

---

## Architecture

```text
React UI (localhost:5173)
   │  REST + Server-Sent Events (SSE)
   ▼
FastAPI Backend (127.0.0.1:8000 — Control Plane)
   ├── Agent Loop (Python, max_retries=3, cancelable)
   ├── LiteLLM Client (Gemini default; API keys stay HERE)
   ├── SQLite DB (sessions + event timeline, WAL mode)
   └── SandboxManager (Docker SDK)
          │
          │  docker exec (hard timeout + output truncation)
          ▼
┌─────────────────────────────────────────────────┐
│  Docker Sandbox Container (Execution Plane)     │
│  • /workspace (isolated copy of repo or blank)  │
│  • Non-root user (`sandbox`)                    │
│  • 512m RAM · 1 CPU · 128 PIDs · cap_drop=ALL   │
│  • network_mode=none (air-gapped)               │
│  • ZERO API keys or host credentials            │
└─────────────────────────────────────────────────┘
```

---

## Security Measures

- **No secrets in the sandbox:** LLM API keys stay strictly on the FastAPI backend; containers only receive 4 harmless env vars (`CI`, `GIT_PAGER`, `TERM`, `PYTHONDONTWRITEBYTECODE`).
- **Safe repo copying:** Copying a local repository excludes `.env`, `.env.*`, `*.pem`, `*.key`, `id_rsa*`, `id_ed25519*`, `.netrc`, `.git`, `node_modules`, and **all symlinks**—and rejects sensitive paths (`~/.ssh`, `~/.aws`, `~/.gnupg`, `~/.docker`, `~/.config`, `/etc`, and `CodeVault` itself).
- **In-container path confinement:** File tools execute inside Docker using base64-encoded JSON payloads and `os.path.realpath` checks against `/workspace` to prevent shell injection, `../` traversal, and symlink escapes.
- **Host path & secret redaction:** Session API responses omit full host paths, and `redact_secrets()` scrubs API key patterns before persisting or streaming events.
- **Local-only binding:** Backend defaults to `127.0.0.1`. Do not expose with `--host 0.0.0.0` without adding authentication.

---

## Project Structure

```text
CodeVault/
├── backend/
│   ├── app/
│   │   ├── main.py              # FastAPI routes, SSE stream, file viewer, ZIP export, security guards
│   │   ├── config.py            # Environment settings (Pydantic)
│   │   ├── db.py                # SQLite models (sessions, events) with WAL mode
│   │   ├── agent/
│   │   │   ├── prompts.py       # System prompt
│   │   │   ├── tools.py         # 7 sandboxed tool schemas & executor
│   │   │   ├── llm.py           # Provider-agnostic LiteLLM wrapper
│   │   │   └── loop.py          # Single-agent ReAct loop (3-retry limit + cancel)
│   │   └── sandbox/
│   │       ├── Dockerfile       # Hardened Python 3.12 + git + ripgrep + pytest image
│   │       └── manager.py       # SandboxManager interface & DockerSandboxManager
│   ├── requirements.txt
│   └── test_agent.py            # Standalone terminal end-to-end test
├── frontend/
│   └── src/
│       ├── App.tsx              # Main workspace layout (Sidebar, Timeline, Diff/Files inspector)
│       ├── api/client.ts        # Typed REST + SSE client
│       ├── types.ts             # Shared TypeScript types
│       ├── index.css            # Dark developer UI theme
│       └── components/
│           ├── Sidebar.tsx      # Docker health, New Session form, session history
│           ├── EventTimeline.tsx # Live collapsible tool calls, statuses, retry banners
│           ├── DiffViewer.tsx   # Colorized unified git diff viewer
│           └── FilesPanel.tsx   # File browser, line-numbered code preview, ZIP export
├── .env.example
└── .gitignore
```

---

## API Endpoints

| Method | Endpoint | Description |
| --- | --- | --- |
| `GET` | `/api/health` | Docker status, default model, retry limit, network mode |
| `GET` | `/api/sessions` | List saved sessions |
| `POST` | `/api/sessions` | Create a new session (blank or copied from `source_repo_path`) |
| `GET` | `/api/sessions/{id}` | Session details + persisted event timeline |
| `POST` | `/api/sessions/{id}/run` | Start the agent in the background with a prompt |
| `POST` | `/api/sessions/{id}/cancel` | Cooperatively cancel an active run |
| `GET` | `/api/sessions/{id}/stream` | Live Server-Sent Events (SSE) stream |
| `GET` | `/api/sessions/{id}/diff` | Latest `git status` + unified diff (including untracked files) |
| `GET` | `/api/sessions/{id}/files` | List files in the session workspace |
| `GET` | `/api/sessions/{id}/file?path=...` | Preview a file safely (blocks traversal & symlinks) |
| `GET` | `/api/sessions/{id}/download` | Download the workspace as a `.zip` archive |
| `DELETE` | `/api/sessions/{id}` | Stop/remove Docker container and delete session workspace |

---

## Quick Start

### Prerequisites
- **Docker Desktop** (running)
- **Python 3.12+**
- **Node.js 18+** & `npm` *(used only for the React dev/build tooling; FastAPI runs the backend)*
- An API key for **Gemini** ([Google AI Studio](https://aistudio.google.com/apikey)) — or OpenAI / Anthropic / Groq / OpenRouter

### 1. Clone & Configure `.env`
```bash
git clone https://github.com/Regression028/CodeVault.git
cd CodeVault
cp .env.example .env
chmod 600 .env
```
Open `.env` and add your API key (`.env` is gitignored):
```env
DEFAULT_MODEL=gemini/gemini-3.5-flash-lite
GEMINI_API_KEY=your_key_here
MAX_RETRIES=3
```
*(To use OpenAI instead, set `DEFAULT_MODEL=openai/gpt-4o-mini` and fill in `OPENAI_API_KEY`.)*

### 2. Build the Docker Sandbox Image
```bash
docker build -t codevault-sandbox:latest backend/app/sandbox
```

### 3. Start the Backend (Terminal 1)
```bash
cd backend
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```
Interactive API docs: `http://127.0.0.1:8000/docs`

### 4. Start the Frontend (Terminal 2)
```bash
cd frontend
npm install
npm run dev
```
Open **`http://localhost:5173`** in your browser.

> **macOS tip:** Keep test repos you pass into `Local repo path` in a regular folder such as `~/Projects/` rather than `~/Desktop/`, so macOS privacy restrictions don't block the backend from copying them.

---

## Terminal Smoke Test (Optional)

Run the standalone agent loop against an auto-generated buggy Python project inside Docker (no browser needed):

```bash
cd backend
.venv/bin/python test_agent.py
```

---

## Verified End-to-End Test

CodeVault has been tested live against a buggy `BankAccount` repo inside Docker:
- Ran `pytest` → detected failures → read and edited `bank.py` + `test_bank.py` → added `transfer()` → re-ran `pytest` (`exit 0`, all passed).
- `ls /Users` inside the container → `No such file or directory` (host isolated).
- `env | grep -i GEMINI` → empty (no API key leaked).
- `curl -m 3 https://example.com` → failed (air-gapped).
- Original repo remained untouched on disk.
- Repeated failing commands stopped automatically at **`retry limit reached` (3/3)**.

---

## Future Roadmap

- [ ] **MicroVM backend** (`sbx` / Docker Sandboxes or Firecracker) implementing `SandboxManager`
- [ ] **GitHub URL / ZIP import** for starting sessions without local paths
- [ ] **Authentication** before hosting beyond `127.0.0.1`
- [ ] **Benchmark / eval suite** across multi-file coding tasks

---

## License

MIT
