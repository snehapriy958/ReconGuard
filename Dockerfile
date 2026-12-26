FROM python:3.12-slim@sha256:df5f432ededef71dda688441d1e57f631b2427541ac6cce5cf65da41745d3f76

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 \
    RECONGUARD_ENV=production RECONGUARD_EMBEDDING_BACKEND=fallback_ngram_hash \
    RECONGUARD_EPHEMERAL_EMBEDDINGS=1 HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1
WORKDIR /app
RUN apt-get update && apt-get install -y --no-install-recommends libgomp1 \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --create-home --uid 10001 app
COPY requirements-production.lock .
RUN pip install --no-cache-dir --only-binary=:all: --require-hashes -r requirements-production.lock
COPY backend/app backend/app
COPY backend/alembic backend/alembic
COPY backend/alembic.ini backend/alembic.ini
COPY ml ml
COPY configs configs
COPY models/reconguard_a2_realistic_seed42_ngram_v1.joblib models/
COPY reports/phase4 reports/phase4
COPY reports/benchmarks reports/benchmarks
COPY data/demo data/demo
USER app
EXPOSE 8000
CMD ["sh", "-c", "alembic -c backend/alembic.ini upgrade head && exec uvicorn backend.app.api.main:app --host 0.0.0.0 --port ${PORT:-8000} --workers 1 --no-access-log"]
