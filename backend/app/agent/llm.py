from __future__ import annotations

import json
import os
from dataclasses import dataclass
from typing import Any

import litellm

# Silence noisy telemetry/info logs from LiteLLM
litellm.telemetry = False


@dataclass
class ToolCall:
    id: str
    name: str
    arguments_raw: str

    def parse_args(self) -> tuple[dict[str, Any] | None, str | None]:
        """Parse JSON tool arguments; return (args, error_message)."""
        try:
            parsed = json.loads(self.arguments_raw or "{}")
            if not isinstance(parsed, dict):
                return None, "Tool arguments must be a JSON object."
            return parsed, None
        except json.JSONDecodeError as exc:
            return None, f"Invalid JSON arguments: {exc}"


@dataclass
class LLMResponse:
    content: str
    tool_calls: list[ToolCall]
    tokens_used: int
    raw_message: dict[str, Any]


class LLMClient:
    """Provider-agnostic LLM wrapper (Gemini by default, OpenAI/etc. via 1-line model swap)."""

    def __init__(self, model: str | None = None, api_base: str | None = None) -> None:
        self.model = model or os.getenv("DEFAULT_MODEL", "gemini/gemini-3.5-flash-lite")
        self.api_base = api_base or os.getenv("LLM_API_BASE") or None

    def complete(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
    ) -> LLMResponse:
        kwargs: dict[str, Any] = {
            "model": self.model,
            "messages": messages,
            "tools": tools,
            "tool_choice": "auto",
        }
        if self.api_base:
            kwargs["api_base"] = self.api_base

        response = litellm.completion(**kwargs)
        msg = response.choices[0].message

        tool_calls: list[ToolCall] = []
        for tc in getattr(msg, "tool_calls", None) or []:
            tool_calls.append(
                ToolCall(
                    id=tc.id,
                    name=tc.function.name,
                    arguments_raw=tc.function.arguments or "{}",
                )
            )

        usage = getattr(response, "usage", None)
        tokens_used = int(getattr(usage, "total_tokens", 0) or 0)

        # Keep a clean JSON-serializable assistant message for history / SQLite
        raw_message: dict[str, Any] = {
            "role": "assistant",
            "content": msg.content or "",
        }
        if tool_calls:
            raw_message["tool_calls"] = [
                {
                    "id": tc.id,
                    "type": "function",
                    "function": {"name": tc.name, "arguments": tc.arguments_raw},
                }
                for tc in tool_calls
            ]

        return LLMResponse(
            content=msg.content or "",
            tool_calls=tool_calls,
            tokens_used=tokens_used,
            raw_message=raw_message,
        )
