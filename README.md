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

| System | Cost / 1,000 records | Precision | Recall | F1 | n candidates | Evidence |
|---|---:|---:|---:|---:|---:|---|
| Chosen A2 | ₹42.60 [₹35.69, ₹50.19] | 99.91% [99.82%, 99.98%] | 96.14% [95.60%, 96.72%] | 97.99% [97.70%, 98.29%] | 77,303 | [script](benchmarks/compare_baselines.py) · [JSON](reports/benchmarks/baselines.json) |
| Frozen v1 | ₹59.65 [₹51.57, ₹67.94] | 99.85% [99.71%, 99.96%] | 95.36% [94.74%, 95.98%] | 97.55% [97.21%, 97.86%] | 77,303 | [script](benchmarks/compare_baselines.py) · [JSON](reports/benchmarks/baselines.json) |
| Rule v2 | ₹186.75 [₹173.14, ₹201.64] | 99.68% [99.49%, 99.85%] | 85.25% [84.19%, 86.22%] | 91.90% [91.25%, 92.48%] | 77,303 | [script](benchmarks/compare_baselines.py) · [JSON](reports/benchmarks/baselines.json) |
| Exact reference join | ₹478.90 [₹456.12, ₹501.68] | 100.00% [100.00%, 100.00%] | 65.89% [64.61%, 67.24%] | 79.44% [78.50%, 80.41%] | 77,303 | [script](benchmarks/compare_baselines.py) · [JSON](reports/benchmarks/baselines.json) |

Candidate density: the measured mean-degree-50 crossing and its interval are generated in [Results summary](docs/RESULTS_SUMMARY.md) from [density_sweep.json](reports/benchmarks/density_sweep.json).

## Systems performance

| Dataset | End-to-end p50/p95 | Repeat min–max | Throughput p50 (min–max) | Peak working set p50 (min–max) | Sample |
|---|---:|---:|---:|---:|---|
| 1,000 transactions (1,000 ledger + 1,023 settlement) | 114.12/116.59 s | 92.69–117.12 s | 17.73 (17.27–21.83) | 329.77 MB (326.38–330.64) | n=5, 2,023 source rows |
| 5,000 transactions (5,000 ledger + 5,055 settlement) | 512.41/517.35 s | 462.95–517.65 s | 19.62 (19.42–21.72) | 834.38 MB (738.47–837.55) | n=5, 10,055 source rows |
| 10,000 transactions (10,000 ledger + 10,127 settlement) | 884.87/1063.09 s | 842.42–1093.28 s | 22.75 (18.41–23.89) | 1307.80 MB (1304.01–1348.96) | partial n=4/5, 20,127 source rows |

The five-run range is shown directly; it is not presented as a confidence interval.
- Incomplete: 10,000 transactions, repeat 5 of 5 was stopped after 2065.0 s; configured worker limit was 1800 s. Later sizes not started: 20,000. See `logs\systems_after_10000_rep5.log` and `reports/benchmarks/systems.json`.
Full stage breakdown, API load and conservation results are in [systems.json](reports/benchmarks/systems.json).

## Known limitations

- Evaluation data is synthetic; real-world generalization is unmeasured.
- Candidate load stays under 50 per record up to about 20.32 records per four-day window on this host (interpolated; synthetic sweep).
- Structural validation recall: one_to_many 60.84% auto recall (wider 95% CI 53.15%–68.53%; n=143); many_to_one 63.25% auto recall (wider 95% CI 53.85%–72.14%; n=117). F1 counts review-routed matches as misses; see [Results summary](docs/RESULTS_SUMMARY.md) for methodology and intervals.
- Authentication is not implemented.
- Batch processing is synchronous.

## 2-minute quickstart

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
cd frontend; npm ci; cd ..
uvicorn backend.app.api.main:app --reload
# In another terminal: cd frontend; npm run dev
```

## Screenshots

![Batch dashboard](docs/assets/batch-dashboard.png)

![Decision detail](docs/assets/decision-detail.png)

![Review queue](docs/assets/review-queue.png)

![Exception intelligence](docs/assets/exception-intelligence.png)

## More evidence

See [Results summary](docs/RESULTS_SUMMARY.md), [interview notes](docs/INTERVIEW_NOTES.md), [evaluation protocol](docs/EVALUATION_PROTOCOL.md), and [baseline details](docs/BASELINES.md). Numeric claims above are generated from benchmark JSONs by `benchmarks/generate_presentation.py`.
