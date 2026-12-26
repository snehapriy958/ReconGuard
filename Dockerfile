FROM python:3.12-slim@sha256:df5f432ededef71dda688441d1e57f631b2427541ac6cce5cf65da41745d3f76 AS dependencies
WORKDIR /build
COPY requirements-production.lock .
# Upgrade the build installer using the published wheel hash.
RUN printf '%s\n' 'pip==26.2.2 --hash=sha256:fd7f4dfa8190e014013b9f08f3e973f4e4c26ffd179a204895533a7254813a70' > /tmp/pip.lock \
    && python -m pip install --no-cache-dir --only-binary=:all: --require-hashes --upgrade -r /tmp/pip.lock \
    && python -m venv --without-pip /opt/venv \
    && python -m pip --python /opt/venv install --no-cache-dir --only-binary=:all: --require-hashes -r requirements-production.lock \
    && python -m pip --python /opt/venv check

FROM python:3.12-slim@sha256:df5f432ededef71dda688441d1e57f631b2427541ac6cce5cf65da41745d3f76

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 \
    RECONGUARD_ENV=production RECONGUARD_EMBEDDING_BACKEND=fallback_ngram_hash \
    RECONGUARD_EPHEMERAL_EMBEDDINGS=1 HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 \
    PATH="/opt/venv/bin:$PATH"
WORKDIR /app
RUN apt-get update && apt-get upgrade -y --no-install-recommends \
    && apt-get install -y --no-install-recommends libgomp1 \
    && rm -rf /var/lib/apt/lists/* \
    && /usr/local/bin/python -m pip uninstall -y pip \
    && rm -rf /usr/local/lib/python3.12/ensurepip \
    && useradd --create-home --uid 10001 app \
    && find /usr -xdev -type f \( -perm -4000 -o -perm -2000 \) -exec chmod a-s {} +
COPY --from=dependencies /opt/venv /opt/venv
COPY requirements-production.lock .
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
