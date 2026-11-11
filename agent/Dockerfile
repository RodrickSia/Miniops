# syntax=docker/dockerfile:1.7
FROM python:3.12-slim
COPY --from=ghcr.io/astral-sh/uv:0.9 /uv /bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never
WORKDIR /opt/agent
COPY pyproject.toml uv.lock ./
RUN --mount=type=cache,target=/root/.cache/uv uv sync --frozen --no-dev --no-install-project
COPY minibricks_agent ./minibricks_agent
RUN --mount=type=cache,target=/root/.cache/uv uv sync --frozen --no-dev
ENV PATH="/opt/agent/.venv/bin:$PATH" PYTHONUNBUFFERED=1 MB_STATE_DIR=/var/lib/minibricks
# The agent drives the host's Docker daemon through its socket, so it runs as root inside its container.
VOLUME /var/lib/minibricks
ENTRYPOINT ["minibricks-agent"]
