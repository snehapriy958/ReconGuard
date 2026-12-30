import Link from "next/link";
import type { BatchListItem } from "@/lib/api-types";

export function ScopeBadge({ shared }: { shared?: boolean }) {
  return <span className={shared ? "rg-scope" : "inline-flex rounded-full bg-blue-50 px-2.5 py-1 text-xs font-semibold text-blue-800"}>
    {shared ? "Shared · read-only" : "Workspace · writable"}
  </span>;
}

export function WorkspaceSnapshot({ batch }: { batch: BatchListItem }) {
  const s = batch.summary;
  if (!s) return null;
  const outcomes = [
    { label: "Auto-match", count: s.high_confidence_matches, color: "#087f83" },
    { label: "Needs review", count: s.needs_review, color: "#d49a32" },
    { label: "No match", count: s.likely_no_match, color: "#8b9db1" },
  ];
  const total = outcomes.reduce((n, o) => n + o.count, 0);
  const metrics = [
    ["Source records", batch.n_ledger_records + batch.n_settlement_records, `${batch.n_ledger_records} ledger · ${batch.n_settlement_records} settlement`],
    ["Candidate groups", s.candidates_generated, "Groups evaluated in this run"],
    ["Auto-match decisions", s.high_confidence_matches, "Model outcome"],
    ["Review decisions", s.needs_review, "Model outcome"],
  ] as const;
  return <section aria-label="Batch snapshot" className="space-y-4">
    <div className="flex flex-wrap items-end justify-between gap-3">
      <div><p className="rg-eyebrow">Persisted results</p><h2 className="mt-1 text-xl font-semibold tracking-tight">Latest batch snapshot</h2></div>
      <div className="flex flex-wrap items-center gap-3"><ScopeBadge shared={batch.read_only} />
        <Link className="text-sm font-semibold text-teal-800 underline decoration-teal-300 underline-offset-4" href={`/batches/${batch.batch_id}`}>Open batch →</Link></div>
    </div>
    <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
      {metrics.map(([label, value, hint]) => <div key={label} className="rg-panel rg-metric">
        <p>{label}</p><strong>{value.toLocaleString()}</strong><span className="mt-2 block text-xs leading-5 text-slate-500">{hint}</span>
      </div>)}
    </div>
    <div className="rg-panel p-5 sm:p-6">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <h3 className="font-semibold text-slate-900">Candidate outcomes</h3>
        <span className="text-xs text-slate-500">{total.toLocaleString()} decisions</span>
      </div>
      <p className="mt-1 text-sm text-slate-600">Each decision covers a candidate group. Groups can share source records.</p>
      {total > 0 ? <>
        <div className="mt-5 flex h-3 overflow-hidden rounded-full bg-slate-100" aria-hidden="true">
          {outcomes.filter(o => o.count > 0).map(o => <span key={o.label} style={{ width: `${o.count / total * 100}%`, background: o.color }} />)}
        </div>
        <div className="mt-4 grid gap-3 sm:grid-cols-3">
          {outcomes.map(o => <div key={o.label} className="flex items-center gap-2 text-sm">
            <span className="h-2.5 w-2.5 rounded-full" style={{ background: o.color }} />
            <span className="text-slate-600">{o.label}</span><strong className="ml-auto tabular-nums">{o.count.toLocaleString()}</strong>
          </div>)}
        </div>
      </> : <p className="mt-4 text-sm text-slate-500">No completed candidate decisions to chart.</p>}
      {s.financials && <p className="mt-5 border-t border-slate-100 pt-4 text-sm text-slate-600">
        <strong className="text-slate-800">Ledger exception value</strong> · {new Intl.NumberFormat("en-IN", { style: "currency", currency: "INR" }).format(s.financials.ledger.exception_amount)}
        <span className="block text-xs">Source-value accounting at batch completion. This is not a count of exceptions.</span>
      </p>}
    </div>
  </section>;
}
