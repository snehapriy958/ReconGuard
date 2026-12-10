# Results summary

Generated from benchmark JSON files. Costs are abstract cost units from FP/FN/review weighting, not money. Intervals are the wider of the anchor-transaction and date-block bootstrap intervals unless otherwise stated.

## Reader-facing baseline labels

| Reader-facing label | Internal baseline key |
|---|---|
| ReconGuard model | `chosen_a2` |
| Previous model (v1) | `frozen_v1` |
| Tuned rule-based matcher | `rule_v2_exact_then_fuzzy` |
| Exact-ID join | `exact_reference_join` |

## Chosen A2 on the realistic fresh test batch

- Cost per 1,000 source records: 42.60 cost units; 95% CI [35.69, 50.19] cost units; n=77303 candidates.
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

- On synthetic data, average candidate load stays below 50 candidates per source record up to about 20.32 source records per four-day window (interpolated; bootstrap 95% CI [20.1395, 20.524]; n=1000 resamples). Production would need partitioned blocking for denser windows.
- JSON: `reports/benchmarks/density_sweep.json`; producing script: `benchmarks/density_sweep.py`; reproduce with `python benchmarks/density_sweep.py --seed 42 --structural-share 0.14 --targets 16,24,32,48,64 --timeout-seconds 300`.

## Systems benchmark: C3 bulk persistence

| Dataset | Database | Process p50 (min–max) | Candidate groups/s p50 (min–max) | Source records/s p50 (min–max) | Peak memory MB p50 (min–max) | SQL statements/batch | Repeats |
|---|---|---:|---:|---:|---:|---:|---:|
| 1,000 transactions (2,023 source records) | SQLite in-memory | 38.67 s (37.18–38.95 s) | 437.52 groups/s (434.44–455.27 groups/s) | 52.23 records/s (51.86–54.35 records/s) | 365.82 MB (365.45–366.27 MB) | 82 | 3 |
| 5,000 transactions (10,055 source records) | SQLite in-memory | 125.40 s (125.23–140.43 s) | 607.77 groups/s (543.07–608.96 groups/s) | 80.02 records/s (71.51–80.18 records/s) | 981.93 MB (981.64–982.09 MB) | 352 | 3 |
| 10,000 transactions (20,127 source records) | SQLite in-memory | 239.26 s (238.11–241.78 s) | 650.36 groups/s (643.68–652.97 groups/s) | 84.00 records/s (83.13–84.33 records/s) | 1803.60 MB (1801.07–1809.16 MB) | 712 | 3 |
| 20,000 transactions (40,383 source records) | SQLite in-memory | 460.76 s (452.64–461.41 s) | 658.66 groups/s (657.58–670.83 groups/s) | 87.47 records/s (87.33–89.09 records/s) | 3344.84 MB (3313.43–3346.07 MB) | 1,386 | 3 |

- 1,000 transactions on SQLite in-memory: 2,023 source records, 16,947 candidate groups, runtime p50/min–max 38.67 s (37.18–38.95 s); candidate throughput 437.52 groups/s (434.44–455.27 groups/s); source throughput 52.23 records/s (51.86–54.35 records/s); peak memory 365.82 MB (365.45–366.27 MB); SQL statements per batch 82 across n=3 repeats. Stage p50 seconds (min–max): audit_event_api_seconds 1.31 s (1.30–1.56), batch_finalization_seconds 2.01 s (2.01–2.18), batch_setup_seconds 0.00 s (0.00–0.00), batch_status_transition_seconds 0.00 s (0.00–0.00), blocking_v1 1.96 s (1.78–2.09), blocking_v2 0.30 s (0.22–0.33), bulk_insert_audit_events_seconds 0.71 s (0.66–0.79), bulk_insert_decisions_seconds 0.38 s (0.38–0.38), bulk_insert_evidence_records_seconds 0.49 s (0.47–0.58), bulk_insert_exception_records_seconds 0.42 s (0.37–0.49), bulk_insert_review_tasks_seconds 0.00 s (0.00–0.00), bulk_insert_source_records_seconds 0.02 s (0.02–0.02), candidate_group_assembly_seconds 0.01 s (0.01–0.01), candidate_processing_loop_seconds 9.59 s (9.30–10.08), dataframe_preparation_seconds 0.01 s (0.01–0.01), db_writes 0.00 s (0.00–0.00), decision_orm_construction_seconds 0.99 s (0.94–1.05), evidence_row_construction_seconds 0.45 s (0.43–0.46), evidence_row_preparation_seconds 0.70 s (0.66–0.72), evidence_shap 1.66 s (1.61–1.73), exception_record_construction_seconds 2.29 s (2.26–2.43), feature_extraction 22.91 s (22.32–23.98), financial_aggregation_seconds 0.06 s (0.05–0.06), idempotency_query_seconds 0.02 s (0.02–0.02), input_preparation_seconds 0.01 s (0.01–0.01), json_serialization_seconds 0.53 s (0.48–0.58), model_scoring 0.11 s (0.10–0.12), orm_commit_seconds 0.00 s (0.00–0.00), orm_flush_seconds 0.00 s (0.00–0.00), report_reads_seconds 0.00 s (0.00–0.00), review_task_construction_seconds 0.00 s (0.00–0.00), risk_flags_seconds 1.51 s (1.43–1.56), shap_computation_seconds 0.94 s (0.92–1.06), source_record_persistence_seconds 0.00 s (0.00–0.00), unattributed_process_seconds 0.11 s (0.09–0.11), validation 0.05 s (0.05–0.06).
- 5,000 transactions on SQLite in-memory: 10,055 source records, 76,365 candidate groups, runtime p50/min–max 125.40 s (125.23–140.43 s); candidate throughput 607.77 groups/s (543.07–608.96 groups/s); source throughput 80.02 records/s (71.51–80.18 records/s); peak memory 981.93 MB (981.64–982.09 MB); SQL statements per batch 352 across n=3 repeats. Stage p50 seconds (min–max): audit_event_api_seconds 6.06 s (5.71–6.29), batch_finalization_seconds 9.05 s (8.90–9.38), batch_setup_seconds 0.00 s (0.00–0.00), batch_status_transition_seconds 0.00 s (0.00–0.00), blocking_v1 10.59 s (10.24–11.72), blocking_v2 1.55 s (1.45–1.98), bulk_insert_audit_events_seconds 3.18 s (3.11–3.22), bulk_insert_decisions_seconds 1.74 s (1.73–1.76), bulk_insert_evidence_records_seconds 2.25 s (2.05–2.27), bulk_insert_exception_records_seconds 1.81 s (1.79–2.08), bulk_insert_review_tasks_seconds 0.01 s (0.01–0.01), bulk_insert_source_records_seconds 0.09 s (0.09–0.10), candidate_group_assembly_seconds 0.05 s (0.05–0.05), candidate_processing_loop_seconds 41.48 s (40.93–43.58), dataframe_preparation_seconds 0.02 s (0.02–0.03), db_writes 0.01 s (0.01–0.01), decision_orm_construction_seconds 4.19 s (4.11–4.40), evidence_row_construction_seconds 1.84 s (1.79–1.91), evidence_row_preparation_seconds 2.89 s (2.83–3.03), evidence_shap 7.10 s (6.98–7.23), exception_record_construction_seconds 10.45 s (10.19–10.59), feature_extraction 58.45 s (57.21–69.06), financial_aggregation_seconds 0.25 s (0.24–0.27), idempotency_query_seconds 0.02 s (0.02–0.02), input_preparation_seconds 0.04 s (0.03–0.04), json_serialization_seconds 2.27 s (2.26–2.41), model_scoring 0.35 s (0.31–0.36), orm_commit_seconds 0.01 s (0.01–0.01), orm_flush_seconds 0.00 s (0.00–0.00), report_reads_seconds 0.00 s (0.00–0.00), review_task_construction_seconds 0.01 s (0.01–0.01), risk_flags_seconds 6.19 s (6.10–6.49), shap_computation_seconds 4.22 s (3.96–4.40), source_record_persistence_seconds 0.00 s (0.00–0.00), unattributed_process_seconds 0.45 s (0.44–0.59), validation 0.19 s (0.17–0.25).
- 10,000 transactions on SQLite in-memory: 20,127 source records, 155,841 candidate groups, runtime p50/min–max 239.26 s (238.11–241.78 s); candidate throughput 650.36 groups/s (643.68–652.97 groups/s); source throughput 84.00 records/s (83.13–84.33 records/s); peak memory 1803.60 MB (1801.07–1809.16 MB); SQL statements per batch 712 across n=3 repeats. Stage p50 seconds (min–max): audit_event_api_seconds 11.77 s (11.23–11.98), batch_finalization_seconds 18.94 s (18.66–19.97), batch_setup_seconds 0.00 s (0.00–0.00), batch_status_transition_seconds 0.00 s (0.00–0.00), blocking_v1 19.58 s (19.56–20.82), blocking_v2 3.11 s (3.06–3.15), bulk_insert_audit_events_seconds 6.34 s (6.30–6.94), bulk_insert_decisions_seconds 3.81 s (3.57–4.31), bulk_insert_evidence_records_seconds 4.61 s (4.53–5.16), bulk_insert_exception_records_seconds 3.77 s (3.65–3.79), bulk_insert_review_tasks_seconds 0.01 s (0.01–0.01), bulk_insert_source_records_seconds 0.22 s (0.19–0.27), candidate_group_assembly_seconds 0.21 s (0.20–0.22), candidate_processing_loop_seconds 83.80 s (82.31–84.74), dataframe_preparation_seconds 0.03 s (0.03–0.05), db_writes 0.02 s (0.02–0.02), decision_orm_construction_seconds 8.48 s (8.27–8.61), evidence_row_construction_seconds 3.75 s (3.64–3.85), evidence_row_preparation_seconds 5.86 s (5.74–6.00), evidence_shap 13.68 s (13.59–13.96), exception_record_construction_seconds 21.08 s (21.03–22.14), feature_extraction 104.37 s (103.20–104.61), financial_aggregation_seconds 0.52 s (0.50–0.54), idempotency_query_seconds 0.02 s (0.02–0.03), input_preparation_seconds 0.08 s (0.07–0.08), json_serialization_seconds 4.57 s (4.46–4.90), model_scoring 0.63 s (0.57–0.65), orm_commit_seconds 0.01 s (0.01–0.01), orm_flush_seconds 0.00 s (0.00–0.00), report_reads_seconds 0.00 s (0.00–0.00), review_task_construction_seconds 0.02 s (0.02–0.02), risk_flags_seconds 12.36 s (12.23–12.53), shap_computation_seconds 7.86 s (7.82–7.96), source_record_persistence_seconds 0.01 s (0.01–0.01), unattributed_process_seconds 0.88 s (0.86–0.98), validation 0.36 s (0.33–0.56).
- 20,000 transactions on SQLite in-memory: 40,383 source records, 304,071 candidate groups, runtime p50/min–max 460.76 s (452.64–461.41 s); candidate throughput 658.66 groups/s (657.58–670.83 groups/s); source throughput 87.47 records/s (87.33–89.09 records/s); peak memory 3344.84 MB (3313.43–3346.07 MB); SQL statements per batch 1,386 across n=3 repeats. Stage p50 seconds (min–max): audit_event_api_seconds 23.12 s (22.72–24.22), batch_finalization_seconds 38.17 s (38.05–38.97), batch_setup_seconds 0.00 s (0.00–0.00), batch_status_transition_seconds 0.00 s (0.00–0.00), blocking_v1 41.30 s (41.04–41.77), blocking_v2 6.21 s (6.15–6.36), bulk_insert_audit_events_seconds 13.20 s (13.10–13.22), bulk_insert_decisions_seconds 8.14 s (7.39–8.31), bulk_insert_evidence_records_seconds 9.16 s (9.15–9.44), bulk_insert_exception_records_seconds 7.52 s (7.24–7.81), bulk_insert_review_tasks_seconds 0.02 s (0.02–0.03), bulk_insert_source_records_seconds 0.42 s (0.41–0.46), candidate_group_assembly_seconds 0.56 s (0.55–0.66), candidate_processing_loop_seconds 163.55 s (160.30–164.55), dataframe_preparation_seconds 0.06 s (0.06–0.09), db_writes 0.03 s (0.03–0.03), decision_orm_construction_seconds 16.48 s (16.36–16.67), evidence_row_construction_seconds 7.13 s (7.11–7.31), evidence_row_preparation_seconds 11.28 s (11.23–11.45), evidence_shap 26.04 s (25.81–26.19), exception_record_construction_seconds 41.58 s (40.70–41.84), feature_extraction 191.33 s (188.15–193.31), financial_aggregation_seconds 1.04 s (1.01–1.04), idempotency_query_seconds 0.02 s (0.02–0.03), input_preparation_seconds 0.18 s (0.14–0.18), json_serialization_seconds 9.24 s (9.09–9.48), model_scoring 1.07 s (1.05–1.10), orm_commit_seconds 0.02 s (0.02–0.02), orm_flush_seconds 0.00 s (0.00–0.00), report_reads_seconds 0.00 s (0.00–0.00), review_task_construction_seconds 0.04 s (0.04–0.04), risk_flags_seconds 24.07 s (23.83–24.71), shap_computation_seconds 14.59 s (14.58–14.92), source_record_persistence_seconds 0.02 s (0.02–0.03), unattributed_process_seconds 1.97 s (1.70–2.01), validation 0.90 s (0.63–1.00).
- C3 systems JSON: `reports/benchmarks/systems_c3.json`; SQLite in-memory; 3 repeats per size.

## Before optimization (historical measurements)

### Original pipeline before optimization

| Dataset | Database | Process p50 (min–max) | Source records/s p50 (min–max) | Peak memory MB p50 (min–max) | Repeats |
|---|---|---:|---:|---:|---:|
| 1,000 transactions (2,023 source records) | SQLite in-memory | 121.79 s (99.98–145.60 s) | 16.60 records/s (13.89–20.23 records/s) | 333.73 MB (331.30–338.39 MB) | 5 |
| 5,000 transactions (10,055 source records) | SQLite in-memory | 665.93 s (602.02–729.85 s) | 15.23 records/s (13.77–16.70 records/s) | 761.76 MB (753.34–770.18 MB) | 2 |

### C2 before bulk-persistence optimization

| Dataset | Database | Process p50 (min–max) | Source records/s p50 (min–max) | Peak memory MB p50 (min–max) | Repeats | SQL statements/batch |
|---|---|---:|---:|---:|---:|---:|
| 1,000 transactions (2,023 source records) | SQLite in-memory | 53.97 s (52.66–69.83 s) | 37.45 records/s (28.95–38.37 records/s) | 293.34 MB (293.17–295.04 MB) | 3 | 151,608 |
| 5,000 transactions (10,055 source records) | SQLite in-memory | 250.60 s (238.59–254.05 s) | 40.09 records/s (39.55–42.11 records/s) | 609.54 MB (604.91–610.80 MB) | 3 | 682,757 |
| 10,000 transactions (20,127 source records) | SQLite in-memory | 686.86 s (675.23–778.79 s) | 29.29 records/s (25.83–29.79 records/s) | 965.70 MB (947.88–974.14 MB) | 3 | 1,393,533 |
| 20,000 transactions (40,383 source records) | SQLite in-memory | 1472.74 s (1311.23–1530.11 s) | 27.40 records/s (26.38–30.77 records/s) | 1238.63 MB (1051.14–1277.45 MB) | 3 | 2,718,543 |

Sources: `reports/benchmarks/systems.json` (original and C2 timing/throughput/memory) and `reports/benchmarks/systems_c3.json` (C2 SQL counts). These are historical before-optimization measurements.

## API and conservation measurements

- Mid-size upload: 1,000 ledger + 1,023 settlement records in 120.10 s (single request).
- `/health`: 7.83 requests/s, p95 0.609 s at concurrency 4 (n=40 requests).
- `/batches`: 7.71 requests/s, p95 0.629 s at concurrency 4 (n=40 requests).
- `/analytics/portfolio`: 7.25 requests/s, p95 0.731 s at concurrency 4 (n=40 requests).
- `/model/evaluation`: 7.58 requests/s, p95 0.596 s at concurrency 4 (n=40 requests).
- Record conservation held on 100/100 batches (transaction sizes 12–100; structural share 0.05–0.50).

API and conservation JSON: `reports/benchmarks/systems.json`; system throughput and SQL reproduction details are in `reports/benchmarks/systems_c3.json`.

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
| without_reference_features | +14.52 [5.61, 24.59] | one_to_one -0.82 pp -1.36 to -0.32; one_to_many +2.82 pp -0.84 to 7.03; many_to_one -1.75 pp -5.48 to 1.55 | -0.000073 -0.000111 to -0.000040 |
| without_vendor_lexical_features | +2.31 [0.16, 4.79] | one_to_one -0.04 pp -0.31 to 0.20; one_to_many +0.70 pp -1.59 to 3.45; many_to_one +0.00 pp -2.57 to 2.61 | -0.000033 -0.000072 to -0.000008 |
| without_embedding_description_features | -0.99 -4.95 to 2.15 | one_to_one +0.00 pp -0.16 to 0.16; one_to_many +0.00 pp -3.38 to 3.76; many_to_one +0.00 pp [0.00, 0.00] | -0.000008 -0.000022 to 0.000004 |
| without_competition_features | -0.99 -6.93 to 3.80 | one_to_one -0.04 pp -0.12 to 0.00; one_to_many +0.70 pp -5.19 to 6.62; many_to_one +0.00 pp -2.68 to 2.56 | -0.000001 -0.000018 to 0.000016 |
| without_structural_features | +49.01 [37.78, 62.38] | one_to_one -6.22 pp -7.41 to -5.14; one_to_many +10.56 pp [5.55, 16.07]; many_to_one +2.63 pp -0.93 to 6.67 | -0.000118 -0.000163 to -0.000077 |

- Docker context payload file-size sum: 2,768,604,355 bytes (2.578 GiB) before `.dockerignore`, 5,386,134 bytes (0.005 GiB) after; this is a workspace file-size sum, not Docker CLI transfer bytes.
- PostgreSQL 16 benchmark was not run because Compose could not reach Docker Engine: `unable to get image 'postgres:16': failed to connect to the docker API at npipe:////./pipe/dockerDesktopLinuxEngine; check if the path is correct and if the daemon is running: open //./pipe/dockerDesktopLinuxEngine: The system cannot find the file specified.`. SQLite results are not substituted.
- Reproduce the data and checks with `benchmarks/phase_r_robustness.py`, `benchmarks/phase_r_feature_ablations.py`, and `benchmarks/phase_r_cost_decomposition.py`; full commands and generated results are in `reports/benchmarks/phase_r_robustness.json`.

