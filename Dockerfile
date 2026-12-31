FROM python:3.13-slim
COPY --from=ghcr.io/astral-sh/uv:latest /uv /usr/local/bin/uv
WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project
COPY src ./src
RUN uv sync --frozen --no-dev
RUN useradd -m app
USER app
ENV PATH="/app/.venv/bin:$PATH"
CMD ["uvicorn", "agentkit.api.main:app", "--host", "0.0.0.0", "--port", "8000"]
