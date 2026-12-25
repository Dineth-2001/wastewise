FROM ghcr.io/astral-sh/uv:0.10.2 AS uv
FROM python:3.12-slim-bookworm
COPY --from=uv /uv /uvx /bin/
WORKDIR /app/backend
ENV UV_COMPILE_BYTECODE=1
COPY backend/pyproject.toml backend/uv.lock ./
COPY ml/pyproject.toml /app/ml/
COPY ml/src /app/ml/src
RUN uv sync --locked --no-dev --no-editable
COPY backend/app ./app
COPY backend/alembic.ini ./
COPY backend/migrations ./migrations
RUN useradd --create-home wastewise
USER wastewise
EXPOSE 8000
CMD ["/app/backend/.venv/bin/uvicorn", "app.main:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000"]
