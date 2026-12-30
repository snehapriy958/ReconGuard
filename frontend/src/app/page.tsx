"use client";

import Link from "next/link";
import { ArrowRight, BookOpen, Layers3, Plus } from "lucide-react";
import { listBatches } from "@/lib/api-client";
import { useApi } from "@/lib/use-api";
import { LoadingState, ErrorState, EmptyState } from "@/components/dashboard/states";
import { BatchStatusBadge } from "@/components/dashboard/batch-status-badge";
import { ScopeBadge, WorkspaceSnapshot } from "@/components/dashboard/workspace-snapshot";

export default function Home() {
  const state = useApi(() => listBatches(), []);
  const batches = state.status === "success" ? state.data.batches : [];
  const shared = batches.find(b => b.read_only);
  const workspace = batches.filter(b => !b.read_only);
  const snapshot = workspace.find(b => b.status === "COMPLETED" && b.summary) ??
    batches.find(b => b.read_only && b.status === "COMPLETED" && b.summary);
  return <div className="rg-page space-y-8">
    <header className="rg-hero px-6 py-7 sm:px-9 sm:py-9">
      <div className="relative z-10 max-w-3xl">
        <p className="text-xs font-semibold uppercase tracking-[.16em] text-teal-200">Financial operations / Overview</p>
        <h1 className="mt-3 text-3xl font-semibold tracking-tight sm:text-4xl">Reconciliation workspace</h1>
        <p className="mt-3 max-w-xl text-sm leading-6 text-slate-200">Track reconciliation runs, investigate exceptions and follow the evidence behind each decision.</p>
        <div className="mt-6 flex flex-wrap gap-3">
          <Link href="/upload" className="rg-light"><Plus size={17} /> Reconcile records</Link>
          {shared && <Link href={`/batches/${shared.batch_id}`} className="rg-light"><BookOpen size={16} /> Open read-only showcase</Link>}
        </div>
      </div>
    </header>
    <div className="flex flex-wrap items-center gap-2 text-sm text-slate-600">
      <Layers3 size={16} aria-hidden="true" /><strong className="text-slate-800">Workspace scope</strong>
      <span>· Your writable runs and the separate shared showcase</span>
    </div>
    {state.status === "loading" && <LoadingState label="Loading workspace results…" />}
    {state.status === "error" && <ErrorState error={state.error} onRetry={state.refetch} />}
    {snapshot && <WorkspaceSnapshot batch={snapshot} />}
    <section id="batches" className="space-y-4">
      <div className="flex flex-wrap items-end justify-between gap-2">
        <div><p className="rg-eyebrow">Run history</p><h2 className="mt-1 text-xl font-semibold tracking-tight">Batch history</h2></div>
        <Link className="rg-secondary" href="/reviews">Open review queue <ArrowRight size={16} /></Link>
      </div>
      {state.status === "success" && workspace.length === 0 && <div className="rg-panel p-5">
        <p className="font-semibold">No writable runs yet</p>
        <p className="mt-1 text-sm text-slate-600">Run a synthetic sample from Reconcile to create a batch in your session.</p>
      </div>}
      {state.status === "success" && batches.length === 0 && <EmptyState>No batches are available in this workspace.</EmptyState>}
      {batches.length > 0 && <div className="rg-panel divide-y divide-slate-100 overflow-hidden">
        {batches.map(b => <Link key={b.batch_id} href={`/batches/${b.batch_id}`}
          className="flex flex-wrap items-center justify-between gap-3 px-5 py-4 transition hover:bg-slate-50">
          <div className="min-w-0"><div className="flex flex-wrap items-center gap-2">
            <span className="font-semibold">{b.read_only ? "Shared showcase" : b.batch_id}</span><ScopeBadge shared={b.read_only} />
          </div><p className="mt-1 text-sm text-slate-600">{b.n_ledger_records.toLocaleString()} ledger · {b.n_settlement_records.toLocaleString()} settlement records
            {b.summary && ` · ${b.summary.candidates_generated.toLocaleString()} candidate groups`}</p></div>
          <span className="flex items-center gap-3"><BatchStatusBadge status={b.status} /><ArrowRight size={16} className="text-slate-500" /></span>
        </Link>)}
      </div>}
    </section>
  </div>;
}
