FROM ghcr.io/astral-sh/uv:0.6.14-python3.12-bookworm-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy

WORKDIR /app

RUN groupadd --system mcp && useradd --system --gid mcp --create-home mcp && chown mcp:mcp /app

COPY --chown=mcp:mcp pyproject.toml uv.lock ./
USER mcp
RUN uv sync --locked --no-dev --no-install-project

COPY --chown=mcp:mcp README.md LICENSE ./
COPY --chown=mcp:mcp src ./src
RUN uv sync --locked --no-dev

EXPOSE 8000

CMD ["/app/.venv/bin/our-groceries-mcp", "--transport", "streamable-http", "--host", "0.0.0.0"]
