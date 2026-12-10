# Interview notes

Generated from the repository's benchmark reports; use the linked JSONs as the source of truth.

## Class-balance bug

The first pooled candidate construction had cross-split negatives excluded, inflating the labeled-pool positive rate. See `reports/benchmarks/class_balance_bias.json` for measured split counts and rates, and `reports/benchmarks/a2_independent_batches_ngram.json` for independent per-split batches.

## Calibration and thresholds

The chosen policy uses LOW=0.3333333333333333 and HIGH=0.9, derived from the validation cost comparison in `reports/benchmarks/a2_validation_fix_comparison.json`. Costs use abstract units with FP=10, FN=3, and review=1 weights; they are not currency. Calibration comparisons and the uncalibrated choice are recorded there; the policy maps low probabilities to no-match, middle probabilities to review, and high probabilities to auto-match.

## Density limit

On synthetic data, average candidate load stays below 50 candidates per source record up to about 20.32 source records per four-day window. Production would need partitioned blocking for denser windows; this is an interpolated operating point, not a universal capacity guarantee. See `reports/benchmarks/density_sweep.json` (95% bootstrap interval [20.1395, 20.524]).

## Structural recall diagnosis

| one_to_many | 143 | 1 | 16 | 39 | 87 | 60.84% [53.15%, 68.53%] |
| many_to_one | 117 | 3 | 26 | 14 | 74 | 63.25% [53.85%, 72.14%] |

The full counts, probability distributions, uncertainty and missed-group records are in `reports/benchmarks/phase_s2_structural_recall_validation.json`.

## Rule-baseline redesign

The first Phase B test batch informed the redesign; the newer fresh batch is the clean evaluation for the revised rules. The rule-v2 semantics and paired comparisons are documented in `reports/benchmarks/baselines.json` under methodology and paired differences. Costs use abstract cost units with weights FP=10, FN=3, and review=1; they do not represent money.

## Phase R robustness and cost

Training noise was 1.0. Across the fresh test noise levels, frozen A2 cost at noise 1.00 was 36.60 cost units per 1,000 source records (95% CI [30.929885629040278, 42.07359522625559] cost units, n=76959 candidate groups). Structural blocking recall and model recall are separated in `reports/benchmarks/phase_r_robustness.json`; on the highest noise batch, 1:many blocking recovered 216 of 217 groups while A2's downstream per-type recall is shown alongside it.

On validation, the largest cost component was `false_negative_cost` and the highest-cost relationship type was `one_to_many`. The component decomposition uses the frozen (0.333333, 0.90) policy, not fresh test outcomes.
The feature ablations were retrained only on train and evaluated only on validation with fixed thresholds; they are diagnostic, not shipped. The strongest cost increase was the structural-feature ablation, which also shifted recall differently by relationship type. See the paired intervals in `reports/benchmarks/phase_r_robustness.json`.
Docker context payload file-size sum fell from 2.578 GiB to 0.005 GiB under `.dockerignore`. PostgreSQL benchmarking was blocked by Docker Engine availability; the exact error and log are included in the report.

