import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import BatchDecisionsPage from "../page";
import { getBatchDecisions } from "@/lib/api-client";

vi.mock("@/lib/api-client", () => ({ getBatchDecisions: vi.fn() }));

describe("batch decision filters", () => {
  it("requests filters over the full batch and resets the page offset", async () => {
    vi.mocked(getBatchDecisions).mockImplementation(async (_batch, options) => ({
      batch_id: "b1", decisions: [], page: { total: 100, limit: 50, offset: options?.offset ?? 0 },
    }));
    await act(async () => { render(<BatchDecisionsPage params={Promise.resolve({ batchId: "b1" })} />); });
    fireEvent.click((await screen.findAllByRole("button", { name: "Next" }))[0]);
    await waitFor(() => expect(getBatchDecisions).toHaveBeenLastCalledWith("b1", expect.objectContaining({ offset: 50 })));
    fireEvent.change(screen.getByLabelText("Outcome"), { target: { value: "NEEDS_REVIEW" } });
    await waitFor(() => expect(getBatchDecisions).toHaveBeenLastCalledWith("b1", expect.objectContaining({ offset: 0, decision: "NEEDS_REVIEW" })));
    fireEvent.click(await screen.findByRole("button", { name: "Risk Flagged" }));
    await waitFor(() => expect(getBatchDecisions).toHaveBeenLastCalledWith("b1", expect.objectContaining({ offset: 0, decision: "NEEDS_REVIEW", risk: "flagged" })));
  });
});
