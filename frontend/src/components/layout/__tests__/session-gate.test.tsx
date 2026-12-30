import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, fireEvent, waitFor } from "@testing-library/react";
import { SessionGate } from "../session-gate";
import { getSession, startDemo, loginWithToken } from "@/lib/api-client";

vi.mock("@/lib/api-client", () => ({
  getSession: vi.fn(), startDemo: vi.fn(), loginWithToken: vi.fn(),
}));

describe("SessionGate", () => {
  beforeEach(() => vi.resetAllMocks());

  it("starts an isolated demo with one click", async () => {
    vi.mocked(getSession).mockResolvedValueOnce({ authenticated: false, demo_enabled: true })
      .mockResolvedValueOnce({ authenticated: true, demo_enabled: true });
    vi.mocked(startDemo).mockResolvedValue({ authenticated: true });
    render(<SessionGate>Workspace</SessionGate>);
    fireEvent.click(await screen.findByRole("button", { name: "Start new demo session" }));
    await screen.findByText("Workspace");
    expect(startDemo).toHaveBeenCalledOnce();
    expect(loginWithToken).not.toHaveBeenCalled();
  });

  it("supports token login when demos are disabled", async () => {
    vi.mocked(getSession).mockResolvedValueOnce({ authenticated: false, demo_enabled: false })
      .mockResolvedValueOnce({ authenticated: true, demo_enabled: false });
    vi.mocked(loginWithToken).mockResolvedValue({ authenticated: true });
    render(<SessionGate>Workspace</SessionGate>);
    const input = await screen.findByLabelText("Access token");
    expect(screen.queryByText("Start new demo session")).not.toBeInTheDocument();
    fireEvent.change(input, { target: { value: "signed-token" } });
    fireEvent.click(screen.getByRole("button", { name: "Sign in" }));
    await waitFor(() => expect(loginWithToken).toHaveBeenCalledWith("signed-token"));
    await screen.findByText("Workspace");
  });
});
