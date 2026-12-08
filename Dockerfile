FROM python:3.13-slim
WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN pip install --no-cache-dir uv==0.13.7 && uv sync --locked --no-dev --no-install-project --no-cache
ENV PATH="/app/.venv/bin:${PATH}" PYTHONPATH=/app/src PYTHONUNBUFFERED=1
COPY alembic.ini ./
COPY migrations ./migrations
COPY src ./src
