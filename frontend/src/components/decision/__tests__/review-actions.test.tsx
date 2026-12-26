import { describe, it, expect, vi, afterEach } from "vitest";
import { render, screen, fireEvent, waitFor } from "@testing-library/react";
import { ReviewActions } from "../review-actions";
import { ApiError, approveReview, rejectReview } from "@/lib/api-client";

vi.mock("@/lib/api-client", async () => {
  const actual = await vi.importActual<typeof import("@/lib/api-client")>("@/lib/api-client");
  return { ...actual, approveReview: vi.fn(), rejectReview: vi.fn() };
});

describe("ReviewActions", () => {
  afterEach(() => vi.clearAllMocks());

  it("hides actions for resolved reviews", () => {
    render(<ReviewActions reviewId="REV-1" status="APPROVED" onResolved={vi.fn()} />);
    expect(screen.getByText(/already approved/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Approve" })).not.toBeInTheDocument();
  });

  it.each(["Approve", "Reject"] as const)("uses the authenticated identity for %s", async (action) => {
    const fn = action === "Approve" ? approveReview : rejectReview;
    vi.mocked(fn).mockResolvedValue({ review_id: "REV-1", status: action.toUpperCase() });
    const resolved = vi.fn();
    render(<ReviewActions reviewId="REV-1" status="OPEN" onResolved={resolved} />);
    expect(screen.queryByLabelText(/reviewer name/i)).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: action }));
    await waitFor(() => expect(fn).toHaveBeenCalledWith("REV-1"));
    await waitFor(() => expect(resolved).toHaveBeenCalled());
  });

  it("disables actions while submitting", async () => {
    let finish!: (value: { review_id: string; status: string }) => void;
    vi.mocked(approveReview).mockReturnValue(new Promise((resolve) => { finish = resolve; }));
    render(<ReviewActions reviewId="REV-1" status="OPEN" onResolved={vi.fn()} />);
    fireEvent.click(screen.getByRole("button", { name: "Approve" }));
    expect(screen.getByRole("button", { name: "Reject" })).toBeDisabled();
    finish({ review_id: "REV-1", status: "APPROVED" });
    await waitFor(() => expect(screen.getByRole("button", { name: "Reject" })).toBeEnabled());
  });

  it("reports conflicts and refreshes", async () => {
    vi.mocked(approveReview).mockRejectedValue(new ApiError("already resolved", 409));
    const resolved = vi.fn();
    render(<ReviewActions reviewId="REV-1" status="OPEN" onResolved={resolved} />);
    fireEvent.click(screen.getByRole("button", { name: "Approve" }));
    await waitFor(() => expect(screen.getByText(/already resolved/)).toBeInTheDocument());
    expect(resolved).toHaveBeenCalled();
  });

  it.each([[404, /no longer exists/], [0, /Could not reach/]] as const)(
    "reports status %i", async (status, message) => {
      vi.mocked(approveReview).mockRejectedValue(new ApiError("Could not reach API", status));
      render(<ReviewActions reviewId="REV-1" status="OPEN" onResolved={vi.fn()} />);
      fireEvent.click(screen.getByRole("button", { name: "Approve" }));
      await waitFor(() => expect(screen.getByText(message)).toBeInTheDocument());
    }
  );
});
