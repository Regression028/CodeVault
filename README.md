# CodeVault

An autonomous coding agent that executes code, edits files, and runs tests inside an isolated **Docker sandbox**—with a **FastAPI** backend, **SQLite** storage, and a **React** frontend.

> **Status:** Early development (building step by step)

---

## Architecture

```text
React UI  ──(REST + SSE)──▶  FastAPI Backend (Control Plane)
                                ├── Single-Agent Loop (Python)
                                ├── Public LLM API (provider-agnostic)
                                ├── SQLite Database (sessions, messages, step logs)
                                └── Docker SDK Manager
                                       │
                                       ▼
                             Docker Sandbox Container (Execution Plane)
                                ├── /workspace (isolated repo copy)
                                ├── Non-root user + CPU / RAM / PID limits
                                └── Restricted or disabled network access
```

**Design principle:** LLM API keys, database access, and agent logic stay strictly on the **backend**. The **Docker container** only executes commands and edits files inside `/workspace`.

---

## Tech Stack

| Layer | Technology |
| --- | --- |
| **Agent & Backend** | Python 3.12+, FastAPI |
| **Sandbox** | Docker + Docker SDK for Python |
| **LLM** | Any public LLM (via LiteLLM / OpenAI-compatible API) |
| **Database** | SQLite (with SQLAlchemy / SQLModel) |
| **Frontend** | React + TypeScript (Vite) |
| **Live Updates** | Server-Sent Events (SSE) |

---

## Prerequisites

- **Python** 3.12+
- **Node.js** 18+ (and `npm`)
- **Docker Desktop** (running locally)
- An API key for any supported public LLM provider (e.g., OpenAI, Gemini, Anthropic, Groq, OpenRouter)

---

## Roadmap

- [ ] **Step 1:** Docker sandbox (`Dockerfile` + container lifecycle & command execution)
- [ ] **Step 2:** Core agent tools (`list_files`, `search_files`, `read_file`, `edit_file`, `write_file`, `run_command`, `git_diff`)
- [ ] **Step 3:** Single-agent ReAct loop with step limits, output truncation, and loop detection
- [ ] **Step 4:** FastAPI backend + SQLite persistence + SSE live event streaming
- [ ] **Step 5:** React frontend (session sidebar, live timeline, diff viewer)
- [ ] **Step 6:** Security hardening & evaluation on sample coding tasks

---

## Security Goals

- Run untrusted code as a **non-root user** inside the container
- Enforce **CPU, memory, PID, and command timeout** limits
- Isolate `/workspace` per session and prevent path traversal / symlink escapes
- Keep **LLM API keys and host secrets out** of the sandbox container
- Support **air-gapped execution** (`network_mode="none"`) by default

---

## Getting Started

*Setup commands will be filled in as each component is implemented.*

1. Clone this repository:
   ```bash
   git clone https://github.com/Regression028/CodeVault.git
   cd CodeVault
   ```
2. Follow the setup instructions added in upcoming milestones.

---

## License

MIT *(update if you prefer a different license)*
