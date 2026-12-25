from __future__ import annotations

from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

# Project root: CodeVault/
PROJECT_ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(PROJECT_ROOT / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # LLM
    default_model: str = "gemini/gemini-3.5-flash-lite"
    llm_api_base: str = ""

    # Agent guardrails
    max_retries: int = 3
    max_agent_steps: int = 25
    command_timeout_sec: int = 60
    max_output_chars: int = 12000

    # Docker sandbox
    sandbox_image: str = "codevault-sandbox:latest"
    sandbox_memory_limit: str = "512m"
    sandbox_cpu_limit: float = 1.0
    sandbox_pids_limit: int = 128
    sandbox_network_mode: str = "none"

    # Storage & CORS
    database_path: str = "./data/codevault.db"
    workspaces_dir: str = "./data/workspaces"
    cors_origins: str = "http://localhost:5173"

    @property
    def resolved_database_path(self) -> Path:
        p = Path(self.database_path)
        return p if p.is_absolute() else (PROJECT_ROOT / p).resolve()

    @property
    def resolved_workspaces_dir(self) -> Path:
        p = Path(self.workspaces_dir)
        return p if p.is_absolute() else (PROJECT_ROOT / p).resolve()

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


settings = Settings()
