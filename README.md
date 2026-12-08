# ReconGuard

**A learned, risk-aware financial reconciliation engine — with bounded
autonomy, human review, and a full audit trail — built end-to-end for a
payments/settlement reconciliation problem.**

ReconGuard takes raw ledger records (what your books say you were owed)
and settlement records (what actually landed from a payment processor or
bank), and decides — with a calibrated, measured probability, not a
hand-tuned rule — whether each pair or group of records represents the
same underlying transaction. High-confidence matches are auto-reconciled.
Genuinely uncertain ones are routed to a human. Everything the system does
is logged as an immutable event so any decision can be traced back to the
evidence that produced it.

This project was built for Razorpay's reconciliation problem statement as
a hackathon MVP. It is a real, working system — real PostgreSQL, a real
trained and calibrated model, a real Next.js frontend — but it is **not**
a production-certified financial system. See [Known limitations](#known-limitations)
for an honest account of where it currently falls short.

---

## Table of contents

1. [What problem this solves](#what-problem-this-solves)
2. [The ReconGuard approach](#the-reconguard-approach)
3. [Architecture](#architecture)
4. [Matching pipeline](#matching-pipeline)
5. [ML approach](#ml-approach)
6. [Safety and governance](#safety-and-governance)
7. [Human review](#human-review)
8. [Exceptions](#exceptions)
9. [Auditability](#auditability)
10. [Dataset and evaluation](#dataset-and-evaluation)
11. [Model metrics](#model-metrics)
12. [Tech stack](#tech-stack)
13. [Application routes](#application-routes)
14. [API](#api)
15. [Project structure](#project-structure)
16. [Setup](#setup)
17. [Testing](#testing)
18. [Demo flow](#demo-flow)
19. [Known limitations](#known-limitations)
20. [Submission materials](#submission-materials)

---

## What problem this solves

Financial reconciliation — matching a company's internal ledger against
what a payment processor or bank actually settled — sounds like it should
be a simple join. In practice it almost never is:

- **Multiple source systems** each with their own record-keeping
  conventions, so there's no shared primary key to join on.
- **Inconsistent references** — a reference ID present on the ledger side
  might be truncated, reformatted, or missing entirely by the time it
  reaches a settlement file.
- **Amount, date, and vendor-name drift** — processor fees get deducted,
  settlement lags the original transaction by days, and vendor names get
  corrupted by different upstream systems (`"Adani Enterprises"` vs
  `"ADANIENT"` vs `"Adani Enteprrises"`).
- **One-to-many and many-to-one relationships** — a single ledger
  transaction can be split across multiple settlement lines, and several
  ledger transactions can be batched into a single settlement line. A
  naive one-to-one join structurally cannot represent either case.
- **Ambiguity and operational risk** — some candidates genuinely have
  several plausible matches, and an automated system that is confidently
  wrong here doesn't just misclassify a row, it silently corrupts a
  company's financial records.

ReconGuard is for **finance and payments operations teams** who need to
reconcile ledger and settlement data at a scale where manual matching is
too slow, but where blind automation is too risky — the system needs to
know when to act on its own and when to hand off to a person.

## The ReconGuard approach

ReconGuard implements the full pipeline end to end:

```
Source ingestion
  -> Normalization
    -> Candidate generation / blocking (pairwise + structural)
      -> Feature extraction (22 features per candidate)
        -> Deterministic + fuzzy matching signals feed the model
          -> ML ranking (LightGBM)
            -> Probability calibration (sigmoid / Platt scaling)
              -> Confidence thresholds (three-way policy)
                -> Safe abstention (LIKELY_NO_MATCH / NEEDS_REVIEW)
                  -> Human review (approve / reject, ML decision preserved)
                  -> Exception creation (evidence-based root-cause category)
                    -> Evidence + audit trail (every step, immutable)
```

Nothing in this pipeline is a black box: every stage has a documented
design decision, a measured result, and (where relevant) a documented
failure that was found and fixed during development. Deep-dive
write-ups for each stage live in [`docs/`](docs/) and are linked
throughout this README.

## Architecture

```
┌─────────────────────────┐        ┌──────────────────────────────────┐
│   Next.js frontend        │  HTTP  │        FastAPI backend            │
│   (batch dashboard,        │ ─────► │   (single API surface,             │
│    decision detail,        │◄────── │    orchestration + persistence,    │
│    review queue,            │        │    no LLM agents, no RAG)          │
│    exception queue,         │        │                                    │
│    audit timeline)          │        │  ┌──────────────────────────┐      │
└─────────────────────────┘        │  │  Candidate generation      │      │
                                       │  │  (blocking V1 + V2)        │      │
                                       │  └──────────────────────────┘      │
                                       │  ┌──────────────────────────┐      │
                                       │  │  Feature extraction        │      │
                                       │  │  (group_extractor.py)      │      │
                                       │  └──────────────────────────┘      │
                                       │  ┌──────────────────────────┐      │
                                       │  │  LightGBM + calibrator     │      │
                                       │  │  (reconlens_phase4_final)  │      │
                                       │  └──────────────────────────┘      │
                                       │  ┌──────────────────────────┐      │
                                       │  │  Workflow state machines   │      │
                                       │  │  Risk layer / audit trail  │      │
                                       │  └──────────────────────────┘      │
                                       │                 │                    │
                                       │                 ▼                    │
                                       │        PostgreSQL 16                 │
                                       │  (batches, source_records,           │
                                       │   decisions, evidence_records,       │
                                       │   review_tasks, exception_records,   │
                                       │   audit_events)                      │
                                       └──────────────────────────────────┘
```

**No LLM agents, no RAG, no chatbot layer.** The learned reconciliation
model *is* the AI here; the API layer is orchestration, persistence, and
human oversight around it — deliberately, not by omission.

The backend is a single FastAPI application (`backend/app/api/main.py`)
backed by seven PostgreSQL tables via SQLAlchemy, with Alembic migrations.
SQLite is used only as an explicit, opt-in isolated-test backend
(`RECONLENS_TEST_SQLITE=1`) — never a silent fallback for real runs.

The frontend is a Next.js (App Router) + TypeScript application with a
single typed API-client module as the only place that calls `fetch()`,
and hand-built shadcn-style UI primitives (Radix + class-variance-authority
+ tailwind-merge — the same libraries shadcn/ui itself is built on).

Full write-up: [`docs/architecture.md`](docs/architecture.md).

## Matching pipeline

Candidates are generated in two passes:

- **Blocking V1** (pairwise): amount window (±5%, floor ₹50) × date window
  (0–7 days after the ledger date). Achieves 100% recall on one-to-one
  pairs, but is structurally incapable of representing split or batched
  settlements — it only ever compares one ledger record to one settlement
  record.
- **Blocking V2** (structural): a bounded combinatorial search (group size
  2–3) over the same date window, tuned via a real tolerance sweep to
  0.025 relative / ₹7 absolute floor — the tightest setting that still
  achieves 100% recall on both structural relationship types.

Every candidate is represented as a `CandidateGroup(ledger_ids, settlement_ids)`
so **one-to-one, one-ledger-to-many-settlements, and
many-ledger-to-one-settlement** are all handled through the same feature
schema — amounts are aggregated as combined sums, dates as the group's
full span, and string/reference similarity as the maximum across every
member pair (a single strongly-matching pair is real evidence even if
other cross-pairs look unrelated).

Combined, V1 + V2 generate **10,980 candidates** from 586 ledger and 607
settlement records — a large, deliberate over-generation (structural
candidates outnumber true structural groups roughly 200:1) whose cost is
paid explicitly at the candidate stage so that recall is never the
bottleneck; the ranking model's job is to separate true matches from this
wider pool. Full write-up, including the tolerance sweep and a documented
Phase 1 date-generation bug found and fixed along the way:
[`docs/candidate_generation.md`](docs/candidate_generation.md) and
[`docs/structural_matching.md`](docs/structural_matching.md).

## ML approach

### Current serving artifact (Phase S)

The backend now serves the versioned realistic-trained LightGBM n-gram
artifact at `models/reconguard_a2_realistic_seed42_ngram_v1.joblib`. Its
feature order, embedding backend/version, training seed/version, package
version and source commit are embedded in the artifact. The runtime loads
the LOW/HIGH policy from that artifact, whose source of truth is
[`configs/threshold_policy.json`](configs/threshold_policy.json). The
previous Phase 4 bundle remains available through
`RECONGUARD_MODEL_ARTIFACT=models/reconlens_phase4_final.joblib`; set the
runtime embedding backend to the one used by that bundle when rolling back.

The Phase 4 material below is historical context. It describes the previous
calibrated artifact and its smaller labeled pool; current A2 results and
fresh-test uncertainty are generated in the Phase B reports below.

The earlier Phase 4 model comparison trained and compared two models on the same unified (pairwise +
structural) labeled dataset:

- **Logistic Regression** (baseline, `class_weight='balanced'`,
  `StandardScaler` preprocessing)
- **LightGBM** (`num_leaves=15, max_depth=4, learning_rate=0.05,
  n_estimators=200, class_weight='balanced'`) — selected as the final
  ranking model, strictly outperforming Logistic Regression on every
  validation metric (see [Model metrics](#model-metrics))

LightGBM's raw output is **calibrated with sigmoid (Platt) scaling** —
isotonic regression was tried first and rejected because it collapsed the
model's output to just 3 distinct probability values on a small,
well-separated validation half, a degenerate step function rather than
genuine calibration. Sigmoid scaling preserves 121 distinct, smoothly
spread probability values at the cost of a higher (but honest) Brier
score. Full write-up: [`docs/calibration.md`](docs/calibration.md).

The earlier Phase 4 calibrated probabilities fed a **three-way threshold policy**
(HIGH = 0.85, LOW = 0.50) chosen via a cost-sensitive grid search
(false positives weighted 10× a false negative's 3×, per the project's
stated financial-risk assumption), with an explicit bounded-autonomy
floor — the HIGH threshold was never allowed to drop below 0.85, even
when a pure cost-minimization on a small validation sample would have
chosen lower. Full write-up: [`docs/threshold_policy.md`](docs/threshold_policy.md).

A known, explicitly-tracked limitation: **one-to-many (split settlement)
recall drops to 66.7%** on the held-out test set (2 of 6 missed) — visible
only once, since validation had just 3 one-to-many positives to evaluate
against. This is surfaced operationally via a risk flag
(`KNOWN_LOW_GENERALIZATION`), not hidden or silently patched by lowering a
threshold with too little data to tune it safely. See
[Safety and governance](#safety-and-governance) and
[`docs/model_comparison.md`](docs/model_comparison.md) /
[`docs/structural_matching.md`](docs/structural_matching.md) for full
numbers.

## Safety and governance

ReconGuard makes a hard structural separation between **model confidence**
(the calibrated probability) and **risk** (known, measured facts about a
candidate's reliability that the probability alone doesn't communicate).
`compute_risk_flags()` in `backend/app/workflow/risk.py` returns only a
`list[str]` — there is no code path by which it can alter a probability
or a decision label. A `HIGH_CONFIDENCE_MATCH` with risk flags is still a
`HIGH_CONFIDENCE_MATCH`; the flags are metadata a human can act on, not a
silent second decision layer.

Risk flags include (grounded in measured evaluation results, not
arbitrary):

| Flag | Condition | Why |
|---|---|---|
| `STRUCTURAL_MATCH` / `ONE_TO_MANY_RELATIONSHIP` / `MANY_TO_ONE_RELATIONSHIP` | relationship type | Surfaces non-trivial structure |
| `KNOWN_LOW_GENERALIZATION` | one_to_many | Held-out test recall 66.7% for this type |
| `INSUFFICIENT_VALIDATION_SAMPLE` | many_to_one | Validation had zero positive examples of this type |
| `HIGH_COMPETITION` | ≥5 competing candidates | Grounded in a real documented false-negative case |
| `WEAK_REFERENCE_EVIDENCE` / `MISSING_REFERENCE` | reference signal absent/weak | Reference features are the single most valuable evidence type (ablation-confirmed) |
| `HIGH_STRUCTURAL_AMBIGUITY` | candidate plausible as both one-to-many and many-to-one | Same condition behind the documented false negative |

The **three-way decision** (`HIGH_CONFIDENCE_MATCH` / `NEEDS_REVIEW` /
`LIKELY_NO_MATCH`) and its thresholds are the single source of truth for
what auto-reconciles; the risk layer never silently routes a flagged
high-confidence match to review, because that would defeat the point of
exposing risk *separately* from a measured threshold policy. Full policy:
[`docs/risk_policy.md`](docs/risk_policy.md).

## Human review

Candidates that land in the `NEEDS_REVIEW` band create a `ReviewTask`
(status `OPEN`), visible in the frontend's review queue. A reviewer can
**approve** or **reject** a task (`POST /reviews/{id}/approve` /
`/reject`), each with double-submit protection and explicit 404/409
error handling.

Critically, approving or rejecting a review **never rewrites the
underlying ML decision.** `ReconciliationDecision.decision` (the model's
output) is immutable after creation; human action only ever changes
`workflow_state` (e.g. `NEEDS_REVIEW` → `APPROVED_BY_REVIEWER`) and
creates a new audit event recording the reviewer's identity, action, and
the model's original calibrated probability for comparison. This
invariant is verified directly by a test that asserts the decision field
is bit-identical before and after approval, and was confirmed against a
real approve and a real reject performed over HTTP against a live
PostgreSQL instance.

## Exceptions

Candidates that fall below the LOW threshold (or have no viable candidate
at all) become an `ExceptionRecord` with a **root-cause category**,
evaluated in a fixed priority order so the same conditions always produce
the same category:

1. `NO_CANDIDATE_FOUND` — zero candidates on either side
2. `STRUCTURAL_AMBIGUITY` — plausible as both one-to-many and many-to-one
3. `HIGH_COMPETITION` — five or more competing candidates
4. `INSUFFICIENT_EVIDENCE` — weak reference and weak vendor similarity together
5. `LOW_MATCH_CONFIDENCE` — fallback, but still a measurable statement
   (the actual probability and threshold are included in the reason text)

`GET /exceptions/{id}` returns a deeper, on-demand **root-cause analysis**
(observed evidence, interpretation, contributing factors, investigation
guidance) built by a deterministic root-cause engine
(`backend/app/workflow/exception_intelligence.py`) that refines the
persisted category with an evidence-dimension drill-down (amount / date /
vendor / reference), with precedence between simultaneously-weak
dimensions grounded in the ML model's own feature-importance findings
(amount > reference > vendor > date) rather than arbitrary ordering.
Original, immutable, persisted facts and the derived analysis are kept in
clearly separate response fields.

## Auditability

Every meaningful state change — batch creation, model evaluation, review
creation, human approval/rejection, exception creation, batch completion
— is recorded as one immutable event via `record_event()`
(`backend/app/audit.py`), which only ever `INSERT`s. There is no
`update_event()` or `delete_event()` anywhere in the codebase.

Each event captures: `event_id`, `entity_type`, `entity_id`, `event_type`,
`actor_type` (`SYSTEM` / `MODEL` / `HUMAN`), `actor_id`, `previous_state`,
`new_state`, a JSON `payload`, and a `timestamp`. A `MODEL_EVALUATED` event
carries the raw and calibrated probability, decision, relationship type,
and risk flags; a `REVIEW_APPROVED` event explicitly includes the
original model decision and probability in its payload, as a persisted,
queryable proof that nothing was overwritten.

`GET /audit/{entity_type}/{entity_id}` returns the full ordered history
for a batch, decision, or review. `GET /decisions/{id}/audit` merges
decision-level events with the human-review events that live under a
separate `REVIEW` entity namespace, so a decision's full traceable
history — from `MODEL_EVALUATED` through any human action — is available
from one endpoint. Immutability here is honestly application-level
(a single INSERT-only write function), not oversold as database-enforced
or cryptographic. Full details: [`docs/audit_trail.md`](docs/audit_trail.md).

## Dataset and evaluation

The project trains and evaluates against an internally-generated
synthetic dataset with genuine ground truth, built specifically so that
"no match" is a real, learnable outcome rather than an edge case bolted
on afterward:

| | Count |
|---|---|
| Ground-truth transactions | 600 |
| Ledger records | 586 |
| Settlement records | 607 |
| Unified candidates (V1 + V2) | 10,980 |
| Labeled candidates (post leakage-exclusion) | 3,629 |

**Structural distribution** (of the 600 ground-truth transactions):

| Relationship | Count |
|---|---|
| One-to-one | 481 |
| Batched settlement (many-to-one) | 50 |
| Split settlement (one-to-many) | 36 |
| Ledger-only (pending settlement) | 19 |
| Settlement-only (e.g. fee reversal) | 14 |

The train/val/test split is assigned at the **ground-truth transaction
level, before any corruption is applied**, so that two noisy variants of
the same underlying transaction can never land in different splits —
leakage is structurally impossible rather than something to remember to
check for. A stricter leakage rule is applied again at candidate-labeling
time: both records in a candidate pair must agree on ground-truth split,
or the pair is excluded entirely (this excluded 7,351 of 10,980 unified
candidates — a large, honestly-reported fraction, since structural
candidates freely span the date-windowed pool).

## Model metrics

<!-- BEGIN GENERATED A2 MODEL RESULTS -->
The following results are generated from `reports/benchmarks/model_large_scale.json`. Intervals are the wider of 1,000 anchor-transaction and 1,000 contiguous 14-day date-block bootstrap intervals. Test batches were evaluated once per dataset/backend; override flags were false.

| Dataset | Model | n | Positive | Precision (95% CI) | Recall (95% CI) | F1 (95% CI) | ROC-AUC (95% CI) | PR-AUC (95% CI) | Brier (95% CI) | ECE (95% CI) |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| realistic | v1 (labeled pool, class-imbalanced; fallback n-gram) | 75530 | 4701 | 0.9962 (0.9941–0.9982) | 0.9547 (0.9486–0.9606) | 0.9750 (0.9717–0.9783) | 0.9997 (0.9995–0.9998) | 0.9972 (0.9963–0.9980) | 0.0037 (0.0033–0.0040) | 0.0267 (0.0258–0.0277) |
| realistic | A2 n-gram | 75530 | 4701 | 1.0000 (1.0000–1.0000) | 0.8226 (0.8091–0.8350) | 0.9027 (0.8945–0.9101) | 0.9999 (0.9998–0.9999) | 0.9987 (0.9982–0.9991) | 0.0013 (0.0011–0.0016) | 0.0005 (0.0005–0.0009) |
| realistic | A2 MiniLM | 75530 | 4701 | 1.0000 (1.0000–1.0000) | 0.8243 (0.8128–0.8348) | 0.9037 (0.8968–0.9100) | 0.9999 (0.9998–0.9999) | 0.9986 (0.9981–0.9990) | 0.0013 (0.0011–0.0016) | 0.0005 (0.0004–0.0009) |
| structural_enriched | v1 (labeled pool, class-imbalanced; fallback n-gram) | 86813 | 4496 | 0.9969 (0.9950–0.9986) | 0.9188 (0.9104–0.9266) | 0.9563 (0.9516–0.9606) | 0.9994 (0.9992–0.9996) | 0.9941 (0.9926–0.9954) | 0.0045 (0.0042–0.0049) | 0.0281 (0.0273–0.0290) |
| structural_enriched | A2 n-gram | 86813 | 4496 | 0.9913 (0.9882–0.9943) | 0.9584 (0.9525–0.9645) | 0.9746 (0.9711–0.9781) | 0.9998 (0.9997–0.9998) | 0.9966 (0.9958–0.9974) | 0.0020 (0.0018–0.0023) | 0.0008 (0.0006–0.0011) |
| structural_enriched | A2 MiniLM | 86813 | 4496 | 0.9922 (0.9894–0.9947) | 0.9566 (0.9503–0.9625) | 0.9741 (0.9703–0.9776) | 0.9998 (0.9997–0.9998) | 0.9963 (0.9955–0.9972) | 0.0021 (0.0018–0.0024) | 0.0008 (0.0006–0.0012) |

Per relationship type:

| Dataset | Type | Model | n | Positive | Precision (95% CI) | Recall (95% CI) | F1 (95% CI) | ROC-AUC (95% CI) | PR-AUC (95% CI) | Brier (95% CI) | ECE (95% CI) |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| realistic | 1:1 | v1 n-gram | 9497 | 4261 | 0.9998 (0.9993–1.0000) | 0.9869 (0.9833–0.9904) | 0.9933 (0.9914–0.9951) | 1.0000 (1.0000–1.0000) | 1.0000 (0.9999–1.0000) | 0.0038 (0.0033–0.0044) | 0.0291 (0.0282–0.0303) |
| realistic | 1:1 | A2 n-gram | 9497 | 4261 | 1.0000 (1.0000–1.0000) | 0.8695 (0.8581–0.8805) | 0.9302 (0.9237–0.9365) | 1.0000 (1.0000–1.0000) | 1.0000 (1.0000–1.0000) | 0.0007 (0.0003–0.0011) | 0.0014 (0.0012–0.0020) |
| realistic | 1:1 | A2 MiniLM | 9497 | 4261 | 1.0000 (1.0000–1.0000) | 0.8712 (0.8611–0.8817) | 0.9311 (0.9254–0.9371) | 1.0000 (1.0000–1.0000) | 1.0000 (1.0000–1.0000) | 0.0006 (0.0003–0.0010) | 0.0015 (0.0014–0.0022) |
| realistic | 1:N | v1 n-gram | 35780 | 238 | 0.9112 (0.8587–0.9591) | 0.6471 (0.5905–0.7093) | 0.7568 (0.7106–0.8051) | 0.9992 (0.9989–0.9995) | 0.9097 (0.8794–0.9370) | 0.0034 (0.0028–0.0040) | 0.0242 (0.0231–0.0255) |
| realistic | 1:N | A2 n-gram | 35780 | 238 | 1.0000 (1.0000–1.0000) | 0.2563 (0.2016–0.3102) | 0.4080 (0.3356–0.4735) | 0.9995 (0.9993–0.9997) | 0.9353 (0.9103–0.9563) | 0.0015 (0.0011–0.0018) | 0.0009 (0.0008–0.0015) |
| realistic | 1:N | A2 MiniLM | 35780 | 238 | 1.0000 (1.0000–1.0000) | 0.2563 (0.2016–0.3102) | 0.4080 (0.3356–0.4735) | 0.9995 (0.9992–0.9996) | 0.9336 (0.9092–0.9540) | 0.0015 (0.0012–0.0019) | 0.0009 (0.0008–0.0015) |
| realistic | N:1 | v1 n-gram | 30253 | 202 | 0.9923 (0.9730–1.0000) | 0.6386 (0.5721–0.7050) | 0.7771 (0.7243–0.8239) | 0.9931 (0.9891–0.9963) | 0.8658 (0.8249–0.9048) | 0.0039 (0.0034–0.0045) | 0.0294 (0.0280–0.0309) |
| realistic | N:1 | A2 n-gram | 30253 | 202 | 1.0000 (1.0000–1.0000) | 0.5000 (0.4255–0.5677) | 0.6667 (0.5970–0.7243) | 0.9978 (0.9966–0.9989) | 0.9073 (0.8717–0.9416) | 0.0013 (0.0010–0.0017) | 0.0005 (0.0004–0.0010) |
| realistic | N:1 | A2 MiniLM | 30253 | 202 | 1.0000 (1.0000–1.0000) | 0.5050 (0.4340–0.5729) | 0.6711 (0.6053–0.7285) | 0.9975 (0.9961–0.9986) | 0.9036 (0.8680–0.9386) | 0.0014 (0.0010–0.0018) | 0.0004 (0.0004–0.0009) |
| structural_enriched | 1:1 | v1 n-gram | 8949 | 3715 | 0.9992 (0.9981–1.0000) | 0.9841 (0.9797–0.9881) | 0.9916 (0.9892–0.9938) | 1.0000 (0.9999–1.0000) | 1.0000 (0.9999–1.0000) | 0.0041 (0.0035–0.0048) | 0.0299 (0.0289–0.0312) |
| structural_enriched | 1:1 | A2 n-gram | 8949 | 3715 | 0.9987 (0.9973–0.9997) | 0.9989 (0.9976–0.9997) | 0.9988 (0.9980–0.9995) | 1.0000 (1.0000–1.0000) | 1.0000 (1.0000–1.0000) | 0.0008 (0.0004–0.0013) | 0.0013 (0.0009–0.0020) |
| structural_enriched | 1:1 | A2 MiniLM | 8949 | 3715 | 0.9981 (0.9965–0.9995) | 0.9987 (0.9973–0.9997) | 0.9984 (0.9974–0.9992) | 1.0000 (1.0000–1.0000) | 1.0000 (0.9999–1.0000) | 0.0012 (0.0006–0.0018) | 0.0014 (0.0008–0.0021) |
| structural_enriched | 1:N | v1 n-gram | 45566 | 453 | 0.9676 (0.9420–0.9889) | 0.5938 (0.5473–0.6409) | 0.7360 (0.6975–0.7726) | 0.9991 (0.9988–0.9993) | 0.9321 (0.9138–0.9479) | 0.0038 (0.0034–0.0043) | 0.0244 (0.0237–0.0254) |
| structural_enriched | 1:N | A2 n-gram | 45566 | 453 | 0.9321 (0.9040–0.9597) | 0.7572 (0.7183–0.7982) | 0.8356 (0.8086–0.8642) | 0.9992 (0.9990–0.9994) | 0.9394 (0.9234–0.9556) | 0.0021 (0.0018–0.0025) | 0.0011 (0.0009–0.0016) |
| structural_enriched | 1:N | A2 MiniLM | 45566 | 453 | 0.9441 (0.9190–0.9662) | 0.7461 (0.7060–0.7884) | 0.8335 (0.8045–0.8621) | 0.9991 (0.9989–0.9994) | 0.9335 (0.9156–0.9512) | 0.0022 (0.0019–0.0026) | 0.0012 (0.0010–0.0017) |
| structural_enriched | N:1 | v1 n-gram | 32298 | 328 | 0.9952 (0.9848–1.0000) | 0.6280 (0.5749–0.6801) | 0.7701 (0.7276–0.8078) | 0.9924 (0.9879–0.9957) | 0.8591 (0.8253–0.8908) | 0.0056 (0.0050–0.0062) | 0.0330 (0.0315–0.0348) |
| structural_enriched | N:1 | A2 n-gram | 32298 | 328 | 0.9696 (0.9354–0.9958) | 0.7774 (0.7306–0.8222) | 0.8629 (0.8312–0.8922) | 0.9971 (0.9959–0.9981) | 0.9084 (0.8811–0.9333) | 0.0022 (0.0017–0.0026) | 0.0005 (0.0004–0.0012) |
| structural_enriched | N:1 | A2 MiniLM | 32298 | 328 | 0.9731 (0.9483–0.9923) | 0.7713 (0.7233–0.8133) | 0.8605 (0.8291–0.8885) | 0.9972 (0.9962–0.9982) | 0.9091 (0.8824–0.9335) | 0.0022 (0.0017–0.0026) | 0.0006 (0.0005–0.0013) |

Historical v1 result on the original labeled pool (class-imbalanced), evaluated at probability threshold 0.5:

n=100, positives=77, negatives=23.

| Metric | n | Value (95% CI) |
|---|---:|---:|
| precision | 100 | 1.0000 (1.0000–1.0000) |
| recall | 100 | 0.9610 (0.9091–1.0000) |
| f1 | 100 | 0.9801 (0.9524–1.0000) |
| roc_auc | 100 | 0.9983 (0.9930–1.0000) |
| pr_auc | 100 | 0.9995 (0.9976–1.0000) |
| brier | 100 | 0.0203 (0.0063–0.0386) |
| ece | 100 | 0.0577 (0.0349–0.0853) |

Inference throughput on deterministic candidate subsets with n-gram feature extraction:

| Candidate groups | Feature seconds | Feature sec/10k | A2 n-gram score sec | A2 MiniLM score sec | Peak RSS (MB) |
|---:|---:|---:|---:|---:|---:|
| 5000 | 21.319 | 42.639 | 0.0718 | 0.0063 | 433.2 |
| 20000 | 37.709 | 18.855 | 0.0218 | 0.0230 | 449.1 |
Feature extraction was the measured bottleneck: at 20000 groups it took 37.709 seconds, while the slower model scorer took 0.0230 seconds. Linear extrapolation from that feature rate projects 568.5 seconds to extract features for the realistic 20,000-transaction candidate set (301531 groups); this is a projection, not a full observed-batch run.

The selected calibration was `none` for both datasets. Thresholds and costs come from validation only; the realistic and enriched thresholds differ substantially. The enriched test has lower precision than realistic, and its reported source-record conflict fraction remains nonzero. See the JSON for threshold stability, false-positive counts and exact auto-match precision bounds, conflict counts, three-way policy costs, split balance, fold purge counts, and backend fingerprints.

Regenerate with `python benchmarks/assemble_model_large_scale.py --seed 42` followed by `python benchmarks/render_model_large_scale_readme.py`.
<!-- END GENERATED A2 MODEL RESULTS -->

## Tech stack

**Backend:** Python, FastAPI, SQLAlchemy + Alembic, PostgreSQL 16,
scikit-learn (Logistic Regression baseline, calibration), LightGBM (final
ranking model), RapidFuzz (string similarity), sentence-transformers
(`all-MiniLM-L6-v2`, with a documented deterministic n-gram-hashing
fallback when no network route to Hugging Face is available), pandas /
numpy / pyarrow, Docker.

**Frontend:** Next.js (App Router), TypeScript, Tailwind CSS, Recharts,
hand-built shadcn-style primitives on Radix UI + class-variance-authority
+ tailwind-merge, Vitest + Testing Library for tests.

There is no Celery/Redis task queue in this project — batches are
processed synchronously within the `POST /batches` request.

## Application routes

| Route | Purpose |
|---|---|
| `/` | Batch selector — list of submitted batches |
| `/batches/[batchId]` | Batch dashboard — summary stats, outcome/confidence/root-cause charts, batch-level audit timeline |
| `/batches/[batchId]/decisions` | Full decision table for a batch (filterable/sortable by decision, relationship, risk) |
| `/decisions/[decisionId]` | Confidence card, evidence breakdown, raw record comparison, operational risk, audit timeline |
| `/reviews` | Human review queue, filterable by status (open/approved/rejected/all) |
| `/reviews/[reviewId]` | Review detail — confidence card, evidence, approve/reject actions, review history |
| `/exceptions` | Exception queue, filterable by root-cause category |
| `/exceptions/[exceptionId]` | Exception detail — root-cause analysis, record comparison, operational risk |

## API

FastAPI app: `backend/app/api/main.py`. Interactive Swagger docs are
available at `/docs` once the server is running. Full endpoint-by-endpoint
reference: [`docs/api.md`](docs/api.md).

| Method | Path | Purpose |
|---|---|---|
| GET | `/batches` | List all batches |
| POST | `/batches` | Submit ledger + settlement records; runs the full pipeline synchronously |
| GET | `/batches/{batch_id}` | Batch status and summary |
| GET | `/batches/{batch_id}/decisions` | All reconciliation decisions in a batch |
| GET | `/decisions/{decision_id}` | Full confidence-card payload — probability, decision, risk flags, evidence, raw records |
| GET | `/decisions/{decision_id}/audit` | Decision's full merged audit history, including human-review events |
| GET | `/reviews` | Review queue (filter by `status`, `batch_id`) |
| GET | `/reviews/{review_id}` | Review detail with evidence snapshot |
| POST | `/reviews/{review_id}/approve` | Human approval — preserves the original ML decision |
| POST | `/reviews/{review_id}/reject` | Human rejection — same preservation guarantee |
| GET | `/exceptions` | List exceptions (filter by `category`, `batch_id`) |
| GET | `/exceptions/{exception_id}` | Exception detail with root-cause analysis |
| GET | `/audit/{entity_type}/{entity_id}` | Full ordered audit history for a batch, decision, or review |

## Project structure

```
reconlens/
├── backend/
│   ├── app/
│   │   ├── api/main.py            # the FastAPI app — every route lives here
│   │   ├── pipeline.py            # batch processing: candidates -> features -> model -> workflow
│   │   ├── audit.py               # append-only audit event recording
│   │   ├── db.py                  # SQLAlchemy engine/session (Postgres by default)
│   │   ├── review_actions.py      # approve/reject business logic
│   │   ├── models/                # SQLAlchemy ORM models (batch, decision, review, exception, evidence, ...)
│   │   └── workflow/               # state machines, risk flags, exception root-cause engine
│   ├── alembic/                    # DB migrations
│   └── tests/                      # pytest suite (109 test functions across 6 files)
├── frontend/
│   └── src/
│       ├── app/                    # Next.js App Router pages (see Application routes)
│       ├── components/             # dashboard/, decision/, ui/ (hand-built primitives)
│       └── lib/                    # api-client.ts (sole fetch layer), api-types.ts, use-api.ts
├── ml/
│   ├── data_generation/            # synthetic ledger/settlement + ground-truth generator
│   ├── candidate_generation/       # blocking_v1.py (pairwise), blocking_v2.py (structural)
│   ├── features/                   # normalize, numeric, string_similarity, reference, embeddings,
│   │                                #   structural, group_extractor, validate, quality_report
│   ├── training/                   # baseline + LightGBM training scripts
│   └── evaluation/                 # held-out test evaluation scripts
├── models/                         # trained artifacts (LightGBM, calibrator, logreg baseline)
├── data/
│   ├── raw/                        # ledger.csv, settlement.csv (+ hidden ground truth, eval-only)
│   └── processed/                  # extracted feature parquet/csv files
├── reports/                        # phase3/, phase4/ — JSON evaluation reports backing this README
├── configs/threshold_policy.json   # the selected HIGH/LOW threshold policy
├── docs/                           # deep-dive design docs, one per subsystem (linked throughout this README)
├── docker-compose.yml              # postgres + api services
├── Dockerfile
└── requirements.txt
```

## Setup

### Backend

```bash
# from repo root
pip install -r requirements.txt

# Postgres must be running and reachable at DATABASE_URL
# (defaults to postgresql+psycopg2://postgres:reconlens@localhost:5432/reconlens)
cd backend
alembic upgrade head
uvicorn backend.app.api.main:app --reload
```

The API listens on `http://localhost:8000` by default; Swagger UI is at
`http://localhost:8000/docs`.

### Frontend

```bash
cd frontend
cp .env.local.example .env.local   # NEXT_PUBLIC_API_BASE_URL=http://localhost:8000
npm install
npm run dev
```

The app listens on `http://localhost:3000` by default. CORS is
pre-configured on the backend for this origin.

### Database

The project targets **PostgreSQL 16**. `DATABASE_URL` (env var) controls
the connection string; `backend/app/db.py` defaults to
`postgresql+psycopg2://postgres:reconlens@localhost:5432/reconlens`.
SQLite is available only for isolated test runs via
`RECONLENS_TEST_SQLITE=1` — it is never a silent production fallback.

### Environment variables

| Variable | Where | Default | Purpose |
|---|---|---|---|
| `DATABASE_URL` | backend | `postgresql+psycopg2://postgres:reconlens@localhost:5432/reconlens` | SQLAlchemy connection string |
| `RECONLENS_TEST_SQLITE` | backend | unset | Set to `1` to force an isolated in-memory SQLite backend for tests |
| `NEXT_PUBLIC_API_BASE_URL` | frontend | `http://localhost:8000` | Base URL the frontend calls |

### Model / data requirements

The pipeline loads a pre-trained model bundle from
`models/reconlens_phase4_final.joblib` (LightGBM + sigmoid calibrator +
feature-column order, bundled together) — this file is included in the
repository, so no separate training step is required to run the API.
Retraining from scratch would use the scripts in `ml/training/` and
`scripts/` against `data/processed/unified_features.parquet`.

### Docker

```bash
docker compose up --build
```

This starts PostgreSQL 16 and the API together (`docker-compose.yml`),
running `alembic upgrade head` before starting `uvicorn`. The Dockerfile
also attempts a best-effort pre-cache of the `all-MiniLM-L6-v2`
sentence-transformer model at build time; if that network call isn't
available in a given build environment, it fails silently and the
documented n-gram-hashing fallback embedder takes over at runtime instead
of crashing the build. The frontend is not included in this
`docker-compose.yml` and is run separately via `npm run dev` / `npm run
build`.

## Testing

These commands assume the relevant dependencies are already installed
(`pip install -r requirements.txt` for backend, `npm install` for
frontend) — they are not run as part of preparing this documentation.

```bash
# Backend tests
pytest

# Include tests marked slow (the default excludes them)
pytest -o addopts=

# Frontend tests
cd frontend && npm run test

# Frontend production build
cd frontend && npm run build
```

## Demo flow

**Flow 1 — automated high-confidence match**
`POST /batches` → pipeline runs → a candidate scores above the HIGH
threshold → `AUTO_MATCHED` → evidence persisted → `MODEL_EVALUATED` +
`AUTO_MATCH_CREATED` audit events.

**Flow 2 — human review**
A candidate lands between thresholds → `NEEDS_REVIEW` → a `ReviewTask` is
created → a reviewer approves or rejects it via
`POST /reviews/{id}/approve` or `/reject` → `workflow_state` advances
(e.g. to `APPROVED_BY_REVIEWER`) while the original ML `decision` and
calibrated probability remain untouched → audit event recorded with the
reviewer's identity.

**Flow 3 — exception / no viable match**
A candidate scores below the LOW threshold, or no candidate exists at all
→ `LIKELY_NO_MATCH` → `ExceptionRecord` created with a root-cause category
→ `GET /exceptions/{id}` returns a full root-cause analysis (observed
evidence, interpretation, investigation guidance) → `EXCEPTION_CREATED`
audit event.

All three flows have been verified against a real batch run over live
PostgreSQL, not just unit-tested in isolation (see
[`docs/workflow.md`](docs/workflow.md) for the exact recorded run).

## Known limitations

This is a hackathon MVP, and it is documented as one rather than
oversold:

- **One-to-many (split settlement) recall is measurably worse than
  one-to-one** — 66.7% vs 98.6% on held-out test. This is surfaced via a
  risk flag (`KNOWN_LOW_GENERALIZATION`), not hidden, and not yet fixed
  with a type-aware threshold because too few structural positive
  examples exist to tune one safely.
- **Many-to-one had zero positive examples in validation** — its
  held-out test performance (n=1) is not statistically meaningful, and
  this is flagged operationally via `INSUFFICIENT_VALIDATION_SAMPLE`.
- **Semantic similarity currently runs on a deterministic n-gram-hashing
  fallback**, not real `sentence-transformers` embeddings, in any
  environment without network access to Hugging Face. Every report and
  metadata file tags which backend actually produced its numbers, so
  fallback output is never mistaken for genuine semantic similarity. The
  Dockerfile attempts to pre-bake the real model at build time to close
  this gap in deployment.
- **The dataset is synthetic**, generated with a controlled, documented
  corruption model rather than real bank/processor data. Reported metrics
  describe performance on this synthetic distribution, not a guarantee
  about real-world data with different corruption patterns.
- **Audit-trail immutability is application-level**, enforced by having
  exactly one INSERT-only write function with no corresponding
  update/delete function — it is not database-enforced (e.g. no
  append-only table constraints) or cryptographically verifiable.
- **The threshold policy is uniform across relationship types**, despite
  one-to-many's measurably worse performance, per an explicit project
  decision not to tune a second threshold against too little structural
  data.
- **No authentication or multi-tenancy** — CORS is scoped to local
  development origins only, appropriate for a local demonstration, not a
  deployed multi-tenant service.
- **No task queue** — batches are processed synchronously within the
  request; this is fine at this project's data volumes but would not
  scale to large production batches without introducing an async worker.

This project should be read as a demonstration of a *complete, honestly
evaluated* reconciliation pipeline with real bounded-autonomy and
governance mechanisms — not as a finished, production-hardened financial
system.

## Submission materials

- [`docs/submission.md`](docs/submission.md) — Razorpay Buildathon
  submission writeup (problem, solution, AI usage, architecture,
  results, limitations).
- [`docs/demo_script.md`](docs/demo_script.md) — a 5-minute demo script.
- [`docs/know_your_project.md`](docs/know_your_project.md) — a
  beginner-level walkthrough of the project, grounded in the actual
  implementation.
- [`docs/interview_prep.md`](docs/interview_prep.md) — likely judge/
  interviewer questions with honest, implementation-tied answers.

## Candidate blocking density limit

<!-- BEGIN GENERATED CANDIDATE DENSITY -->
The indexed structural blocker was measured on a fixed 180-day synthetic date span at structural share 0.14, with no candidate caps or drops. The candidate-load crossings below are linearly interpolated between measured points and are host-specific.

**Candidate load stays under 50 per record up to about 20.3245 records per 4-day window on this host** (interpolated; 95% bootstrap CI 20.1395–20.524, n=1000 valid draws). The interpolated mean-load crossing for 200 candidates per record is about 33.61 records/window. 95% bootstrap CI for the 200-candidate crossing: 33.0964–33.6488 (562 valid draws).

| Mean source rows per 4-day window | Mean candidates/record (95% CI, n) | p95 candidates/record (95% CI) | Maximum candidates/record (95% CI) | V2 runtime | Peak working set |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 17.2107 | 26.616309 (25.312425–28.011781, n=1165) | 69.0 (65.0–76.6) | 210 (129.0–210.0) | 0.124225 s | 87.238 MB |
| 25.5219 | 89.031393 (85.877939–92.144078, n=1752) | 236.45 (224.0–256.45) | 425 (397.0–425.0) | 0.600945 s | 101.656 MB |
| 33.6561 | 200.63246 (193.990414–207.143066, n=2329) | 536.2 (494.0–569.61) | 1897 (1183.0–1897.0) | 1.85759 s | 135.176 MB |
| 49.4102 | 603.933962 (592.096176–615.498585, n=3498) | 1318.45 (1267.45–1376.15) | 2827 (2324.0–2827.0) | 7.560519 s | 317.168 MB |
| 65.3862 | 1350.091006 (1330.154909–1371.278094, n=4670) | 2657.1 (2608.0–2724.65) | 8746 (4855.0–8746.0) | 25.290413 s | 784.395 MB |

See the full [density sweep report](reports/benchmarks/density_sweep.json). Regenerate this README block with `python benchmarks/render_candidate_density_readme.py`.
<!-- END GENERATED CANDIDATE DENSITY -->

<!-- BEGIN GENERATED A2 FRESH TEST -->

### Realistic clean test (seed 20261209)

Generated 5,000 ground-truth transactions at 3 records/day; requested structural share 0.14000, realized 0.14460 (723/5,000). Blocking produced 74,842 candidates (4,719 positive, 70,123 negative; positive rate 0.06305). Each model was evaluated once; repeat override: `False`.

Overall metrics use the wider 95% interval from the 1,000-resample anchor-transaction and contiguous 14-day date band bootstraps.

| Model / policy | P (95% CI) | R (95% CI) | F1 (95% CI) | ROC-AUC (95% CI) | PR-AUC (95% CI) | Brier (95% CI) | ECE (95% CI) | Cost / 1,000 source records (95% CI) | Auto FP / exact FDR upper 95% | Conflict rate |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Chosen A2 n-gram (0.3333/0.9000 LOW/HIGH) | 0.99890 (0.99779–0.99978) | 0.95974 (0.95388–0.96517) | 0.97893 (0.97587–0.98179) | 0.99991 (0.99988–0.99994) | 0.99882 (0.99839–0.99917) | 0.00139 (0.00118–0.00163) | 0.00074 (0.00064–0.00112) | 44.47306 (37.04437–52.99376) | 5 / 0.00232 | 0.00129 |
| Frozen v1 (0.5000/0.8500 LOW/HIGH) | 0.99734 (0.99577–0.99869) | 0.95423 (0.94824–0.95996) | 0.97531 (0.97207–0.97832) | 0.99977 (0.99966–0.99985) | 0.99761 (0.99690–0.99830) | 0.00407 (0.00376–0.00442) | 0.02795 (0.02713–0.02893) | 64.28288 (55.17036–74.19027) | 12 / 0.00430 | 0.00357 |
| First-round A2 n-gram (superseded policy) (0.9971/0.9971 LOW/HIGH) | 1.00000 (1.00000–1.00000) | 0.82348 (0.81120–0.83562) | 0.90320 (0.89576–0.91045) | 0.99991 (0.99988–0.99994) | 0.99882 (0.99842–0.99919) | 0.00139 (0.00117–0.00162) | 0.00074 (0.00064–0.00109) | 247.52377 (227.31775–268.91838) | 0 / 0.00077 | 0.00000 |
| First-round A2 MiniLM (superseded policy) (0.9973/0.9973 LOW/HIGH) | 1.00000 (1.00000–1.00000) | 0.82433 (0.81367–0.83539) | 0.90371 (0.89726–0.91031) | 0.99991 (0.99987–0.99994) | 0.99879 (0.99837–0.99914) | 0.00141 (0.00118–0.00167) | 0.00080 (0.00070–0.00116) | 246.33518 (227.90462–263.28744) | 0 / 0.00077 | 0.00000 |

Per-relationship-type metrics (each with its own wider 95% bootstrap interval):

| Model | Type | n / positives | Precision (95% CI) | Recall (95% CI) | F1 (95% CI) | PR-AUC (95% CI) |
|---|---|---:|---:|---:|---:|---:|
| Chosen A2 n-gram | 1:1 | 9,774 / 4,287 | 0.99977 (0.99928–1.00000) | 0.99417 (0.99163–0.99646) | 0.99696 (0.99567–0.99812) | 1.00000 (0.99999–1.00000) |
| Chosen A2 n-gram | 1:N | 37,401 / 255 | 0.97761 (0.95069–1.00000) | 0.51373 (0.44947–0.57896) | 0.67352 (0.61620–0.72730) | 0.91511 (0.88767–0.93928) |
| Chosen A2 n-gram | N:1 | 27,667 / 177 | 0.99270 (0.97419–1.00000) | 0.76836 (0.70107–0.82842) | 0.86624 (0.82311–0.90343) | 0.91533 (0.87869–0.94568) |
| Frozen v1 | 1:1 | 9,774 / 4,287 | 0.99976 (0.99928–1.00000) | 0.98484 (0.98111–0.98836) | 0.99224 (0.99037–0.99402) | 0.99998 (0.99996–0.99999) |
| Frozen v1 | 1:N | 37,401 / 255 | 0.93939 (0.90164–0.97143) | 0.60784 (0.54618–0.67054) | 0.73810 (0.68633–0.78745) | 0.89913 (0.86783–0.92725) |
| Frozen v1 | N:1 | 27,667 / 177 | 0.99213 (0.97391–1.00000) | 0.71186 (0.64535–0.77474) | 0.82895 (0.78159–0.87033) | 0.87353 (0.82870–0.91213) |
| First-round A2 n-gram (superseded policy) | 1:1 | 9,774 / 4,287 | 1.00000 (1.00000–1.00000) | 0.86984 (0.85913–0.88142) | 0.93039 (0.92423–0.93698) | 1.00000 (0.99999–1.00000) |
| First-round A2 n-gram (superseded policy) | 1:N | 37,401 / 255 | 1.00000 (1.00000–1.00000) | 0.23137 (0.17529–0.28786) | 0.37580 (0.29829–0.44704) | 0.91511 (0.88819–0.94001) |
| First-round A2 n-gram (superseded policy) | N:1 | 27,667 / 177 | 1.00000 (1.00000–1.00000) | 0.55367 (0.47783–0.63366) | 0.71273 (0.64667–0.77576) | 0.91533 (0.87970–0.94703) |
| First-round A2 MiniLM (superseded policy) | 1:1 | 9,774 / 4,287 | 1.00000 (1.00000–1.00000) | 0.87054 (0.85970–0.88005) | 0.93079 (0.92456–0.93620) | 1.00000 (0.99999–1.00000) |
| First-round A2 MiniLM (superseded policy) | 1:N | 37,401 / 255 | 1.00000 (1.00000–1.00000) | 0.23137 (0.17759–0.28839) | 0.37580 (0.30162–0.44768) | 0.91662 (0.88960–0.94056) |
| First-round A2 MiniLM (superseded policy) | N:1 | 27,667 / 177 | 1.00000 (1.00000–1.00000) | 0.55932 (0.48634–0.63159) | 0.71739 (0.65441–0.77420) | 0.91257 (0.87579–0.94754) |

The first test batches informed threshold diagnosis and remain in the existing seed-42 reports. This independently generated batch was created only after the validation choice was committed and is the clean test for this policy.


### Structural-Enriched clean test (seed 20261210)

Generated 5,000 ground-truth transactions at 3 records/day; requested structural share 0.26000, realized 0.25960 (1,298/5,000). Blocking produced 87,598 candidates (4,484 positive, 83,114 negative; positive rate 0.05119). Each model was evaluated once; repeat override: `False`.

Overall metrics use the wider 95% interval from the 1,000-resample anchor-transaction and contiguous 14-day date band bootstraps.

| Model / policy | P (95% CI) | R (95% CI) | F1 (95% CI) | ROC-AUC (95% CI) | PR-AUC (95% CI) | Brier (95% CI) | ECE (95% CI) | Cost / 1,000 source records (95% CI) | Auto FP / exact FDR upper 95% | Conflict rate |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Chosen A2 n-gram (0.3333/0.9000 LOW/HIGH) | 0.99856 (0.99714–0.99953) | 0.92707 (0.91859–0.93469) | 0.96149 (0.95694–0.96560) | 0.99971 (0.99963–0.99979) | 0.99602 (0.99502–0.99699) | 0.00194 (0.00165–0.00225) | 0.00051 (0.00043–0.00088) | 71.73785 (61.79886–81.77524) | 6 / 0.00284 | 0.00118 |
| Frozen v1 (0.5000/0.8500 LOW/HIGH) | 0.99663 (0.99456–0.99855) | 0.92306 (0.91381–0.93199) | 0.95843 (0.95356–0.96348) | 0.99932 (0.99903–0.99956) | 0.99348 (0.99192–0.99491) | 0.00455 (0.00402–0.00510) | 0.02779 (0.02651–0.02917) | 92.59988 (80.10234–106.27829) | 14 / 0.00527 | 0.00266 |
| First-round A2 n-gram (superseded policy) (0.6016/0.6016 LOW/HIGH) | 0.99056 (0.98696–0.99365) | 0.95919 (0.95296–0.96520) | 0.97462 (0.97100–0.97800) | 0.99976 (0.99968–0.99982) | 0.99650 (0.99556–0.99734) | 0.00194 (0.00165–0.00225) | 0.00054 (0.00049–0.00102) | 94.37119 (78.11946–111.29699) | 41 / 0.01223 | 0.01073 |
| First-round A2 MiniLM (superseded policy) (0.6032/0.6032 LOW/HIGH) | 0.99146 (0.98853–0.99426) | 0.95785 (0.95190–0.96410) | 0.97436 (0.97078–0.97821) | 0.99974 (0.99965–0.99980) | 0.99616 (0.99515–0.99707) | 0.00201 (0.00171–0.00233) | 0.00061 (0.00051–0.00104) | 92.20626 (75.87089–107.95365) | 37 / 0.01122 | 0.00964 |

Per-relationship-type metrics (each with its own wider 95% bootstrap interval):

| Model | Type | n / positives | Precision (95% CI) | Recall (95% CI) | F1 (95% CI) | PR-AUC (95% CI) |
|---|---|---:|---:|---:|---:|---:|
| Chosen A2 n-gram | 1:1 | 8,688 / 3,710 | 0.99919 (0.99784–1.00000) | 0.99380 (0.99101–0.99642) | 0.99649 (0.99502–0.99791) | 0.99998 (0.99995–1.00000) |
| Chosen A2 n-gram | 1:N | 45,195 / 443 | 0.98755 (0.97233–1.00000) | 0.53725 (0.49107–0.58881) | 0.69591 (0.65548–0.73715) | 0.94374 (0.92762–0.95773) |
| Chosen A2 n-gram | N:1 | 33,715 / 331 | 1.00000 (1.00000–1.00000) | 0.70091 (0.64922–0.74923) | 0.82416 (0.78731–0.85664) | 0.89620 (0.86691–0.92222) |
| Frozen v1 | 1:1 | 8,688 / 3,710 | 0.99836 (0.99635–0.99973) | 0.98383 (0.97922–0.98799) | 0.99104 (0.98847–0.99322) | 0.99990 (0.99982–0.99997) |
| Frozen v1 | 1:N | 45,195 / 443 | 0.97561 (0.95555–0.99288) | 0.63205 (0.58370–0.68124) | 0.76712 (0.72824–0.80273) | 0.92974 (0.91359–0.94635) |
| Frozen v1 | N:1 | 33,715 / 331 | 0.99524 (0.98424–1.00000) | 0.63142 (0.57956–0.68499) | 0.77264 (0.73187–0.81239) | 0.86123 (0.82760–0.89273) |
| First-round A2 n-gram (superseded policy) | 1:1 | 8,688 / 3,710 | 0.99758 (0.99567–0.99894) | 0.99919 (0.99811–1.00000) | 0.99838 (0.99734–0.99921) | 0.99998 (0.99995–1.00000) |
| First-round A2 n-gram (superseded policy) | 1:N | 45,195 / 443 | 0.92077 (0.88825–0.95278) | 0.76072 (0.72071–0.80043) | 0.83313 (0.80252–0.86030) | 0.94262 (0.92649–0.95687) |
| First-round A2 n-gram (superseded policy) | N:1 | 33,715 / 331 | 0.98846 (0.97358–1.00000) | 0.77644 (0.72929–0.82119) | 0.86971 (0.83913–0.89834) | 0.90817 (0.88217–0.93270) |
| First-round A2 MiniLM (superseded policy) | 1:1 | 8,688 / 3,710 | 0.99785 (0.99615–0.99920) | 0.99919 (0.99811–1.00000) | 0.99852 (0.99757–0.99933) | 0.99998 (0.99994–1.00000) |
| First-round A2 MiniLM (superseded policy) | 1:N | 45,195 / 443 | 0.92697 (0.89635–0.95431) | 0.74492 (0.70282–0.78637) | 0.82603 (0.79487–0.85648) | 0.93602 (0.91905–0.95187) |
| First-round A2 MiniLM (superseded policy) | N:1 | 33,715 / 331 | 0.98851 (0.97444–1.00000) | 0.77946 (0.73475–0.82114) | 0.87162 (0.84193–0.89781) | 0.90475 (0.87770–0.92669) |

The first test batches informed threshold diagnosis and remain in the existing seed-42 reports. This independently generated batch was created only after the validation choice was committed and is the clean test for this policy.

<!-- END GENERATED A2 FRESH TEST -->

<!-- BEGIN GENERATED PHASE B BASELINES -->

### Baseline comparison: cost first

Costs are per 1,000 source records with wider 95% bootstrap CIs. F1 is secondary: it counts review-routed matches as misses, so raw LightGBM at 0.50 can score higher F1 while costing more. Full results, per-type metrics, paired comparisons and workload assumptions are in [docs/BASELINES.md](docs/BASELINES.md).

| Dataset | System | Cost / 1,000 records (wider 95% CI) | F1 (wider 95% CI) |
|---|---|---:|---:|
| realistic (seed 20261211) | Exact reference join | 478.8996 [456.1231, 501.6836] | 0.7944 [0.7850, 0.8041] |
| realistic (seed 20261211) | Rule v1 (first weaker design) | 536.7778 [496.0511, 577.3072] | 0.7836 [0.7725, 0.7945] |
| realistic (seed 20261211) | Rule v2 (exact then fuzzy 1:1) | 186.7482 [173.1365, 201.6392] | 0.9190 [0.9125, 0.9248] |
| realistic (seed 20261211) | Logistic regression | 95.6419 [84.8945, 107.7746] | 0.9538 [0.9492, 0.9582] |
| realistic (seed 20261211) | LightGBM at 0.50 | 68.4283 [53.5348, 84.7022] | 0.9861 [0.9835, 0.9888] |
| realistic (seed 20261211) | Chosen A2 | 42.5951 [35.6907, 50.1873] | 0.9799 [0.9770, 0.9829] |
| realistic (seed 20261211) | Frozen v1 | 59.6529 [51.5677, 67.9378] | 0.9755 [0.9721, 0.9786] |
| structural enriched (seed 20261212) | Exact reference join | 506.7628 [481.5875, 531.3456] | 0.7633 [0.7516, 0.7757] |
| structural enriched (seed 20261212) | Rule v1 (first weaker design) | 590.5815 [542.2969, 634.0680] | 0.7666 [0.7552, 0.7790] |
| structural enriched (seed 20261212) | Rule v2 (exact then fuzzy 1:1) | 270.5104 [251.0588, 289.3869] | 0.8773 [0.8693, 0.8848] |
| structural enriched (seed 20261212) | Logistic regression | 166.8477 [152.1325, 182.7451] | 0.9059 [0.8989, 0.9125] |
| structural enriched (seed 20261212) | LightGBM at 0.50 | 100.5035 [82.7130, 120.4536] | 0.9761 [0.9726, 0.9797] |
| structural enriched (seed 20261212) | Chosen A2 | 64.3696 [56.5702, 73.2575] | 0.9655 [0.9615, 0.9694] |
| structural enriched (seed 20261212) | Frozen v1 | 90.4334 [79.1737, 101.4932] | 0.9595 [0.9552, 0.9636] |

<!-- END GENERATED PHASE B BASELINES -->
