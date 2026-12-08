# Baselines and business impact

Generated from `reports/benchmarks/baselines.json`. Test candidates are the two clean fresh batches; all rule tuning and LR fitting/calibration use only validation/train/calibration. Intervals use 1,000 anchor-transaction and 1,000 14-day-block resamples; the wider interval is shown.

## Reproduction

With the Phase A2 train/calibration/validation feature caches and the two clean test caches present, run `python benchmarks/run_bounded.py --timeout-seconds 1800 --log logs/phase_b_baselines.log -- .venv/Scripts/python.exe benchmarks/compare_baselines.py`. The one-shot guard rejects an existing run; for an explicitly logged repeat use `--allow-repeat`. Then regenerate docs and charts with `python benchmarks/run_bounded.py --timeout-seconds 300 --log logs/render_baselines.log -- python benchmarks/render_baselines.py`. The chart renderer needs the pinned matplotlib dependency in `requirements.txt`.

**Scoring-attempt note:** Initial attempt completed model scoring for realistic, then stopped during paired-CI report assembly with a code error. The retry used --allow-repeat, re-scored realistic, and completed both batches. Final JSON contains only the successful run; realistic candidates were computationally scored twice across attempts.

## Step 0: extracted prior clean-test results

These values were extracted from the existing clean fresh-test JSONs. The prior JSONs contain aggregate and type metrics but do not retain chosen-A2 candidate-level false-positive probabilities; those are listed below from the paired scoring output.

| Dataset | System | Type | Precision (95% CI) | Recall (95% CI) | F1 (95% CI) | Cost / 1,000 source records (95% CI) |
|---|---|---|---:|---:|---:|---:|
| realistic | Frozen v1 | overall | 0.9973 [0.9958, 0.9987] | 0.9542 [0.9482, 0.9600] | 0.9753 [0.9721, 0.9783] | 64.2829 [55.1704, 74.1903] |
| realistic | Frozen v1 | 1:1 | 0.9998 [0.9993, 1.0000] | 0.9848 [0.9811, 0.9884] | 0.9922 [0.9904, 0.9940] | 10.1030 [7.5277, 13.1760] |
| realistic | Frozen v1 | 1:N | 0.9394 [0.9016, 0.9714] | 0.6078 [0.5462, 0.6705] | 0.7381 [0.6863, 0.7874] | 34.7662 [26.6442, 42.9898] |
| realistic | Frozen v1 | N:1 | 0.9921 [0.9739, 1.0000] | 0.7119 [0.6453, 0.7747] | 0.8289 [0.7816, 0.8703] | 19.4136 [15.4517, 24.0689] |
| realistic | Chosen A2 | overall | 0.9989 [0.9978, 0.9998] | 0.9597 [0.9539, 0.9652] | 0.9789 [0.9759, 0.9818] | 44.4731 [37.0444, 52.9938] |
| realistic | Chosen A2 | 1:1 | 0.9998 [0.9993, 1.0000] | 0.9942 [0.9916, 0.9965] | 0.9970 [0.9957, 0.9981] | 4.5563 [2.5753, 7.4287] |
| realistic | Chosen A2 | 1:N | 0.9776 [0.9507, 1.0000] | 0.5137 [0.4495, 0.5790] | 0.6735 [0.6162, 0.7273] | 28.0309 [21.9889, 34.3700] |
| realistic | Chosen A2 | N:1 | 0.9927 [0.9742, 1.0000] | 0.7684 [0.7011, 0.8284] | 0.8662 [0.8231, 0.9034] | 11.8859 [8.3201, 15.9469] |
| structural_enriched | Frozen v1 | overall | 0.9966 [0.9946, 0.9986] | 0.9231 [0.9138, 0.9320] | 0.9584 [0.9536, 0.9635] | 92.5999 [80.1023, 106.2783] |
| structural_enriched | Frozen v1 | 1:1 | 0.9984 [0.9964, 0.9997] | 0.9838 [0.9792, 0.9880] | 0.9910 [0.9885, 0.9932] | 14.9577 [9.3486, 22.4365] |
| structural_enriched | Frozen v1 | 1:N | 0.9756 [0.9556, 0.9929] | 0.6321 [0.5837, 0.6812] | 0.7671 [0.7282, 0.8027] | 45.0699 [35.5245, 55.1122] |
| structural_enriched | Frozen v1 | N:1 | 0.9952 [0.9842, 1.0000] | 0.6314 [0.5796, 0.6850] | 0.7726 [0.7319, 0.8124] | 32.5723 [26.9607, 38.5775] |
| structural_enriched | Chosen A2 | overall | 0.9986 [0.9971, 0.9995] | 0.9271 [0.9186, 0.9347] | 0.9615 [0.9569, 0.9656] | 71.7378 [61.7989, 81.7752] |
| structural_enriched | Chosen A2 | 1:1 | 0.9992 [0.9978, 1.0000] | 0.9938 [0.9910, 0.9964] | 0.9965 [0.9950, 0.9979] | 6.3964 [2.8513, 11.5135] |
| structural_enriched | Chosen A2 | 1:N | 0.9876 [0.9723, 1.0000] | 0.5372 [0.4911, 0.5888] | 0.6959 [0.6555, 0.7372] | 40.4448 [33.1628, 47.2397] |
| structural_enriched | Chosen A2 | N:1 | 1.0000 [1.0000, 1.0000] | 0.7009 [0.6492, 0.7492] | 0.8242 [0.7873, 0.8566] | 24.8967 [20.0748, 30.5058] |

## Realistic (seed 20261209)

74,842 candidates, 4,719 positives, 10,096 source records. Exact/rule/LR/LightGBM/chosen A2 all score the same candidate set. Rule grid: {'relative_amount_tolerance': [0.01, 0.02, 0.025, 0.05], 'date_window_days': [1, 2, 3, 4], 'rapidfuzz_token_set_ratio_min': [0.6, 0.75, 0.9]}. Rule parameters selected on validation by minimizing FP×10 + missed-positive NO_MATCH×3 + REVIEW×1.

| System | Precision (wider 95% CI) | Recall (wider 95% CI) | F1 (wider 95% CI) | Auto rate (wider 95% CI) | Auto FP / count | Auto precision (wider 95% CI) | Exact one-sided 95% FDR upper bound | Review rate (wider 95% CI) | Cost / 1,000 records (wider 95% CI) | Manual workload |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Exact reference join | 1.0000 [1.0000, 1.0000] | 0.6679 [0.6528, 0.6822] | 0.8009 [0.7899, 0.8111] | 0.0421 [0.0394, 0.0454] | 0/3152 | 1.0000 [1.0000, 1.0000] | 0.0009 | 0.0000 [0.0000, 0.0000] | 465.6300 [441.5462, 490.5903] | 3604/10096 (0.3570) |
| Rule-based | 0.9919 [0.9880, 0.9953] | 0.6448 [0.6310, 0.6584] | 0.7816 [0.7713, 0.7915] | 0.0410 [0.0384, 0.0440] | 25/3068 | 0.9919 [0.9880, 0.9953] | 0.0114 | 0.0596 [0.0566, 0.0625] | 530.5071 [490.1867, 568.7475] | 3675/10096 (0.3640) |
| Logistic regression | 0.9970 [0.9951, 0.9986] | 0.9091 [0.9008, 0.9165] | 0.9510 [0.9465, 0.9552] | 0.0575 [0.0532, 0.0620] | 13/4303 | 0.9970 [0.9951, 0.9986] | 0.0048 | 0.0075 [0.0068, 0.0084] | 101.6244 [90.8256, 112.4282] | 1420/10096 (0.1406) |
| LightGBM at 0.50 | 0.9889 [0.9850, 0.9924] | 0.9807 [0.9767, 0.9846] | 0.9848 [0.9817, 0.9878] | 0.0625 [0.0581, 0.0673] | 52/4680 | 0.9889 [0.9850, 0.9924] | 0.0140 | 0.0000 [0.0000, 0.0000] | 78.5460 [60.2194, 98.7545] | 306/10096 (0.0303) |
| Chosen A2 | 0.9989 [0.9978, 0.9998] | 0.9597 [0.9543, 0.9654] | 0.9789 [0.9760, 0.9820] | 0.0606 [0.0565, 0.0654] | 5/4534 | 0.9989 [0.9978, 0.9998] | 0.0023 | 0.0026 [0.0022, 0.0030] | 44.4731 [36.8438, 52.7957] | 633/10096 (0.0627) |

### Per relationship type

| System | Type | n / positives | Precision (wider 95% CI) | Recall (wider 95% CI) | F1 (wider 95% CI) | Auto rate (wider 95% CI) | Auto FP / count | Auto precision (wider 95% CI) | Exact one-sided 95% FDR upper bound | Review rate (wider 95% CI) | Cost / 1,000 records (wider 95% CI) |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Exact reference join | 1:1 | 9,774 / 4,287 | 1.0000 [1.0000, 1.0000] | 0.7087 [0.6929, 0.7231] | 0.8295 [0.8186, 0.8393] | 0.3108 [0.3009, 0.3213] | 0/3038 | 1.0000 [1.0000, 1.0000] | 0.0010 | 0.0000 [0.0000, 0.0000] | 371.1371 [351.2282, 394.0174] |
| Exact reference join | 1:N | 37,401 / 255 | 1.0000 [1.0000, 1.0000] | 0.4471 [0.3788, 0.5163] | 0.6179 [0.5494, 0.6810] | 0.0030 [0.0025, 0.0037] | 0/114 | 1.0000 [1.0000, 1.0000] | 0.0259 | 0.0000 [0.0000, 0.0000] | 41.8978 [34.4691, 49.6236] |
| Exact reference join | N:1 | 27,667 / 177 | 0.0000 [0.0000, 0.0000] | 0.0000 [0.0000, 0.0000] | 0.0000 [0.0000, 0.0000] | 0.0000 [0.0000, 0.0000] | 0/0 | 0.0000 [0.0000, 0.0000] | 1.0000 | 0.0000 [0.0000, 0.0000] | 52.5951 [45.4561, 60.9152] |
| Rule-based | 1:1 | 9,774 / 4,287 | 0.9965 [0.9939, 0.9986] | 0.6608 [0.6463, 0.6739] | 0.7947 [0.7842, 0.8041] | 0.2909 [0.2816, 0.3007] | 10/2843 | 0.9965 [0.9939, 0.9986] | 0.0060 | 0.1726 [0.1646, 0.1808] | 228.4073 [215.3254, 241.6848] |
| Rule-based | 1:N | 37,401 / 255 | 0.9379 [0.8834, 0.9810] | 0.5922 [0.5343, 0.6564] | 0.7260 [0.6765, 0.7744] | 0.0043 [0.0037, 0.0050] | 10/161 | 0.9379 [0.8834, 0.9810] | 0.1031 | 0.0430 [0.0396, 0.0468] | 173.1379 [148.7718, 198.3979] |
| Rule-based | N:1 | 27,667 / 177 | 0.9219 [0.8500, 0.9846] | 0.3333 [0.2593, 0.4065] | 0.4896 [0.4038, 0.5690] | 0.0023 [0.0017, 0.0029] | 5/64 | 0.9219 [0.8500, 0.9846] | 0.1573 | 0.0420 [0.0388, 0.0448] | 128.9620 [113.5078, 143.5346] |
| Logistic regression | 1:1 | 9,774 / 4,287 | 0.9984 [0.9970, 0.9995] | 0.9886 [0.9850, 0.9917] | 0.9934 [0.9916, 0.9952] | 0.4343 [0.4226, 0.4465] | 7/4245 | 0.9984 [0.9970, 0.9995] | 0.0031 | 0.0090 [0.0071, 0.0110] | 16.5412 [11.1926, 22.3876] |
| Logistic regression | 1:N | 37,401 / 255 | 0.9792 [0.9298, 1.0000] | 0.1843 [0.1346, 0.2353] | 0.3102 [0.2369, 0.3798] | 0.0013 [0.0009, 0.0017] | 1/48 | 0.9792 [0.9298, 1.0000] | 0.0951 | 0.0073 [0.0064, 0.0084] | 38.8273 [33.2805, 44.5721] |
| Logistic regression | N:1 | 27,667 / 177 | 0.5000 [0.1663, 0.8750] | 0.0282 [0.0057, 0.0562] | 0.0535 [0.0110, 0.1036] | 0.0004 [0.0001, 0.0007] | 5/10 | 0.5000 [0.1663, 0.8750] | 0.7776 | 0.0073 [0.0059, 0.0086] | 46.2559 [39.3225, 53.8852] |
| LightGBM at 0.50 | 1:1 | 9,774 / 4,287 | 0.9991 [0.9979, 0.9998] | 0.9991 [0.9979, 0.9998] | 0.9991 [0.9983, 0.9997] | 0.4386 [0.4267, 0.4502] | 4/4287 | 0.9991 [0.9979, 0.9998] | 0.0021 | 0.0000 [0.0000, 0.0000] | 5.1506 [1.5848, 9.8059] |
| LightGBM at 0.50 | 1:N | 37,401 / 255 | 0.8230 [0.7643, 0.8750] | 0.7843 [0.7317, 0.8370] | 0.8032 [0.7613, 0.8443] | 0.0065 [0.0057, 0.0074] | 43/243 | 0.8230 [0.7643, 0.8750] | 0.2222 | 0.0000 [0.0000, 0.0000] | 58.9342 [43.6807, 78.1572] |
| LightGBM at 0.50 | N:1 | 27,667 / 177 | 0.9667 [0.9317, 0.9937] | 0.8192 [0.7625, 0.8750] | 0.8869 [0.8494, 0.9203] | 0.0054 [0.0045, 0.0063] | 5/150 | 0.9667 [0.9317, 0.9937] | 0.0688 | 0.0000 [0.0000, 0.0000] | 14.4612 [9.1125, 20.1070] |
| Chosen A2 | 1:1 | 9,774 / 4,287 | 0.9998 [0.9993, 1.0000] | 0.9942 [0.9917, 0.9965] | 0.9970 [0.9957, 0.9981] | 0.4362 [0.4248, 0.4481] | 1/4263 | 0.9998 [0.9993, 1.0000] | 0.0011 | 0.0028 [0.0017, 0.0039] | 4.5563 [2.4762, 7.4287] |
| Chosen A2 | 1:N | 37,401 / 255 | 0.9776 [0.9512, 1.0000] | 0.5137 [0.4498, 0.5741] | 0.6735 [0.6163, 0.7260] | 0.0036 [0.0030, 0.0042] | 3/134 | 0.9776 [0.9512, 1.0000] | 0.0568 | 0.0039 [0.0032, 0.0046] | 28.0309 [22.2861, 34.5681] |
| Chosen A2 | N:1 | 27,667 / 177 | 0.9927 [0.9762, 1.0000] | 0.7684 [0.7073, 0.8361] | 0.8662 [0.8246, 0.9053] | 0.0050 [0.0042, 0.0058] | 1/137 | 0.9927 [0.9762, 1.0000] | 0.0342 | 0.0008 [0.0005, 0.0012] | 11.8859 [8.1220, 16.0460] |

Point-estimate exceptions: Rule-based has higher point-estimate F1 on 1:N (0.7260 vs 0.6735). LightGBM at 0.50 has higher point-estimate F1 on overall (0.9848 vs 0.9789). LightGBM at 0.50 has higher point-estimate F1 on 1:1 (0.9991 vs 0.9970). LightGBM at 0.50 has higher point-estimate F1 on 1:N (0.8032 vs 0.6735). LightGBM at 0.50 has higher point-estimate F1 on N:1 (0.8869 vs 0.8662).

### Paired comparisons against chosen A2

| Baseline | A2 minus baseline F1 (wider 95% CI) | A2 minus baseline cost / 1,000 (wider 95% CI) | F1 includes zero | Cost includes zero |
|---|---:|---:|---|---|
| Exact reference join | 0.1680 to 0.1880 | -443.6410 to -398.5737 | False | False |
| Rule-based | 0.1871 to 0.2072 | -524.5716 to -454.4374 | False | False |
| Logistic regression | 0.0243 to 0.0318 | -67.2544 to -47.4445 | False | False |
| LightGBM at 0.50 | -0.0087 to -0.0031 | -49.9232 to -19.5102 | False | False |

### Manual-workload reduction versus baselines

| Baseline | Baseline workload | A2 workload | Relative reduction | Paired absolute reduction (wider 95% CI) | Includes zero |
|---|---:|---:|---:|---:|---|
| Rule-based | 0.3640 | 0.0627 | 0.8278 | 0.1760 to 0.2928 | False |
| Exact reference join | 0.3570 | 0.0627 | 0.8244 | 0.1667 to 0.2040 | False |

Chosen A2 auto-match false-positive groups:

- 1:1: 1; p=0.931357, group size 1
- 1:N: 3; p=0.921670, group size 2; p=0.960995, group size 2; p=0.904306, group size 2
- N:1: 1; p=0.966730, group size 2

### Workload and sensitivity

Workload means unique source records in REVIEW or in a missed positive candidate routed NO_MATCH, after removing records already in any HIGH group; it is divided by all source records. This assumes a person must discover each missed positive and uses HIGH > REVIEW > NO_MATCH precedence.

The rule baseline uses only three interpretable candidate-level checks and a finite 48-point grid; it benefits from blocking-derived amount/date signals and may be limited by grid granularity. REVIEW on exactly two passing checks can increase manual work, while choosing a higher vendor threshold can reduce false positives at the cost of recall. Reported results are validation-selected, not test-tuned.

In the paired comparison table, an interval containing zero is not statistically distinguishable from zero at the reported bootstrap level. The rule baseline has a finite validation-tuned grid and uses amount/date signals already represented in the candidate generator; the review rule can raise its workload while reducing false positives.

Test threshold sensitivity is descriptive only; the policy was fixed on validation. See the JSON for full cost sweeps and bootstrap draws.

## Structural Enriched (seed 20261210)

87,598 candidates, 4,484 positives, 10,162 source records. Exact/rule/LR/LightGBM/chosen A2 all score the same candidate set. Rule grid: {'relative_amount_tolerance': [0.01, 0.02, 0.025, 0.05], 'date_window_days': [1, 2, 3, 4], 'rapidfuzz_token_set_ratio_min': [0.6, 0.75, 0.9]}. Rule parameters selected on validation by minimizing FP×10 + missed-positive NO_MATCH×3 + REVIEW×1.

| System | Precision (wider 95% CI) | Recall (wider 95% CI) | F1 (wider 95% CI) | Auto rate (wider 95% CI) | Auto FP / count | Auto precision (wider 95% CI) | Exact one-sided 95% FDR upper bound | Review rate (wider 95% CI) | Cost / 1,000 records (wider 95% CI) | Manual workload |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Exact reference join | 1.0000 [1.0000, 1.0000] | 0.6309 [0.6162, 0.6459] | 0.7737 [0.7626, 0.7849] | 0.0323 [0.0281, 0.0367] | 0/2829 | 1.0000 [1.0000, 1.0000] | 0.0011 | 0.0000 [0.0000, 0.0000] | 488.5849 [462.5984, 515.7449] | 4219/10162 (0.4152) |
| Rule-based | 0.9824 [0.9765, 0.9872] | 0.6215 [0.6040, 0.6375] | 0.7614 [0.7481, 0.7735] | 0.0324 [0.0283, 0.0364] | 50/2837 | 0.9824 [0.9765, 0.9872] | 0.0223 | 0.0571 [0.0530, 0.0612] | 622.6137 [566.1976, 686.2871] | 4043/10162 (0.3979) |
| Logistic regression | 0.9934 [0.9902, 0.9963] | 0.8334 [0.8218, 0.8454] | 0.9064 [0.8991, 0.9140] | 0.0429 [0.0373, 0.0489] | 25/3762 | 0.9934 [0.9902, 0.9963] | 0.0093 | 0.0100 [0.0087, 0.0114] | 172.6038 [152.8218, 191.2050] | 2546/10162 (0.2505) |
| LightGBM at 0.50 | 0.9901 [0.9866, 0.9930] | 0.9607 [0.9546, 0.9667] | 0.9752 [0.9718, 0.9786] | 0.0497 [0.0433, 0.0562] | 43/4351 | 0.9901 [0.9866, 0.9930] | 0.0127 | 0.0000 [0.0000, 0.0000] | 94.2728 [79.4110, 111.2084] | 608/10162 (0.0598) |
| Chosen A2 | 0.9986 [0.9971, 0.9998] | 0.9271 [0.9189, 0.9358] | 0.9615 [0.9571, 0.9662] | 0.0475 [0.0413, 0.0539] | 6/4163 | 0.9986 [0.9971, 0.9998] | 0.0028 | 0.0033 [0.0027, 0.0039] | 71.7378 [61.2035, 81.5809] | 1129/10162 (0.1111) |

### Per relationship type

| System | Type | n / positives | Precision (wider 95% CI) | Recall (wider 95% CI) | F1 (wider 95% CI) | Auto rate (wider 95% CI) | Auto FP / count | Auto precision (wider 95% CI) | Exact one-sided 95% FDR upper bound | Review rate (wider 95% CI) | Cost / 1,000 records (wider 95% CI) |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Exact reference join | 1:1 | 8,688 / 3,710 | 1.0000 [1.0000, 1.0000] | 0.7148 [0.6992, 0.7304] | 0.8337 [0.8230, 0.8442] | 0.3052 [0.2940, 0.3158] | 0/2652 | 1.0000 [1.0000, 1.0000] | 0.0011 | 0.0000 [0.0000, 0.0000] | 312.3401 [290.7892, 333.6031] |
| Exact reference join | 1:N | 45,195 / 443 | 1.0000 [1.0000, 1.0000] | 0.3995 [0.3533, 0.4451] | 0.5710 [0.5222, 0.6161] | 0.0039 [0.0032, 0.0047] | 0/177 | 1.0000 [1.0000, 1.0000] | 0.0168 | 0.0000 [0.0000, 0.0000] | 78.5278 [68.4831, 90.0413] |
| Exact reference join | N:1 | 33,715 / 331 | 0.0000 [0.0000, 0.0000] | 0.0000 [0.0000, 0.0000] | 0.0000 [0.0000, 0.0000] | 0.0000 [0.0000, 0.0000] | 0/0 | 0.0000 [0.0000, 0.0000] | 1.0000 | 0.0000 [0.0000, 0.0000] | 97.7170 [88.2700, 108.0496] |
| Rule-based | 1:1 | 8,688 / 3,710 | 0.9923 [0.9882, 0.9958] | 0.6617 [0.6465, 0.6774] | 0.7940 [0.7829, 0.8051] | 0.2848 [0.2749, 0.2954] | 19/2474 | 0.9923 [0.9882, 0.9958] | 0.0112 | 0.1616 [0.1538, 0.1706] | 207.3411 [190.4128, 223.9766] |
| Rule-based | 1:N | 45,195 / 443 | 0.9328 [0.8905, 0.9670] | 0.5643 [0.5142, 0.6132] | 0.7032 [0.6630, 0.7416] | 0.0059 [0.0049, 0.0071] | 18/268 | 0.9328 [0.8905, 0.9670] | 0.0980 | 0.0461 [0.0416, 0.0515] | 232.5330 [199.6605, 269.5360] |
| Rule-based | N:1 | 33,715 / 331 | 0.8632 [0.7925, 0.9303] | 0.2477 [0.1982, 0.2951] | 0.3850 [0.3208, 0.4435] | 0.0028 [0.0023, 0.0035] | 13/95 | 0.8632 [0.7925, 0.9303] | 0.2087 | 0.0450 [0.0420, 0.0483] | 182.7396 [160.4974, 207.9340] |
| Logistic regression | 1:1 | 8,688 / 3,710 | 0.9981 [0.9962, 0.9995] | 0.9838 [0.9786, 0.9884] | 0.9909 [0.9880, 0.9932] | 0.4209 [0.4089, 0.4344] | 7/3657 | 0.9981 [0.9962, 0.9995] | 0.0036 | 0.0104 [0.0080, 0.0128] | 16.3354 [10.7238, 24.0159] |
| Logistic regression | 1:N | 45,195 / 443 | 0.9733 [0.9322, 1.0000] | 0.1648 [0.1296, 0.2019] | 0.2819 [0.2285, 0.3352] | 0.0017 [0.0012, 0.0022] | 2/75 | 0.9733 [0.9322, 1.0000] | 0.0816 | 0.0104 [0.0083, 0.0126] | 66.2271 [57.0754, 76.4638] |
| Logistic regression | N:1 | 33,715 / 331 | 0.4667 [0.2726, 0.6667] | 0.0423 [0.0217, 0.0655] | 0.0776 [0.0403, 0.1180] | 0.0009 [0.0006, 0.0013] | 16/30 | 0.4667 [0.2726, 0.6667] | 0.6915 | 0.0094 [0.0078, 0.0110] | 90.0413 [77.3445, 103.2277] |
| LightGBM at 0.50 | 1:1 | 8,688 / 3,710 | 0.9981 [0.9965, 0.9995] | 0.9992 [0.9982, 1.0000] | 0.9987 [0.9977, 0.9996] | 0.4275 [0.4155, 0.4399] | 7/3714 | 0.9981 [0.9965, 0.9995] | 0.0035 | 0.0000 [0.0000, 0.0000] | 7.7741 [2.5512, 13.8777] |
| LightGBM at 0.50 | 1:N | 45,195 / 443 | 0.9213 [0.8915, 0.9484] | 0.7923 [0.7551, 0.8295] | 0.8519 [0.8266, 0.8764] | 0.0084 [0.0069, 0.0100] | 30/381 | 0.9213 [0.8915, 0.9484] | 0.1053 | 0.0000 [0.0000, 0.0000] | 56.6818 [43.6922, 69.1867] |
| LightGBM at 0.50 | N:1 | 33,715 / 331 | 0.9766 [0.9569, 0.9930] | 0.7553 [0.7064, 0.8023] | 0.8518 [0.8200, 0.8810] | 0.0076 [0.0065, 0.0087] | 6/256 | 0.9766 [0.9569, 0.9930] | 0.0457 | 0.0000 [0.0000, 0.0000] | 29.8170 [22.9261, 36.9046] |
| Chosen A2 | 1:1 | 8,688 / 3,710 | 0.9992 [0.9978, 1.0000] | 0.9938 [0.9909, 0.9963] | 0.9965 [0.9950, 0.9979] | 0.4247 [0.4116, 0.4377] | 3/3690 | 0.9992 [0.9978, 1.0000] | 0.0021 | 0.0033 [0.0021, 0.0047] | 6.3964 [2.8538, 11.3167] |
| Chosen A2 | 1:N | 45,195 / 443 | 0.9876 [0.9724, 1.0000] | 0.5372 [0.4816, 0.5873] | 0.6959 [0.6477, 0.7367] | 0.0053 [0.0043, 0.0065] | 3/241 | 0.9876 [0.9724, 1.0000] | 0.0319 | 0.0048 [0.0038, 0.0058] | 40.4448 [33.2612, 48.3197] |
| Chosen A2 | N:1 | 33,715 / 331 | 1.0000 [1.0000, 1.0000] | 0.7009 [0.6478, 0.7485] | 0.8242 [0.7863, 0.8562] | 0.0069 [0.0059, 0.0079] | 0/232 | 1.0000 [1.0000, 1.0000] | 0.0128 | 0.0013 [0.0009, 0.0017] | 24.8967 [20.1732, 29.7210] |

Point-estimate exceptions: Rule-based has higher point-estimate F1 on 1:N (0.7032 vs 0.6959). LightGBM at 0.50 has higher point-estimate F1 on overall (0.9752 vs 0.9615). LightGBM at 0.50 has higher point-estimate F1 on 1:1 (0.9987 vs 0.9965). LightGBM at 0.50 has higher point-estimate F1 on 1:N (0.8519 vs 0.6959). LightGBM at 0.50 has higher point-estimate F1 on N:1 (0.8518 vs 0.8242).

### Paired comparisons against chosen A2

| Baseline | A2 minus baseline F1 (wider 95% CI) | A2 minus baseline cost / 1,000 (wider 95% CI) | F1 includes zero | Cost includes zero |
|---|---:|---:|---|---|
| Exact reference join | 0.1765 to 0.1986 | -441.5519 to -392.5359 | False | False |
| Rule-based | 0.1889 to 0.2126 | -612.2983 to -497.3430 | False | False |
| Logistic regression | 0.0493 to 0.0611 | -116.6232 to -85.7115 | False | False |
| LightGBM at 0.50 | -0.0170 to -0.0108 | -35.4310 to -11.3142 | False | False |

### Manual-workload reduction versus baselines

| Baseline | Baseline workload | A2 workload | Relative reduction | Paired absolute reduction (wider 95% CI) | Includes zero |
|---|---:|---:|---:|---:|---|
| Rule-based | 0.3979 | 0.1111 | 0.7208 | 0.1694 to 0.2946 | False |
| Exact reference join | 0.4152 | 0.1111 | 0.7324 | 0.1724 to 0.2134 | False |

Chosen A2 auto-match false-positive groups:

- 1:1: 3; p=0.957093, group size 1; p=0.987180, group size 1; p=0.992151, group size 1
- 1:N: 3; p=0.946840, group size 2; p=0.926555, group size 2; p=0.949348, group size 3
- N:1: 0

### Workload and sensitivity

Workload means unique source records in REVIEW or in a missed positive candidate routed NO_MATCH, after removing records already in any HIGH group; it is divided by all source records. This assumes a person must discover each missed positive and uses HIGH > REVIEW > NO_MATCH precedence.

The rule baseline uses only three interpretable candidate-level checks and a finite 48-point grid; it benefits from blocking-derived amount/date signals and may be limited by grid granularity. REVIEW on exactly two passing checks can increase manual work, while choosing a higher vendor threshold can reduce false positives at the cost of recall. Reported results are validation-selected, not test-tuned.

In the paired comparison table, an interval containing zero is not statistically distinguishable from zero at the reported bootstrap level. The rule baseline has a finite validation-tuned grid and uses amount/date signals already represented in the candidate generator; the review rule can raise its workload while reducing false positives.

Test threshold sensitivity is descriptive only; the policy was fixed on validation. See the JSON for full cost sweeps and bootstrap draws.
