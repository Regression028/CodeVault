"""Quick end-to-end test for Step 3: Docker sandbox + Gemini single-agent loop.

Run from the `backend/` folder:
    .venv/bin/python test_agent.py
"""

from __future__ import annotations

import os
import shutil
import uuid
from pathlib import Path

from dotenv import load_dotenv

from app.agent import LLMClient, run_agent_loop
from app.sandbox import DockerSandboxManager

PROJECT_ROOT = Path(__file__).resolve().parents[1]
load_dotenv(PROJECT_ROOT / ".env")


def make_sample_workspace(workspace_dir: Path) -> None:
    """Create a tiny buggy Python repo so we can watch the agent fix it."""
    if workspace_dir.exists():
        shutil.rmtree(workspace_dir)
    workspace_dir.mkdir(parents=True, exist_ok=True)

    # Intentional bug: subtracts instead of adding
    (workspace_dir / "math_utils.py").write_text(
        "def add(a: int, b: int) -> int:\n    return a - b\n",
        encoding="utf-8",
    )
    (workspace_dir / "test_math_utils.py").write_text(
        "from math_utils import add\n\n"
        "def test_add():\n"
        "    assert add(2, 3) == 5\n"
        "    assert add(-1, 1) == 0\n",
        encoding="utf-8",
    )


def print_event(event_type: str, payload: dict) -> None:
    if event_type == "status":
        print(f"\n[STATUS] {payload['message']}")
    elif event_type == "assistant":
        print(f"\n[AGENT step {payload['step']}] {payload['content']}")
    elif event_type == "tool_call":
        print(f"  -> CALL {payload['tool']}({payload['args']})")
    elif event_type == "tool_result":
        preview = payload["output"].strip()
        if len(preview) > 400:
            preview = preview[:400] + "\n     ... (truncated in console preview)"
        print(
            f"  <- RESULT {payload['tool']} "
            f"[exit={payload['exit_code']}, {payload['duration_ms']}ms]\n     "
            + preview.replace("\n", "\n     ")
        )
    elif event_type == "diff":
        print(f"\n[FINAL DIFF]\n{payload['diff']}")
    elif event_type == "error":
        print(f"\n[ERROR step {payload['step']}] {payload['error']}")
    elif event_type == "done":
        print(f"\n[DONE] status={payload['status']} steps={payload.get('steps')} tokens={payload.get('tokens', 0)}")


def main() -> None:
    model = os.getenv("DEFAULT_MODEL", "gemini/gemini-3.5-flash-lite")
    if model.startswith("gemini/") and not os.getenv("GEMINI_API_KEY"):
        raise SystemExit(
            "GEMINI_API_KEY is empty! Open CodeVault/.env, paste your key, and re-run."
        )

    session_id = uuid.uuid4().hex[:12]
    workspace_dir = PROJECT_ROOT / "data" / "workspaces" / f"test-{session_id}"
    make_sample_workspace(workspace_dir)

    sandbox = DockerSandboxManager(
        image=os.getenv("SANDBOX_IMAGE", "codevault-sandbox:latest"),
        mem_limit=os.getenv("SANDBOX_MEMORY_LIMIT", "512m"),
        cpu_limit=float(os.getenv("SANDBOX_CPU_LIMIT", "1.0")),
        pids_limit=int(os.getenv("SANDBOX_PIDS_LIMIT", "128")),
        network_mode=os.getenv("SANDBOX_NETWORK_MODE", "none"),
        max_output_chars=int(os.getenv("MAX_OUTPUT_CHARS", "12000")),
    )

    sandbox_id = sandbox.start(session_id, workspace_dir)
    try:
        llm = LLMClient(model=model)
        result = run_agent_loop(
            task="Run pytest, find why the test fails, fix the bug in math_utils.py, and re-run pytest to confirm it passes.",
            sandbox=sandbox,
            sandbox_id=sandbox_id,
            llm=llm,
            max_steps=int(os.getenv("MAX_AGENT_STEPS", "25")),
            max_retries=int(os.getenv("MAX_RETRIES", "3")),
            command_timeout_sec=int(os.getenv("COMMAND_TIMEOUT_SEC", "60")),
            on_event=print_event,
        )
        print(f"\nSummary: status={result.status}, steps={result.steps_taken}, failed_retries={result.failed_retries}")
    finally:
        sandbox.stop_and_remove(sandbox_id)
        print(f"Cleaned up container for session {session_id}. Workspace kept at: {workspace_dir}")


if __name__ == "__main__":
    main()
