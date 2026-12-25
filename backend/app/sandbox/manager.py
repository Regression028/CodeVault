from __future__ import annotations

import shlex
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass
from pathlib import Path

import docker
from docker.errors import NotFound

DEFAULT_IMAGE = "codevault-sandbox:latest"
DEFAULT_MAX_OUTPUT_CHARS = 12_000


def truncate_output(text: str, max_chars: int = DEFAULT_MAX_OUTPUT_CHARS) -> tuple[str, bool]:
    """Keep the head and tail of long command outputs so logs don't overflow the LLM context."""
    if len(text) <= max_chars:
        return text, False
    head_len = int(max_chars * 0.6)
    tail_len = max_chars - head_len
    omitted = len(text) - max_chars
    return (
        f"{text[:head_len]}\n\n... [truncated {omitted} chars] ...\n\n{text[-tail_len:]}",
        True,
    )


@dataclass
class CommandResult:
    exit_code: int
    stdout: str
    stderr: str
    duration_ms: int
    truncated: bool = False


class SandboxManager(ABC):
    """Interface for isolated execution backends (Docker containers now, microVMs later)."""

    @abstractmethod
    def start(self, session_id: str, workspace_path: Path) -> str:
        """Start a sandbox for the given session workspace and return its ID."""

    @abstractmethod
    def exec_command(
        self, sandbox_id: str, command: str, timeout_sec: int = 60
    ) -> CommandResult:
        """Run a shell command inside the sandbox with a hard timeout."""

    @abstractmethod
    def git_diff(self, sandbox_id: str) -> str:
        """Return git status + diff for changes made inside /workspace."""

    @abstractmethod
    def stop_and_remove(self, sandbox_id: str) -> None:
        """Tear down the sandbox cleanly."""


class DockerSandboxManager(SandboxManager):
    """Runs each session inside a hardened Docker container."""

    def __init__(
        self,
        image: str = DEFAULT_IMAGE,
        mem_limit: str = "512m",
        cpu_limit: float = 1.0,
        pids_limit: int = 128,
        network_mode: str = "none",
        max_output_chars: int = DEFAULT_MAX_OUTPUT_CHARS,
    ) -> None:
        self.image = image
        self.mem_limit = mem_limit
        self.cpu_limit = cpu_limit
        self.pids_limit = pids_limit
        self.network_mode = network_mode
        self.max_output_chars = max_output_chars
        self.client = docker.from_env()

    def start(self, session_id: str, workspace_path: Path) -> str:
        resolved = workspace_path.resolve()
        resolved.mkdir(parents=True, exist_ok=True)

        container = self.client.containers.run(
            image=self.image,
            name=f"codevault-{session_id[:12]}",
            detach=True,
            user="sandbox",
            working_dir="/workspace",
            volumes={str(resolved): {"bind": "/workspace", "mode": "rw"}},
            mem_limit=self.mem_limit,
            nano_cpus=int(self.cpu_limit * 1_000_000_000),
            pids_limit=self.pids_limit,
            network_mode=self.network_mode,
            cap_drop=["ALL"],
            security_opt=["no-new-privileges"],
            environment={
                "CI": "true",
                "GIT_PAGER": "cat",
                "TERM": "dumb",
                "PYTHONDONTWRITEBYTECODE": "1",
            },
        )

        # Ensure /workspace is a git repo so `git diff` always captures agent edits
        init_cmd = (
            "if [ ! -d .git ]; then "
            "git init -q && git add -A && "
            "git commit -q --allow-empty -m 'initial workspace snapshot'; "
            "fi"
        )
        self.exec_command(container.id, init_cmd, timeout_sec=30)
        return container.id

    def exec_command(
        self, sandbox_id: str, command: str, timeout_sec: int = 60
    ) -> CommandResult:
        container = self.client.containers.get(sandbox_id)
        # Wrap with coreutils `timeout -k 5` so hung commands are reliably killed
        wrapped = f"timeout -k 5 {int(timeout_sec)} bash -lc {shlex.quote(command)}"

        started = time.perf_counter()
        exec_result = container.exec_run(
            cmd=["bash", "-c", wrapped],
            workdir="/workspace",
            user="sandbox",
            demux=True,
        )
        duration_ms = int((time.perf_counter() - started) * 1000)

        raw_stdout, raw_stderr = exec_result.output or (b"", b"")
        stdout_text = (raw_stdout or b"").decode("utf-8", errors="replace")
        stderr_text = (raw_stderr or b"").decode("utf-8", errors="replace")

        stdout_text, out_trunc = truncate_output(stdout_text, self.max_output_chars)
        stderr_text, err_trunc = truncate_output(stderr_text, self.max_output_chars)

        if exec_result.exit_code == 124:
            stderr_text = f"{stderr_text}\n[Command timed out after {timeout_sec}s]".strip()

        return CommandResult(
            exit_code=exec_result.exit_code,
            stdout=stdout_text,
            stderr=stderr_text,
            duration_ms=duration_ms,
            truncated=out_trunc or err_trunc,
        )

    def git_diff(self, sandbox_id: str) -> str:
        status = self.exec_command(sandbox_id, "git status --short", timeout_sec=15)
        diff = self.exec_command(sandbox_id, "git diff", timeout_sec=15)
        untracked = self.exec_command(
            sandbox_id, "git ls-files --others --exclude-standard", timeout_sec=15
        )
        parts = []
        if status.stdout.strip():
            parts.append(f"### Changed files\n{status.stdout.strip()}")
        diff_chunks = []
        if diff.stdout.strip():
            diff_chunks.append(diff.stdout.strip())
        for rel in untracked.stdout.splitlines():
            rel = rel.strip()
            if not rel:
                continue
            # `git diff --no-index` exits 1 when files differ, which is expected
            new_diff = self.exec_command(
                sandbox_id,
                f"git diff --no-index -- /dev/null {shlex.quote(rel)}",
                timeout_sec=10,
            )
            if new_diff.stdout.strip():
                diff_chunks.append(new_diff.stdout.strip())
        if diff_chunks:
            parts.append("### Diff\n" + "\n\n".join(diff_chunks))
        return "\n\n".join(parts) if parts else "(no changes)"

    def stop_and_remove(self, sandbox_id: str) -> None:
        try:
            container = self.client.containers.get(sandbox_id)
            container.remove(force=True)
        except NotFound:
            pass
