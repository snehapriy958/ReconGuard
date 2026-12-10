# Evaluation Protocol

## Split unit and timing

ReconGuard assigns each ground-truth transaction to exactly one split before
it creates either corrupted source record. Every ledger and settlement
variant derived from that transaction keeps the same hidden split assignment.
Structural groups are formed only from transactions in the same split. Hidden
ground-truth IDs and split labels are evaluation metadata; they are never
features.

The scaled generator uses deterministic 55% train, 10% calibration, 10%
validation, and 25% test assignments (integer counts are allocated by
shuffling that fixed-size split list with the supplied seed). The legacy
600-transaction invocation retains its original 70% train, 15% validation,
15% test protocol so that the original dataset remains regenerable.

For the A2 large-scale experiment, each split is generated as its own dataset
and process using `--independent-split`, a seed derived from the root seed and
split name, and a disjoint `--id-offset`. Its ledger, settlement, ground truth,
blocking, labels, and features are scoped to that split, so every blocked
candidate is labeled within its batch without cross-split candidate omission.
Do not combine these records before blocking.

Candidate rows are dependent because they can share source records and
ground-truth transactions. A2 model evaluation reports both 1,000-resample
anchor-transaction bootstrap intervals and 1,000-resample contiguous 14-day
date-block bootstrap intervals; the headline interval is the wider envelope.
Training hyperparameter selection uses five contiguous date bands. For each
validation band, training candidates sharing any source record or ground-truth
transaction ID with validation candidates are purged, and the resulting purge
count is reported.

The A2 artifacts record the embedding backend name, `sentence-transformers`
package version, and SHA-256 over cached weight and configuration files. The
runtime recomputes this fingerprint and refuses a mismatch. Hugging Face and
Transformers offline flags are forced on; MiniLM must exist in the local
snapshot cache and is loaded by snapshot path with `local_files_only=True`.
Missing weights fail with a clear error; runtime does not download them.

The benchmark workflow is defined by the Makefile targets. `make a2-all`
generates batches, fits both A2 backends, calibrates and selects thresholds on
validation, evaluates each held-out dataset/backend once, measures inference
throughput, builds the historical v1 uncertainty report, and renders the
README results block from benchmark JSON. Each long subcommand is wrapped by
`benchmarks/run_bounded.py`, with its timeout and log path recorded in the
Makefile. The one-shot test sentinels live under the ignored
`data/benchmarks/.state/` directory.

## Permitted use

| Split | Permitted use | Prohibited use |
| --- | --- | --- |
| Train | Fit LightGBM model parameters and learned model state. | Calibration, threshold selection, rule-baseline parameter selection, or final performance claims. |
| Calibration | Fit the probability calibrator after the base model is fixed. | Model fitting, threshold selection, rule-baseline parameter selection, or final performance claims. |
| Validation | Select decision thresholds and rule-baseline parameters. | Fit the LightGBM model or calibrator; report final held-out performance. |
| Test | Evaluate the frozen model, calibrator, thresholds, and selected baselines once for final reporting. | Any fitting, selection, tuning, or repeated evaluation used to change the system. |

The legacy three-way dataset predates this protocol and cannot supply a
dedicated calibration split. Do not present its validation-derived calibration
as evidence from the four-split protocol.

## Data and blocking reproduction

Run the benchmark from the repository root with:

```powershell
.venv/Scripts/python benchmarks/data_and_blocking.py --sizes 5000,20000 --seed 42 --noise-level 1.0 --structural-share 0.99
```

For constant-density date scaling, use `--records-per-day 3` (and omit
`--structural-share` to use the realistic default of 0.14), for example:

```powershell
.venv/Scripts/python benchmarks/data_and_blocking.py --sizes 1000,2000,4000,8000 --seed 42 --records-per-day 3
```

The stress distribution's `structural_share` is split one-third to 1:N and
two-thirds to N:1 source transactions; it is intentionally not a claim about
real-world class prevalence. The default generator invocation (or `--n 600`)
retains the legacy data-generation behavior. The scaling CLI requires an
explicit structural share and writes the four-way split.

## Reporting

Every benchmark headline must include the evaluated sample size and a 95%
bootstrap confidence interval from 1,000 resamples. Resampling units must
respect the ground-truth transaction/group, not individual corrupted variants.
Benchmark artifacts are written to `reports/benchmarks/*.json`; README
benchmark tables must be generated from those artifacts rather than edited
by hand. Record fixed seeds, data-generation parameters, package versions,
and the exact reproduction command with each run.
