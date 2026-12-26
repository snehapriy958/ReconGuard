import { afterEach, describe, expect, it, vi } from "vitest";
import type { NextRequest } from "next/server";
import { GET } from "../../app/api/backend/[...path]/route";

const request = {
  headers: new Headers({ "x-reconguard-staging-key": "untrusted", cookie: "vercel_auth=private; rg_session=app-token" }),
  cookies: { get: (name: string) => name === "rg_session" ? { value: "app-token" } : undefined },
  method: "GET",
  body: null,
  nextUrl: new URL("https://staging.example/api/backend/batches"),
} as unknown as NextRequest;
const context = { params: Promise.resolve({ path: ["batches"] }) };

afterEach(() => {
  vi.unstubAllEnvs();
  vi.unstubAllGlobals();
});

describe("staging proxy", () => {
  it("fails closed when the staging secret is missing", async () => {
    vi.stubEnv("RECONGUARD_API_INTERNAL_URL", "https://api.example");
    vi.stubEnv("RECONGUARD_STAGING_LOCK", "1");
    vi.stubEnv("RECONGUARD_STAGING_GATE_SECRET", "");
    const fetchMock = vi.fn();
    vi.stubGlobal("fetch", fetchMock);
    expect((await GET(request, context)).status).toBe(503);
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("rejects inconsistent staging configuration", async () => {
    vi.stubEnv("RECONGUARD_API_INTERNAL_URL", "https://api.example");
    vi.stubEnv("RECONGUARD_STAGING_LOCK", "0");
    vi.stubEnv("RECONGUARD_STAGING_GATE_SECRET", "s".repeat(64));
    const fetchMock = vi.fn();
    vi.stubGlobal("fetch", fetchMock);
    expect((await GET(request, context)).status).toBe(503);
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("uses the server secret and ignores a client-supplied gate header", async () => {
    const secret = "s".repeat(64);
    vi.stubEnv("RECONGUARD_API_INTERNAL_URL", "https://api.example");
    vi.stubEnv("RECONGUARD_STAGING_LOCK", "1");
    vi.stubEnv("RECONGUARD_STAGING_GATE_SECRET", secret);
    const fetchMock = vi.fn().mockResolvedValue(new Response("{}", { status: 200 }));
    vi.stubGlobal("fetch", fetchMock);
    expect((await GET(request, context)).status).toBe(200);
    expect(fetchMock.mock.calls[0][1].headers.get("x-reconguard-staging-key")).toBe(secret);
    expect(fetchMock.mock.calls[0][1].headers.get("cookie")).toBe("rg_session=app-token");
  });
});
