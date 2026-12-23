# Syrian Airport Data Engine — read-only serving image.
#
# Immutable snapshot model: the image carries code plus a curated serving
# snapshot (operational DB + processed exports + report CSV/JSON), about
# 30 MB of data instead of the full 116 MB data/ tree. Ingestion runs
# separately (GitHub Actions, data/daily branch); a new image is built to
# publish newer data. No secrets are baked in: AVIATIONSTACK_KEY is an
# ingestion-only secret and is never needed to serve.

# ---- builder: install runtime dependencies into a venv -------------------
FROM python:3.12-slim AS builder

ENV PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /build
COPY requirements.txt .
RUN python -m venv /opt/venv \
    && /opt/venv/bin/pip install --upgrade pip \
    && /opt/venv/bin/pip install -r requirements.txt

# ---- runtime --------------------------------------------------------------
FROM python:3.12-slim AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH="/opt/venv/bin:$PATH" \
    PORT=8000 \
    WEB_CONCURRENCY=1

# Non-root runtime user; the app only reads its snapshot.
RUN groupadd --system app && useradd --system --gid app --home /app app

WORKDIR /app
COPY --from=builder /opt/venv /opt/venv

# Code and dashboard.
COPY src/ ./src/
COPY static/ ./static/
COPY reference/ ./reference/

# Curated serving snapshot only: current DB, processed exports, and the
# report CSV/JSON files the API serves. Raw data, backups, staging DBs and
# report PDFs/markdown are excluded by .dockerignore and never copied.
COPY data/damascus_airport.db ./data/damascus_airport.db
COPY data/processed/ ./data/processed/
COPY reports/*.csv reports/*.json ./reports/

RUN chown -R app:app /app
USER app

EXPOSE 8000

# Liveness only: /health touches neither DB nor dataset (see src/api.py).
HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
    CMD python -c "import os,urllib.request; urllib.request.urlopen(f\"http://127.0.0.1:{os.environ.get('PORT','8000')}/health\", timeout=4)" || exit 1

# PORT is injected by most hosting platforms; default 8000 locally.
CMD ["sh", "-c", "exec uvicorn src.api:app --host 0.0.0.0 --port ${PORT:-8000} --workers ${WEB_CONCURRENCY:-1}"]
