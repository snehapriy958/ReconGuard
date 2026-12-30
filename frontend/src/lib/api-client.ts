// ReconLens frontend — API client.
//
// This is the ONLY module that calls fetch() directly. Every component
// imports typed functions from here rather than constructing requests
// itself, per Phase 6.1's explicit requirement ("do not scatter raw fetch
// calls throughout components").

import type {
  BatchListItem,
  BatchDetail,
  BatchCreateResponse,
  Decision,
  DecisionDetail,
  ReviewListItem,
  ReviewDetail,
  ExceptionListItem,
  ExceptionDetail,
  AuditEventItem,
  ModelEvaluationResponse,
  DemoDatasetsResponse,
  ReconciliationStatementResponse,
  PortfolioAnalyticsResponse,
  PageInfo, PageOptions, TransactionItem,
} from "./api-types";

const API_BASE_URL =
  process.env.NEXT_PUBLIC_API_BASE_URL ?? (process.env.NODE_ENV === "production" ? "/api/backend" : "http://localhost:8000");

export class ApiError extends Error {
  status: number;
  detail?: unknown;
  constructor(message: string, status: number, detail?: unknown) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.detail = detail;
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const isFormData = typeof FormData !== "undefined" && init?.body instanceof FormData;
  const defaultHeaders: Record<string, string> = isFormData
    ? {}
    : { "Content-Type": "application/json" };

  let res: Response;
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), init?.method === "POST" ? 120000 : 90000);
  try {
    res = await fetch(`${API_BASE_URL}${path}`, {
      ...init,
      credentials: "include",
      signal: controller.signal,
      headers: {
        ...defaultHeaders,
        ...(init?.headers as Record<string, string>),
      },
    });
  } catch {
    // Network-level failure (backend unreachable) — distinguished from an
    // HTTP error status so the UI can show "can't reach the backend"
    // rather than a generic error.
    throw new ApiError(
      controller.signal.aborted ? "The request timed out. Check your batches before retrying a submission." :
        `Could not reach the ReconGuard API at ${API_BASE_URL}. Is the backend running?`,
      0
    );
  } finally {
    clearTimeout(timer);
  }

  if (!res.ok) {
    if (res.status === 401 && typeof window !== "undefined") {
      window.dispatchEvent(new Event("reconguard-session-expired"));
    }
    let detailText = res.statusText;
    let detailPayload: unknown = undefined;
    try {
      const body = await res.json();
      detailPayload = body.detail;
      if (typeof body.detail === "string") {
        detailText = body.detail;
      } else if (body.detail?.message) {
        detailText = body.detail.message;
      } else if (body.detail) {
        detailText = JSON.stringify(body.detail);
      }
    } catch {
      // body wasn't JSON — fall back to statusText, already set
    }
    throw new ApiError(detailText, res.status, detailPayload);
  }

  return res.json() as Promise<T>;
}

function queryString(options?: object): string {
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(options ?? {})) {
    if (value !== undefined && value !== null && value !== "") params.set(key, String(value));
  }
  return params.size ? `?${params}` : "";
}

export function getSession(): Promise<{ authenticated: boolean; demo_enabled: boolean }> {
  return request("/auth/session");
}

export function startDemo(): Promise<{ authenticated: boolean }> {
  return request("/auth/demo", { method: "POST" });
}

export function loginWithToken(token: string): Promise<{ authenticated: boolean }> {
  return request("/auth/login", { method: "POST", headers: { Authorization: `Bearer ${token}` } });
}

export function logout(): Promise<{ authenticated: boolean }> {
  return request("/auth/logout", { method: "POST" });
}

// ---------------- batches ----------------

export function listBatches(): Promise<{ batches: BatchListItem[] }> {
  return request("/batches");
}

export function getBatch(batchId: string): Promise<BatchDetail> {
  return request(`/batches/${batchId}`);
}

export function getBatchDecisions(
  batchId: string, options?: PageOptions & { decision?: string; relationship?: string; risk?: "flagged" | "none" }
): Promise<{ batch_id: string; decisions: Decision[]; page?: PageInfo }> {
  return request(`/batches/${batchId}/decisions${queryString(options)}`);
}

export function getBatchTransactions(batchId: string, options?: PageOptions & { record_type?: string }):
  Promise<{ transactions: TransactionItem[]; page: PageInfo }> {
  return request(`/batches/${batchId}/transactions${queryString(options)}`);
}

export function getBatchAudit(batchId: string, options?: PageOptions & { event_type?: string }):
  Promise<{ events: AuditEventItem[]; page: PageInfo }> {
  return request(`/batches/${batchId}/audit${queryString(options)}`);
}

export interface BatchInsights {
  confidence_buckets: { bucket: number; count: number }[];
  thresholds: { low: number | null; high: number | null };
  exception_categories: { category: string; count: number }[];
}
export function getBatchInsights(batchId: string): Promise<BatchInsights> {
  return request(`/batches/${batchId}/insights`);
}

export function uploadBatch(
  ledgerFile: File,
  settlementFile: File
): Promise<BatchCreateResponse> {
  const formData = new FormData();
  formData.append("ledger_file", ledgerFile);
  formData.append("settlement_file", settlementFile);

  return request<BatchCreateResponse>("/batches/upload", {
    method: "POST",
    body: formData,
  });
}

// ---------------- decisions ----------------

export function getDecision(decisionId: string): Promise<DecisionDetail> {
  return request(`/decisions/${decisionId}`);
}

// ---------------- reviews ----------------

export function listReviews(
  status?: string,
  batchId?: string, options?: PageOptions
): Promise<{ reviews: ReviewListItem[]; page?: PageInfo }> {
  const params = new URLSearchParams();
  if (status) params.set("status", status);
  if (batchId) params.set("batch_id", batchId);
  if (options) for (const [key, value] of Object.entries(options)) if (value !== undefined) params.set(key, String(value));
  const qs = params.toString();
  return request(`/reviews${qs ? `?${qs}` : ""}`);
}

export function getReview(reviewId: string): Promise<ReviewDetail> {
  return request(`/reviews/${reviewId}`);
}

export function approveReview(
  reviewId: string,
  comment?: string
): Promise<{ review_id: string; status: string }> {
  return request(`/reviews/${reviewId}/approve`, {
    method: "POST",
    body: JSON.stringify({ comment }),
  });
}

export function rejectReview(
  reviewId: string,
  comment?: string
): Promise<{ review_id: string; status: string }> {
  return request(`/reviews/${reviewId}/reject`, {
    method: "POST",
    body: JSON.stringify({ comment }),
  });
}

// ---------------- exceptions ----------------

export function listExceptions(
  category?: string,
  batchId?: string, options?: PageOptions
): Promise<{ exceptions: ExceptionListItem[]; page?: PageInfo }> {
  const params = new URLSearchParams();
  if (category) params.set("category", category);
  if (batchId) params.set("batch_id", batchId);
  if (options) for (const [key, value] of Object.entries(options)) if (value !== undefined) params.set(key, String(value));
  const qs = params.toString();
  return request(`/exceptions${qs ? `?${qs}` : ""}`);
}

export function getException(exceptionId: string): Promise<ExceptionDetail> {
  return request(`/exceptions/${exceptionId}`);
}

// ---------------- audit ----------------

export function getDecisionAudit(
  decisionId: string, offset = 0
): Promise<{ decision_id: string; events: AuditEventItem[]; page?: PageInfo }> {
  return request(`/decisions/${decisionId}/audit?limit=50&offset=${offset}`);
}

export function getAuditTrail(
  entityType: string,
  entityId: string
): Promise<{ entity_type: string; entity_id: string; events: AuditEventItem[] }> {
  return request(`/audit/${entityType}/${entityId}`);
}

// ---------------- model evaluation ----------------

export function getModelEvaluation(): Promise<ModelEvaluationResponse> {
  return request("/model/evaluation");
}

// ---------------- demo datasets ----------------

export function getDemoDatasets(): Promise<DemoDatasetsResponse> {
  return request("/demo-datasets");
}

export function processDemoDataset(
  datasetId: string
): Promise<BatchCreateResponse> {
  return request(`/demo-datasets/${encodeURIComponent(datasetId)}/process`, {
    method: "POST",
  });
}

export function getDemoDatasetFileUrl(
  datasetId: string,
  fileType: "ledger" | "settlement"
): string {
  return `${API_BASE_URL}/demo-datasets/${encodeURIComponent(datasetId)}/files/${fileType}`;
}

// ---------------- exports & close package ----------------

export function getBatchExportUrl(
  batchId: string,
  type: "matched" | "exceptions"
): string {
  return `${API_BASE_URL}/batches/${encodeURIComponent(batchId)}/export/${type}`;
}

export function getReconciliationStatement(
  batchId: string
): Promise<ReconciliationStatementResponse> {
  return request(`/batches/${encodeURIComponent(batchId)}/export/statement`);
}

export function getPortfolioAnalytics(): Promise<PortfolioAnalyticsResponse> {
  return request("/analytics/portfolio");
}
