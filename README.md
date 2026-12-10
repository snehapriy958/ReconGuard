# ReconGuard

ReconGuard helps finance teams reconcile ledger entries with bank and payment settlement records, including one-to-one matches and transactions split or grouped across records. It blocks plausible candidates, scores them, routes uncertain decisions for review, and keeps an append-only audit trail. The reported evaluation uses synthetic test data.

On synthetic test data (n=77,303), the ReconGuard model had about 4x lower expected cost than the tuned rule-based matcher; auto-match precision was 99.91% (95% CI 99.82%–99.98%), and the paired cost difference (model minus rule-based matcher) was -144.15 cost units per 1,000 records (95% paired CI -156.68 to -131.14; [baseline JSON](reports/benchmarks/baselines.json)). Cost units weight false positives at 10, missed matches at 3, and review at 1; they are abstract weights, not money (from `configs/threshold_policy.json`).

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

Stack: FastAPI, LightGBM, Next.js, PostgreSQL. The local demo and reported pipeline benchmarks use SQLite; PostgreSQL is not yet measured.
Backend checks: 209 passed, 9 skipped, 3 deselected; line coverage 90.11% across 3,499 statements. Sources: [test suite report](reports/benchmarks/test_suite_summary.json), [coverage report](reports/benchmarks/backend_coverage.json).

## Key results

| System | Cost units / 1,000 source records | Precision | Recall | F1 | n candidates | Evidence |
|---|---:|---:|---:|---:|---:|---|
| ReconGuard model | 42.60 [35.69, 50.19] cost units | 99.91% [99.82%, 99.98%] | 96.14% [95.60%, 96.72%] | 97.99% [97.70%, 98.29%] | 77,303 | [script](benchmarks/compare_baselines.py) · [JSON](reports/benchmarks/baselines.json) |
| Previous model (v1) | 59.65 [51.57, 67.94] cost units | 99.85% [99.71%, 99.96%] | 95.36% [94.74%, 95.98%] | 97.55% [97.21%, 97.86%] | 77,303 | [script](benchmarks/compare_baselines.py) · [JSON](reports/benchmarks/baselines.json) |
| Tuned rule-based matcher | 186.75 [173.14, 201.64] cost units | 99.68% [99.49%, 99.85%] | 85.25% [84.19%, 86.22%] | 91.90% [91.25%, 92.48%] | 77,303 | [script](benchmarks/compare_baselines.py) · [JSON](reports/benchmarks/baselines.json) |
| Exact-ID join | 478.90 [456.12, 501.68] cost units | 100.00% [100.00%, 100.00%] | 65.89% [64.61%, 67.24%] | 79.44% [78.50%, 80.41%] | 77,303 | [script](benchmarks/compare_baselines.py) · [JSON](reports/benchmarks/baselines.json) |

Costs are abstract cost units, not money: the configured weights are 10 for a false positive, 3 for a missed match, and 1 for a review, read from `configs/threshold_policy.json`. The comparison and uncertainty intervals are generated from benchmark JSONs; details are in [Results summary](docs/RESULTS_SUMMARY.md).

| Reader-facing name | Internal report key |
|---|---|
| ReconGuard model | `chosen_a2` |
| Previous model (v1) | `frozen_v1` |
| Tuned rule-based matcher | `rule_v2_exact_then_fuzzy` |
| Exact-ID join | `exact_reference_join` |

## Systems performance: C3 bulk persistence

At 20,000 transactions on SQLite in-memory, C2 before bulk persistence was 1472.74 s p50 with 2,718,543 SQL statements/batch; C3 was 460.76 s p50 with 1,386 SQL statements/batch (n=3 repeats each; `systems_c3.json`).

| Dataset | Database | Process p50 (min–max) | Candidate groups/s p50 (min–max) | Source records/s p50 (min–max) | Peak memory MB p50 (min–max) | SQL statements/batch | Repeats |
|---|---|---:|---:|---:|---:|---:|---:|
| 1,000 transactions (2,023 source records) | SQLite in-memory | 38.67 s (37.18–38.95 s) | 437.52 groups/s (434.44–455.27 groups/s) | 52.23 records/s (51.86–54.35 records/s) | 365.82 MB (365.45–366.27 MB) | 82 | 3 |
| 5,000 transactions (10,055 source records) | SQLite in-memory | 125.40 s (125.23–140.43 s) | 607.77 groups/s (543.07–608.96 groups/s) | 80.02 records/s (71.51–80.18 records/s) | 981.93 MB (981.64–982.09 MB) | 352 | 3 |
| 10,000 transactions (20,127 source records) | SQLite in-memory | 239.26 s (238.11–241.78 s) | 650.36 groups/s (643.68–652.97 groups/s) | 84.00 records/s (83.13–84.33 records/s) | 1803.60 MB (1801.07–1809.16 MB) | 712 | 3 |
| 20,000 transactions (40,383 source records) | SQLite in-memory | 460.76 s (452.64–461.41 s) | 658.66 groups/s (657.58–670.83 groups/s) | 87.47 records/s (87.33–89.09 records/s) | 3344.84 MB (3313.43–3346.07 MB) | 1,386 | 3 |

The local demo and reported pipeline benchmarks use SQLite; PostgreSQL is not yet measured. Runtime and throughput show p50 with min–max across the 3 repeats, not confidence intervals. Full stage breakdown, SQL counts and C2 comparison are in [systems_c3.json](reports/benchmarks/systems_c3.json); API load and conservation results are in [systems.json](reports/benchmarks/systems.json).

## Known limitations

- Evaluation data is synthetic; real-world generalization is unmeasured.
- In these synthetic batches, the average stayed below 50 candidates per source record up to about 20.32 source records in a four-day window. Denser production traffic would need partitioned blocking.
- Structural validation recall: one_to_many 60.84% auto recall (wider 95% CI 53.15%–68.53%; n=143); many_to_one 63.25% auto recall (wider 95% CI 53.85%–72.14%; n=117). F1 counts review-routed matches as misses; see [Results summary](docs/RESULTS_SUMMARY.md) for methodology and intervals.
- Authentication is not implemented.
- Batch processing is synchronous.

## Quickstart

Commands below are shown for Windows PowerShell.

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

Run from the repository root in PowerShell. The Docker path is **not yet verified** because Docker Engine is unavailable.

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

Open http://localhost:3000. The Compose startup runs Alembic migrations before starting the API. The Docker health check, demo request, and frontend install/dev steps are not yet verified because Docker Engine is unavailable.

## Screenshots

![Batch dashboard](docs/assets/batch-dashboard.png)

![Decision detail](docs/assets/decision-detail.png)

![Review queue](docs/assets/review-queue.png)

![Exception intelligence](docs/assets/exception-intelligence.png)

## More evidence

See [Results summary](docs/RESULTS_SUMMARY.md), [interview notes](docs/INTERVIEW_NOTES.md), [evaluation protocol](docs/EVALUATION_PROTOCOL.md), and [baseline details](docs/BASELINES.md). Numeric claims above are generated from benchmark JSONs by `benchmarks/generate_presentation.py`.
