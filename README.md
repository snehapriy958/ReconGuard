# ReconGuard

[![Functional CI](https://github.com/snehapriy958/ReconGuard/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/snehapriy958/ReconGuard/actions/workflows/ci.yml)
[![Security audits](https://github.com/snehapriy958/ReconGuard/actions/workflows/security.yml/badge.svg?branch=main)](https://github.com/snehapriy958/ReconGuard/actions/workflows/security.yml)

ReconGuard reconciles ledger and settlement records, routes uncertain matches to human reviewers, and preserves the evidence and audit history behind each decision.

## Engineering highlights

- **99.91% auto-match precision** and **97.99% candidate-group F1** on 77,303 synthetic candidates. Precision applies to 4,567 auto-matched groups, including four false positives.
- **77.2% lower expected error cost** than the tuned rule-based baseline on the same synthetic evaluation. The metric uses abstract cost weights, not currency.
- **99.95% fewer SQL statements** in the historical SQLite comparison, from 2,718,543 to 1,386. Historical instrumentation has provenance limitations.
- **2.21× faster PostgreSQL processing** in the separate 250-ledger-record benchmark, from 15.16 s to 6.85 s median end-to-end.
- **455 passing tests** across backend and frontend, including three separately run slow tests. The backend run skipped 10 tests. See [CI runs](https://github.com/snehapriy958/ReconGuard/actions/workflows/ci.yml) for current results.

Functional CI reports backend, frontend, PostgreSQL and Docker build checks separately. Require `backend`, `frontend`, `postgresql`, `container`, `python-security`, `frontend-security` and `container-security` before merging. Security audits remain release gates. The official LightGBM 4.7.0 wheel has an [unresolved high-severity advisory, CVE-2026-92786](https://github.com/advisories/GHSA-fhjh-xqqj-cjf5). The Python and container audits report it, and public release remains blocked. See [SECURITY.md](SECURITY.md) for exposure and safeguards.

These are recorded synthetic and local results, not production performance or real-world accuracy guarantees. See [benchmark methodology and limitations](BENCHMARKS.md).

## Application preview

Screenshots from the current interface using a locally seeded synthetic PostgreSQL showcase.

![ReconGuard landing page](docs/assets/landing.jpg)

![Workspace overview with persisted showcase metrics](docs/assets/overview.jpg)

<details>
<summary>Batch results, review evidence and audit timeline</summary>

![Batch reconciliation results](docs/assets/batch-results.jpg)

![Human review evidence](docs/assets/review-evidence.jpg)

![Batch audit timeline](docs/assets/audit-timeline.jpg)

</details>

## Reconciliation workflow

1. Start a local demo session or sign in with an authorized access token.
2. Open the read-only shared showcase, or submit synthetic ledger and settlement CSVs in a writable workspace.
3. Inspect candidate outcomes and unique source-record accounting in the batch results.
4. Review uncertain decisions using supporting evidence. Reviewer actions preserve the original model decision and appear in the audit timeline.

## Architecture

Next.js serves the workspace, FastAPI verifies identity and workspace access, and PostgreSQL persists batches, decisions, evidence and audit events. SQLAlchemy and Alembic manage persistence and migrations. LightGBM scores candidates using deterministic n-gram features. The active calibration method is `none`, which returns clipped raw probabilities.

The [architecture diagram and component design](ARCHITECTURE.md) describe the blocking, scoring, policy and review boundaries.

## Run locally

### Docker and PostgreSQL

Requirements are Docker with Compose, Node.js 22 and PowerShell 7. The following commands create a local development configuration. Keep the generated values out of Git.

```powershell
$env:POSTGRES_PASSWORD = [Convert]::ToHexString([Security.Cryptography.RandomNumberGenerator]::GetBytes(24))
$env:RECONGUARD_AUTH_SECRET = [Convert]::ToHexString([Security.Cryptography.RandomNumberGenerator]::GetBytes(32))
$env:DATABASE_URL = "postgresql+psycopg2://postgres:$($env:POSTGRES_PASSWORD)@postgres:5432/reconlens"
$env:RECONGUARD_CORS_ORIGINS = 'http://localhost:3000'
$env:RECONGUARD_DEMO_ENABLED = '1'
docker compose up --build -d
docker compose ps
```

Once the API is healthy, seed the showcase in the same terminal.

```powershell
docker compose exec api python -m backend.app.seed_showcase
```

Start the frontend in a second terminal from the repository root.

```powershell
cd frontend
npm ci
$env:NEXT_PUBLIC_API_BASE_URL = 'http://localhost:8010'
npm run dev
```

Open [http://localhost:3000](http://localhost:3000). The API is available on port 8010. Run the Compose commands from the repository root. The local demo setting is for synthetic development data only.

### Without Docker

Use Python 3.12, Node.js 22 and a local PostgreSQL database. Set `DATABASE_URL` to your PostgreSQL SQLAlchemy URL and `RECONGUARD_AUTH_SECRET` to a random value of at least 32 bytes. Set `RECONGUARD_EMBEDDING_BACKEND=fallback_ngram_hash`, then run from the repository root.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-production.txt
.\.venv\Scripts\python.exe -m alembic -c backend/alembic.ini upgrade head
.\.venv\Scripts\python.exe -m backend.app.seed_showcase
.\.venv\Scripts\python.exe -m uvicorn backend.app.api.main:app --port 8000
```

In a second terminal, run `cd frontend`, `npm ci` and `npm run dev`. The development frontend defaults to API port 8000.

## Verification and evidence

Install `requirements-dev.txt` alongside the backend dependencies. Run `pytest -q` and `pytest -q -m slow` from the repository root. Set `RECONGUARD_TEST_POSTGRES_URL` to a disposable PostgreSQL database for integration and concurrency tests. Run `npm ci`, `npm test`, `npm run lint`, `npx tsc --noEmit` and `npm run build` in `frontend`.

Evidence includes the [synthetic baseline evaluation](reports/benchmarks/baselines.json), [historical SQLite C3 report](reports/benchmarks/systems_c3.json) and [PostgreSQL interactive report](reports/benchmarks/postgres_phase3_interactive.json). PostgreSQL cursor events and server calls use different measurement boundaries. The SQLite comparison has incomplete historical provenance.

## Security and deployment

**Public deployment is pending.** Restricted synthetic staging requires explicit risk acceptance and hosted verification. Public production approval has not been granted.

The dependency audit remains failed for LightGBM 4.7.0, [CVE-2026-92786](https://osv.dev/vulnerability/CVE-2026-92786). The serving path uses SHAP and loads a checksum-pinned trusted artifact. The API does not accept model files or paths. No fixed release was identified at the last audit. The frontend minimatch advisory was addressed in the lockfile. Container OS findings remain open. See [security limitations](SECURITY.md) for residual risk and release blockers.

## Documentation

- [Architecture](ARCHITECTURE.md)
- [Benchmarks and methodology](BENCHMARKS.md)
- [Deployment and manual staging checklist](DEPLOYMENT.md)
- [Security](SECURITY.md)
