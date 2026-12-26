import { NextRequest } from "next/server";

export const dynamic = "force-dynamic";
export const runtime = "nodejs";

async function proxy(request: NextRequest, context: { params: Promise<{ path: string[] }> }) {
  const { path } = await context.params;
  const base = process.env.RECONGUARD_API_INTERNAL_URL;
  if (!base || !base.startsWith("https://") || path.some(p => !/^[a-zA-Z0-9_-]+$/.test(p))) {
    return Response.json({ detail: "API unavailable" }, { status: 503 });
  }
  // Vercel Hobby functions accept at most 4.5 MB per request by default.
  const limit = 4_500_000;
  const length = Number(request.headers.get("content-length") || 0);
  if (!Number.isFinite(length) || length > limit || length < 0) return new Response(null, { status: 413 });
  const chunks: Uint8Array[] = [];
  let bytes = 0;
  if (request.body) {
    const reader = request.body.getReader();
    while (true) {
      const part = await reader.read();
      if (part.done) break;
      bytes += part.value.byteLength;
      if (bytes > limit) { await reader.cancel(); return new Response(null, { status: 413 }); }
      chunks.push(part.value);
    }
  }
  const headers = new Headers();
  const stagingSecret = process.env.RECONGUARD_STAGING_GATE_SECRET;
  const stagingLock = process.env.RECONGUARD_STAGING_LOCK ?? "0";
  if (!["0", "1"].includes(stagingLock) || (stagingSecret && stagingLock !== "1") ||
      (stagingLock === "1" && (!stagingSecret || stagingSecret.length < 32))) {
    return Response.json({ detail: "Staging unavailable" }, { status: 503 });
  }
  if (stagingSecret) headers.set("x-reconguard-staging-key", stagingSecret);
  const session = request.cookies.get("rg_session");
  if (session) headers.set("cookie", `rg_session=${session.value}`);
  for (const name of ["authorization", "content-type", "origin"]) {
    const value = request.headers.get(name);
    if (value) headers.set(name, value);
  }
  const body = bytes ? Buffer.concat(chunks) : undefined;
  try {
    const upstream = await fetch(base.replace(/\/$/, "") + "/" + path.map(encodeURIComponent).join("/") + request.nextUrl.search, {
      method: request.method, headers, body, cache: "no-store", redirect: "error",
      signal: AbortSignal.timeout(120000),
    });
    const resultHeaders = new Headers({ "cache-control": "no-store" });
    for (const name of ["content-type", "content-disposition", "retry-after"]) {
      const value = upstream.headers.get(name);
      if (value) resultHeaders.set(name, value);
    }
    for (const cookie of upstream.headers.getSetCookie()) resultHeaders.append("set-cookie", cookie);
    return new Response(upstream.body, { status: upstream.status, headers: resultHeaders });
  } catch {
    return Response.json({ detail: "API unavailable. Check your batches before retrying." }, { status: 503 });
  }
}

export const GET = proxy;
export const POST = proxy;
