# CodeVault Sandbox Image
# A lightweight, isolated Linux environment where the AI agent runs commands.
FROM python:3.12-slim

# Keep Python output unbuffered and prevent interactive prompts from hanging
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    CI=true \
    GIT_PAGER=cat \
    TERM=dumb

# Minimal dev tools the agent needs to inspect, edit, and test repos
RUN apt-get update && apt-get install -y --no-install-recommends \
    bash \
    git \
    ripgrep \
    coreutils \
    findutils \
    curl \
    jq \
    && rm -rf /var/lib/apt/lists/*

# Pre-install pytest so tests work even when internet access is turned off
RUN pip install --no-cache-dir pytest

# Create a non-root user so agent commands never run as root inside the container
RUN groupadd -g 1000 sandbox \
    && useradd -m -u 1000 -g 1000 -s /bin/bash sandbox \
    && mkdir -p /workspace \
    && chown -R sandbox:sandbox /workspace

# Default git identity for tracking agent changes (git diff)
RUN git config --system user.name "CodeVault Agent" \
    && git config --system user.email "agent@codevault.local" \
    && git config --system safe.directory /workspace

USER sandbox
WORKDIR /workspace

# Keep the container alive so we can run multiple commands inside the same session
CMD ["sleep", "infinity"]
