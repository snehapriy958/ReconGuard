# ReconGuard

ReconGuard reconciles financial ledger and settlement records with relationship-aware candidate blocking, a frozen LightGBM decision model, human review routing, and an append-only audit trail.

On the realistic fresh test (n=77,303), chosen A2 cost was 4.38× lower than Rule v2 and auto-match precision was 99.91% (95% CI 99.82%–99.98%); the paired A2−Rule v2 cost difference was -144.15 cost units per 1,000 records (95% paired CI -156.68–-131.14; [baseline JSON](reports/benchmarks/baselines.json)).

## Architecture

```mermaid
flowchart TB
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

## Systems performance: C3 bulk persistence

At 20,000 transactions on SQLite in-memory, C2 before bulk persistence was 1472.74 s p50 with 2,718,543 SQL statements/batch; C3 was 460.76 s p50 with 1,386 SQL statements/batch (n=3 repeats each; `systems_c3.json`).

| Dataset | Database | Process p50 (min–max) | Candidate groups/s p50 (min–max) | Source records/s p50 (min–max) | Peak memory MB p50 (min–max) | SQL statements/batch | Repeats |
|---|---|---:|---:|---:|---:|---:|---:|
| 1,000 transactions (2,023 source records) | SQLite in-memory | 38.67 s (37.18–38.95 s) | 437.52 groups/s (434.44–455.27 groups/s) | 52.23 records/s (51.86–54.35 records/s) | 365.82 MB (365.45–366.27 MB) | 82 | 3 |
| 5,000 transactions (10,055 source records) | SQLite in-memory | 125.40 s (125.23–140.43 s) | 607.77 groups/s (543.07–608.96 groups/s) | 80.02 records/s (71.51–80.18 records/s) | 981.93 MB (981.64–982.09 MB) | 352 | 3 |
| 10,000 transactions (20,127 source records) | SQLite in-memory | 239.26 s (238.11–241.78 s) | 650.36 groups/s (643.68–652.97 groups/s) | 84.00 records/s (83.13–84.33 records/s) | 1803.60 MB (1801.07–1809.16 MB) | 712 | 3 |
| 20,000 transactions (40,383 source records) | SQLite in-memory | 460.76 s (452.64–461.41 s) | 658.66 groups/s (657.58–670.83 groups/s) | 87.47 records/s (87.33–89.09 records/s) | 3344.84 MB (3313.43–3346.07 MB) | 1,386 | 3 |

Runtime and throughput show p50 with min–max across the 3 repeats, not confidence intervals. Full stage breakdown, SQL counts and C2 comparison are in [systems_c3.json](reports/benchmarks/systems_c3.json); API load and conservation results are in [systems.json](reports/benchmarks/systems.json). Every timing row above is SQLite in-memory; PostgreSQL has not yet been measured.

## Known limitations

- Evaluation data is synthetic; real-world generalization is unmeasured.
- Candidate load stays under 50 per record up to about 20.32 records per four-day window on this host (interpolated; synthetic sweep).
- Structural validation recall: one_to_many 60.84% auto recall (wider 95% CI 53.15%–68.53%; n=143); many_to_one 63.25% auto recall (wider 95% CI 53.85%–72.14%; n=117). F1 counts review-routed matches as misses; see [Results summary](docs/RESULTS_SUMMARY.md) for methodology and intervals.
- Authentication is not implemented.
- Batch processing is synchronous.

## Quickstart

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

The API explicitly uses a repository-local SQLite file so an inherited machine-level `DATABASE_URL` cannot redirect the local demo to an external database. Local path verification: **tested on Windows, 2026-12-10, from a committed-state clean clone**.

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

Open http://localhost:3000. The Compose startup runs Alembic migrations before starting the API. The Docker health check, demo request, and frontend install/dev steps remain untested here because Docker Engine is unavailable.

## Screenshots

![Batch dashboard](docs/assets/batch-dashboard.png)

![Decision detail](docs/assets/decision-detail.png)

![Review queue](docs/assets/review-queue.png)

![Exception intelligence](docs/assets/exception-intelligence.png)

## More evidence

See [Results summary](docs/RESULTS_SUMMARY.md), [interview notes](docs/INTERVIEW_NOTES.md), [evaluation protocol](docs/EVALUATION_PROTOCOL.md), and [baseline details](docs/BASELINES.md). Numeric claims above are generated from benchmark JSONs by `benchmarks/generate_presentation.py`.
