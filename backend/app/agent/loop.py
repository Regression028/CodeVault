from __future__ import annotations

import json
import threading
from dataclasses import dataclass, field
from typing import Any, Callable

from app.sandbox.manager import SandboxManager

from .llm import LLMClient
from .prompts import SYSTEM_PROMPT
from .tools import TOOL_SCHEMAS, ToolExecutor

EventCallback = Callable[[str, dict[str, Any]], None]


@dataclass
class AgentResult:
    status: str  # "completed" | "retry_limit_reached" | "max_steps_reached" | "error"
    final_message: str
    diff: str
    steps_taken: int
    total_tokens: int
    failed_retries: int
    messages: list[dict[str, Any]] = field(default_factory=list)


def run_agent_loop(
    task: str,
    sandbox: SandboxManager,
    sandbox_id: str,
    llm: LLMClient,
    max_steps: int = 25,
    max_retries: int = 3,
    command_timeout_sec: int = 60,
    on_event: EventCallback | None = None,
    cancel_event: threading.Event | None = None,
) -> AgentResult:
    """Single-agent ReAct loop with a strict retry limit of `max_retries` (default 3)."""

    def emit(event_type: str, payload: dict[str, Any]) -> None:
        if on_event:
            on_event(event_type, payload)

    def cancelled(step: int, tokens: int, retries: int) -> AgentResult:
        diff = sandbox.git_diff(sandbox_id)
        msg = "Run canceled by user."
        emit("diff", {"diff": diff})
        emit("done", {"status": "canceled", "message": msg, "steps": step, "tokens": tokens})
        return AgentResult(
            status="canceled",
            final_message=msg,
            diff=diff,
            steps_taken=step,
            total_tokens=tokens,
            failed_retries=retries,
            messages=messages,
        )

    executor = ToolExecutor(
        sandbox=sandbox,
        sandbox_id=sandbox_id,
        default_timeout_sec=command_timeout_sec,
    )

    messages: list[dict[str, Any]] = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": task},
    ]

    total_tokens = 0
    consecutive_errors = 0
    failed_command_retries = 0
    last_error_signature: str | None = None

    emit("status", {"message": f"Starting agent ({llm.model}, max_retries={max_retries})"})

    for step in range(1, max_steps + 1):
        if cancel_event and cancel_event.is_set():
            return cancelled(step - 1, total_tokens, max(consecutive_errors, failed_command_retries))

        try:
            response = llm.complete(messages=messages, tools=TOOL_SCHEMAS)
        except Exception as exc:
            emit("error", {"step": step, "error": f"LLM call failed: {exc}"})
            return AgentResult(
                status="error",
                final_message=f"LLM call failed: {exc}",
                diff=sandbox.git_diff(sandbox_id),
                steps_taken=step,
                total_tokens=total_tokens,
                failed_retries=max(consecutive_errors, failed_command_retries),
                messages=messages,
            )

        total_tokens += response.tokens_used
        messages.append(response.raw_message)

        if response.content.strip():
            emit("assistant", {"step": step, "content": response.content})

        # No tool calls means the agent believes the task is finished.
        if not response.tool_calls:
            diff = sandbox.git_diff(sandbox_id)
            emit("diff", {"diff": diff})
            emit("done", {"status": "completed", "steps": step, "tokens": total_tokens})
            return AgentResult(
                status="completed",
                final_message=response.content,
                diff=diff,
                steps_taken=step,
                total_tokens=total_tokens,
                failed_retries=max(consecutive_errors, failed_command_retries),
                messages=messages,
            )

        # Execute each requested tool call inside the sandbox.
        for tc in response.tool_calls:
            if cancel_event and cancel_event.is_set():
                return cancelled(step, total_tokens, max(consecutive_errors, failed_command_retries))

            args, parse_err = tc.parse_args()
            if parse_err is not None:
                output = f"ERROR: {parse_err}"
                exit_code = 1
                duration_ms = 0
                emit("tool_call", {"step": step, "tool": tc.name, "args": tc.arguments_raw})
            else:
                emit("tool_call", {"step": step, "tool": tc.name, "args": args})
                output, exit_code, duration_ms = executor.execute(tc.name, args or {})

            emit(
                "tool_result",
                {
                    "step": step,
                    "tool": tc.name,
                    "exit_code": exit_code,
                    "duration_ms": duration_ms,
                    "output": output,
                },
            )

            messages.append(
                {
                    "role": "tool",
                    "tool_call_id": tc.id,
                    "content": output,
                }
            )

            # Retry limit tracking:
            # - `consecutive_errors` catches repeated broken tool calls in a row.
            # - `failed_command_retries` catches failed test/build loops even when
            #   the agent reads and edits files between attempts.
            if exit_code != 0:
                signature = f"{tc.name}:{json.dumps(args or {}, sort_keys=True)}"
                consecutive_errors += 1
                if tc.name == "run_command":
                    failed_command_retries += 1

                retries_used = max(consecutive_errors, failed_command_retries)
                emit(
                    "status",
                    {
                        "message": f"Attempt failed ({retries_used}/{max_retries} retries used)"
                        + (" — repeated call" if signature == last_error_signature else "")
                    },
                )
                last_error_signature = signature

                if retries_used >= max_retries:
                    diff = sandbox.git_diff(sandbox_id)
                    msg = f"Stopped after reaching retry limit ({max_retries} failed attempts)."
                    emit("diff", {"diff": diff})
                    emit("done", {"status": "retry_limit_reached", "message": msg, "steps": step})
                    return AgentResult(
                        status="retry_limit_reached",
                        final_message=msg,
                        diff=diff,
                        steps_taken=step,
                        total_tokens=total_tokens,
                        failed_retries=retries_used,
                        messages=messages,
                    )
            else:
                consecutive_errors = 0
                last_error_signature = None
                if tc.name == "run_command":
                    failed_command_retries = 0

    diff = sandbox.git_diff(sandbox_id)
    msg = f"Stopped after reaching max steps ({max_steps})."
    emit("diff", {"diff": diff})
    emit("done", {"status": "max_steps_reached", "message": msg, "steps": max_steps})
    return AgentResult(
        status="max_steps_reached",
        final_message=msg,
        diff=diff,
        steps_taken=max_steps,
        total_tokens=total_tokens,
        failed_retries=max(consecutive_errors, failed_command_retries),
        messages=messages,
    )
