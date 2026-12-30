// ReconLens frontend — API types.
//
// These interfaces are written directly from backend/app/api/main.py's
// actual response construction (_decision_to_dict, _evidence_to_dict, and
// each endpoint's return dict) — not guessed, and not a generic/idealized
// schema. If a backend field is optional or nullable in practice (e.g. a
// decision with no risk flags), the type reflects that.

export interface FinancialSideMetrics {
  total_amount: number;
  matched_amount: number;
  review_amount: number;
  exception_amount: number;
  matched_rate: number;
  review_rate: number;
  exception_rate: number;
}

export interface FinancialSummary {
  ledger: FinancialSideMetrics;
  settlement: FinancialSideMetrics;
}

export interface BatchSummary {
  total_records: number;
  candidates_generated: number;
  high_confidence_matches: number;
  needs_review: number;
  likely_no_match: number;
  exceptions: number;
  structural_matches: number;
  one_to_many_matches: number;
  many_to_one_matches: number;
  risk_flagged_decisions: number;
  failed_candidates: number;
  processing_time_seconds: number;
  financials?: FinancialSummary;
}

export type BatchStatus = "CREATED" | "PROCESSING" | "COMPLETED" | "FAILED";

export interface BatchListItem {
  batch_id: string;
  status: BatchStatus;
  n_ledger_records: number;
  n_settlement_records: number;
  created_at: string;
  summary: BatchSummary | null;
  read_only?: boolean;
}

export interface BatchDetail {
  batch_id: string;
  status: BatchStatus;
  summary: BatchSummary | null;
  created_at: string;
  completed_at: string | null;
  failure_reason: string | null;
  read_only?: boolean;
  n_ledger_records?: number;
  n_settlement_records?: number;
  reconciled_source_records?: { ledger: number; settlement: number } | null;
}

export interface PageInfo { total: number; limit: number; offset: number }
export interface PageOptions { limit?: number; offset?: number; search?: string }
export interface TransactionItem { id: string; type: string; data: SourceRecordData }

export type RelationshipType = "one_to_one" | "one_to_many" | "many_to_one";

export type DecisionLabel = "HIGH_CONFIDENCE_MATCH" | "NEEDS_REVIEW" | "LIKELY_NO_MATCH";

export type DecisionWorkflowState =
  | "PENDING"
  | "PROCESSING"
  | "AUTO_MATCHED"
  | "NEEDS_REVIEW"
  | "APPROVED_BY_REVIEWER"
  | "REJECTED_BY_REVIEWER"
  | "LIKELY_NO_MATCH"
  | "EXCEPTION"
  | "FAILED";

export interface Decision {
  decision_id: string;
  batch_id: string;
  ledger_record_ids: string[];
  settlement_record_ids: string[];
  relationship_type: RelationshipType;
  model_name: string;
  model_version: string;
  probability: { raw: number; calibrated: number };
  thresholds: { high: number; low: number };
  decision: DecisionLabel;
  workflow_state: DecisionWorkflowState;
  risk_flags: string[];
  created_at: string;
}

export interface EvidenceItem {
  feature: string;
  value: number;
  direction: "supports_match" | "weakens_match" | "creates_ambiguity";
  strength: "strong" | "moderate" | "weak";
}

// Raw source record content — shape matches SourceRecord.raw_data exactly
// (vendor_name/amount/txn_date/reference_id/description), so a field is
// only shown in the UI if the backend actually stored it.
export interface SourceRecordData {
  vendor_name?: string;
  amount?: number;
  txn_date?: string;
  reference_id?: string;
  description?: string;
  [key: string]: unknown;
}

export interface DecisionDetail extends Decision {
  review?: { review_id: string; status: ReviewStatus } | null;
  evidence: EvidenceItem[];
  ledger_records: (SourceRecordData | null)[];
  settlement_records: (SourceRecordData | null)[];
  // Full feature vector, recomputed server-side from persisted source
  // records via the same extraction function the ML pipeline uses (see
  // backend/app/api/main.py get_decision) — null if recomputation failed
  // for any reason (e.g. a source record was deleted), never fabricated.
  all_features: Record<string, number> | null;
  // Real explanation strings, sourced server-side from
  // backend/app/workflow/risk.py's risk_explanation() — one entry per flag
  // in risk_flags, never fabricated in the frontend.
  risk_flag_explanations: Record<string, string>;
}

export type ReviewStatus = "OPEN" | "IN_REVIEW" | "APPROVED" | "REJECTED";

export interface ReviewListItem {
  read_only?: boolean;
  review_id: string;
  decision_id: string;
  status: ReviewStatus;
  relationship_type: RelationshipType;
  calibrated_probability: number;
  risk_flags: string[];
  created_at: string;
  // Joined through the decision — batch context and structural groups,
  // so the queue never has to flatten a one-to-many/many-to-one case.
  batch_id: string | null;
  ledger_record_ids: string[] | null;
  settlement_record_ids: string[] | null;
  original_ml_decision: DecisionLabel | null;
}

export interface ReviewDetail extends ReviewListItem {
  read_only?: boolean;
  evidence_snapshot: { feature: string; value: number; contribution: number }[] | null;
  assigned_reviewer: string | null;
  resolved_at: string | null;
}

export interface ExceptionListItem {
  exception_id: string;
  decision_id: string;
  category: string;
  reason: string;
  created_at: string;
  relationship_type: RelationshipType | null;
  calibrated_probability: number | null;
  ledger_record_ids: string[] | null;
  settlement_record_ids: string[] | null;
  risk_flags: string[] | null;
  primary_root_cause: string | null;
}

export interface RootCauseAnalysis {
  primary_root_cause: string;
  observed: string[];
  interpretation: string[];
  contributing_factors: string[];
  investigation_guidance: string;
  taxonomy_version: string;
}

export interface ExceptionDetail {
  exception_id: string;
  decision_id: string;
  batch_id: string | null;
  original_category: string;
  original_reason: string;
  created_at: string;
  relationship_type: RelationshipType | null;
  calibrated_probability: number | null;
  workflow_state: DecisionWorkflowState | null;
  risk_flags: string[] | null;
  ledger_record_ids: string[] | null;
  settlement_record_ids: string[] | null;
  root_cause_analysis: RootCauseAnalysis;
}

export interface AuditEventItem {
  event_id: string;
  event_type: string;
  actor_type: "SYSTEM" | "MODEL" | "HUMAN";
  actor_id: string | null;
  previous_state: string | null;
  new_state: string | null;
  payload: Record<string, unknown> | null;
  timestamp: string;
}

// ---------------- upload & validation ----------------

export interface CsvValidationErrorDetail {
  file: "ledger" | "settlement" | string;
  row?: number;
  field?: string;
  message: string;
}

export interface CsvValidationResponseError {
  message: string;
  errors: CsvValidationErrorDetail[];
}

export interface BatchCreateResponse {
  batch_id: string;
  status: BatchStatus;
  summary: BatchSummary | null;
}

// ---------------- model evaluation ----------------

export interface FeatureImportanceItem {
  feature: string;
  importance_gain: number;
  split_count?: number;
}

export interface ModelThresholdPolicy {
  low_threshold: number;
  high_threshold: number;
  fp_cost: number;
  fn_cost: number;
  review_cost: number;
}

export interface ModelInfo {
  name: string;
  model_type: string;
  version: string;
  features_count: number;
  bundle_file: string;
  threshold_policy: ModelThresholdPolicy;
  top_features: FeatureImportanceItem[];
}

export interface DatasetRelationshipDetail {
  total: number;
  positive: number;
  negative: number;
}

export interface DatasetInfo {
  name: string;
  split: string;
  sample_count: number;
  positive_count: number;
  negative_count: number;
  positive_rate: number;
  by_relationship_type: Record<string, DatasetRelationshipDetail>;
  training_samples: number;
  validation_samples: number;
}

export interface EvaluationMetrics {
  accuracy: number;
  precision: number;
  recall: number;
  f1: number;
  roc_auc: number;
  pr_auc: number;
}

export interface ConfusionMatrixData {
  true_positive: number;
  true_negative: number;
  false_positive: number;
  false_negative: number;
  total: number;
}

export interface ClassMetricDetail {
  n: number;
  positive: number;
  precision: number;
  recall: number;
}

export interface RoutingPolicyResults {
  n_auto_match: number;
  n_review: number;
  n_no_match: number;
  auto_match_precision: number;
  auto_match_recall: number;
  review_positive_rate: number;
  likely_no_match_error_rate: number;
}

export interface CalibrationReliabilityBin {
  bin: string;
  n: number;
  mean_predicted: number | null;
  observed_rate: number | null;
}

export interface CalibrationInfo {
  method: string;
  val_fit_samples: number;
  val_eval_samples: number;
  brier_score_before: number;
  brier_score_after: number;
  brier_improved: boolean;
  notes: string;
  methodology_note?: string;
  reliability_before: CalibrationReliabilityBin[];
  reliability_after: CalibrationReliabilityBin[];
}

export interface ModelEvaluationResponse {
  model: ModelInfo;
  dataset: DatasetInfo;
  metrics: EvaluationMetrics;
  confusion_matrix: ConfusionMatrixData;
  class_metrics: Record<string, ClassMetricDetail>;
  routing_policy_results?: RoutingPolicyResults;
  calibration: CalibrationInfo;
  notes: string[];
  benchmark_summary?: {
    report: string;
    a2_report: string;
    historical_v1_label: string;
    test_protocol: string;
    bootstrap_resamples: number;
    headline_ci: string;
    a2_thresholds: { low: number; high: number };
    caveats: string[];
    datasets: Record<string, {
      seed: number;
      candidate_groups: number;
      source_records: number;
      positives: number;
      positive_rate: number;
      chosen_a2: BenchmarkSystemSummary;
      frozen_v1: BenchmarkSystemSummary;
    }>;
  };
}

export interface BenchmarkSystemSummary {
  n_candidates: number;
  positives: number;
  negatives: number;
  precision: number;
  recall: number;
  f1: number;
  ci95: Record<string, { headline_wider: number[] }>;
  cost_per_1000_source_records: number;
  cost_ci95: number[];
  auto_match_precision: number;
  false_positives_auto: number;
  auto_match_fdr_upper_95_one_sided_clopper_pearson: number;
  review_rate: number;
  policy_outcomes: { HIGH: number; REVIEW: number; NO_MATCH: number };
  per_relationship_type: Record<string, {
    n_candidates: number;
    positives: number;
    recall: number;
    recall_ci95: number[];
    precision: number;
    f1: number;
  }>;
}

// ---------------- demo datasets ----------------

export interface DemoDatasetItem {
  id: string;
  name: string;
  description: string;
  ledger_record_count: number;
  settlement_record_count: number;
  tags: string[];
}

export interface DemoDatasetsResponse {
  datasets: DemoDatasetItem[];
}

// ---------------- close package & export ----------------

export interface ReconciliationStatementFinancials {
  total_amount: number;
  matched_amount: number;
  review_amount: number;
  exception_amount: number;
  matched_rate: number;
  review_rate: number;
  exception_rate: number;
}

export interface ReconciliationStatementInvariants {
  ledger_amount_conservation: boolean;
  settlement_amount_conservation: boolean;
  ledger_rate_unity: boolean;
  settlement_rate_unity: boolean;
  all_invariants_hold: boolean;
}

export interface ReconciliationStatementSummary {
  high_confidence_matches: number;
  needs_review: number;
  exceptions: number;
  structural_matches: number;
}

export interface ReconciliationStatementResponse {
  batch_id: string;
  status: BatchStatus;
  created_at: string | null;
  completed_at: string | null;
  ledger_record_count: number;
  settlement_record_count: number;
  ledger: ReconciliationStatementFinancials;
  settlement: ReconciliationStatementFinancials;
  invariants: ReconciliationStatementInvariants;
  summary: ReconciliationStatementSummary;
}

export interface PortfolioAnalyticsResponse {
  total_batches: { completed: number; processing: number; failed: number; total: number };
  total_records: { ledger: number; settlement: number };
  financial_volume: {
    ledger_total_amount: number; settlement_total_amount: number;
    matched_amount: number; review_amount: number; exception_amount: number;
    matched_rate: number; review_rate: number; exception_rate: number;
  };
  open_review_backlog: number;
  exception_record_count: number;
  batch_history: Array<{
    batch_id: string; status: string | null; created_at: string | null;
    completed_at: string | null; ledger_record_count: number;
    settlement_record_count: number; total_amount: number;
    matched_amount: number; review_amount: number; exception_amount: number;
    matched_rate: number; review_rate: number; exception_rate: number;
  }>;
}
