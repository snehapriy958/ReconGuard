# Results summary

Generated from benchmark JSON files. Intervals are the wider of the anchor-transaction and date-block bootstrap intervals unless otherwise stated.

## Chosen A2 on the realistic fresh test batch

- Cost per 1,000 source records: 42.60; 95% CI [35.690692171169395, 50.18733977519227]; n=77303 candidates.
- Recall: 96.14%; 95% CI [95.60%, 96.72%]; n=4746 positive candidate groups.
- F1: 97.99%; 95% CI [97.70%, 98.29%]; n=77303 candidates.
- Precision: 99.91%; 95% CI [99.82%, 99.98%]; n=77303 candidates.
- JSON: `reports/benchmarks/baselines.json`; producing script: `benchmarks/compare_baselines.py`; reproduce with `python benchmarks/compare_baselines.py --allow-repeat` after the first guarded run (the script logs the override).

## Structural validation diagnosis

| Relationship | Positive groups | Not generated | Below LOW | Review | Above HIGH | Auto recall and wider 95% CI |
|---|---:|---:|---:|---:|---:|---:|
| one_to_many | 143 | 1 | 16 | 39 | 87 | 60.84% [53.15%, 68.53%] |
| many_to_one | 117 | 3 | 26 | 14 | 74 | 63.25% [53.85%, 72.14%] |

JSON: `reports/benchmarks/phase_s2_structural_recall_validation.json`; producing script: `benchmarks/diagnose_structural_recall_s2.py`; reproduce with `python benchmarks/diagnose_structural_recall_s2.py`.

## Candidate-density operating point

- Interpolated source-record density at mean candidate degree 50: 20.32 records per four-day window; bootstrap 95% CI [20.1395, 20.524]; valid resamples n=1000.
- JSON: `reports/benchmarks/density_sweep.json`; producing script: `benchmarks/density_sweep.py`; reproduce with `python benchmarks/density_sweep.py --seed 42 --structural-share 0.14 --targets 16,24,32,48,64 --timeout-seconds 300`.

## Systems benchmark

| Dataset | End-to-end p50/p95 | Repeat min–max | Throughput p50 (min–max) | Peak working set p50 (min–max) | Sample |
|---|---:|---:|---:|---:|---|
| 1,000 transactions (1,000 ledger + 1,023 settlement) | 114.12/116.59 s | 92.69–117.12 s | 17.73 (17.27–21.83) | 329.77 MB (326.38–330.64) | n=5, 2,023 source rows |
| 5,000 transactions (5,000 ledger + 5,055 settlement) | 512.41/517.35 s | 462.95–517.65 s | 19.62 (19.42–21.72) | 834.38 MB (738.47–837.55) | n=5, 10,055 source rows |
| 10,000 transactions (10,000 ledger + 10,127 settlement) | 884.87/1063.09 s | 842.42–1093.28 s | 22.75 (18.41–23.89) | 1307.80 MB (1304.01–1348.96) | partial n=4/5, 20,127 source rows |

- 1,000 transactions: p50/p95 end-to-end 114.12/116.59 s; min–max 92.69–117.12 s across n=5 repeats; throughput p50 17.73 source rows/s (min–max 17.27–21.83); peak working set p50 329.77 MB (min–max 326.38–330.64); 2,023 source rows and 16,947 candidate groups. Stage p50 seconds (min–max): blocking_v1 1.87 s (1.51–2.28), blocking_v2 0.33 s (0.27–0.42), db_writes 10.80 s (9.33–11.37), evidence_shap 5.01 s (4.24–5.20), feature_extraction 42.23 s (32.23–43.87), model_scoring 0.10 s (0.06–0.10), unattributed_process_seconds 53.17 s (45.00–56.05), validation 0.05 s (0.04–0.05). Command: `python benchmarks/run_bounded.py --timeout-seconds 21600 --log logs/phase_c_systems_reproduction.log -- python benchmarks/systems.py --mode after --sizes 1000,5000,10000,20000 --repeats 5 --worker-timeout-seconds 1800 --seed 42`; JSON: `reports/benchmarks/systems.json`.
- 5,000 transactions: p50/p95 end-to-end 512.41/517.35 s; min–max 462.95–517.65 s across n=5 repeats; throughput p50 19.62 source rows/s (min–max 19.42–21.72); peak working set p50 834.38 MB (min–max 738.47–837.55); 10,055 source rows and 76,365 candidate groups. Stage p50 seconds (min–max): blocking_v1 9.82 s (7.44–11.22), blocking_v2 1.53 s (1.14–1.57), db_writes 55.50 s (54.48–65.53), evidence_shap 21.36 s (21.13–23.10), feature_extraction 185.37 s (131.03–196.79), model_scoring 0.34 s (0.19–0.34), unattributed_process_seconds 241.60 s (233.30–273.37), validation 0.18 s (0.15–0.23). Command: `python benchmarks/run_bounded.py --timeout-seconds 21600 --log logs/phase_c_systems_reproduction.log -- python benchmarks/systems.py --mode after --sizes 1000,5000,10000,20000 --repeats 5 --worker-timeout-seconds 1800 --seed 42`; JSON: `reports/benchmarks/systems.json`.
- 10,000 transactions: p50/p95 end-to-end 884.87/1063.09 s; min–max 842.42–1093.28 s across n=4 repeats; throughput p50 22.75 source rows/s (min–max 18.41–23.89); peak working set p50 1307.80 MB (min–max 1304.01–1348.96); 20,127 source rows and 155,841 candidate groups. Stage p50 seconds (min–max): blocking_v1 16.33 s (14.75–21.19), blocking_v2 2.61 s (2.41–3.18), db_writes 116.47 s (113.71–146.28), evidence_shap 35.73 s (34.67–44.02), feature_extraction 303.19 s (287.79–353.11), model_scoring 0.54 s (0.38–0.55), unattributed_process_seconds 408.66 s (383.85–531.13), validation 0.30 s (0.28–0.46). Command: `python benchmarks/run_bounded.py --timeout-seconds 21600 --log logs/phase_c_systems_reproduction.log -- python benchmarks/systems.py --mode after --sizes 1000,5000,10000,20000 --repeats 5 --worker-timeout-seconds 1800 --seed 42`; JSON: `reports/benchmarks/systems.json`.
- Incomplete: 10,000 transactions, repeat 5 of 5 was stopped after 2065.0 s; configured worker limit was 1800 s. Later sizes not started: 20,000. See `logs\systems_after_10000_rep5.log` and `reports/benchmarks/systems.json`.

## API and conservation measurements

- Mid-size upload: 1,000 ledger + 1,023 settlement records in 120.10 s (single request).
- `/health`: 7.83 requests/s, p95 0.609 s at concurrency 4 (n=40 requests).
- `/batches`: 7.71 requests/s, p95 0.629 s at concurrency 4 (n=40 requests).
- `/analytics/portfolio`: 7.25 requests/s, p95 0.731 s at concurrency 4 (n=40 requests).
- `/model/evaluation`: 7.58 requests/s, p95 0.596 s at concurrency 4 (n=40 requests).
- Record conservation held on 100/100 batches (transaction sizes 12–100; structural share 0.05–0.50).

JSON and reproduction command: `reports/benchmarks/systems.json` and `benchmarks/systems.py`.

## Validation policy

- Validation-selected policy thresholds: LOW=0.3333333333333333, HIGH=0.9; sourced from `reports/benchmarks/a2_validation_fix_comparison.json`.
- This validation comparison does not replace the frozen fresh-test evaluations.

