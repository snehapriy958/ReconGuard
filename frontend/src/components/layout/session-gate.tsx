"use client";

import { useEffect, useState } from "react";
import { ShieldCheck, FileSpreadsheet, GitCompareArrows, ClipboardCheck, ArrowRight, LockKeyhole } from "lucide-react";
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
    <main className="min-h-screen bg-slate-50 text-slate-900">
      <div className="mx-auto max-w-7xl px-5 py-6 sm:px-8">
        <div className="flex items-center gap-3 border-b border-slate-200 pb-5">
          <span className="flex h-10 w-10 items-center justify-center rounded-xl bg-teal-700 text-white"><ShieldCheck size={23} aria-hidden="true" /></span>
          <span className="text-xl font-bold tracking-tight">ReconGuard</span>
          <span className="hidden border-l border-slate-300 pl-3 text-sm text-slate-500 sm:inline">Financial operations</span>
        </div>
        <div className="grid items-center gap-10 py-12 lg:grid-cols-[1.1fr_0.9fr] lg:py-20">
          <header className="max-w-2xl space-y-5">
            <p className="text-xs font-semibold uppercase tracking-[0.18em] text-teal-700">Reconciliation workspace</p>
            <h1 className="text-4xl font-bold leading-[1.1] tracking-tight text-slate-950 sm:text-6xl">Understand every reconciliation decision.</h1>
            <p className="max-w-xl text-base leading-7 text-slate-600 sm:text-lg">Compare ledger and settlement records, investigate discrepancies and trace each decision back to its evidence.</p>
            {session?.demo_enabled && <button className="rg-primary" disabled={busy} onClick={() => enter(true)}>
              {busy ? "Starting demo…" : "Start new demo session"} <ArrowRight size={17} aria-hidden="true" />
            </button>}
            {session?.demo_enabled && <p className="text-sm leading-6 text-slate-600">A fresh, isolated workspace with synthetic data. Existing authorized workspaces use access token sign in below.</p>}
            {session && <details className="max-w-md rounded-xl border border-slate-200 bg-white p-4">
              <summary className="cursor-pointer font-medium text-slate-800"><LockKeyhole size={15} className="mr-2 inline" />Access token sign in</summary>
              <form className="mt-3 space-y-2" onSubmit={(e) => { e.preventDefault(); enter(false); }}>
                <label htmlFor="access-token">Access token</label>
                <input id="access-token" type="password" autoComplete="off" value={token} onChange={(e) => setToken(e.target.value)} className="block w-full rounded-lg border border-slate-300 p-2" />
                <button disabled={busy || !token.trim()} className="rg-secondary">Sign in</button>
              </form>
            </details>}
            {!session && !error && <p role="status">Checking session…</p>}
            {error && <p role="alert" className="text-sm text-red-700">{error}</p>}
            {!session && error && <button className="rg-secondary" onClick={() => window.location.reload()}>Retry</button>}
          </header>
          <section aria-label="Workflow preview" className="rounded-3xl border border-slate-200 bg-white p-5 shadow-lg sm:p-7">
            <div className="mb-5 flex items-center justify-between"><h2 className="font-semibold text-slate-900">Workflow preview</h2><span className="rounded-full bg-teal-50 px-3 py-1 text-xs font-semibold text-teal-800">ReconGuard</span></div>
            {[[FileSpreadsheet, "Source records", "Ledger and settlement CSVs"], [GitCompareArrows, "Match evidence", "Candidate groups and supporting signals"], [ClipboardCheck, "Review and audit", "Human decisions with a recorded history"]].map(([Icon, title, description]) => {
              const PreviewIcon = Icon as typeof FileSpreadsheet;
              return <div key={String(title)} className="mb-3 flex items-center gap-4 rounded-xl border border-slate-200 bg-slate-50 p-4 last:mb-0">
                <span className="flex h-10 w-10 shrink-0 items-center justify-center rounded-lg bg-teal-100 text-teal-800"><PreviewIcon size={21} aria-hidden="true" /></span>
                <div><h3 className="font-semibold text-slate-900">{String(title)}</h3><p className="text-sm text-slate-600">{String(description)}</p></div>
              </div>;
            })}
          </section>
        </div>
        <section aria-label="How it works" className="grid gap-4 border-t border-slate-200 pt-7 sm:grid-cols-3">
          {[["1. Match", "Candidate groups link ledger and settlement records. LightGBM scores each possible match."],
            ["2. Investigate", "Inspect references, amount differences and supporting evidence. Review uncertain cases."],
            ["3. Audit", "Follow the recorded model and reviewer actions in the audit timeline."]].map(([title, text]) =>
            <article key={title} className="rounded-xl border bg-white p-5"><h2 className="font-semibold">{title}</h2><p className="mt-2 text-sm leading-6 text-slate-600">{text}</p></article>)}
        </section>
      </div>
    </main>
  );
}
