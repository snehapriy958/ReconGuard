# Baselines and business impact (Phase B2)

Every Phase B2 metric below comes from the new B2 clean test batches listed by seed. The first Phase B batches (seeds 20261209 and 20261210) informed the rule redesign; their prior results remain in `reports/benchmarks/baselines_phase_b1.json`. Rules use validation only; LR uses train/calibration only. Chosen A2/v1 artifacts and policies are frozen.
Bootstrap intervals use 1,000 source transaction ground-truth ID resamples and 1,000 contiguous 14-day date band resamples, with the wider interval as headline.

**F1 is secondary to cost:** F1 counts review-routed true matches as misses. Therefore raw LightGBM at 0.50 can have higher F1 while costing more because its false-positive and review/no-match cost differs. Cost uses FP=10, FN routed NO_MATCH=3, REVIEW=1.

## Workload CI correction on the first Phase B batches

The original realistic rule-v1 workload reduction was 30.1307 percentage points, but its reported interval was [17.6010, 29.2789] points, which excluded the point estimate. The original JSON is retained as superseded evidence in `reports/benchmarks/baselines_phase_b1_initial.json`.

The point workload rates used the complete source-record population, but bootstrap draws included candidates only when their anchor unit appeared and divided those partial unions by the full-batch denominator. This mismatched sampled numerator and denominator and biased nonlinear unique-record workload draws downward. The correction samples source-record units with the same anchor/date multiplicities as candidate decisions, divides by source records in that same draw, and uses shared paired draws across systems.

The table below is the corrected reanalysis of those same first batches; rates and paired differences use the same sampled source-record population and shared anchor-ID/date-block draws.

### Realistic first-batch workload

| System | Workload rate (wider 95% CI) | Paired A2 minus baseline rate (wider 95% CI) |
|---|---:|---:|
| Exact reference join | 0.3570 [0.3297, 0.3843] | -0.3179 to -0.2707 |
| Rule v1 (first weaker design) | 0.3640 [0.3369, 0.3911] | -0.3251 to -0.2775 |
| Logistic regression | 0.1406 [0.1234, 0.1538] | -0.0860 to -0.0647 |
| LightGBM at 0.50 | 0.0303 [0.0240, 0.0346] | 0.0276 to 0.0369 |
| Chosen A2 | 0.0627 [0.0540, 0.0698] | — |

| Baseline | Absolute reduction (percentage points, wider 95% CI) | Relative reduction (%, wider 95% CI) |
|---|---:|---:|
| Exact reference join | 29.4275 [27.0675, 31.7875] | 82.4362 [80.0101, 84.7993] |
| Rule v1 (first weaker design) | 30.1307 [27.7502, 32.5113] | 82.7755 [80.6260, 85.3042] |

### Structural Enriched first-batch workload

| System | Workload rate (wider 95% CI) | Paired A2 minus baseline rate (wider 95% CI) |
|---|---:|---:|
| Exact reference join | 0.4152 [0.3852, 0.4451] | -0.3266 to -0.2816 |
| Rule v1 (first weaker design) | 0.3979 [0.3686, 0.4271] | -0.3083 to -0.2652 |
| Logistic regression | 0.2505 [0.2300, 0.2711] | -0.1516 to -0.1273 |
| LightGBM at 0.50 | 0.0598 [0.0487, 0.0668] | 0.0437 to 0.0576 |
| Chosen A2 | 0.1111 [0.0956, 0.1224] | — |

| Baseline | Absolute reduction (percentage points, wider 95% CI) | Relative reduction (%, wider 95% CI) |
|---|---:|---:|
| Exact reference join | 30.4074 [28.1550, 32.6598] | 73.2401 [70.7471, 75.7663] |
| Rule v1 (first weaker design) | 28.6755 [26.5244, 30.8265] | 72.0752 [70.2318, 75.8449] |

## Realistic clean test (seed 20261211)

5,000 transactions, 3 records/day, requested structural share 0.1400, realized share 0.1354, n-gram backend. Blocking yielded 77,303 candidate groups (4,746 positive, 72,557 negative) over 10,142 source records. This is the B2 batch; it was generated after the first Phase B batches informed rule redesign.

### Cost first

| System | Cost / 1,000 source records (wider 95% CI) | Auto FP / auto count | Auto precision (wider 95% CI) | Exact one-sided 95% FDR upper bound | Review rate (wider 95% CI) |
|---|---:|---:|---:|---:|---:|
| Exact reference join | 478.8996 [456.1231, 501.6836] | 0/3127 | 1.0000 [1.0000, 1.0000] | 0.0010 | 0.0000 [0.0000, 0.0000] |
| Rule v1 (first weaker design) | 536.7778 [496.0511, 577.3072] | 26/3100 | 0.9916 [0.9880, 0.9948] | 0.0116 | 0.0574 [0.0544, 0.0607] |
| Rule v2 (exact then fuzzy 1:1) | 186.7482 [173.1365, 201.6392] | 13/4059 | 0.9968 [0.9949, 0.9985] | 0.0051 | 0.0090 [0.0081, 0.0101] |
| Logistic regression | 95.6419 [84.8945, 107.7746] | 7/4340 | 0.9984 [0.9970, 0.9995] | 0.0030 | 0.0066 [0.0058, 0.0073] |
| LightGBM at 0.50 | 68.4283 [53.5348, 84.7022] | 43/4701 | 0.9909 [0.9875, 0.9936] | 0.0118 | 0.0000 [0.0000, 0.0000] |
| Chosen A2 | 42.5951 [35.6907, 50.1873] | 4/4567 | 0.9991 [0.9982, 0.9998] | 0.0020 | 0.0023 [0.0019, 0.0027] |
| Frozen v1 | 59.6529 [51.5677, 67.9378] | 7/4533 | 0.9985 [0.9971, 0.9996] | 0.0029 | 0.0044 [0.0038, 0.0049] |

### F1 secondary

| System | n candidates | Precision (wider 95% CI) | Recall (wider 95% CI) | F1 (wider 95% CI) |
|---|---:|---:|---:|---:|
| Exact reference join | 77,303 | 1.0000 [1.0000, 1.0000] | 0.6589 [0.6461, 0.6724] | 0.7944 [0.7850, 0.8041] |
| Rule v1 (first weaker design) | 77,303 | 0.9916 [0.9880, 0.9948] | 0.6477 [0.6331, 0.6626] | 0.7836 [0.7725, 0.7945] |
| Rule v2 (exact then fuzzy 1:1) | 77,303 | 0.9968 [0.9949, 0.9985] | 0.8525 [0.8419, 0.8622] | 0.9190 [0.9125, 0.9248] |
| Logistic regression | 77,303 | 0.9984 [0.9970, 0.9995] | 0.9130 [0.9048, 0.9210] | 0.9538 [0.9492, 0.9582] |
| LightGBM at 0.50 | 77,303 | 0.9909 [0.9875, 0.9936] | 0.9815 [0.9772, 0.9854] | 0.9861 [0.9835, 0.9888] |
| Chosen A2 | 77,303 | 0.9991 [0.9982, 0.9998] | 0.9614 [0.9560, 0.9672] | 0.9799 [0.9770, 0.9829] |
| Frozen v1 | 77,303 | 0.9985 [0.9971, 0.9996] | 0.9536 [0.9474, 0.9598] | 0.9755 [0.9721, 0.9786] |

### Per relationship type

| System | Type | n / positives | Cost / 1,000 (wider 95% CI) | Precision (wider 95% CI) | Recall (wider 95% CI) | F1 (wider 95% CI) | Auto FP / auto count | Auto precision (wider 95% CI) | Exact FDR upper bound | Review rate (wider 95% CI) |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Exact reference join | 1:1 | 9,582/4,330 | 386.9059 [364.4178, 408.5067] | 1.0000 [1.0000, 1.0000] | 0.6979 [0.6847, 0.7111] | 0.8221 [0.8128, 0.8312] | 0/3022 | 1.0000 [1.0000, 1.0000] | 0.0010 | 0.0000 [0.0000, 0.0000] |
| Exact reference join | 1:N | 38,014/258 | 45.2573 [38.1582, 52.0607] | 1.0000 [1.0000, 1.0000] | 0.4070 [0.3472, 0.4694] | 0.5785 [0.5155, 0.6389] | 0/105 | 1.0000 [1.0000, 1.0000] | 0.0281 | 0.0000 [0.0000, 0.0000] |
| Exact reference join | N:1 | 29,707/158 | 46.7363 [39.0456, 53.8355] | 0.0000 [0.0000, 0.0000] | 0.0000 [0.0000, 0.0000] | 0.0000 [0.0000, 0.0000] | 0/0 | 0.0000 [0.0000, 0.0000] | 1.0000 | 0.0000 [0.0000, 0.0000] |
| Rule v1 (first weaker design) | 1:1 | 9,582/4,330 | 225.9909 [210.2149, 240.4925] | 0.9959 [0.9934, 0.9982] | 0.6663 [0.6517, 0.6815] | 0.7984 [0.7876, 0.8091] | 12/2897 | 0.9959 [0.9934, 0.9982] | 0.0067 | 0.1659 [0.1574, 0.1737] |
| Rule v1 (first weaker design) | 1:N | 38,014/258 | 174.7190 [148.0798, 202.6326] | 0.9563 [0.9034, 0.9935] | 0.5930 [0.5277, 0.6590] | 0.7321 [0.6802, 0.7811] | 7/160 | 0.9563 [0.9034, 0.9935] | 0.0806 | 0.0432 [0.0393, 0.0477] |
| Rule v1 (first weaker design) | N:1 | 29,707/158 | 136.0678 [118.6157, 152.9333] | 0.8372 [0.7174, 0.9460] | 0.2278 [0.1579, 0.3054] | 0.3582 [0.2637, 0.4488] | 7/43 | 0.8372 [0.7174, 0.9460] | 0.2841 | 0.0407 [0.0374, 0.0440] |
| Rule v2 (exact then fuzzy 1:1) | 1:1 | 9,582/4,330 | 94.7545 [85.1903, 105.7977] | 0.9967 [0.9947, 0.9985] | 0.9102 [0.9013, 0.9186] | 0.9515 [0.9465, 0.9562] | 13/3954 | 0.9967 [0.9947, 0.9985] | 0.0052 | 0.0726 [0.0670, 0.0785] |
| Rule v2 (exact then fuzzy 1:1) | 1:N | 38,014/258 | 45.2573 [37.8624, 52.0607] | 1.0000 [1.0000, 1.0000] | 0.4070 [0.3454, 0.4669] | 0.5785 [0.5134, 0.6366] | 0/105 | 1.0000 [1.0000, 1.0000] | 0.0281 | 0.0000 [0.0000, 0.0000] |
| Rule v2 (exact then fuzzy 1:1) | N:1 | 29,707/158 | 46.7363 [39.6298, 54.4271] | 0.0000 [0.0000, 0.0000] | 0.0000 [0.0000, 0.0000] | 0.0000 [0.0000, 0.0000] | 0/0 | 0.0000 [0.0000, 0.0000] | 1.0000 | 0.0000 [0.0000, 0.0000] |
| Logistic regression | 1:1 | 9,582/4,330 | 14.3956 [9.6628, 19.8210] | 0.9986 [0.9974, 0.9995] | 0.9891 [0.9860, 0.9920] | 0.9939 [0.9922, 0.9954] | 6/4289 | 0.9986 [0.9974, 0.9995] | 0.0028 | 0.0074 [0.0058, 0.0092] |
| Logistic regression | 1:N | 38,014/258 | 40.7218 [34.6061, 46.8349] | 1.0000 [1.0000, 1.0000] | 0.1860 [0.1395, 0.2398] | 0.3137 [0.2449, 0.3869] | 0/48 | 1.0000 [1.0000, 1.0000] | 0.0605 | 0.0075 [0.0065, 0.0086] |
| Logistic regression | N:1 | 29,707/158 | 40.5246 [33.6226, 47.9220] | 0.6667 [0.0000, 1.0000] | 0.0127 [0.0000, 0.0338] | 0.0248 [0.0000, 0.0645] | 1/3 | 0.6667 [0.0000, 1.0000] | 0.8646 | 0.0051 [0.0042, 0.0061] |
| LightGBM at 0.50 | 1:1 | 9,582/4,330 | 8.7754 [3.8454, 14.3980] | 0.9982 [0.9968, 0.9993] | 0.9993 [0.9986, 1.0000] | 0.9987 [0.9979, 0.9994] | 8/4335 | 0.9982 [0.9968, 0.9993] | 0.0033 | 0.0000 [0.0000, 0.0000] |
| LightGBM at 0.50 | 1:N | 38,014/258 | 44.4685 [32.1436, 58.8666] | 0.8719 [0.8250, 0.9120] | 0.8178 [0.7681, 0.8631] | 0.8440 [0.8086, 0.8757] | 31/242 | 0.8719 [0.8250, 0.9120] | 0.1689 | 0.0000 [0.0000, 0.0000] |
| LightGBM at 0.50 | N:1 | 29,707/158 | 15.1844 [10.1533, 21.0042] | 0.9677 [0.9329, 0.9928] | 0.7595 [0.6903, 0.8291] | 0.8511 [0.8031, 0.8926] | 4/124 | 0.9677 [0.9329, 0.9928] | 0.0723 | 0.0000 [0.0000, 0.0000] |
| Chosen A2 | 1:1 | 9,582/4,330 | 5.4230 [2.8594, 8.7779] | 0.9995 [0.9988, 1.0000] | 0.9947 [0.9925, 0.9968] | 0.9971 [0.9960, 0.9982] | 2/4309 | 0.9995 [0.9988, 1.0000] | 0.0015 | 0.0030 [0.0020, 0.0042] |
| Chosen A2 | 1:N | 38,014/258 | 24.3542 [19.5203, 29.4838] | 0.9871 [0.9677, 1.0000] | 0.5930 [0.5273, 0.6543] | 0.7409 [0.6877, 0.7857] | 2/155 | 0.9871 [0.9677, 1.0000] | 0.0401 | 0.0032 [0.0025, 0.0039] |
| Chosen A2 | N:1 | 29,707/158 | 12.8180 [9.1698, 16.7620] | 1.0000 [1.0000, 1.0000] | 0.6519 [0.5763, 0.7285] | 0.7893 [0.7312, 0.8429] | 0/103 | 1.0000 [1.0000, 1.0000] | 0.0287 | 0.0009 [0.0006, 0.0013] |
| Frozen v1 | 1:1 | 9,582/4,330 | 13.2124 [9.0712, 18.4382] | 0.9991 [0.9979, 0.9998] | 0.9852 [0.9816, 0.9889] | 0.9921 [0.9902, 0.9939] | 4/4270 | 0.9991 [0.9979, 0.9998] | 0.0021 | 0.0086 [0.0067, 0.0106] |
| Frozen v1 | 1:N | 38,014/258 | 28.0024 [22.5794, 34.0170] | 0.9880 [0.9699, 1.0000] | 0.6357 [0.5686, 0.7059] | 0.7736 [0.7215, 0.8231] | 2/166 | 0.9880 [0.9699, 1.0000] | 0.0374 | 0.0048 [0.0040, 0.0058] |
| Frozen v1 | N:1 | 29,707/158 | 18.4382 [14.0998, 22.8752] | 0.9897 [0.9664, 1.0000] | 0.6076 [0.5342, 0.6857] | 0.7529 [0.6938, 0.8108] | 1/97 | 0.9897 [0.9664, 1.0000] | 0.0480 | 0.0024 [0.0019, 0.0030] |

### Paired differences versus chosen A2

A2 minus baseline; CIs use the same anchor-ID and date-block resamples. An interval containing zero is not statistically distinguishable from zero.

| Baseline | F1 difference (wider 95% CI) | Cost difference / 1,000 (wider 95% CI) | F1 CI includes 0 | Cost CI includes 0 |
|---|---:|---:|---|---|
| Exact reference join | 0.1759 to 0.1956 | -459.1796 to -413.7226 | False | False |
| Rule v1 (first weaker design) | 0.1846 to 0.2080 | -532.2594 to -455.8199 | False | False |
| Rule v2 (exact then fuzzy 1:1) | 0.0550 to 0.0666 | -156.6777 to -131.1378 | False | False |
| Logistic regression | 0.0225 to 0.0298 | -62.4162 to -44.0717 | False | False |
| LightGBM at 0.50 | -0.0087 to -0.0036 | -40.1351 to -13.8015 | False | False |
| Frozen v1 | 0.0024 to 0.0066 | -22.9738 to -11.1393 | False | False |

### Manual workload

Workload is the unique source records appearing in a REVIEW candidate or a positive candidate routed NO_MATCH, excluding any record in a HIGH group, divided by the source-record population. This assumes humans must discover missed positives. Both systems in each paired draw use the same sampled clusters and the denominator is source records in that draw. Workload CI method is stored per metric: percentile if it includes the point estimate, otherwise centered absolute bootstrap error. Code asserts every CI contains its point estimate.

| Baseline | Baseline rate (95% CI) | A2 rate (95% CI) | Absolute reduction (percentage points, wider 95% CI) | Relative reduction (percent, wider 95% CI) |
|---|---:|---:|---:|---:|
| Exact reference join | 0.3642 [0.3360, 0.3925] | 0.0599 [0.0505, 0.0670] | 30.4279 [28.0345, 32.8214] | 83.5409 [81.4101, 85.6188] |
| Rule v1 (first weaker design) | 0.3628 [0.3354, 0.3903] | 0.0599 [0.0505, 0.0670] | 30.2899 [27.9936, 32.5861] | 83.4783 [81.4959, 85.9186] |
| Rule v2 (exact then fuzzy 1:1) | 0.1824 [0.1641, 0.1980] | 0.0599 [0.0505, 0.0670] | 12.2461 [10.8078, 13.3780] | 67.1351 [63.2916, 70.8902] |
| Logistic regression | 0.1352 [0.1191, 0.1487] | 0.0599 [0.0505, 0.0670] | 7.5232 [6.4420, 8.3619] | 55.6528 [51.1348, 60.3663] |
| LightGBM at 0.50 | 0.0290 [0.0220, 0.0334] | 0.0599 [0.0505, 0.0670] | -3.0960 [-3.5623, -2.5757] | -106.8027 [-143.5101, -83.2350] |
| Frozen v1 | 0.0664 [0.0570, 0.0740] | 0.0599 [0.0505, 0.0670] | 0.6409 [0.1734, 1.0696] | 9.6582 [4.2517, 16.2432] |

### Where another baseline beats A2

Exact reference join has higher precision on overall: 1.0000 vs A2 0.9991. Exact reference join has lower review rate on overall: 0.0000 vs A2 0.0023. Exact reference join has lower exact FDR upper bound on overall: 0.0010 vs A2 0.0020. Exact reference join has fewer auto-match false positives on overall: 0.0000 vs A2 4.0000. Exact reference join has higher precision on 1:1: 1.0000 vs A2 0.9995. Exact reference join has lower review rate on 1:1: 0.0000 vs A2 0.0030. Exact reference join has lower exact FDR upper bound on 1:1: 0.0010 vs A2 0.0015. Exact reference join has fewer auto-match false positives on 1:1: 0.0000 vs A2 2.0000. Exact reference join has higher precision on 1:N: 1.0000 vs A2 0.9871. Exact reference join has lower review rate on 1:N: 0.0000 vs A2 0.0032. Exact reference join has lower exact FDR upper bound on 1:N: 0.0281 vs A2 0.0401. Exact reference join has fewer auto-match false positives on 1:N: 0.0000 vs A2 2.0000. Exact reference join has lower review rate on N:1: 0.0000 vs A2 0.0009. Rule v1 (first weaker design) has higher auto-match rate on 1:N: 0.0042 vs A2 0.0041. Rule v2 (exact then fuzzy 1:1) has higher precision on 1:N: 1.0000 vs A2 0.9871. Rule v2 (exact then fuzzy 1:1) has lower review rate on 1:N: 0.0000 vs A2 0.0032. Rule v2 (exact then fuzzy 1:1) has lower exact FDR upper bound on 1:N: 0.0281 vs A2 0.0401. Rule v2 (exact then fuzzy 1:1) has fewer auto-match false positives on 1:N: 0.0000 vs A2 2.0000. Rule v2 (exact then fuzzy 1:1) has lower review rate on N:1: 0.0000 vs A2 0.0009. Logistic regression has higher precision on 1:N: 1.0000 vs A2 0.9871. Logistic regression has fewer auto-match false positives on 1:N: 0.0000 vs A2 2.0000. LightGBM at 0.50 has higher F1 on overall: 0.9861 vs A2 0.9799. LightGBM at 0.50 has higher recall on overall: 0.9815 vs A2 0.9614. LightGBM at 0.50 has higher auto-match rate on overall: 0.0608 vs A2 0.0591. LightGBM at 0.50 has lower review rate on overall: 0.0000 vs A2 0.0023. LightGBM at 0.50 has higher F1 on 1:1: 0.9987 vs A2 0.9971. LightGBM at 0.50 has higher recall on 1:1: 0.9993 vs A2 0.9947. LightGBM at 0.50 has higher auto-match rate on 1:1: 0.4524 vs A2 0.4497. LightGBM at 0.50 has lower review rate on 1:1: 0.0000 vs A2 0.0030. LightGBM at 0.50 has higher F1 on 1:N: 0.8440 vs A2 0.7409. LightGBM at 0.50 has higher recall on 1:N: 0.8178 vs A2 0.5930. LightGBM at 0.50 has higher auto-match rate on 1:N: 0.0064 vs A2 0.0041. LightGBM at 0.50 has lower review rate on 1:N: 0.0000 vs A2 0.0032. LightGBM at 0.50 has higher F1 on N:1: 0.8511 vs A2 0.7893. LightGBM at 0.50 has higher recall on N:1: 0.7595 vs A2 0.6519. LightGBM at 0.50 has higher auto-match rate on N:1: 0.0042 vs A2 0.0035. LightGBM at 0.50 has lower review rate on N:1: 0.0000 vs A2 0.0009. LightGBM at 0.50 has lower manual-workload rate overall: 0.0290 vs A2 0.0599. Frozen v1 has higher F1 on 1:N: 0.7736 vs A2 0.7409. Frozen v1 has higher precision on 1:N: 0.9880 vs A2 0.9871. Frozen v1 has higher recall on 1:N: 0.6357 vs A2 0.5930. Frozen v1 has higher auto-match rate on 1:N: 0.0044 vs A2 0.0041. Frozen v1 has lower exact FDR upper bound on 1:N: 0.0374 vs A2 0.0401.

### Rule definitions

Rule v1 is the first weaker pre-redesign version and remains reported as a separate baseline. Rule v2 first autos exact, nonmissing reference-equal blocked candidates. It then applies validation-tuned amount/date/vendor checks to remaining 1:1 candidates only; all three pass routes AUTO and exactly two REVIEW. It can auto exact structural candidates, but cannot fuzzy-match 1:N/N:1, does not search subset sums, and does not produce candidates outside the blocking universe. No v3 structural upper-bound rule was built.

On validation, rule v2 cost was 1,159 cost units versus exact join 2,838; non-worseness check: True. Full validation grid is saved in the JSON.

## Structural Enriched clean test (seed 20261212)

5,000 transactions, 3 records/day, requested structural share 0.2600, realized share 0.2632, n-gram backend. Blocking yielded 86,171 candidate groups (4,470 positive, 81,701 negative) over 10,129 source records. This is the B2 batch; it was generated after the first Phase B batches informed rule redesign.

### Cost first

| System | Cost / 1,000 source records (wider 95% CI) | Auto FP / auto count | Auto precision (wider 95% CI) | Exact one-sided 95% FDR upper bound | Review rate (wider 95% CI) |
|---|---:|---:|---:|---:|---:|
| Exact reference join | 506.7628 [481.5875, 531.3456] | 0/2759 | 1.0000 [1.0000, 1.0000] | 0.0011 | 0.0000 [0.0000, 0.0000] |
| Rule v1 (first weaker design) | 590.5815 [542.2969, 634.0680] | 27/2822 | 0.9904 [0.9863, 0.9938] | 0.0132 | 0.0581 [0.0552, 0.0614] |
| Rule v2 (exact then fuzzy 1:1) | 270.5104 [251.0588, 289.3869] | 14/3518 | 0.9960 [0.9936, 0.9980] | 0.0062 | 0.0081 [0.0073, 0.0090] |
| Logistic regression | 166.8477 [152.1325, 182.7451] | 18/3734 | 0.9952 [0.9927, 0.9973] | 0.0071 | 0.0109 [0.0099, 0.0120] |
| LightGBM at 0.50 | 100.5035 [82.7130, 120.4536] | 55/4369 | 0.9874 [0.9829, 0.9910] | 0.0157 | 0.0000 [0.0000, 0.0000] |
| Chosen A2 | 64.3696 [56.5702, 73.2575] | 4/4180 | 0.9990 [0.9981, 0.9998] | 0.0022 | 0.0030 [0.0026, 0.0035] |
| Frozen v1 | 90.4334 [79.1737, 101.4932] | 17/4155 | 0.9959 [0.9938, 0.9978] | 0.0061 | 0.0055 [0.0049, 0.0061] |

### F1 secondary

| System | n candidates | Precision (wider 95% CI) | Recall (wider 95% CI) | F1 (wider 95% CI) |
|---|---:|---:|---:|---:|
| Exact reference join | 86,171 | 1.0000 [1.0000, 1.0000] | 0.6172 [0.6021, 0.6336] | 0.7633 [0.7516, 0.7757] |
| Rule v1 (first weaker design) | 86,171 | 0.9904 [0.9863, 0.9938] | 0.6253 [0.6101, 0.6418] | 0.7666 [0.7552, 0.7790] |
| Rule v2 (exact then fuzzy 1:1) | 86,171 | 0.9960 [0.9936, 0.9980] | 0.7839 [0.7716, 0.7960] | 0.8773 [0.8693, 0.8848] |
| Logistic regression | 86,171 | 0.9952 [0.9927, 0.9973] | 0.8313 [0.8199, 0.8419] | 0.9059 [0.8989, 0.9125] |
| LightGBM at 0.50 | 86,171 | 0.9874 [0.9829, 0.9910] | 0.9651 [0.9595, 0.9706] | 0.9761 [0.9726, 0.9797] |
| Chosen A2 | 86,171 | 0.9990 [0.9981, 0.9998] | 0.9342 [0.9269, 0.9412] | 0.9655 [0.9615, 0.9694] |
| Frozen v1 | 86,171 | 0.9959 [0.9938, 0.9978] | 0.9257 [0.9178, 0.9330] | 0.9595 [0.9552, 0.9636] |

### Per relationship type

| System | Type | n / positives | Cost / 1,000 (wider 95% CI) | Precision (wider 95% CI) | Recall (wider 95% CI) | F1 (wider 95% CI) | Auto FP / auto count | Auto precision (wider 95% CI) | Exact FDR upper bound | Review rate (wider 95% CI) |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Exact reference join | 1:1 | 8,804/3,691 | 330.5361 [308.8928, 351.2686] | 1.0000 [1.0000, 1.0000] | 0.6976 [0.6816, 0.7141] | 0.8219 [0.8107, 0.8332] | 0/2575 | 1.0000 [1.0000, 1.0000] | 0.0012 | 0.0000 [0.0000, 0.0000] |
| Exact reference join | 1:N | 43,021/433 | 73.7486 [64.2709, 82.6340] | 1.0000 [1.0000, 1.0000] | 0.4249 [0.3768, 0.4748] | 0.5964 [0.5474, 0.6439] | 0/184 | 1.0000 [1.0000, 1.0000] | 0.0161 | 0.0000 [0.0000, 0.0000] |
| Exact reference join | N:1 | 34,346/346 | 102.4780 [91.8156, 113.4367] | 0.0000 [0.0000, 0.0000] | 0.0000 [0.0000, 0.0000] | 0.0000 [0.0000, 0.0000] | 0/0 | 0.0000 [0.0000, 0.0000] | 1.0000 | 0.0000 [0.0000, 0.0000] |
| Rule v1 (first weaker design) | 1:1 | 8,804/3,691 | 198.3414 [183.9224, 213.0541] | 0.9948 [0.9915, 0.9973] | 0.6684 [0.6527, 0.6841] | 0.7995 [0.7884, 0.8109] | 13/2480 | 0.9948 [0.9915, 0.9973] | 0.0083 | 0.1627 [0.1542, 0.1707] |
| Rule v1 (first weaker design) | 1:N | 43,021/433 | 215.6185 [190.9344, 243.2669] | 0.9667 [0.9430, 0.9874] | 0.5358 [0.4882, 0.5824] | 0.6895 [0.6487, 0.7288] | 8/240 | 0.9667 [0.9430, 0.9874] | 0.0593 | 0.0463 [0.0426, 0.0501] |
| Rule v1 (first weaker design) | N:1 | 34,346/346 | 176.6216 [157.0737, 198.4451] | 0.9412 [0.8925, 0.9826] | 0.2775 [0.2266, 0.3265] | 0.4286 [0.3641, 0.4860] | 6/102 | 0.9412 [0.8925, 0.9826] | 0.1128 | 0.0462 [0.0426, 0.0500] |
| Rule v2 (exact then fuzzy 1:1) | 1:1 | 8,804/3,691 | 94.2837 [83.3177, 106.1358] | 0.9958 [0.9932, 0.9982] | 0.8995 [0.8893, 0.9091] | 0.9452 [0.9398, 0.9506] | 14/3334 | 0.9958 [0.9932, 0.9982] | 0.0066 | 0.0789 [0.0734, 0.0851] |
| Rule v2 (exact then fuzzy 1:1) | 1:N | 43,021/433 | 73.7486 [65.4482, 82.3378] | 1.0000 [1.0000, 1.0000] | 0.4249 [0.3775, 0.4740] | 0.5964 [0.5481, 0.6431] | 0/184 | 1.0000 [1.0000, 1.0000] | 0.0161 | 0.0000 [0.0000, 0.0000] |
| Rule v2 (exact then fuzzy 1:1) | N:1 | 34,346/346 | 102.4780 [92.4079, 113.1405] | 0.0000 [0.0000, 0.0000] | 0.0000 [0.0000, 0.0000] | 0.0000 [0.0000, 0.0000] | 0/0 | 0.0000 [0.0000, 0.0000] | 1.0000 | 0.0000 [0.0000, 0.0000] |
| Logistic regression | 1:1 | 8,804/3,691 | 14.0192 [9.8726, 19.2517] | 0.9989 [0.9978, 0.9997] | 0.9848 [0.9807, 0.9887] | 0.9918 [0.9897, 0.9939] | 4/3639 | 0.9989 [0.9978, 0.9997] | 0.0025 | 0.0106 [0.0084, 0.0129] |
| Logistic regression | 1:N | 43,021/433 | 66.1467 [58.2486, 75.2345] | 0.9420 [0.8783, 0.9878] | 0.1501 [0.1160, 0.1897] | 0.2590 [0.2064, 0.3172] | 4/69 | 0.9420 [0.8783, 0.9878] | 0.1278 | 0.0109 [0.0097, 0.0122] |
| Logistic regression | N:1 | 34,346/346 | 86.6818 [74.6322, 99.0275] | 0.6154 [0.3846, 0.8485] | 0.0462 [0.0243, 0.0721] | 0.0860 [0.0460, 0.1321] | 10/26 | 0.6154 [0.3846, 0.8485] | 0.5643 | 0.0110 [0.0097, 0.0126] |
| LightGBM at 0.50 | 1:1 | 8,804/3,691 | 5.3312 [2.0733, 9.1816] | 0.9992 [0.9983, 1.0000] | 0.9978 [0.9962, 0.9992] | 0.9985 [0.9976, 0.9993] | 3/3686 | 0.9992 [0.9983, 1.0000] | 0.0021 | 0.0000 [0.0000, 0.0000] |
| LightGBM at 0.50 | 1:N | 43,021/433 | 62.0002 [46.3990, 77.4089] | 0.9036 [0.8672, 0.9364] | 0.8014 [0.7634, 0.8372] | 0.8494 [0.8225, 0.8743] | 37/384 | 0.9036 [0.8672, 0.9364] | 0.1248 | 0.0000 [0.0000, 0.0000] |
| LightGBM at 0.50 | N:1 | 34,346/346 | 33.1721 [24.1880, 43.0497] | 0.9498 [0.9248, 0.9748] | 0.8208 [0.7827, 0.8606] | 0.8806 [0.8526, 0.9068] | 15/299 | 0.9498 [0.9248, 0.9748] | 0.0762 | 0.0000 [0.0000, 0.0000] |
| Chosen A2 | 1:1 | 8,804/3,691 | 5.3312 [2.5669, 8.8854] | 0.9995 [0.9986, 1.0000] | 0.9938 [0.9911, 0.9962] | 0.9966 [0.9952, 0.9978] | 2/3670 | 0.9995 [0.9986, 1.0000] | 0.0017 | 0.0022 [0.0012, 0.0033] |
| Chosen A2 | 1:N | 43,021/433 | 36.6275 [30.9927, 43.2422] | 0.9959 [0.9864, 1.0000] | 0.5589 [0.5104, 0.6097] | 0.7160 [0.6751, 0.7568] | 1/243 | 0.9959 [0.9864, 1.0000] | 0.0194 | 0.0046 [0.0039, 0.0056] |
| Chosen A2 | N:1 | 34,346/346 | 22.4109 [17.0772, 28.0432] | 0.9963 [0.9883, 1.0000] | 0.7688 [0.7197, 0.8130] | 0.8679 [0.8362, 0.8955] | 1/267 | 0.9963 [0.9883, 1.0000] | 0.0176 | 0.0013 [0.0009, 0.0017] |
| Frozen v1 | 1:1 | 8,804/3,691 | 14.0192 [10.1688, 18.6618] | 0.9989 [0.9978, 0.9997] | 0.9829 [0.9787, 0.9872] | 0.9909 [0.9886, 0.9931] | 4/3632 | 0.9989 [0.9978, 0.9997] | 0.0025 | 0.0095 [0.0075, 0.0117] |
| Frozen v1 | 1:N | 43,021/433 | 46.6976 [38.2047, 56.6690] | 0.9606 [0.9357, 0.9819] | 0.6189 [0.5714, 0.6630] | 0.7528 [0.7153, 0.7863] | 11/279 | 0.9606 [0.9357, 0.9819] | 0.0644 | 0.0059 [0.0051, 0.0068] |
| Frozen v1 | N:1 | 34,346/346 | 29.7167 [24.1880, 35.3441] | 0.9918 [0.9791, 1.0000] | 0.6994 [0.6500, 0.7478] | 0.8203 [0.7842, 0.8535] | 2/244 | 0.9918 [0.9791, 1.0000] | 0.0256 | 0.0038 [0.0030, 0.0048] |

### Paired differences versus chosen A2

A2 minus baseline; CIs use the same anchor-ID and date-block resamples. An interval containing zero is not statistically distinguishable from zero.

| Baseline | F1 difference (wider 95% CI) | Cost difference / 1,000 (wider 95% CI) | F1 CI includes 0 | Cost CI includes 0 |
|---|---:|---:|---|---|
| Exact reference join | 0.1910 to 0.2136 | -466.0924 to -418.9925 | False | False |
| Rule v1 (first weaker design) | 0.1871 to 0.2113 | -570.9399 to -480.5015 | False | False |
| Rule v2 (exact then fuzzy 1:1) | 0.0808 to 0.0957 | -225.0987 to -186.4893 | False | False |
| Logistic regression | 0.0540 to 0.0652 | -116.0060 to -90.5297 | False | False |
| LightGBM at 0.50 | -0.0139 to -0.0074 | -50.9453 to -23.1982 | False | False |
| Frozen v1 | 0.0031 to 0.0090 | -34.8504 to -17.6720 | False | False |

### Manual workload

Workload is the unique source records appearing in a REVIEW candidate or a positive candidate routed NO_MATCH, excluding any record in a HIGH group, divided by the source-record population. This assumes humans must discover missed positives. Both systems in each paired draw use the same sampled clusters and the denominator is source records in that draw. Workload CI method is stored per metric: percentile if it includes the point estimate, otherwise centered absolute bootstrap error. Code asserts every CI contains its point estimate.

| Baseline | Baseline rate (95% CI) | A2 rate (95% CI) | Absolute reduction (percentage points, wider 95% CI) | Relative reduction (percent, wider 95% CI) |
|---|---:|---:|---:|---:|
| Exact reference join | 0.4269 [0.3949, 0.4589] | 0.0987 [0.0860, 0.1087] | 32.8167 [30.2232, 35.4101] | 76.8733 [74.5910, 79.1313] |
| Rule v1 (first weaker design) | 0.3971 [0.3667, 0.4275] | 0.0987 [0.0860, 0.1087] | 29.8351 [27.4629, 32.2073] | 75.1367 [73.0565, 78.2431] |
| Rule v2 (exact then fuzzy 1:1) | 0.2788 [0.2570, 0.3006] | 0.0987 [0.0860, 0.1087] | 18.0077 [16.4616, 19.5538] | 64.5892 [60.6237, 67.9767] |
| Logistic regression | 0.2533 [0.2330, 0.2737] | 0.0987 [0.0860, 0.1087] | 15.4606 [14.0954, 16.8257] | 61.0288 [57.6375, 64.4600] |
| LightGBM at 0.50 | 0.0522 [0.0425, 0.0583] | 0.0987 [0.0860, 0.1087] | -4.6500 [-5.2819, -4.0024] | -89.0359 [-114.1035, -72.1201] |
| Frozen v1 | 0.1054 [0.0931, 0.1152] | 0.0987 [0.0860, 0.1087] | 0.6713 [0.0949, 1.1866] | 6.3670 [1.3639, 13.0956] |

### Where another baseline beats A2

Exact reference join has higher precision on overall: 1.0000 vs A2 0.9990. Exact reference join has lower review rate on overall: 0.0000 vs A2 0.0030. Exact reference join has lower exact FDR upper bound on overall: 0.0011 vs A2 0.0022. Exact reference join has fewer auto-match false positives on overall: 0.0000 vs A2 4.0000. Exact reference join has higher precision on 1:1: 1.0000 vs A2 0.9995. Exact reference join has lower review rate on 1:1: 0.0000 vs A2 0.0022. Exact reference join has lower exact FDR upper bound on 1:1: 0.0012 vs A2 0.0017. Exact reference join has fewer auto-match false positives on 1:1: 0.0000 vs A2 2.0000. Exact reference join has higher precision on 1:N: 1.0000 vs A2 0.9959. Exact reference join has lower review rate on 1:N: 0.0000 vs A2 0.0046. Exact reference join has lower exact FDR upper bound on 1:N: 0.0161 vs A2 0.0194. Exact reference join has fewer auto-match false positives on 1:N: 0.0000 vs A2 1.0000. Exact reference join has lower review rate on N:1: 0.0000 vs A2 0.0013. Exact reference join has fewer auto-match false positives on N:1: 0.0000 vs A2 1.0000. Rule v2 (exact then fuzzy 1:1) has higher precision on 1:N: 1.0000 vs A2 0.9959. Rule v2 (exact then fuzzy 1:1) has lower review rate on 1:N: 0.0000 vs A2 0.0046. Rule v2 (exact then fuzzy 1:1) has lower exact FDR upper bound on 1:N: 0.0161 vs A2 0.0194. Rule v2 (exact then fuzzy 1:1) has fewer auto-match false positives on 1:N: 0.0000 vs A2 1.0000. Rule v2 (exact then fuzzy 1:1) has lower review rate on N:1: 0.0000 vs A2 0.0013. Rule v2 (exact then fuzzy 1:1) has fewer auto-match false positives on N:1: 0.0000 vs A2 1.0000. LightGBM at 0.50 has higher F1 on overall: 0.9761 vs A2 0.9655. LightGBM at 0.50 has higher recall on overall: 0.9651 vs A2 0.9342. LightGBM at 0.50 has higher auto-match rate on overall: 0.0507 vs A2 0.0485. LightGBM at 0.50 has lower review rate on overall: 0.0000 vs A2 0.0030. LightGBM at 0.50 has higher F1 on 1:1: 0.9985 vs A2 0.9966. LightGBM at 0.50 has higher recall on 1:1: 0.9978 vs A2 0.9938. LightGBM at 0.50 has higher auto-match rate on 1:1: 0.4187 vs A2 0.4169. LightGBM at 0.50 has lower review rate on 1:1: 0.0000 vs A2 0.0022. LightGBM at 0.50 has higher F1 on 1:N: 0.8494 vs A2 0.7160. LightGBM at 0.50 has higher recall on 1:N: 0.8014 vs A2 0.5589. LightGBM at 0.50 has higher auto-match rate on 1:N: 0.0089 vs A2 0.0056. LightGBM at 0.50 has lower review rate on 1:N: 0.0000 vs A2 0.0046. LightGBM at 0.50 has higher F1 on N:1: 0.8806 vs A2 0.8679. LightGBM at 0.50 has higher recall on N:1: 0.8208 vs A2 0.7688. LightGBM at 0.50 has higher auto-match rate on N:1: 0.0087 vs A2 0.0078. LightGBM at 0.50 has lower review rate on N:1: 0.0000 vs A2 0.0013. LightGBM at 0.50 has lower manual-workload rate overall: 0.0522 vs A2 0.0987. Frozen v1 has higher F1 on 1:N: 0.7528 vs A2 0.7160. Frozen v1 has higher recall on 1:N: 0.6189 vs A2 0.5589. Frozen v1 has higher auto-match rate on 1:N: 0.0065 vs A2 0.0056.

### Rule definitions

Rule v1 is the first weaker pre-redesign version and remains reported as a separate baseline. Rule v2 first autos exact, nonmissing reference-equal blocked candidates. It then applies validation-tuned amount/date/vendor checks to remaining 1:1 candidates only; all three pass routes AUTO and exactly two REVIEW. It can auto exact structural candidates, but cannot fuzzy-match 1:N/N:1, does not search subset sums, and does not produce candidates outside the blocking universe. No v3 structural upper-bound rule was built.

On validation, rule v2 cost was 1,614 cost units versus exact join 3,087; non-worseness check: True. Full validation grid is saved in the JSON.
