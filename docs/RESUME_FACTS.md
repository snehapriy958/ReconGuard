# Resume facts

Generated from benchmark JSONs by `benchmarks/generate_presentation.py`. All intervals are the wider reported 95% bootstrap CI.

**Speed measurements are SQLite in-memory; PostgreSQL has not yet been measured.**

| Result | Value | 95% CI | n | Database / dataset | Source JSON |
|---|---:|---:|---:|---|---|
| Chosen A2 cost per 1,000 source records | ₹42.60 | [₹35.69, ₹50.19] | 77,303 | realistic clean fresh test, seed 20261211; candidate evaluation (database not applicable), 4746 positives | [`baselines.json`](reports/benchmarks/baselines.json) |
| Chosen A2 precision | 99.91% | [99.82%, 99.98%] | 77,303 | realistic clean fresh test, seed 20261211; candidate evaluation (database not applicable), 4746 positives | [`baselines.json`](reports/benchmarks/baselines.json) |
| Chosen A2 recall | 96.14% | [95.60%, 96.72%] | 77,303 | realistic clean fresh test, seed 20261211; candidate evaluation (database not applicable), 4746 positives | [`baselines.json`](reports/benchmarks/baselines.json) |
| Chosen A2 F1 | 97.99% | [97.70%, 98.29%] | 77,303 | realistic clean fresh test, seed 20261211; candidate evaluation (database not applicable), 4746 positives | [`baselines.json`](reports/benchmarks/baselines.json) |
| Frozen v1 cost per 1,000 source records | ₹59.65 | [₹51.57, ₹67.94] | 77,303 | realistic clean fresh test, seed 20261211; candidate evaluation (database not applicable), 4746 positives | [`baselines.json`](reports/benchmarks/baselines.json) |
| Frozen v1 recall | 95.36% | [94.74%, 95.98%] | 77,303 | realistic clean fresh test, seed 20261211; candidate evaluation (database not applicable), 4746 positives | [`baselines.json`](reports/benchmarks/baselines.json) |
| Frozen A2 1:N recall at noise 1.0 | 52.31% | [45.33%, 59.11%] | 216 | synthetic fresh noise test, seed 20261224, noise 1.0; positives=216; database not applicable | [`phase_r_robustness.json`](reports/benchmarks/phase_r_robustness.json) |
| Frozen A2 N:1 recall at noise 1.0 | 68.60% | [61.87%, 75.32%] | 172 | synthetic fresh noise test, seed 20261224, noise 1.0; positives=172; database not applicable | [`phase_r_robustness.json`](reports/benchmarks/phase_r_robustness.json) |
| 1:N blocking recall at noise 1.0 | 99.54% | [98.56%, 100.00%] | 217 | synthetic fresh noise test, seed 20261224, noise 1.0; database not applicable | [`phase_r_robustness.json`](reports/benchmarks/phase_r_robustness.json) |
| N:1 blocking recall at noise 1.0 | 98.29% | [95.95%, 100.00%] | 175 | synthetic fresh noise test, seed 20261224, noise 1.0; database not applicable | [`phase_r_robustness.json`](reports/benchmarks/phase_r_robustness.json) |

Systems timing context comes from SQLite in-memory runs; the 5,000-transaction timing used 5 repeats.
