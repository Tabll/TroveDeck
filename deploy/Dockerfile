FROM python:3.14.8-slim-bookworm AS base
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 UV_PROJECT_ENVIRONMENT=/opt/venv PATH=/opt/venv/bin:$PATH
WORKDIR /app
RUN pip install --no-cache-dir uv==0.13.0
COPY pyproject.toml uv.lock LICENSE ./
FROM base AS service
RUN --mount=type=cache,target=/root/.cache/uv UV_CACHE_DIR=/root/.cache/uv uv sync --frozen --no-dev --no-install-project
COPY src ./src
RUN --mount=type=cache,target=/root/.cache/uv UV_CACHE_DIR=/root/.cache/uv uv sync --frozen --no-dev --no-editable
COPY alembic.ini ./
COPY migrations ./migrations
COPY web/dist ./web/dist
# Local umask must not make packaged source unreadable to the runtime user.
RUN chmod -R a+rX /app/src /app/migrations /app/web /app/alembic.ini /app/pyproject.toml
USER 10001:10001
CMD ["uvicorn", "knowledgecenter.app:app", "--host", "0.0.0.0", "--port", "8000", "--no-access-log", "--no-proxy-headers"]
FROM base AS worker
RUN apt-get update && apt-get install -y --no-install-recommends tesseract-ocr tesseract-ocr-eng tesseract-ocr-chi-sim && rm -rf /var/lib/apt/lists/*
RUN --mount=type=cache,target=/root/.cache/uv UV_CACHE_DIR=/root/.cache/uv uv sync --frozen --no-dev --extra worker --no-install-project
COPY src ./src
RUN --mount=type=cache,target=/root/.cache/uv UV_CACHE_DIR=/root/.cache/uv uv sync --frozen --no-dev --extra worker --no-editable
RUN chmod -R a+rX /app/src
USER 10001:10001
CMD ["python", "-m", "knowledgecenter.worker"]
