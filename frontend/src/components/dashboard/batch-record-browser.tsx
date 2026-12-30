"use client";

import { useState } from "react";
import Link from "next/link";
import { getBatchAudit, getBatchTransactions } from "@/lib/api-client";
import { useApi } from "@/lib/use-api";
import { LoadingState, ErrorState, EmptyState } from "./states";
import { PageControls } from "./page-controls";
import { AuditTimeline } from "@/components/decision/audit-timeline";
import { formatCurrency } from "@/lib/formatters";

export function BatchRecordBrowser({ batchId, kind }: { batchId: string; kind: "transactions" | "audit" }) {
  const [offset, setOffset] = useState(0);
  const [search, setSearch] = useState("");
  const [type, setType] = useState("");
  const transactions = useApi(() => kind === "transactions" ? getBatchTransactions(batchId, { limit: 50, offset, search, record_type: type }) : Promise.resolve(null), [batchId, kind, offset, search, type]);
  const audit = useApi(() => kind === "audit" ? getBatchAudit(batchId, { limit: 50, offset, event_type: type }) : Promise.resolve(null), [batchId, kind, offset, type]);
  const state = kind === "transactions" ? transactions : audit;
  const page = state.status === "success" ? state.data?.page : undefined;
  return <div className="mx-auto max-w-5xl px-5 py-8 sm:px-8">
    <Link className="text-sm text-slate-600 underline" href={`/batches/${batchId}`}>Batch overview</Link>
    <h1 className="mt-4 text-2xl font-bold">{kind === "audit" ? "Batch audit timeline" : "Source transactions"}</h1>
    <p className="mt-2 text-sm text-slate-600">{kind === "audit" ? "Recorded events in sequence order." : "Inspect the original ledger and settlement records for this batch."}</p>
    <div className="my-5 flex flex-wrap items-center gap-3">
      <label className="text-sm">{kind === "audit" ? "Event type" : "Record type"}
        <select value={type} onChange={e => { setType(e.target.value); setOffset(0); }} className="ml-2 rounded border bg-white p-2">
          <option value="">All</option>
          {(kind === "audit" ? ["BATCH_CREATED", "PROCESSING_STARTED", "MODEL_EVALUATED", "AUTO_MATCH_CREATED", "REVIEW_TASK_CREATED", "REVIEW_APPROVED", "REVIEW_REJECTED", "EXCEPTION_CREATED", "BATCH_COMPLETED"] : ["LEDGER", "SETTLEMENT"]).map(t => <option key={t}>{t}</option>)}
        </select>
      </label>
      {kind === "transactions" && <form onSubmit={e => { e.preventDefault(); setSearch(String(new FormData(e.currentTarget).get("search") || "")); setOffset(0); }}>
        <label className="text-sm">Search records <input name="search" maxLength={100} className="rounded border bg-white p-2" /></label>
        <button className="ml-2 rounded border px-3 py-2 text-sm">Search</button>
      </form>}
    </div>
    {state.status === "loading" && <LoadingState />}
    {state.status === "error" && <ErrorState error={state.error} onRetry={state.refetch} />}
    <PageControls page={page} onOffset={setOffset} />
    {kind === "audit" && audit.status === "success" && audit.data && <AuditTimeline events={audit.data.events} />}
    {kind === "transactions" && transactions.status === "success" && transactions.data && (transactions.data.transactions.length ?
      <ul className="grid gap-3 sm:grid-cols-2">{transactions.data.transactions.map(r => <li key={`${r.type}-${r.id}`} className="rounded-xl border bg-white p-4">
        <p className="text-xs font-semibold text-slate-500">{r.type}</p><p className="break-all font-mono text-sm">{r.id}</p>
        <p className="mt-2 font-semibold">{r.data.vendor_name || "Unknown vendor"} · {typeof r.data.amount === "number" ? formatCurrency(r.data.amount) : "—"}</p>
        <p className="text-sm text-slate-600">{r.data.txn_date} · Ref {r.data.reference_id || "not provided"}</p>
      </li>)}</ul> : <EmptyState>No matching records.</EmptyState>)}
    <PageControls page={page} onOffset={setOffset} />
  </div>;
}
