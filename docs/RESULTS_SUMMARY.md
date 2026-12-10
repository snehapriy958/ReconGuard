# Results summary

Generated from benchmark JSON files. Costs are abstract cost units from FP/FN/review weighting, not money. Intervals are the wider of the anchor-transaction and date-block bootstrap intervals unless otherwise stated.

## Chosen A2 on the realistic fresh test batch

- Cost per 1,000 source records: 42.60 cost units; 95% CI [35.690692171169395, 50.18733977519227] cost units; n=77303 candidates.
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

| Dataset | Database | End-to-end p50/p95 | Repeat min–max | Throughput p50 (min–max) | Peak working set p50 (min–max) | Sample |
|---|---|---:|---:|---:|---:|---|
| 1,000 transactions (1,000 ledger + 1,023 settlement) | SQLite in-memory | 114.12/116.59 s | 92.69–117.12 s | 17.73 (17.27–21.83) | 329.77 MB (326.38–330.64) | n=5 (requested 3), 2,023 source rows |
| 5,000 transactions (5,000 ledger + 5,055 settlement) | SQLite in-memory | 512.41/517.35 s | 462.95–517.65 s | 19.62 (19.42–21.72) | 834.38 MB (738.47–837.55) | n=5 (requested 3), 10,055 source rows |
| 10,000 transactions (10,000 ledger + 10,127 settlement) | SQLite in-memory | 884.87/1063.09 s | 842.42–1093.28 s | 22.75 (18.41–23.89) | 1307.80 MB (1304.01–1348.96) | n=4 (requested 3), 20,127 source rows |

- 1,000 transactions (database: SQLite in-memory): p50/p95 end-to-end 114.12/116.59 s; min–max 92.69–117.12 s across n=5 repeats; throughput p50 17.73 source rows/s (min–max 17.27–21.83); peak working set p50 329.77 MB (min–max 326.38–330.64); 2,023 source rows and 16,947 candidate groups. Stage p50 seconds (min–max): blocking_v1 1.87 s (1.51–2.28), blocking_v2 0.33 s (0.27–0.42), db_writes 10.80 s (9.33–11.37), evidence_shap 5.01 s (4.24–5.20), feature_extraction 42.23 s (32.23–43.87), model_scoring 0.10 s (0.06–0.10), unattributed_process_seconds 53.17 s (45.00–56.05), validation 0.05 s (0.04–0.05). Command: `python benchmarks/run_bounded.py --timeout-seconds 21600 --log logs/phase_c_systems_reproduction.log -- python benchmarks/systems.py --mode after --phase-c3 --sizes 1000,5000,10000,20000 --repeats 3 --worker-timeout-seconds 1800 --seed 42`; JSON: `reports/benchmarks/systems.json`.
- 5,000 transactions (database: SQLite in-memory): p50/p95 end-to-end 512.41/517.35 s; min–max 462.95–517.65 s across n=5 repeats; throughput p50 19.62 source rows/s (min–max 19.42–21.72); peak working set p50 834.38 MB (min–max 738.47–837.55); 10,055 source rows and 76,365 candidate groups. Stage p50 seconds (min–max): blocking_v1 9.82 s (7.44–11.22), blocking_v2 1.53 s (1.14–1.57), db_writes 55.50 s (54.48–65.53), evidence_shap 21.36 s (21.13–23.10), feature_extraction 185.37 s (131.03–196.79), model_scoring 0.34 s (0.19–0.34), unattributed_process_seconds 241.60 s (233.30–273.37), validation 0.18 s (0.15–0.23). Command: `python benchmarks/run_bounded.py --timeout-seconds 21600 --log logs/phase_c_systems_reproduction.log -- python benchmarks/systems.py --mode after --phase-c3 --sizes 1000,5000,10000,20000 --repeats 3 --worker-timeout-seconds 1800 --seed 42`; JSON: `reports/benchmarks/systems.json`.
- 10,000 transactions (database: SQLite in-memory): p50/p95 end-to-end 884.87/1063.09 s; min–max 842.42–1093.28 s across n=4 repeats; throughput p50 22.75 source rows/s (min–max 18.41–23.89); peak working set p50 1307.80 MB (min–max 1304.01–1348.96); 20,127 source rows and 155,841 candidate groups. Stage p50 seconds (min–max): blocking_v1 16.33 s (14.75–21.19), blocking_v2 2.61 s (2.41–3.18), db_writes 116.47 s (113.71–146.28), evidence_shap 35.73 s (34.67–44.02), feature_extraction 303.19 s (287.79–353.11), model_scoring 0.54 s (0.38–0.55), unattributed_process_seconds 408.66 s (383.85–531.13), validation 0.30 s (0.28–0.46). Command: `python benchmarks/run_bounded.py --timeout-seconds 21600 --log logs/phase_c_systems_reproduction.log -- python benchmarks/systems.py --mode after --phase-c3 --sizes 1000,5000,10000,20000 --repeats 3 --worker-timeout-seconds 1800 --seed 42`; JSON: `reports/benchmarks/systems.json`.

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

## Phase R robustness and validation cost

- Fresh-batch noise study: training noise level 1.0; each new batch uses 5,000 transactions, structural share 0.14, and 3 records/day. Seeds, candidate counts, per-type scores, blocking recall and wider cluster-bootstrap 95% CIs are in `reports/benchmarks/phase_r_robustness.json`.
- At noise 1.00, frozen A2 cost was 36.60 cost units per 1,000 source records (95% CI [30.929885629040278, 42.07359522625559] cost units; n=76959 candidates). The full curve is shown in [phase-r-noise-robustness.png](assets/phase-r-noise-robustness.png).
- Cost is abstract cost units, not money: FP = 10 per auto-match false positive; FN = 3 per positive routed NO_MATCH; review = 1 per review candidate. See the table below for per-type contributions.
| Relationship | n (positive) | FP count | FN NO_MATCH count | Review count | FP cost units/1,000 [95% CI] | FN cost units/1,000 [95% CI] | Review cost units/1,000 [95% CI] | Total cost units/1,000 [95% CI] |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| overall | 45914 (2828 positive) | 2 | 46 | 91 | 3.30 [0.00, 8.25] | 22.77 [15.84, 30.20] | 15.02 [11.88, 18.15] | 41.09 [32.18, 51.00] |
| one_to_one | 5934 (2572 positive) | 0 | 4 | 13 | 0.00 [0.00, 0.00] | 1.98 [0.50, 3.97] | 2.15 [0.99, 3.30] | 4.13 [1.98, 6.60] |
| one_to_many | 21963 (142 positive) | 1 | 16 | 58 | 1.65 [0.00, 4.95] | 7.92 [3.47, 12.87] | 9.57 [6.93, 12.38] | 19.14 [13.20, 26.07] |
| many_to_one | 18017 (114 positive) | 1 | 26 | 20 | 1.65 [0.00, 4.95] | 12.87 [8.42, 18.32] | 3.30 [1.82, 4.95] | 17.82 [12.21, 24.59] |

### Robustness metrics (all CIs are the wider of 1,000-resample anchor-ID and 14-day-block bootstrap)

| Noise | System | n (positive) | Precision [95% CI] | Recall [95% CI] | F1 [95% CI] | Cost units/1,000 [95% CI] | Auto FP count [95% CI] |
|---:|---|---:|---:|---:|---:|---:|---:|
| 0.0 | frozen_a2 | 78401 (4743 positive) | 0.9996 [0.9989, 1.0000] | 1.0000 [1.0000, 1.0000] | 0.9998 [0.9995, 1.0000] | 7.87 [5.02, 11.41] | 2 [0, 5] |
| 0.0 | rule_v2 | 78401 (4743 positive) | 0.9976 [0.9959, 0.9989] | 0.9642 [0.9587, 0.9695] | 0.9806 [0.9776, 0.9835] | 94.42 [82.72, 108.29] | 11 [5, 19] |
| 0.0 | logistic_regression | 78401 (4743 positive) | 1.0000 [1.0000, 1.0000] | 0.9237 [0.9158, 0.9323] | 0.9603 [0.9561, 0.9650] | 62.16 [53.80, 70.03] | 0 [0, 0] |
| 0.25 | frozen_a2 | 76602 (4724 positive) | 0.9991 [0.9983, 0.9998] | 0.9896 [0.9867, 0.9925] | 0.9944 [0.9928, 0.9960] | 18.18 [13.41, 23.85] | 4 [1, 9] |
| 0.25 | rule_v2 | 76602 (4724 positive) | 0.9973 [0.9951, 0.9991] | 0.9454 [0.9387, 0.9519] | 0.9707 [0.9670, 0.9741] | 113.56 [99.45, 128.27] | 12 [4, 22] |
| 0.25 | logistic_regression | 76602 (4724 positive) | 0.9982 [0.9968, 0.9993] | 0.9295 [0.9214, 0.9369] | 0.9626 [0.9583, 0.9666] | 77.40 [67.06, 87.53] | 8 [3, 14] |
| 0.5 | frozen_a2 | 76451 (4695 positive) | 0.9989 [0.9978, 0.9998] | 0.9819 [0.9775, 0.9856] | 0.9903 [0.9881, 0.9923] | 26.25 [20.38, 33.01] | 5 [1, 10] |
| 0.5 | rule_v2 | 76451 (4695 positive) | 0.9956 [0.9932, 0.9977] | 0.9150 [0.9069, 0.9227] | 0.9536 [0.9492, 0.9579] | 151.74 [135.92, 167.65] | 19 [10, 28] |
| 0.5 | logistic_regression | 76451 (4695 positive) | 0.9975 [0.9959, 0.9988] | 0.9176 [0.9087, 0.9253] | 0.9558 [0.9512, 0.9599] | 88.89 [79.54, 99.44] | 11 [5, 18] |
| 0.75 | frozen_a2 | 76198 (4711 positive) | 0.9985 [0.9972, 0.9996] | 0.9707 [0.9659, 0.9756] | 0.9844 [0.9817, 0.9870] | 35.27 [28.22, 43.12] | 7 [2, 14] |
| 0.75 | rule_v2 | 76198 (4711 positive) | 0.9978 [0.9962, 0.9993] | 0.8852 [0.8759, 0.8944] | 0.9381 [0.9328, 0.9433] | 164.63 [149.93, 178.04] | 9 [3, 16] |
| 0.75 | logistic_regression | 76198 (4711 positive) | 0.9974 [0.9958, 0.9988] | 0.9115 [0.9034, 0.9194] | 0.9525 [0.9478, 0.9568] | 94.68 [82.86, 106.11] | 11 [5, 18] |
| 1.0 | frozen_a2 | 76959 (4730 positive) | 1.0000 [1.0000, 1.0000] | 0.9613 [0.9558, 0.9668] | 0.9803 [0.9774, 0.9831] | 36.60 [30.93, 42.07] | 0 [0, 0] |
| 1.0 | rule_v2 | 76959 (4730 positive) | 0.9968 [0.9943, 0.9988] | 0.8558 [0.8457, 0.8658] | 0.9209 [0.9149, 0.9268] | 189.06 [171.95, 207.56] | 13 [5, 24] |
| 1.0 | logistic_regression | 76959 (4730 positive) | 0.9977 [0.9961, 0.9991] | 0.9161 [0.9081, 0.9239] | 0.9551 [0.9506, 0.9595] | 93.09 [82.34, 104.43] | 10 [4, 17] |

### Per relationship type

| Noise | System | Relationship | n (positive) | Precision [95% CI] | Recall [95% CI] | F1 [95% CI] | Cost units/1,000 [95% CI] | Auto FP [95% CI] |
|---:|---|---|---:|---:|---:|---:|---:|---:|
| 0.0 | frozen_a2 | one_to_one | 9593 (4292 positive) | 1.0000 [1.0000, 1.0000] | 1.0000 [1.0000, 1.0000] | 1.0000 [1.0000, 1.0000] | 0.00 [0.00, 0.00] | 0 [0, 0] |
| 0.0 | frozen_a2 | one_to_many | 39039 (281 positive) | 0.9929 [0.9817, 1.0000] | 1.0000 [1.0000, 1.0000] | 0.9965 [0.9908, 1.0000] | 7.08 [4.33, 10.62] | 2 [0, 5] |
| 0.0 | frozen_a2 | many_to_one | 29769 (170 positive) | 1.0000 [1.0000, 1.0000] | 1.0000 [1.0000, 1.0000] | 1.0000 [1.0000, 1.0000] | 0.79 [0.30, 1.48] | 0 [0, 0] |
| 0.0 | rule_v2 | one_to_one | 9593 (4292 positive) | 0.9974 [0.9954, 0.9989] | 1.0000 [1.0000, 1.0000] | 0.9987 [0.9977, 0.9994] | 44.26 [35.21, 55.08] | 11 [5, 19] |
| 0.0 | rule_v2 | one_to_many | 39039 (281 positive) | 1.0000 [1.0000, 1.0000] | 1.0000 [1.0000, 1.0000] | 1.0000 [1.0000, 1.0000] | 0.00 [0.00, 0.00] | 0 [0, 0] |
| 0.0 | rule_v2 | many_to_one | 29769 (170 positive) | 0.0000 [0.0000, 0.0000] | 0.0000 [0.0000, 0.0000] | 0.0000 [0.0000, 0.0000] | 50.16 [42.49, 58.42] | 0 [0, 0] |
| 0.0 | logistic_regression | one_to_one | 9593 (4292 positive) | 1.0000 [1.0000, 1.0000] | 1.0000 [1.0000, 1.0000] | 1.0000 [1.0000, 1.0000] | 0.00 [0.00, 0.00] | 0 [0, 0] |
| 0.0 | logistic_regression | one_to_many | 39039 (281 positive) | 1.0000 [1.0000, 1.0000] | 0.2954 [0.2364, 0.3559] | 0.4560 [0.3823, 0.5250] | 31.77 [26.36, 37.28] | 0 [0, 0] |
| 0.0 | logistic_regression | many_to_one | 29769 (170 positive) | 1.0000 [1.0000, 1.0000] | 0.0353 [0.0109, 0.0701] | 0.0682 [0.0216, 0.1310] | 30.39 [24.69, 35.90] | 0 [0, 0] |
| 0.25 | frozen_a2 | one_to_one | 9705 (4336 positive) | 1.0000 [1.0000, 1.0000] | 0.9998 [0.9991, 1.0000] | 0.9999 [0.9995, 1.0000] | 0.50 [0.00, 1.29] | 0 [0, 0] |
| 0.25 | frozen_a2 | one_to_many | 35914 (215 positive) | 0.9837 [0.9637, 1.0000] | 0.8419 [0.7908, 0.8857] | 0.9073 [0.8750, 0.9344] | 12.52 [8.64, 16.99] | 3 [0, 7] |
| 0.25 | frozen_a2 | many_to_one | 30983 (173 positive) | 0.9938 [0.9771, 1.0000] | 0.9191 [0.8764, 0.9593] | 0.9550 [0.9296, 0.9767] | 5.17 [2.58, 8.55] | 1 [0, 3] |
| 0.25 | rule_v2 | one_to_one | 9705 (4336 positive) | 0.9972 [0.9948, 0.9991] | 0.9896 [0.9864, 0.9924] | 0.9934 [0.9914, 0.9950] | 50.07 [40.64, 61.11] | 12 [4, 22] |
| 0.25 | rule_v2 | one_to_many | 35914 (215 positive) | 1.0000 [1.0000, 1.0000] | 0.8140 [0.7583, 0.8657] | 0.8974 [0.8625, 0.9280] | 11.92 [8.05, 15.80] | 0 [0, 0] |
| 0.25 | rule_v2 | many_to_one | 30983 (173 positive) | 0.0000 [0.0000, 0.0000] | 0.0000 [0.0000, 0.0000] | 0.0000 [0.0000, 0.0000] | 51.56 [43.82, 59.91] | 0 [0, 0] |
| 0.25 | logistic_regression | one_to_one | 9705 (4336 positive) | 0.9998 [0.9993, 1.0000] | 0.9988 [0.9977, 0.9998] | 0.9993 [0.9987, 0.9998] | 2.48 [0.89, 4.97] | 1 [0, 4] |
| 0.25 | logistic_regression | one_to_many | 35914 (215 positive) | 0.9649 [0.9077, 1.0000] | 0.2558 [0.1980, 0.3202] | 0.4044 [0.3280, 0.4828] | 31.69 [25.73, 38.25] | 2 [0, 5] |
| 0.25 | logistic_regression | many_to_one | 30983 (173 positive) | 0.5000 [0.1814, 0.8333] | 0.0289 [0.0060, 0.0585] | 0.0546 [0.0116, 0.1070] | 43.22 [35.97, 50.87] | 5 [1, 10] |
| 0.5 | frozen_a2 | one_to_one | 9752 (4253 positive) | 0.9995 [0.9988, 1.0000] | 0.9995 [0.9988, 1.0000] | 0.9995 [0.9991, 0.9999] | 2.59 [0.40, 5.87] | 2 [0, 5] |
| 0.5 | frozen_a2 | one_to_many | 34750 (241 positive) | 0.9839 [0.9626, 1.0000] | 0.7593 [0.7034, 0.8136] | 0.8571 [0.8191, 0.8927] | 17.00 [12.73, 22.17] | 3 [0, 7] |
| 0.5 | frozen_a2 | many_to_one | 31949 (201 positive) | 1.0000 [1.0000, 1.0000] | 0.8756 [0.8274, 0.9189] | 0.9337 [0.9055, 0.9577] | 6.66 [4.38, 9.25] | 0 [0, 0] |
| 0.5 | rule_v2 | one_to_one | 9752 (4253 positive) | 0.9954 [0.9930, 0.9976] | 0.9718 [0.9668, 0.9773] | 0.9835 [0.9808, 0.9864] | 68.51 [57.87, 80.04] | 19 [10, 28] |
| 0.5 | rule_v2 | one_to_many | 34750 (241 positive) | 1.0000 [1.0000, 1.0000] | 0.6763 [0.6164, 0.7336] | 0.8069 [0.7627, 0.8463] | 23.27 [18.19, 28.94] | 0 [0, 0] |
| 0.5 | rule_v2 | many_to_one | 31949 (201 positive) | 0.0000 [0.0000, 0.0000] | 0.0000 [0.0000, 0.0000] | 0.0000 [0.0000, 0.0000] | 59.96 [51.90, 68.31] | 0 [0, 0] |
| 0.5 | logistic_regression | one_to_one | 9752 (4253 positive) | 0.9984 [0.9970, 0.9995] | 0.9986 [0.9974, 0.9995] | 0.9985 [0.9975, 0.9993] | 8.75 [4.07, 14.52] | 7 [3, 13] |
| 0.5 | logistic_regression | one_to_many | 34750 (241 positive) | 0.9630 [0.9070, 1.0000] | 0.2158 [0.1640, 0.2687] | 0.3525 [0.2796, 0.4208] | 34.01 [28.34, 40.37] | 2 [0, 5] |
| 0.5 | logistic_regression | many_to_one | 31949 (201 positive) | 0.8182 [0.5455, 1.0000] | 0.0448 [0.0154, 0.0781] | 0.0849 [0.0299, 0.1435] | 46.14 [39.38, 53.00] | 2 [0, 5] |
| 0.75 | frozen_a2 | one_to_one | 9643 (4289 positive) | 0.9998 [0.9993, 1.0000] | 0.9958 [0.9939, 0.9977] | 0.9978 [0.9967, 0.9987] | 4.07 [1.89, 7.15] | 1 [0, 3] |
| 0.75 | frozen_a2 | one_to_many | 35279 (237 positive) | 0.9625 [0.9231, 0.9930] | 0.6498 [0.5868, 0.7066] | 0.7758 [0.7273, 0.8182] | 22.45 [16.49, 29.51] | 6 [1, 12] |
| 0.75 | frozen_a2 | many_to_one | 31276 (185 positive) | 1.0000 [1.0000, 1.0000] | 0.8000 [0.7421, 0.8564] | 0.8889 [0.8520, 0.9227] | 8.74 [5.96, 12.02] | 0 [0, 0] |
| 0.75 | rule_v2 | one_to_one | 9643 (4289 positive) | 0.9978 [0.9959, 0.9993] | 0.9426 [0.9354, 0.9495] | 0.9694 [0.9655, 0.9731] | 76.70 [67.26, 87.24] | 9 [3, 16] |
| 0.75 | rule_v2 | one_to_many | 35279 (237 positive) | 1.0000 [1.0000, 1.0000] | 0.5359 [0.4703, 0.6009] | 0.6978 [0.6398, 0.7507] | 32.79 [27.12, 39.34] | 0 [0, 0] |
| 0.75 | rule_v2 | many_to_one | 31276 (185 positive) | 0.0000 [0.0000, 0.0000] | 0.0000 [0.0000, 0.0000] | 0.0000 [0.0000, 0.0000] | 55.14 [47.38, 63.19] | 0 [0, 0] |
| 0.75 | logistic_regression | one_to_one | 9643 (4289 positive) | 0.9991 [0.9981, 0.9998] | 0.9921 [0.9893, 0.9945] | 0.9956 [0.9941, 0.9970] | 10.33 [6.16, 15.10] | 4 [1, 9] |
| 0.75 | logistic_regression | one_to_many | 35279 (237 positive) | 0.9189 [0.8235, 1.0000] | 0.1435 [0.0988, 0.1886] | 0.2482 [0.1776, 0.3154] | 39.44 [33.58, 46.00] | 3 [0, 7] |
| 0.75 | logistic_regression | many_to_one | 31276 (185 positive) | 0.5556 [0.1667, 1.0000] | 0.0270 [0.0055, 0.0542] | 0.0515 [0.0107, 0.1005] | 44.91 [38.05, 52.46] | 4 [0, 9] |
| 1.0 | frozen_a2 | one_to_one | 9801 (4342 positive) | 1.0000 [1.0000, 1.0000] | 0.9940 [0.9915, 0.9961] | 0.9970 [0.9957, 0.9980] | 4.28 [2.59, 6.27] | 0 [0, 0] |
| 1.0 | frozen_a2 | one_to_many | 35397 (216 positive) | 1.0000 [1.0000, 1.0000] | 0.5231 [0.4533, 0.5911] | 0.6869 [0.6238, 0.7430] | 18.70 [15.12, 22.58] | 0 [0, 0] |
| 1.0 | frozen_a2 | many_to_one | 31761 (172 positive) | 1.0000 [1.0000, 1.0000] | 0.6860 [0.6187, 0.7532] | 0.8138 [0.7644, 0.8592] | 13.63 [10.04, 17.60] | 0 [0, 0] |
| 1.0 | rule_v2 | one_to_one | 9801 (4342 positive) | 0.9967 [0.9940, 0.9988] | 0.9125 [0.9040, 0.9216] | 0.9527 [0.9481, 0.9579] | 98.96 [85.43, 113.48] | 13 [5, 24] |
| 1.0 | rule_v2 | one_to_many | 35397 (216 positive) | 1.0000 [1.0000, 1.0000] | 0.3981 [0.3333, 0.4615] | 0.5695 [0.5000, 0.6316] | 38.79 [32.52, 45.65] | 0 [0, 0] |
| 1.0 | rule_v2 | many_to_one | 31761 (172 positive) | 0.0000 [0.0000, 0.0000] | 0.0000 [0.0000, 0.0000] | 0.0000 [0.0000, 0.0000] | 51.32 [43.56, 59.67] | 0 [0, 0] |
| 1.0 | logistic_regression | one_to_one | 9801 (4342 positive) | 0.9986 [0.9972, 0.9995] | 0.9866 [0.9830, 0.9901] | 0.9926 [0.9906, 0.9944] | 16.71 [11.53, 22.78] | 6 [2, 11] |
| 1.0 | logistic_regression | one_to_many | 35397 (216 positive) | 0.9787 [0.9318, 1.0000] | 0.2130 [0.1582, 0.2728] | 0.3498 [0.2727, 0.4286] | 31.03 [25.36, 36.41] | 1 [0, 3] |
| 1.0 | logistic_regression | many_to_one | 31761 (172 positive) | 0.5000 [0.0000, 1.0000] | 0.0174 [0.0000, 0.0393] | 0.0337 [0.0000, 0.0745] | 45.35 [37.49, 53.70] | 3 [0, 7] |

### Blocking recall

| Noise | Relationship | Recovered / true | Recall [95% CI] |
|---:|---|---:|---:|
| 0.0 | one_to_one | 4292/4292 | 100.00% [100.00%, 100.00%] |
| 0.0 | one_to_many | 281/282 | 99.65% [98.85%, 100.00%] |
| 0.0 | many_to_one | 170/173 | 98.27% [95.95%, 100.00%] |
| 0.25 | one_to_one | 4336/4336 | 100.00% [100.00%, 100.00%] |
| 0.25 | one_to_many | 215/215 | 100.00% [100.00%, 100.00%] |
| 0.25 | many_to_one | 173/179 | 96.65% [93.85%, 98.95%] |
| 0.5 | one_to_one | 4253/4253 | 100.00% [100.00%, 100.00%] |
| 0.5 | one_to_many | 241/241 | 100.00% [100.00%, 100.00%] |
| 0.5 | many_to_one | 201/206 | 97.57% [95.15%, 99.51%] |
| 0.75 | one_to_one | 4289/4289 | 100.00% [100.00%, 100.00%] |
| 0.75 | one_to_many | 237/239 | 99.16% [97.90%, 100.00%] |
| 0.75 | many_to_one | 185/188 | 98.40% [96.28%, 100.00%] |
| 1.0 | one_to_one | 4342/4342 | 100.00% [100.00%, 100.00%] |
| 1.0 | one_to_many | 216/217 | 99.54% [98.56%, 100.00%] |
| 1.0 | many_to_one | 172/175 | 98.29% [95.95%, 100.00%] |

### Feature-group ablations (validation only; not shipped)

Positive cost deltas mean higher cost than full A2; negative recall deltas mean lower recall. Hyperparameters and thresholds are fixed to the frozen model/policy.
| Features removed | Δ cost units/1,000 [95% CI] | Δ recall by type [95% CI] | Δ ROC-AUC [95% CI] |
|---|---:|---|---:|
| without_reference_features | +14.52 [+5.61, +24.59] | one_to_one -0.82 pp [-1.36, -0.32]; one_to_many +2.82 pp [-0.84, +7.03]; many_to_one -1.75 pp [-5.48, +1.55] | -0.000073 [-0.000111, -0.000040] |
| without_vendor_lexical_features | +2.31 [+0.16, +4.79] | one_to_one -0.04 pp [-0.31, +0.20]; one_to_many +0.70 pp [-1.59, +3.45]; many_to_one +0.00 pp [-2.57, +2.61] | -0.000033 [-0.000072, -0.000008] |
| without_embedding_description_features | -0.99 [-4.95, +2.15] | one_to_one +0.00 pp [-0.16, +0.16]; one_to_many +0.00 pp [-3.38, +3.76]; many_to_one +0.00 pp [+0.00, +0.00] | -0.000008 [-0.000022, +0.000004] |
| without_competition_features | -0.99 [-6.93, +3.80] | one_to_one -0.04 pp [-0.12, +0.00]; one_to_many +0.70 pp [-5.19, +6.62]; many_to_one +0.00 pp [-2.68, +2.56] | -0.000001 [-0.000018, +0.000016] |
| without_structural_features | +49.01 [+37.78, +62.38] | one_to_one -6.22 pp [-7.41, -5.14]; one_to_many +10.56 pp [+5.55, +16.07]; many_to_one +2.63 pp [-0.93, +6.67] | -0.000118 [-0.000163, -0.000077] |

- Docker context payload file-size sum: 2,768,604,355 bytes (2.578 GiB) before `.dockerignore`, 5,386,134 bytes (0.005 GiB) after; this is a workspace file-size sum, not Docker CLI transfer bytes.
- PostgreSQL 16 benchmark was not run because Compose could not reach Docker Engine: `unable to get image 'postgres:16': failed to connect to the docker API at npipe:////./pipe/dockerDesktopLinuxEngine; check if the path is correct and if the daemon is running: open //./pipe/dockerDesktopLinuxEngine: The system cannot find the file specified.`. SQLite results are not substituted.
- Reproduce the data and checks with `benchmarks/phase_r_robustness.py`, `benchmarks/phase_r_feature_ablations.py`, and `benchmarks/phase_r_cost_decomposition.py`; full commands and generated results are in `reports/benchmarks/phase_r_robustness.json`.

