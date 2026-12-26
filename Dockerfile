FROM python:3.12-slim

WORKDIR /app

COPY --from=ghcr.io/astral-sh/uv:0.6 /uv /usr/local/bin/uv
COPY pyproject.toml uv.lock .python-version README.md ./
COPY src ./src
COPY data ./data
COPY scripts ./scripts

RUN uv sync --frozen --no-dev

ENV SHADOWGATE_HOST=127.0.0.1
ENV SHADOWGATE_PORT=8813

EXPOSE 8813

CMD ["uv", "run", "--no-sync", "shadowgate", "serve", "--host", "127.0.0.1", "--port", "8813"]
