# Resume facts

Generated from benchmark JSONs by `benchmarks/generate_presentation.py`. Bootstrap intervals use the wider reported 95% CI; timing rows show repeat ranges.

**Speed measurements are SQLite in-memory; PostgreSQL has not yet been measured.**

Costs are abstract cost units from the configured FP:FN:review weighting, not currency. The interval column uses a bootstrap CI where available; otherwise it states the reported range or why a CI does not apply.

| Result | Value | 95% CI / range | n | Database / dataset | Source JSON |
|---|---:|---:|---:|---|---|
| Chosen A2 cost per 1,000 source records | 42.60 cost units | [35.69 cost units, 50.19 cost units] | 77,303 | realistic clean fresh test, seed 20261211; candidate evaluation (database not applicable), 4746 positives | [`baselines.json`](reports/benchmarks/baselines.json) |
| Chosen A2 precision | 99.91% | [99.82%, 99.98%] | 77,303 | realistic clean fresh test, seed 20261211; candidate evaluation (database not applicable), 4746 positives | [`baselines.json`](reports/benchmarks/baselines.json) |
| Chosen A2 recall | 96.14% | [95.60%, 96.72%] | 77,303 | realistic clean fresh test, seed 20261211; candidate evaluation (database not applicable), 4746 positives | [`baselines.json`](reports/benchmarks/baselines.json) |
| Chosen A2 F1 | 97.99% | [97.70%, 98.29%] | 77,303 | realistic clean fresh test, seed 20261211; candidate evaluation (database not applicable), 4746 positives | [`baselines.json`](reports/benchmarks/baselines.json) |
| Frozen v1 cost per 1,000 source records | 59.65 cost units | [51.57 cost units, 67.94 cost units] | 77,303 | realistic clean fresh test, seed 20261211; candidate evaluation (database not applicable), 4746 positives | [`baselines.json`](reports/benchmarks/baselines.json) |
| Frozen v1 recall | 95.36% | [94.74%, 95.98%] | 77,303 | realistic clean fresh test, seed 20261211; candidate evaluation (database not applicable), 4746 positives | [`baselines.json`](reports/benchmarks/baselines.json) |
| Frozen A2 1:N recall at noise 1.0 | 52.31% | [45.33%, 59.11%] | 216 | synthetic fresh noise test, seed 20261224, noise 1.0; positives=216; database not applicable | [`phase_r_robustness.json`](reports/benchmarks/phase_r_robustness.json) |
| Frozen A2 N:1 recall at noise 1.0 | 68.60% | [61.87%, 75.32%] | 172 | synthetic fresh noise test, seed 20261224, noise 1.0; positives=172; database not applicable | [`phase_r_robustness.json`](reports/benchmarks/phase_r_robustness.json) |
| 1:N blocking recall at noise 1.0 | 99.54% | [98.56%, 100.00%] | 217 | synthetic fresh noise test, seed 20261224, noise 1.0; database not applicable | [`phase_r_robustness.json`](reports/benchmarks/phase_r_robustness.json) |
| N:1 blocking recall at noise 1.0 | 98.29% | [95.95%, 100.00%] | 175 | synthetic fresh noise test, seed 20261224, noise 1.0; database not applicable | [`phase_r_robustness.json`](reports/benchmarks/phase_r_robustness.json) |
| Rule v2 cost per 1,000 source records | 186.75 cost units | [173.14 cost units, 201.64 cost units] | 77,303 | realistic clean fresh test, seed 20261211; candidate evaluation (database not applicable), 4746 positives | [`baselines.json`](reports/benchmarks/baselines.json) |
| Chosen A2 − Rule v2 cost difference per 1,000 source records | -144.15 cost units | [-156.68 cost units, -131.14 cost units] | 77,303 | realistic clean fresh test, seed 20261211; candidate evaluation (database not applicable), 4746 positives | [`baselines.json`](reports/benchmarks/baselines.json) |
| Logistic regression cost per 1,000 source records | 95.64 cost units | [84.89 cost units, 107.77 cost units] | 77,303 | realistic clean fresh test, seed 20261211; candidate evaluation (database not applicable), 4746 positives | [`baselines.json`](reports/benchmarks/baselines.json) |
| Chosen A2 − Logistic regression cost difference per 1,000 source records | -53.05 cost units | [-62.42 cost units, -44.07 cost units] | 77,303 | realistic clean fresh test, seed 20261211; candidate evaluation (database not applicable), 4746 positives | [`baselines.json`](reports/benchmarks/baselines.json) |
| 20,000-transaction runtime C2 before bulk persistence | p50 1472.74 s; min–max 1311.23–1530.11 s | N/A (repeat range) | 3 | 20,000 transactions; SQLite in-memory | [`systems_c3.json`](reports/benchmarks/systems_c3.json) |
| 20,000-transaction runtime C3 after bulk persistence | p50 460.76 s; min–max 452.64–461.41 s | N/A (repeat range) | 3 | 20,000 transactions; SQLite in-memory | [`systems_c3.json`](reports/benchmarks/systems_c3.json) |
| 20,000-transaction SQL statements per batch C2 before bulk persistence | 2,718,543 | N/A (SQL count, not an interval) | 3 | 20,000 transactions; SQLite in-memory | [`systems_c3.json`](reports/benchmarks/systems_c3.json) |
| 20,000-transaction SQL statements per batch C3 after bulk persistence | 1,386 | N/A (SQL count, not an interval) | 3 | 20,000 transactions; SQLite in-memory | [`systems_c3.json`](reports/benchmarks/systems_c3.json) |
| Conservation invariant | 100/100 batches held | N/A (invariant check) | 100 | Generated varied-size batches | [`systems.json`](reports/benchmarks/systems.json) |
| Backend line coverage | 90.11% | N/A (test-run measurement) | 3,499 | Backend code; pytest -m not slow | [`backend_coverage.json`](reports/benchmarks/backend_coverage.json) |

The 20,000-transaction C2 and C3 timing and SQL counts each use 3 repeats for each version, as recorded in `reports/benchmarks/systems_c3.json`.
Refresh the committed coverage snapshot with `python -m pytest -m "not slow" --cov=backend --cov-report=json:reports/benchmarks/backend_coverage.json`, then regenerate this page. CI writes its transient report to ignored `coverage-ci.json` so it cannot change this snapshot.
