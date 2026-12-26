"use client";

import { useEffect, useState } from "react";
import { getSession, loginWithToken, startDemo } from "@/lib/api-client";

export function SessionGate({ children }: { children: React.ReactNode }) {
  const [session, setSession] = useState<{ authenticated: boolean; demo_enabled: boolean } | null>(null);
  const [token, setToken] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    let active = true;
    const expire = () => setSession((previous) => previous && { ...previous, authenticated: false });
    window.addEventListener("reconguard-session-expired", expire);
    getSession().then((s) => { if (active) setSession(s); })
      .catch(() => { if (active) setError("Could not connect to the API."); });
    return () => {
      active = false;
      window.removeEventListener("reconguard-session-expired", expire);
    };
  }, []);

  async function enter(demo: boolean) {
    setBusy(true);
    setError("");
    try {
      if (demo) await startDemo();
      else await loginWithToken(token.trim());
      setToken("");
      setSession(await getSession());
    } catch (e) {
      setError(e instanceof Error ? e.message : "Could not start session.");
    } finally {
      setBusy(false);
    }
  }

  if (session?.authenticated) return children;
  return (
    <main className="min-h-screen bg-slate-50 px-5 py-12 text-slate-900 sm:py-20">
      <div className="mx-auto max-w-4xl space-y-8">
        <p className="text-sm font-semibold tracking-wide text-emerald-700">RECONGUARD · FINANCIAL OPERATIONS</p>
        <header className="max-w-3xl space-y-4">
          <h1 className="text-4xl font-bold tracking-tight sm:text-5xl">Understand every reconciliation decision.</h1>
          <p className="text-lg leading-8 text-slate-600">Financial reconciliation compares an internal ledger with external settlements. ReconGuard matches records, flags discrepancies and preserves the evidence behind each decision.</p>
          {session?.demo_enabled && <button className="rounded-lg bg-slate-950 px-5 py-3 font-semibold text-white hover:bg-slate-800" disabled={busy}
            onClick={() => enter(true)}>{busy ? "Starting demo…" : "Explore Demo"}</button>}
          <p className="text-sm text-slate-500">Synthetic data · Isolated session · No registration</p>
        </header>
        <section aria-label="How it works" className="grid gap-4 sm:grid-cols-3">
          {[["1. Match", "Candidate groups link ledger and settlement records. LightGBM scores each possible match."],
            ["2. Investigate", "Inspect references, amount differences and supporting evidence. Review uncertain cases."],
            ["3. Audit", "Follow the recorded model and reviewer actions in the audit timeline."]].map(([title, text]) =>
            <article key={title} className="rounded-xl border bg-white p-5"><h2 className="font-semibold">{title}</h2><p className="mt-2 text-sm leading-6 text-slate-600">{text}</p></article>)}
        </section>
      {!session && !error && <p role="status">Checking session…</p>}
      {session && <details className="max-w-md rounded-xl border bg-white p-4"><summary className="cursor-pointer font-medium">Access token sign in</summary>
        <form className="mt-3 space-y-2" onSubmit={(e) => { e.preventDefault(); enter(false); }}>
          <label htmlFor="access-token">Access token</label>
          <input id="access-token" type="password" autoComplete="off" value={token}
            onChange={(e) => setToken(e.target.value)} className="block w-full rounded border p-2" />
          <button disabled={busy || !token.trim()} className="rounded border px-4 py-2">Sign in</button>
        </form></details>
      }
      {error && <p role="alert">{error}</p>}
      {!session && error && <button onClick={() => window.location.reload()}>Retry</button>}
      </div>
    </main>
  );
}
