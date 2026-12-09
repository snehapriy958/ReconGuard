# Interview notes

Generated from the repository's benchmark reports; use the linked JSONs as the source of truth.

## Class-balance bug

The first pooled candidate construction had cross-split negatives excluded, inflating the labeled-pool positive rate. See `reports/benchmarks/class_balance_bias.json` for measured split counts and rates, and `reports/benchmarks/a2_independent_batches_ngram.json` for independent per-split batches.

## Calibration and thresholds

The chosen policy uses LOW=0.3333333333333333 and HIGH=0.9, derived from the validation cost comparison in `reports/benchmarks/a2_validation_fix_comparison.json`. Calibration comparisons and the uncalibrated choice are recorded there; the policy maps low probabilities to no-match, middle probabilities to review, and high probabilities to auto-match.

## Density limit

The measured interpolation reaches mean degree 50 at 20.32 source records per four-day window (95% bootstrap interval [20.1395, 20.524]). See `reports/benchmarks/density_sweep.json`; this is a synthetic-data operating observation, not a universal capacity guarantee.

## Structural recall diagnosis

| one_to_many | 143 | 1 | 16 | 39 | 87 | 60.84% [53.15%, 68.53%] |
| many_to_one | 117 | 3 | 26 | 14 | 74 | 63.25% [53.85%, 72.14%] |

The full counts, probability distributions, uncertainty and missed-group records are in `reports/benchmarks/phase_s2_structural_recall_validation.json`.

## Rule-baseline redesign

The first Phase B test batch informed the redesign; the newer fresh batch is the clean evaluation for the revised rules. The rule-v2 semantics and paired comparisons are documented in `reports/benchmarks/baselines.json` under methodology and paired differences.

