# Architecture

```mermaid
flowchart LR
  Web[Next.js] --> Proxy[Same-origin API proxy]
  Proxy --> API[FastAPI]
  API --> Validate[Input and identity checks]
  Validate --> Block[V1 and indexed V2 blocking]
  Block --> Features[Deterministic features]
  Features --> Model[LightGBM and calibration]
  Model --> Policy[Fixed decision policy]
  Policy --> DB[(PostgreSQL)]
  DB --> Review[Human review]
  Review --> DB
```

## Components

The frontend renders paginated records and persisted evidence. The API verifies signed identities and workspace ownership. PostgreSQL stores batches, source records, decisions, evidence, review tasks, exceptions and audit events. Alembic owns schema changes.

Blocking produces one-to-one and bounded grouped candidates. Feature extraction compares amounts, dates, references and vendor text. The active model uses deterministic n-gram embeddings. Its calibration method is `none`, so the calibrator returns raw probabilities clipped to numerical bounds. Fixed thresholds determine the model outcome. Risk flags provide operational context. Confidence is an estimate, not a guarantee.

## Data and isolation

A batch owns source records and decisions. Decisions own evidence, exceptions and review tasks. Audit events carry a batch ID and a monotonically allocated sequence. Workspace IDs scope batch access. A registered demo identity can read the shared showcase and write only its own workspace.

New demo samples and newly seeded showcases use a deterministic, explicitly fictional merchant vocabulary. Existing showcases retain their original synthetic records and audit history. The optional vocabulary leaves historical training and benchmark generation unchanged. The overview snapshot labels its batch scope and separates candidate decisions from unique source-record accounting. Archived Phase 4 sigmoid evaluation is historical and does not describe the active identity calibrator.

Restricted staging disables demo identities. Operators issue expiring signed identities for individual workspaces or a read-only `showcase-v1` viewer. The Next.js server proxy adds a separate staging gate key, and the API requires it for all HTTP routes except liveness. The proxy forwards only the application session cookie. Vercel deployment protection restricts access to the proxy itself. Both services must be configured with the staging lock and key.

Batch writes use transactions and bulk persistence. Workspace and content hashes enforce idempotency. Review resolution uses authenticated identities and transactional state changes. Original ML decisions remain intact after review. PostgreSQL advisory locks coordinate online processing and demo cleanup across instances.

## Trade-offs

Synchronous processing keeps deployment simple and can occupy the single processing slot. Requests are bounded by bytes, records, date density and estimated combination work. Demo candidate counts and storage are additionally capped. Shared results avoid copying the showcase per visitor. Cleanup removes only registered expired demo workspaces. Offline benchmarks retain larger workloads.

Historical MiniLM artifacts and fingerprint checks remain in the repository. Public production uses the validated n-gram artifact. Historical embedding compatibility requires the original matching local weights and environment.

## Persistence and decision policy

The batch table owns workspace and content-hash identity. Source records use a batch-scoped composite key. Decisions reference the batch and retain the ledger and settlement member IDs for one-to-one, one-to-many and many-to-one relationships. Evidence, review tasks and exceptions reference decisions. Audit events reference batches and carry a unique per-batch sequence.

The active policy uses a high threshold of 0.90 and a low threshold of 0.3333. Scores between thresholds require review. Lower scores are routed as likely no match. Model output remains unchanged after approval or rejection. Review resolution locks the review row, advances workflow state and writes the authenticated actor's audit event in the same transaction.

Feature contributions are computed from the fixed, verified LightGBM artifact. The service does use contribution prediction. The security assessment therefore depends on preventing untrusted model loading. See SECURITY.md.
