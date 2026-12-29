# syntax=docker/dockerfile:1.7

# ---------------------------------------------------------------------------
# Stage 1: Builder — install Python dependencies into an isolated venv
# ---------------------------------------------------------------------------
FROM python:3.11-slim AS builder

ENV PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /build

RUN python -m venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH"

COPY backend/requirements.txt ./requirements.txt
RUN pip install --upgrade pip && \
    pip install -r requirements.txt

# ---------------------------------------------------------------------------
# Stage 2: Runtime — minimal non-root production image
# ---------------------------------------------------------------------------
FROM python:3.11-slim AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app \
    PATH="/opt/venv/bin:$PATH" \
    HOME=/home/appuser \
    MPLCONFIGDIR=/tmp/matplotlib \
    ARTIFACT_DIR=/app/artifacts \
    RUN_MIGRATIONS=true

# Create unprivileged runtime user/group
RUN groupadd --gid 10001 appgroup && \
    useradd --uid 10001 --gid appgroup --create-home --home-dir /home/appuser --shell /usr/sbin/nologin appuser

WORKDIR /app

# Copy isolated Python virtualenv from builder
COPY --from=builder /opt/venv /opt/venv

# Copy backend source, migrations, and entrypoint
COPY --chown=appuser:appgroup backend/app ./app
COPY --chown=appuser:appgroup backend/alembic ./alembic
COPY --chown=appuser:appgroup backend/alembic.ini ./alembic.ini
COPY --chown=appuser:appgroup backend/cli.py ./cli.py
COPY --chown=appuser:appgroup backend/entrypoint.sh ./entrypoint.sh

# Normalize line endings (safe for Windows checkouts) and mark executable
RUN sed -i 's/\r$//' /app/entrypoint.sh && chmod +x /app/entrypoint.sh

# Copy licence-safe demo datasets to /data (matches Path(__file__).parents[2] / "data" in app/main.py)
COPY --chown=appuser:appgroup data /data

# Ensure writable artifact and matplotlib cache dirs for non-root user
RUN mkdir -p /app/artifacts /tmp/matplotlib && \
    chown -R appuser:appgroup /app/artifacts /tmp/matplotlib

USER appuser

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/health', timeout=3)"]

ENTRYPOINT ["/app/entrypoint.sh"]
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
