import { beforeEach, describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import PortfolioPage from "../page";
import { getPortfolioAnalytics } from "@/lib/api-client";

vi.mock("@/lib/api-client", () => ({ getPortfolioAnalytics: vi.fn() }));

describe("PortfolioPage", () => {
  beforeEach(() => vi.mocked(getPortfolioAnalytics).mockResolvedValue({
    total_batches: { completed: 1, processing: 0, failed: 0, total: 1 },
    total_records: { ledger: 4, settlement: 4 },
    financial_volume: { ledger_total_amount: 100, settlement_total_amount: 100,
      matched_amount: 80, review_amount: 10, exception_amount: 10,
      matched_rate: .8, review_rate: .1, exception_rate: .1 },
    open_review_backlog: 1, exception_record_count: 1,
    batch_history: [{ batch_id: "B-1", status: "COMPLETED", created_at: null,
      completed_at: null, ledger_record_count: 4, settlement_record_count: 4,
      total_amount: 100, matched_amount: 80, review_amount: 10, exception_amount: 10,
      matched_rate: .8, review_rate: .1, exception_rate: .1 }],
  }));

  it("loads cross-batch analytics from the portfolio API", async () => {
    render(<PortfolioPage />);
    expect(await screen.findByRole("heading", { name: "Portfolio analytics" })).toBeTruthy();
    expect(await screen.findByText("B-1")).toBeTruthy();
    expect(screen.getByText("Open reviews")).toBeTruthy();
  });
});
