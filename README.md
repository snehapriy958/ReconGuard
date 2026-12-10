# ReconGuard

ReconGuard reconciles financial ledger and settlement records with relationship-aware candidate blocking, a frozen LightGBM decision model, human review routing, and an append-only audit trail.

## Architecture

```mermaid
flowchart LR
  CSV[Ledger + settlement CSV] --> API[FastAPI validation]
  API --> Block[Blocking V1 + indexed V2]
  Block --> Features[Deterministic feature extraction]
  Features --> Model[LightGBM + fixed policy]
  Model --> Decisions[Immutable decisions]
  Decisions --> Review[Review queue]
  Decisions --> Audit[Append-only audit]
  API <--> DB[(PostgreSQL)]
  Web[Next.js] --> API
```

## Key results

| System | Cost units / 1,000 source records | Precision | Recall | F1 | n candidates | Evidence |
|---|---:|---:|---:|---:|---:|---|
| Chosen A2 | 42.60 [35.69, 50.19] cost units | 99.91% [99.82%, 99.98%] | 96.14% [95.60%, 96.72%] | 97.99% [97.70%, 98.29%] | 77,303 | [script](benchmarks/compare_baselines.py) · [JSON](reports/benchmarks/baselines.json) |
| Frozen v1 | 59.65 [51.57, 67.94] cost units | 99.85% [99.71%, 99.96%] | 95.36% [94.74%, 95.98%] | 97.55% [97.21%, 97.86%] | 77,303 | [script](benchmarks/compare_baselines.py) · [JSON](reports/benchmarks/baselines.json) |
| Rule v2 | 186.75 [173.14, 201.64] cost units | 99.68% [99.49%, 99.85%] | 85.25% [84.19%, 86.22%] | 91.90% [91.25%, 92.48%] | 77,303 | [script](benchmarks/compare_baselines.py) · [JSON](reports/benchmarks/baselines.json) |
| Exact reference join | 478.90 [456.12, 501.68] cost units | 100.00% [100.00%, 100.00%] | 65.89% [64.61%, 67.24%] | 79.44% [78.50%, 80.41%] | 77,303 | [script](benchmarks/compare_baselines.py) · [JSON](reports/benchmarks/baselines.json) |

Costs are abstract cost units from the FP/FN/review weighting, not monetary amounts. Phase R adds validation cost decomposition, fresh-batch noise robustness, per-type blocking recall and feature-group ablations; the tables and uncertainty intervals are generated in [Results summary](docs/RESULTS_SUMMARY.md) from [phase_r_robustness.json](reports/benchmarks/phase_r_robustness.json).

## Systems performance

| Dataset | Database | End-to-end p50/p95 | Repeat min–max | Throughput p50 (min–max) | Peak working set p50 (min–max) | Sample |
|---|---|---:|---:|---:|---:|---|
| 1,000 transactions (1,000 ledger + 1,023 settlement) | SQLite in-memory | 114.12/116.59 s | 92.69–117.12 s | 17.73 (17.27–21.83) | 329.77 MB (326.38–330.64) | n=5 (requested 3), 2,023 source rows |
| 5,000 transactions (5,000 ledger + 5,055 settlement) | SQLite in-memory | 512.41/517.35 s | 462.95–517.65 s | 19.62 (19.42–21.72) | 834.38 MB (738.47–837.55) | n=5 (requested 3), 10,055 source rows |
| 10,000 transactions (10,000 ledger + 10,127 settlement) | SQLite in-memory | 884.87/1063.09 s | 842.42–1093.28 s | 22.75 (18.41–23.89) | 1307.80 MB (1304.01–1348.96) | n=4 (requested 3), 20,127 source rows |

The five-run range is shown directly; it is not presented as a confidence interval.
Full stage breakdown, API load and conservation results are in [systems.json](reports/benchmarks/systems.json). Systems timing in this table was measured on SQLite in-memory; PostgreSQL has not yet been measured.

## Known limitations

- Evaluation data is synthetic; real-world generalization is unmeasured.
- Candidate load stays under 50 per record up to about 20.32 records per four-day window on this host (interpolated; synthetic sweep).
- Structural validation recall: one_to_many 60.84% auto recall (wider 95% CI 53.15%–68.53%; n=143); many_to_one 63.25% auto recall (wider 95% CI 53.85%–72.14%; n=117). F1 counts review-routed matches as misses; see [Results summary](docs/RESULTS_SUMMARY.md) for methodology and intervals.
- Authentication is not implemented.
- Batch processing is synchronous.

## Quickstart

### Docker

Run from the repository root in PowerShell. The Docker path is **untested in this environment** because Docker Engine is unavailable.

```powershell
docker compose up --build
```

Leave that terminal running. In a second PowerShell window, check the API and process a bundled demo scenario:

```powershell
Invoke-RestMethod -Uri http://localhost:8010/health
# Expected JSON: {"status":"ok"}
Invoke-RestMethod -Method Post -Uri http://localhost:8010/demo-datasets/clean-settlement/process | ConvertTo-Json -Depth 8
```

In a third PowerShell window, install and start the frontend:

```powershell
cd frontend
npm ci
$env:NEXT_PUBLIC_API_BASE_URL = 'http://localhost:8010'
npm run dev
```

Open http://localhost:3000. The Compose startup runs Alembic migrations before starting the API. The Docker health check, demo request, and frontend install/dev steps are all untested here because Docker Engine is unavailable.

### Local Python

This local path uses a SQLite database file in the repository and API port 8000. Run the API commands from the repository root:

```powershell
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
$env:DATABASE_URL = 'sqlite:///./reconguard.db'
.venv\Scripts\python.exe -m uvicorn backend.app.api.main:app --reload
```

In a separate PowerShell window, install and start the frontend:

```powershell
cd frontend
npm ci
$env:NEXT_PUBLIC_API_BASE_URL = 'http://127.0.0.1:8000'
npm run dev
```

Open `http://localhost:3000/batches` and `http://localhost:3000/model-evaluation`. Check and load a demo scenario from a third PowerShell window:

```powershell
Invoke-RestMethod -Uri http://127.0.0.1:8000/health
# Expected JSON: {"status":"ok"}
Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8000/demo-datasets/clean-settlement/process | ConvertTo-Json -Depth 8
```

The API explicitly uses a repository-local SQLite file so an inherited machine-level `DATABASE_URL` cannot redirect the local demo to an external database. Local path verification: **tested on Windows, 2026-12-10, from a committed-state clean clone**. The Docker path above remains untested here.

## Screenshots

![Batch dashboard](docs/assets/batch-dashboard.png)

![Decision detail](docs/assets/decision-detail.png)

![Review queue](docs/assets/review-queue.png)

![Exception intelligence](docs/assets/exception-intelligence.png)

## More evidence

See [Results summary](docs/RESULTS_SUMMARY.md), [interview notes](docs/INTERVIEW_NOTES.md), [evaluation protocol](docs/EVALUATION_PROTOCOL.md), and [baseline details](docs/BASELINES.md). Numeric claims above are generated from benchmark JSONs by `benchmarks/generate_presentation.py`.
