"use client";

import { Suspense, useState } from "react";
import { useSearchParams } from "next/navigation";
import Link from "next/link";
import { listExceptions } from "@/lib/api-client";
import { useApi } from "@/lib/use-api";
import { LoadingState, ErrorState, EmptyState } from "@/components/dashboard/states";
import { Badge } from "@/components/ui/badge";
import { RelationshipDisplay } from "@/components/dashboard/relationship-display";
import { RiskFlags } from "@/components/dashboard/risk-flags";
import { formatProbability } from "@/lib/decision-display";
import { humanizeRootCause, rootCauseTone } from "@/lib/root-cause-display";
import { PageControls } from "@/components/dashboard/page-controls";

export default function ExceptionQueuePage() {
  return <Suspense fallback={<LoadingState label="Loading exceptions…" />}><ExceptionQueue /></Suspense>;
}

function ExceptionQueue() {
  const batchId = useSearchParams()?.get("batch_id") || undefined;
  const [offset, setOffset] = useState(0);
  const [category, setCategory] = useState("");
  const [search, setSearch] = useState("");
  const state = useApi(() => listExceptions(category || undefined, batchId, { limit: 50, offset, search }), [category, offset, search, batchId]);
  const filtered = state.status === "success" ? state.data.exceptions : [];

  return (
    <div className="mx-auto max-w-4xl p-4 sm:p-8">
      <h1 className="mb-1 text-2xl font-semibold text-slate-900">Exceptions</h1>
      {batchId ? <p className="mb-2 text-sm text-teal-800">Batch scope · <Link className="underline" href="/exceptions">Show all authorized exceptions</Link></p> :
        <p className="mb-2 text-sm text-slate-600">Scope · Your workspace and the shared read-only showcase</p>}
      <p className="mb-6 text-sm text-slate-500">
        Why these candidates weren&apos;t automatically reconciled, with the
        evidence behind each explanation.
      </p>

      <div className="mb-4 flex flex-col gap-3 sm:flex-row sm:flex-wrap sm:items-end">
        <label className="flex flex-col gap-1 text-sm">Category<select className="max-w-full rounded border bg-white p-2" value={category}
          onChange={e => { setCategory(e.target.value); setOffset(0); }}><option value="">All</option>
          {["NO_CANDIDATE_FOUND", "STRUCTURAL_AMBIGUITY", "HIGH_COMPETITION", "INSUFFICIENT_EVIDENCE", "LOW_MATCH_CONFIDENCE"].map(c => <option key={c} value={c}>{c.replaceAll("_", " ")}</option>)}
        </select></label>
        <form className="flex items-end gap-2" onSubmit={e => { e.preventDefault(); setSearch(String(new FormData(e.currentTarget).get("search") || "")); setOffset(0); }}>
          <label className="flex min-w-0 flex-col gap-1 text-sm">Search<input name="search" maxLength={100} className="min-w-0 rounded border bg-white p-2" /></label>
          <button className="rounded border px-3 py-2 text-sm">Search</button>
        </form>
      </div>
      {state.status === "success" && <PageControls page={state.data.page} onOffset={setOffset} />}

      {state.status === "loading" && <LoadingState label="Loading exceptions…" />}
      {state.status === "error" && <ErrorState error={state.error} onRetry={state.refetch} />}

      {state.status === "success" && state.data.exceptions.length === 0 && (
        <EmptyState>{category || search
          ? "No exceptions match this view. Try clearing the search or category."
          : "No exceptions were produced for this workspace."}</EmptyState>
      )}

      {state.status === "success" && state.data.exceptions.length > 0 && filtered.length === 0 && (
        <EmptyState>No exceptions match this root cause.</EmptyState>
      )}

      {filtered.length > 0 && (
        <ul className="space-y-3">
          {filtered.map((e) => (
            <li key={e.exception_id}>
              <Link
                href={`/exceptions/${e.exception_id}`}
                className="block rounded-lg border border-slate-200 bg-white p-4 transition-colors hover:border-slate-300"
              >
                <div className="flex items-start justify-between gap-3">
                  <div className="min-w-0 break-words">
                    {e.ledger_record_ids && e.settlement_record_ids && e.relationship_type && (
                      <RelationshipDisplay
                        relationshipType={e.relationship_type}
                        ledgerIds={e.ledger_record_ids}
                        settlementIds={e.settlement_record_ids}
                      />
                    )}
                  </div>
                  {e.calibrated_probability !== null && (
                    <div className="shrink-0 text-right">
                      <p className="text-lg font-semibold tabular-nums text-slate-900">
                        {formatProbability(e.calibrated_probability)}
                      </p>
                      <p className="text-xs text-slate-500">match probability</p>
                    </div>
                  )}
                </div>
                <div className="mt-3 flex flex-wrap items-center gap-2">
                  {e.primary_root_cause && (
                    <Badge variant={rootCauseTone(e.primary_root_cause)}>
                      {humanizeRootCause(e.primary_root_cause)}
                    </Badge>
                  )}
                  {e.risk_flags && <RiskFlags flags={e.risk_flags} />}
                </div>
              </Link>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
