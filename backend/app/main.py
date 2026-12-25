from __future__ import annotations

import asyncio
import io
import json
import os
import re
import shutil
import threading
import uuid
import zipfile
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, AsyncGenerator

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from app.agent import LLMClient, run_agent_loop
from app.config import PROJECT_ROOT, settings
from app.db import SessionLocal, SessionRecord, append_event, init_db
from app.sandbox import DockerSandboxManager

# Load provider API keys (GEMINI_API_KEY, OPENAI_API_KEY, etc.) into process env
load_dotenv(PROJECT_ROOT / ".env")


class EventBus:
    """Thread-safe pub/sub connecting background agent threads to SSE streams."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._subscribers: dict[str, list[tuple[asyncio.AbstractEventLoop, asyncio.Queue]]] = {}

    def subscribe(self, session_id: str) -> tuple[asyncio.AbstractEventLoop, asyncio.Queue]:
        loop = asyncio.get_running_loop()
        queue: asyncio.Queue = asyncio.Queue()
        with self._lock:
            self._subscribers.setdefault(session_id, []).append((loop, queue))
        return loop, queue

    def unsubscribe(
        self, session_id: str, sub: tuple[asyncio.AbstractEventLoop, asyncio.Queue]
    ) -> None:
        with self._lock:
            subs = self._subscribers.get(session_id, [])
            if sub in subs:
                subs.remove(sub)
            if not subs and session_id in self._subscribers:
                del self._subscribers[session_id]

    def publish(self, session_id: str, event_data: dict[str, Any]) -> None:
        with self._lock:
            subs = list(self._subscribers.get(session_id, []))
        for loop, queue in subs:
            loop.call_soon_threadsafe(queue.put_nowait, event_data)


event_bus = EventBus()
cancel_flags: dict[str, threading.Event] = {}
active_threads: dict[str, threading.Thread] = {}
_sandbox_singleton: DockerSandboxManager | None = None

COPY_IGNORE_PATTERNS = shutil.ignore_patterns(
    ".git",
    "node_modules",
    ".venv",
    "venv",
    "__pycache__",
    ".pytest_cache",
    ".DS_Store",
    ".env",
    ".env.*",
    "*.pem",
    "*.key",
    "*.p12",
    "*.pfx",
    "id_rsa*",
    "id_ed25519*",
    ".netrc",
)

SECRET_ENV_VARS = (
    "GEMINI_API_KEY",
    "OPENAI_API_KEY",
    "ANTHROPIC_API_KEY",
    "GROQ_API_KEY",
    "OPENROUTER_API_KEY",
)

_SECRET_PATTERN = re.compile(
    r"(AIza[0-9A-Za-z_-]{20,}|AQ\.[0-9A-Za-z_-]{20,}|sk-[0-9A-Za-z_-]{20,}|Bearer\s+[0-9A-Za-z._-]{20,})"
)

_BLOCKED_SOURCE_ROOTS = (
    Path("/etc"),
    Path("/var"),
    Path("/usr"),
    Path("/System"),
    Path("/Library"),
    Path.home() / ".ssh",
    Path.home() / ".aws",
    Path.home() / ".gnupg",
    Path.home() / ".config",
    Path.home() / ".docker",
)


def redact_secrets(text: str) -> str:
    """Scrub loaded API keys and common token patterns before persisting or streaming text."""
    if not text:
        return text
    cleaned = text
    for var in SECRET_ENV_VARS:
        val = os.getenv(var, "").strip()
        if len(val) >= 8:
            cleaned = cleaned.replace(val, "[REDACTED]")
    return _SECRET_PATTERN.sub("[REDACTED]", cleaned)


def _safe_copy_ignore(directory: str, entries: list[str]) -> set[str]:
    """Ignore secret files, build artifacts, and any symlinks when copying a repo."""
    ignored = set(COPY_IGNORE_PATTERNS(directory, entries))
    base = Path(directory)
    for name in entries:
        if (base / name).is_symlink():
            ignored.add(name)
    return ignored


def _is_blocked_source(src: Path) -> bool:
    home = Path.home().resolve()
    root = PROJECT_ROOT.resolve()
    if src == Path("/") or src == home:
        return True
    if src == root or root.is_relative_to(src) or src.is_relative_to(root):
        return True
    for blocked in _BLOCKED_SOURCE_ROOTS:
        b = blocked.resolve()
        if src == b or src.is_relative_to(b):
            return True
    return False


def get_sandbox() -> DockerSandboxManager:
    global _sandbox_singleton
    if _sandbox_singleton is None:
        _sandbox_singleton = DockerSandboxManager(
            image=settings.sandbox_image,
            mem_limit=settings.sandbox_memory_limit,
            cpu_limit=settings.sandbox_cpu_limit,
            pids_limit=settings.sandbox_pids_limit,
            network_mode=settings.sandbox_network_mode,
            max_output_chars=settings.max_output_chars,
        )
    return _sandbox_singleton


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncGenerator[None, None]:
    init_db()
    settings.resolved_workspaces_dir.mkdir(parents=True, exist_ok=True)
    yield


app = FastAPI(title="CodeVault API", version="0.1.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


class CreateSessionRequest(BaseModel):
    title: str = Field(default="New task", max_length=200)
    source_repo_path: str | None = None
    model: str | None = None


class RunPromptRequest(BaseModel):
    prompt: str = Field(min_length=1, max_length=20_000)


def _prepare_workspace(session_id: str, source_repo_path: str | None) -> Path:
    workspace = settings.resolved_workspaces_dir / session_id
    cleaned = (source_repo_path or "").strip()
    if cleaned:
        src = Path(cleaned).expanduser().resolve()
        if not src.exists() or not src.is_dir():
            raise HTTPException(
                status_code=400,
                detail="source_repo_path does not exist or is not a directory.",
            )
        if _is_blocked_source(src):
            raise HTTPException(
                status_code=400,
                detail="source_repo_path points to a protected directory and cannot be mounted.",
            )
        try:
            shutil.copytree(src, workspace, symlinks=True, ignore=_safe_copy_ignore)
        except OSError as exc:
            if workspace.exists():
                shutil.rmtree(workspace, ignore_errors=True)
            raise HTTPException(
                status_code=400,
                detail=(
                    f"Could not copy source_repo_path ({exc.__class__.__name__}: "
                    f"{exc.strerror or 'permission or I/O error'})."
                ),
            ) from exc
    else:
        workspace.mkdir(parents=True, exist_ok=True)
    return workspace


def _sanitize_payload(payload: dict[str, Any]) -> dict[str, Any]:
    sanitized: dict[str, Any] = {}
    for k, v in payload.items():
        if isinstance(v, str):
            sanitized[k] = redact_secrets(v)
        elif isinstance(v, dict):
            sanitized[k] = _sanitize_payload(v)
        else:
            sanitized[k] = v
    return sanitized


def _emit_and_store(session_id: str, event_type: str, payload: dict[str, Any]) -> None:
    record = append_event(session_id, event_type, _sanitize_payload(payload))
    event_bus.publish(session_id, record)


def _run_session_worker(
    session_id: str,
    prompt: str,
    model: str,
    workspace_path: Path,
    cancel_event: threading.Event,
) -> None:
    sandbox_id: str | None = None
    try:
        sandbox = get_sandbox()
        with SessionLocal() as db:
            rec = db.get(SessionRecord, session_id)
            if not rec:
                return
            sandbox_id = rec.sandbox_id

        if not sandbox_id:
            _emit_and_store(session_id, "status", {"message": "Starting Docker sandbox..."})
            sandbox_id = sandbox.start(session_id, workspace_path)
            with SessionLocal() as db:
                rec = db.get(SessionRecord, session_id)
                if rec:
                    rec.sandbox_id = sandbox_id
                    db.commit()

        llm = LLMClient(model=model, api_base=settings.llm_api_base or None)
        result = run_agent_loop(
            task=prompt,
            sandbox=sandbox,
            sandbox_id=sandbox_id,
            llm=llm,
            max_steps=settings.max_agent_steps,
            max_retries=settings.max_retries,
            command_timeout_sec=settings.command_timeout_sec,
            on_event=lambda et, pl: _emit_and_store(session_id, et, pl),
            cancel_event=cancel_event,
        )

        with SessionLocal() as db:
            rec = db.get(SessionRecord, session_id)
            if rec:
                rec.status = result.status
                rec.steps_taken += result.steps_taken
                rec.total_tokens += result.total_tokens
                db.commit()

    except Exception as exc:
        _emit_and_store(session_id, "error", {"error": str(exc)})
        _emit_and_store(session_id, "done", {"status": "error", "message": str(exc)})
        with SessionLocal() as db:
            rec = db.get(SessionRecord, session_id)
            if rec:
                rec.status = "error"
                db.commit()
    finally:
        cancel_flags.pop(session_id, None)
        active_threads.pop(session_id, None)


@app.get("/api/health")
def health() -> dict[str, Any]:
    docker_ok = False
    docker_error = None
    try:
        get_sandbox().client.ping()
        docker_ok = True
    except Exception:
        docker_error = "Docker engine is not running or unreachable."

    return {
        "status": "ok",
        "docker_available": docker_ok,
        "docker_error": docker_error,
        "default_model": settings.default_model,
        "max_retries": settings.max_retries,
        "max_steps": settings.max_agent_steps,
        "network_mode": settings.sandbox_network_mode,
    }


@app.get("/api/sessions")
def list_sessions() -> list[dict[str, Any]]:
    with SessionLocal() as db:
        rows = db.query(SessionRecord).order_by(SessionRecord.created_at.desc()).all()
        return [r.to_dict() for r in rows]


@app.post("/api/sessions", status_code=201)
def create_session(body: CreateSessionRequest) -> dict[str, Any]:
    session_id = uuid.uuid4().hex[:12]
    workspace = _prepare_workspace(session_id, body.source_repo_path)
    model = (body.model or "").strip() or settings.default_model

    with SessionLocal() as db:
        rec = SessionRecord(
            id=session_id,
            title=body.title.strip() or "New task",
            model=model,
            status="idle",
            source_repo_path=body.source_repo_path,
            workspace_path=str(workspace),
        )
        db.add(rec)
        db.commit()
        db.refresh(rec)
        return rec.to_dict()


@app.get("/api/sessions/{session_id}")
def get_session(session_id: str) -> dict[str, Any]:
    with SessionLocal() as db:
        rec = db.get(SessionRecord, session_id)
        if not rec:
            raise HTTPException(status_code=404, detail="Session not found")
        data = rec.to_dict()
        data["events"] = [ev.to_dict() for ev in rec.events]
        return data


@app.post("/api/sessions/{session_id}/run")
def run_session(session_id: str, body: RunPromptRequest) -> dict[str, Any]:
    if session_id in active_threads and active_threads[session_id].is_alive():
        raise HTTPException(status_code=409, detail="Session is already running")

    with SessionLocal() as db:
        rec = db.get(SessionRecord, session_id)
        if not rec:
            raise HTTPException(status_code=404, detail="Session not found")
        rec.status = "running"
        model = rec.model
        workspace_path = Path(rec.workspace_path)
        db.commit()

    _emit_and_store(session_id, "user", {"content": body.prompt})

    cancel_event = threading.Event()
    cancel_flags[session_id] = cancel_event
    thread = threading.Thread(
        target=_run_session_worker,
        args=(session_id, body.prompt, model, workspace_path, cancel_event),
        daemon=True,
    )
    active_threads[session_id] = thread
    thread.start()

    return {"status": "running", "session_id": session_id}


@app.post("/api/sessions/{session_id}/cancel")
def cancel_session(session_id: str) -> dict[str, Any]:
    flag = cancel_flags.get(session_id)
    if not flag:
        return {"status": "not_running", "session_id": session_id}
    flag.set()
    _emit_and_store(session_id, "status", {"message": "Cancellation requested..."})
    return {"status": "canceling", "session_id": session_id}


@app.get("/api/sessions/{session_id}/stream")
async def stream_session(session_id: str) -> StreamingResponse:
    with SessionLocal() as db:
        if not db.get(SessionRecord, session_id):
            raise HTTPException(status_code=404, detail="Session not found")

    sub = event_bus.subscribe(session_id)
    _, queue = sub

    async def event_generator() -> AsyncGenerator[str, None]:
        try:
            yield ": connected\n\n"
            while True:
                try:
                    event_data = await asyncio.wait_for(queue.get(), timeout=15.0)
                    yield f"data: {json.dumps(event_data)}\n\n"
                except asyncio.TimeoutError:
                    # Keep-alive comment prevents proxies/browsers from closing idle SSE streams
                    yield ": ping\n\n"
        finally:
            event_bus.unsubscribe(session_id, sub)

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@app.get("/api/sessions/{session_id}/diff")
def get_diff(session_id: str) -> dict[str, Any]:
    with SessionLocal() as db:
        rec = db.get(SessionRecord, session_id)
        if not rec:
            raise HTTPException(status_code=404, detail="Session not found")
        sandbox_id = rec.sandbox_id

    if not sandbox_id:
        return {"diff": "(sandbox not started yet)"}
    try:
        diff = get_sandbox().git_diff(sandbox_id)
    except Exception as exc:
        return {"diff": f"(could not read diff: {exc})"}
    return {"diff": diff}


WORKSPACE_SKIP_DIRS = {".git", "__pycache__", "node_modules", ".pytest_cache", ".venv", "venv"}
MAX_PREVIEW_BYTES = 200_000


def _get_workspace_root(session_id: str) -> Path:
    with SessionLocal() as db:
        rec = db.get(SessionRecord, session_id)
        if not rec:
            raise HTTPException(status_code=404, detail="Session not found")
        workspace = Path(rec.workspace_path).resolve()
    if not workspace.exists():
        raise HTTPException(status_code=404, detail="Workspace directory not found")
    return workspace


def _resolve_safe_workspace_file(workspace: Path, rel_path: str) -> Path:
    if not rel_path or rel_path.startswith("/") or "\\" in rel_path:
        raise HTTPException(status_code=400, detail="Invalid file path")
    candidate = workspace / rel_path
    if candidate.is_symlink():
        raise HTTPException(status_code=400, detail="Symlinks are not allowed")
    resolved = candidate.resolve()
    if resolved == workspace or not resolved.is_relative_to(workspace):
        raise HTTPException(status_code=400, detail="Path escapes workspace")
    if not resolved.is_file():
        raise HTTPException(status_code=404, detail="File not found")
    return resolved


@app.get("/api/sessions/{session_id}/files")
def list_workspace_files(session_id: str) -> dict[str, Any]:
    workspace = _get_workspace_root(session_id)
    files: list[dict[str, Any]] = []
    for cur, dirs, names in os.walk(workspace):
        dirs[:] = sorted(d for d in dirs if d not in WORKSPACE_SKIP_DIRS)
        cur_path = Path(cur)
        for name in sorted(names):
            full = cur_path / name
            if full.is_symlink():
                continue
            rel = full.relative_to(workspace).as_posix()
            try:
                size = full.stat().st_size
            except OSError:
                continue
            files.append({"path": rel, "size": size})
            if len(files) >= 500:
                return {"files": files, "truncated": True}
    return {"files": files, "truncated": False}


@app.get("/api/sessions/{session_id}/file")
def read_workspace_file(
    session_id: str,
    path: str = Query(..., min_length=1, max_length=500),
) -> dict[str, Any]:
    workspace = _get_workspace_root(session_id)
    target = _resolve_safe_workspace_file(workspace, path)
    size = target.stat().st_size
    if size > MAX_PREVIEW_BYTES:
        raise HTTPException(
            status_code=413,
            detail=f"File is too large to preview ({size} bytes). Use Download ZIP.",
        )
    content = target.read_text(encoding="utf-8", errors="replace")
    return {"path": path, "size": size, "content": content}


@app.get("/api/sessions/{session_id}/download")
def download_workspace_zip(session_id: str) -> StreamingResponse:
    workspace = _get_workspace_root(session_id)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, mode="w", compression=zipfile.ZIP_DEFLATED) as zf:
        for cur, dirs, names in os.walk(workspace):
            dirs[:] = sorted(d for d in dirs if d not in WORKSPACE_SKIP_DIRS)
            cur_path = Path(cur)
            for name in sorted(names):
                full = cur_path / name
                if full.is_symlink() or not full.is_file():
                    continue
                arcname = full.relative_to(workspace).as_posix()
                zf.write(full, arcname=arcname)
    buf.seek(0)
    filename = f"codevault-{session_id}.zip"
    return StreamingResponse(
        buf,
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@app.delete("/api/sessions/{session_id}")
def delete_session(session_id: str) -> dict[str, Any]:
    flag = cancel_flags.get(session_id)
    if flag:
        flag.set()

    with SessionLocal() as db:
        rec = db.get(SessionRecord, session_id)
        if not rec:
            raise HTTPException(status_code=404, detail="Session not found")
        sandbox_id = rec.sandbox_id
        workspace_path = Path(rec.workspace_path)
        db.delete(rec)
        db.commit()

    if sandbox_id:
        try:
            get_sandbox().stop_and_remove(sandbox_id)
        except Exception:
            pass

    if workspace_path.exists():
        shutil.rmtree(workspace_path, ignore_errors=True)

    return {"deleted": True, "session_id": session_id}
