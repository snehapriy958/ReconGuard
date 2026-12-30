# Official Ubuntu 24.04 LTS image, pinned to its published digest.
FROM ubuntu:24.04@sha256:541f4bc68ba6724c7bbf055e3f8e9fd1be134f690a5521a22e7904249ed82f09 AS dependencies
ENV DEBIAN_FRONTEND=noninteractive
# Ubuntu supplies Python and its build-only venv tooling through signed APT repositories.
RUN apt-get update && apt-get install -y --no-install-recommends python3.12 python3.12-venv ca-certificates && rm -rf /var/lib/apt/lists/*
WORKDIR /build
COPY requirements-production.lock .
# Only the hash-pinned application wheels enter the runtime virtual environment.
RUN python3.12 -m venv /opt/installer \
    && printf '%s\n' 'pip==26.2.2 --hash=sha256:fd7f4dfa8190e014013b9f08f3e973f4e4c26ffd179a204895533a7254813a70' > /tmp/pip.lock \
    && /opt/installer/bin/python -m pip install --no-cache-dir --only-binary=:all: --require-hashes --upgrade -r /tmp/pip.lock \
    && python3.12 -m venv --without-pip /opt/venv \
    && /opt/installer/bin/python -m pip --python /opt/venv install --no-cache-dir --only-binary=:all: --require-hashes -r requirements-production.lock \
    && /opt/installer/bin/python -m pip --python /opt/venv check
FROM ubuntu:24.04@sha256:541f4bc68ba6724c7bbf055e3f8e9fd1be134f690a5521a22e7904249ed82f09
ENV DEBIAN_FRONTEND=noninteractive PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 \
    RECONGUARD_ENV=production RECONGUARD_EMBEDDING_BACKEND=fallback_ngram_hash \
    RECONGUARD_EPHEMERAL_EMBEDDINGS=1 HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 \
    PATH="/opt/venv/bin:$PATH"
WORKDIR /app
RUN apt-get update && apt-get upgrade -y --no-install-recommends \
    && apt-get install -y --no-install-recommends python3.12 libgomp1 ca-certificates \
    && rm -rf /var/lib/apt/lists/* \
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
