# Benchmarks

All measured datasets are synthetic. Results depend on hardware, candidate density, database and runtime. They do not establish real-world financial accuracy.

## Historical evidence

The [SQLite C3 report](reports/benchmarks/systems_c3.json) records 20,000 transactions at 460.76 s median over three repeats, with 1,386 SQL statements per batch. Earlier C2 reported 1,472.74 s and 2,718,543 statements. These historical counters must be interpreted using the original methodology. The [baseline comparison](reports/benchmarks/baselines.json) reports 99.91% auto-match precision on 77,303 synthetic candidates and 42.60 abstract cost units per 1,000 source records. Costs are not currency.

## PostgreSQL

The [interactive report](reports/benchmarks/postgres_phase3_interactive.json) and [large report](reports/benchmarks/postgres_phase3_large.json) contain isolated schema runs, checksums, timing, memory and statement counters. The 20,000-record bulk run took 776.52 s and peaked at 2,456 MiB locally. It is an offline workload. The Phase 3 250-record bulk median was 6.85 s with 244 MiB peak RSS.

SQLAlchemy cursor events count executions at the client boundary. PostgreSQL statement statistics count server calls. Neither is a measurement of network round trips. Bulk inserts may use multiple statements. The reports retain their original provenance and limitations.

## Showcase measurements

Seed 42 produced 500 ledger and 523 settlement records with 7,805 candidates. Local seeding took 35.91 s, peaked at 263.3 MiB and added 23,035,904 database bytes. A 250-ledger interactive run produced 3,696 candidates in 13.33 s with 238.1 MiB peak RSS. These are single local observations, not hosted guarantees.

## Demo storage and capacity

The demo permits four registered workspaces and one batch per workspace. Each run is capped at 5,000 candidates. A shared showcase is stored once. The observed showcase added 23,035,904 bytes including its 39,025 evidence rows and 15,613 audit events.

For planning, allow 16 KiB per candidate, plus 9 MiB per request for source data, and double the result for indexes and database overhead. Four full workspaces then require approximately 697 MiB, plus the showcase and existing database. This is a conservative estimate. PostgreSQL may retain space after deletes. The 700,000,000-byte pre-run gate and serialized processing prevent additional runs once the threshold is reached. One in-flight run can exceed the threshold. Monitor actual size and retain headroom below the provider limit.

The local production-profile smoke test measured 5.51 s to readiness, 192.7 MiB idle and 234.5 MiB peak process-tree RSS during a 250-record request taking 6.75 s. These Windows measurements have no CPU or memory constraint and do not establish hosted performance.

The remediated Linux image, limited to 512 MiB and 0.1 CPU, reached readiness 81.35 s after container start. A warm 250-ledger, 261-settlement request generated 3,696 candidates and completed in 90.50 s, with 206.4 MiB peak container memory. This leaves about 29.5 s of the 120 s proxy timeout for additional delays. An earlier image measured 67.8 s to readiness and 79.31 s for the request. Cold starts and hosted contention can exceed the available budget. These local observations include concurrent verification workloads and do not establish hosted performance.

## Reproduction

```sh
python benchmarks/postgres_phase3.py --local --sizes 250 --repeats 3 --modes bulk --output reports/benchmarks/local_new.json
python -m pytest -m slow
```

The benchmark needs PostgreSQL binaries and psutil. Use a new output path. Large runs require substantial memory and time. Decision parity is checked by canonical digest tests in `backend/tests/test_transaction_reliability.py`. Historical SQLite statement counts and newer cursor/server metrics have different measurement boundaries. Some historical provenance cannot be independently reconstructed from the recorded JSON alone.

## Evaluation protocol and provenance

Ground-truth transactions are assigned to splits before source corruption. The scaled protocol uses 55% training, 10% calibration, 10% validation and 25% test. The A2 experiments use independent generated splits with derived seeds and disjoint IDs. The legacy 600-transaction protocol used 70% training, 15% validation and 15% test and had no dedicated calibration split.

Candidate rows can share source records. Evaluation reports 1,000-resample anchor-transaction and contiguous 14-day-block bootstrap intervals, using the wider interval as the headline. Training folds purge shared source records and ground-truth IDs across date bands. Threshold selection uses validation. Frozen test results should not be reused for tuning.

The B2 comparison uses fresh test batches after the first B batches informed rule redesign. F1 treats review-routed true matches as misses. The cost metric weights false positives at 10, no-match false negatives at 3 and reviews at 1. Workload counts unique source records. Earlier workload intervals used inconsistent sampled numerators and denominators. The corrected paired resampling uses the same sampled source population.

The [structural diagnosis](reports/benchmarks/phase_s2_structural_recall_validation.json) is validation-only and its per-type threshold comparisons are descriptive. No threshold change was adopted. The [historical inventory](reports/benchmarks/docs_historical_metrics.json) records the former documentation inventory. Its existence does not establish independent reproduction of every historical claim.

## DEV feedback and evidence

The [DEV discussion](https://dev.to/sneha_kumari/how-i-reduced-27-million-database-queries-to-1386-without-changing-a-single-decision-1eg4) and Phase 5 review distinguish the following guarantees. Historical results remain unchanged.

| Recommendation | Status and evidence |
|---|---|
| Separate cursor events, server calls, rows and round trips | Implemented. `benchmarks/postgres_phase3.py` records cursor events and `pg_stat_statements` separately. Round trips are unmeasured. Row counts describe persisted data. |
| Consistent instrumentation and PostgreSQL measurements | Verified in the isolated PostgreSQL benchmark reports above. The historical SQLite comparison has incomplete instrumentation provenance. |
| Investigate historical p50 | Open provenance limitation. The recorded C2 summary differs from its listed worker median according to the DEV article. The original C2 worker artifact is unavailable here. Preserve the reported summary with this caveat. |
| Preserve decision hashes and validate supporting content | Verified by `test_transaction_reliability.py` and the decision, evidence, review and audit projections in `benchmarks/postgres_phase3.py`. A decision hash alone does not prove complete database equivalence. |
| Deterministic per-batch ordering and contiguous indices | Implemented and verified by `backend/app/audit.py`, the audit sequence migration, and `test_sequence_constraint_and_rollback_leave_no_gap`. Historical backfill uses stored IDs and cannot reconstruct causal order. |
| Avoid timestamp or generated-ID ordering guarantees | Implemented for new batch events using a transactional counter and uniqueness constraint. Global commit order is outside the contract. |
| Concurrent batches and conflicting writes | Verified by `test_postgres_reliability.py`. Review resolution locks the review row and preserves the winning decision. Global entity versioning is deferred until mutable shared entities require it. |
| Preserve original decisions on reconsideration | Implemented for review resolution in `backend/app/review_actions.py`. The original model output is retained. Separate versioned supersedes chains are deferred. |
| Atomicity, retries and idempotency | Verified in `test_transaction_reliability.py` and `test_postgres_reliability.py`. Workspace plus canonicalized source content identifies a batch. A changed payload creates a different batch. Client-key conflict handling and versioned canonicalization are outside the current API contract. |
| Compare COPY, staging tables and byte-aware chunks | Deferred. Existing bounded executemany is measured in the PostgreSQL reports. No evidence here establishes a need for another insertion path or chunk policy. |
| Per-table and pipeline execution ceilings, drift alerts | Implemented in `benchmarks/persistence_regression.py` and enforced by `test_persistence_observability.py`. CI reports actual cursor events against fixed-workload ceilings. Timing signals are advisory. |
| Lost response and lock contention | Verified against PostgreSQL in `test_persistence_observability.py`. A committed batch is replayed after a simulated lost response. Lock timeouts roll back and allow retry. A waiting duplicate observes the committed winner. |
| Parameter-aware and byte-aware chunks | The production row cap also respects the SQLAlchemy dialect parameter budget. The psycopg2 test checks actual flattened parameters. Byte-aware sizing was measured and remains experimental. |
| Global ordering by timestamps or IDs | Not applicable. The contract is logical order within a batch. |

## Persistence regression measurements

The [fixed](reports/benchmarks/persistence_observability_fixed.json) and [byte trial](reports/benchmarks/persistence_observability_byte_trial.json) reports contain 25 warm runs each, after one excluded warmup. Both use the same 24 ledger and 24 settlement records, the pinned model, ephemeral embeddings and disposable PostgreSQL with psycopg2. Each run clears its isolated schema after checking decisions, evidence, exceptions, audit order and generated associations. This small workload produced 24 decisions, 120 evidence rows, six exceptions and 51 audit events. It produced no review tasks. Concurrent review resolution is covered separately in `test_postgres_reliability.py`.

Fixed chunks recorded 12 cursor events against a ceiling of 18. The byte trial recorded 14. Fixed p50/p95 were 128.79/182.78 ms and the 16 KiB JSON-size trial recorded 125.74/188.30 ms. All 50 correctness projections matched. The trial ran after the fixed series on a shared local machine. These results do not establish a universal latency difference. The trial adds serialization and statements without a stable benefit, so production retains fixed chunks.

The fixed-run median feature extraction, SHAP computation, persistence savepoint and commit times were 25.14, 8.85, 21.36 and 4.82 ms respectively. Stage timings can overlap. The report includes per-run timings. The savepoint covers the flush and bulk writes. Commit is measured separately.

Cursor events count client execution callbacks. Each event is attributed to its first target or FROM table. Transaction control is counted separately. These counts do not measure network round trips or PostgreSQL statement statistics. The ceilings apply to the fixed workload and must be reviewed if its shape changes. The rowwise regression test verifies that the ceilings catch a return to per-row inserts.

CI runs 20 warm iterations and reports actual counts and timing. A last-half median above 125% of the first-half median flags a review. Push workflows also retain up to 20 branch summaries in the Actions cache and compare against the median of up to ten matching environment fingerprints after at least three comparable runs. Fingerprints include CPU, platform, Python, SQLAlchemy, PostgreSQL, driver, model and workload. Timing warnings are advisory because hosted runner contention can vary. Pull requests do not save history. Cache eviction or changing runners can leave insufficient history.

To reproduce, set `RECONGUARD_BENCH_DATABASE_URL` to a disposable loopback PostgreSQL database with schema creation rights. Use new output paths.

```sh
OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 python benchmarks/persistence_regression.py --repeats 25 --output /tmp/rg-fixed.json
OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 python benchmarks/persistence_regression.py --repeats 25 --byte-trial --output /tmp/rg-byte.json
python -m pytest -q -rP backend/tests/test_persistence_observability.py
```

Set `RECONGUARD_TEST_POSTGRES_URL` to the same disposable database for the PostgreSQL tests. They exercise 50, 150 and 300 ms lock timeouts and a waiting duplicate. The benchmark's byte size is a JSON estimate, not the wire size. A single oversized row is submitted alone.
