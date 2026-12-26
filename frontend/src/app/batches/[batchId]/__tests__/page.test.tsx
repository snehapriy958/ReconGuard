import { Suspense } from "react";
import { act, render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import BatchDashboard from "../page";
import { getBatch, getAuditTrail, getBatchInsights } from "@/lib/api-client";

vi.mock("@/lib/api-client", () => ({ getBatch: vi.fn(), getAuditTrail: vi.fn(), getBatchInsights: vi.fn() }));

async function renderPage() {
  await act(async () => {
    render(<Suspense fallback={null}><BatchDashboard params={Promise.resolve({ batchId: "b1" })} /></Suspense>);
  });
}

describe("Batch dashboard", () => {
  beforeEach(() => vi.resetAllMocks());

  it("shows a loading state while the batch is pending", async () => {
    vi.mocked(getBatch).mockReturnValue(new Promise(() => {}));
    vi.mocked(getAuditTrail).mockReturnValue(new Promise(() => {}));
    vi.mocked(getBatchInsights).mockReturnValue(new Promise(() => {}));
    await renderPage();
    expect(await screen.findByText("Loading batch…")).toBeInTheDocument();
  });

  it("surfaces a failed batch request", async () => {
    vi.mocked(getBatch).mockRejectedValue(new Error("Batch unavailable"));
    vi.mocked(getAuditTrail).mockResolvedValue({ entity_type: "BATCH", entity_id: "b1", events: [] });
    vi.mocked(getBatchInsights).mockRejectedValue(new Error("Insights unavailable"));
    await renderPage();
    expect(await screen.findByText("Batch unavailable")).toBeInTheDocument();
  });

  it("keeps the summary visible when insights fail", async () => {
    vi.mocked(getBatch).mockResolvedValue({ batch_id: "b1", status: "PROCESSING", created_at: "2026-01-01",
      completed_at: null, failure_reason: null, summary: null });
    vi.mocked(getAuditTrail).mockResolvedValue({ entity_type: "BATCH", entity_id: "b1", events: [] });
    vi.mocked(getBatchInsights).mockRejectedValue(new Error("Insights unavailable"));
    await renderPage();
    expect(await screen.findByText("This batch is still processing — refresh to check progress.")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Source transactions" })).toBeInTheDocument();
  });

  it("renders summary and bounded aggregate insights with navigation to records", async () => {
    vi.mocked(getBatch).mockResolvedValue({ batch_id: "b1", status: "COMPLETED", created_at: "2026-01-01",
      completed_at: null, failure_reason: null, summary: { total_records: 10, candidates_generated: 4,
      high_confidence_matches: 2, needs_review: 1, likely_no_match: 1, exceptions: 1, structural_matches: 0,
      one_to_many_matches: 0, many_to_one_matches: 0, risk_flagged_decisions: 0, failed_candidates: 0, processing_time_seconds: 1 } });
    vi.mocked(getAuditTrail).mockResolvedValue({ entity_type: "BATCH", entity_id: "b1", events: [] });
    vi.mocked(getBatchInsights).mockResolvedValue({ confidence_buckets: [{ bucket: 8, count: 4 }],
      thresholds: { low: .2, high: .9 }, exception_categories: [{ category: "LOW_MATCH_CONFIDENCE", count: 1 }] });
    await renderPage();
    expect(await screen.findByText("Reconciliation outcomes")).toBeInTheDocument();
    expect(await screen.findByText("Confidence distribution")).toBeInTheDocument();
    expect(screen.getByText("LOW MATCH CONFIDENCE")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Source transactions" })).toHaveAttribute("href", "/batches/b1/transactions");
    expect(getBatchInsights).toHaveBeenCalledWith("b1");
  });
});
