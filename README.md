# ReconGuard

ReconGuard reconciles financial ledger entries with settlement records. It scores candidate relationships, routes uncertain decisions to reviewers, and records evidence and audit events. All public demonstration data is synthetic.

## Explore

In the local demo, select **Start new demo session** to enter an isolated workspace without registration. Open the shared read-only showcase from Overview, or run the synthetic sample from Reconcile to create a writable batch. Inspect evidence, resolve a review and follow the batch audit timeline. Analytics links to portfolio and model evaluation. Existing authorized workspaces use access token sign in. Restricted staging disables anonymous demo access and uses operator-issued, expiring access tokens. See [deployment](DEPLOYMENT.md) for the staging setup.

![Reconciliation dashboard](docs/assets/batch-dashboard.png)

![Decision detail](docs/assets/decision-detail.png)

Screenshots show the application during an earlier local run. The live demo link is pending deployment.

## Stack

Next.js, FastAPI, PostgreSQL, LightGBM, deterministic character n-gram features, SQLAlchemy and Alembic.

## Local quick start

Use Python 3.12, Node.js 22 and PostgreSQL. From the repository root, set `DATABASE_URL` to a local PostgreSQL SQLAlchemy URL.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-production.txt
$env:DATABASE_URL = 'postgresql+psycopg2://USER:PASSWORD@localhost:5432/reconguard'
$env:RECONGUARD_EMBEDDING_BACKEND = 'fallback_ngram_hash'
.\.venv\Scripts\python.exe -m alembic -c backend/alembic.ini upgrade head
.\.venv\Scripts\python.exe -m backend.app.seed_showcase
.\.venv\Scripts\python.exe -m uvicorn backend.app.api.main:app --port 8000
```

In a second terminal run `cd frontend`, `npm ci` and `npm run dev`. Open http://localhost:3000. Replace the example database credentials with local values and keep them outside Git.

## Engineering evidence

The pipeline supports grouped matches, confidence scoring, authenticated reviews, workspace isolation and ordered audit events. The active artifact uses an identity calibrator. PostgreSQL integration tests verify concurrent writes and migration behavior. The shared showcase contains 500 ledger records and 523 settlements. See [benchmarks](BENCHMARKS.md) for measurements and limitations.

Read [architecture](ARCHITECTURE.md), [deployment](DEPLOYMENT.md) and [security](SECURITY.md) before preparing a release.
