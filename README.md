# CodeVault

An autonomous coding agent that executes code, edits files, and runs tests inside an isolated **Docker sandbox**—with a **FastAPI** backend, **SQLite** storage, and a **React** frontend.

> **Security highlights:** Non-root Docker container (`sandbox`), air-gapped by default (`network_mode="none"`), CPU/RAM/PID limits, dropped capabilities (`cap_drop=["ALL"]`), secret redaction, symlink/secret-file blocking on repo copy, and host paths omitted from API responses.

---

## Architecture

```text
React UI  ──(REST + SSE)──▶  FastAPI Backend (Control Plane)
                                ├── Single-Agent Loop (Python, max_retries=3)
                                ├── Public LLM API (LiteLLM — Gemini default)
                                ├── SQLite Database (sessions + step events, WAL)
                                └── SandboxManager (Docker SDK)
                                       │
                                       ▼
                             Docker Sandbox Container (Execution Plane)
                                ├── /workspace (isolated repo copy)
                                ├── Non-root user + CPU / RAM / PID limits
                                └── network_mode=none (air-gapped default)
```

---

## Tech Stack

| Layer | Technology |
| --- | --- |
| **Agent & Backend** | Python 3.12+, FastAPI, Uvicorn |
| **Sandbox** | Docker + Docker SDK for Python (`SandboxManager` abstraction ready for microVMs) |
| **LLM** | LiteLLM (Gemini `gemini-3.5-flash-lite` default; OpenAI/Anthropic/Groq/OpenRouter via `.env`) |
| **Database** | SQLite (SQLAlchemy 2.0, WAL mode) |
| **Frontend** | React 18 + TypeScript + Vite |
| **Live Updates** | Server-Sent Events (SSE) |

---

## Roadmap

- [x] **Step 1:** Docker sandbox (`Dockerfile` + hardened image)
- [x] **Step 2:** `SandboxManager` abstraction & `DockerSandboxManager`
- [x] **Step 3:** Single-agent tools + ReAct loop with **retry limit = 3**
- [x] **Step 4:** FastAPI backend + SQLite persistence + SSE live streaming + security hardening
- [x] **Step 5:** React frontend (session sidebar, live timeline, Stop button, diff viewer)
- [ ] **Step 6:** MicroVM backend option (Docker Sandboxes `sbx`) & task evaluation suite

---

## Getting Started

### 1. Prerequisites
- **Docker Desktop** (running)
- **Python 3.12+**
- **Node.js 18+** (for the React dev/build tooling)
- A **Gemini API key** (or OpenAI/etc.)

### 2. Clone & Configure Environment
```bash
git clone https://github.com/Regression028/CodeVault.git
cd CodeVault
cp .env.example .env
chmod 600 .env
```
Open `.env` and paste your key next to `GEMINI_API_KEY=` (never commit `.env`).

### 3. Build the Docker Sandbox Image
```bash
docker build -t codevault-sandbox:latest backend/app/sandbox
```

### 4. Start the Backend (Terminal 1)
```bash
cd backend
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```
API docs: `http://127.0.0.1:8000/docs`

### 5. Start the Frontend (Terminal 2)
```bash
cd frontend
npm install
npm run dev
```
Open **`http://localhost:5173`** in your browser!

> **Optional terminal smoke test:** Run `cd backend && .venv/bin/python test_agent.py` to watch the agent fix a sample buggy Python module inside Docker without the UI.

---

## Security Notes

- Always keep the backend bound to `127.0.0.1` until authentication is added.
- Never mount sensitive folders (`~/.ssh`, `~/.aws`, or `CodeVault` itself) as `source_repo_path`.
- LLM API keys stay strictly on the FastAPI backend and are never passed into Docker containers.

---

## License

MIT
