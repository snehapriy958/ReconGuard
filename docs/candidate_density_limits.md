# Candidate density: measured limits and possible follow-ups

The current indexed V2 search remains semantically equivalent to the preserved
reference on the original legacy dataset and generated equivalence datasets.
It does not cap or drop candidates. The current scale runs show that date-window
density, rather than total transaction count alone, controls structural search
cost. See the measured profiles in
[`reports/benchmarks/density_sweep.json`](../reports/benchmarks/density_sweep.json)
and [`reports/benchmarks/data_and_blocking.json`](../reports/benchmarks/data_and_blocking.json).

The following are proposals only. None has been implemented or used to alter
the reported candidate sets.

## Possible options

### Deferred structural search

Run structural combinations only for records that remain unmatched or
ambiguous after pairwise matching. This could reduce work when most records
have a strong one-to-one match. It could miss a valid structural group whose
members also happen to have confident pairwise candidates. Before adopting it,
measure test-split recall separately for one-to-many and many-to-one groups,
including cases where a true structural member has a competing one-to-one
candidate. Keep all matching thresholds frozen during that comparison.

### Weak text signal as an alternate retrieval path

Use a weak vendor or reference signal as an alternate way to retrieve groups
alongside the existing amount-sum path, without requiring every group member
to share an exact normalized vendor. This may recover groups with amount
corruption outside the current tolerance, while also admitting many more false
candidates. Measure per-type candidate recall, false candidate volume, and
memory/runtime at each observed window density. Do not turn a missing vendor
or reference into a hard exclusion.

### Top candidates by amount residual

Keep only the closest amount-residual groups per record after candidate
generation. This can bound downstream feature extraction and inference volume,
but it can remove a true group when several decoys have smaller residuals.
Measure structural recall as the retained count changes, with particular
attention to fee deductions, split settlements, and N:1 batches. The result
must be compared against the complete uncapped reference output.

Any future implementation should first be evaluated on the unchanged held-out
test split and then on a separately generated density sweep. No tolerance,
threshold, or test-set change is implied by these proposals.
