FROM python:3.12-slim
COPY --from=ghcr.io/astral-sh/uv:0.5 /uv /usr/local/bin/uv
WORKDIR /app/backend
COPY backend/pyproject.toml backend/uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project
COPY backend/ ./
COPY goldset/ /app/goldset/
RUN uv sync --frozen --no-dev
ENV PATH="/app/backend/.venv/bin:$PATH"
CMD ["sh", "-c", "alembic upgrade head && uvicorn aerodoc.api:app --host 0.0.0.0 --port 8000"]
