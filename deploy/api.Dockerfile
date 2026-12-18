FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PATH="/srv/backend/.venv/bin:$PATH"
WORKDIR /srv/backend
COPY backend/uv.lock backend/pyproject.toml ./
RUN pip install --no-cache-dir uv==0.11.19 && uv sync --locked --no-dev --no-install-project --no-cache \
    && install -d -o 10001 -g 10001 /run/watchdog
COPY backend/app ./app
COPY backend/migrations ./migrations
COPY backend/alembic.ini ./
USER 10001:10001
