"use client";

import Link from "next/link";
import { use, useState } from "react";
import { getBatchDecisions } from "@/lib/api-client";
import { useApi } from "@/lib/use-api";
import { LoadingState, ErrorState } from "@/components/dashboard/states";
import { DecisionTable, EMPTY_DECISION_FILTERS, type DecisionFilters } from "@/components/dashboard/decision-table";
import { PageControls } from "@/components/dashboard/page-controls";

export default function BatchDecisionsPage({
  params,
}: {
  params: Promise<{ batchId: string }>;
}) {
  const { batchId } = use(params);
  const [offset, setOffset] = useState(0);
  const [filters, setFilters] = useState<DecisionFilters>(EMPTY_DECISION_FILTERS);
  const [search, setSearch] = useState("");
  const state = useApi(() => getBatchDecisions(batchId, {
    limit: 50, offset, search,
    decision: filters.decision === "ALL" ? undefined : filters.decision,
    relationship: filters.relationship === "ALL" ? undefined : filters.relationship,
    risk: filters.risk === "ALL" ? undefined : filters.risk === "FLAGGED" ? "flagged" : "none",
  }), [batchId, offset, filters, search]);
  function changeFilters(next: DecisionFilters) {
    setFilters(next);
    setOffset(0);
  }

  return (
    <div className="mx-auto max-w-6xl px-5 py-8 sm:px-8">
      <Link
        href={`/batches/${batchId}`}
        className="text-sm text-slate-500 hover:text-slate-700"
      >
        ← Batch overview
      </Link>

      <h1 className="mt-2 mb-1 font-mono text-lg font-semibold text-slate-900">
        Decisions for {batchId}
      </h1>
      <p className="mb-6 text-sm text-slate-500">
        What ReconGuard decided for each reconciliation candidate, and why it
        should (or shouldn&apos;t) be trusted at face value.
      </p>
      <div className="mb-5 flex flex-wrap items-end gap-3">
        <label className="text-sm">Outcome<select className="ml-2 rounded border bg-white p-2" value={filters.decision} onChange={e => changeFilters({ ...filters, decision: e.target.value as DecisionFilters["decision"] })}>
          <option value="ALL">All outcomes</option><option value="HIGH_CONFIDENCE_MATCH">Matched</option>
          <option value="NEEDS_REVIEW">Needs review</option><option value="LIKELY_NO_MATCH">Exception</option>
        </select></label>
        <form onSubmit={e => { e.preventDefault(); setSearch(String(new FormData(e.currentTarget).get("search") || "")); setOffset(0); }}>
          <label className="text-sm">Record ID <input name="search" maxLength={100} className="rounded border bg-white p-2" /></label>
          <button className="ml-2 rounded border bg-white px-3 py-2 text-sm">Search</button>
        </form>
      </div>

      {state.status === "loading" && <LoadingState label="Loading decisions…" />}
      {state.status === "error" && (
        <ErrorState error={state.error} onRetry={state.refetch} />
      )}
      {state.status === "success" && (
        <><PageControls page={state.data.page} onOffset={setOffset} /><DecisionTable decisions={state.data.decisions} filters={filters} onFiltersChange={changeFilters} />
          <PageControls page={state.data.page} onOffset={setOffset} /></>
      )}
    </div>
  );
}
