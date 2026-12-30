"use client";

import { useApi } from "@/lib/use-api";
import { getPortfolioAnalytics } from "@/lib/api-client";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { ErrorState, LoadingState } from "@/components/dashboard/states";
import { AnalyticsNav } from "@/components/layout/analytics-nav";

const money = (value: number) => new Intl.NumberFormat("en-IN", {
  style: "currency", currency: "INR", maximumFractionDigits: 0,
}).format(value);

export default function PortfolioPage() {
  const state = useApi(getPortfolioAnalytics, []);
  return <main className="mx-auto max-w-6xl space-y-6 p-6 md:p-8">
    <header><h1 className="text-2xl font-bold text-slate-900">Portfolio analytics</h1>
      <p className="mt-1 text-sm text-slate-500">Read-only totals across completed reconciliation batches.</p></header>
    <AnalyticsNav current="portfolio" />
    {state.status === "loading" && <LoadingState label="Loading portfolio analytics…" />}
    {state.status === "error" && <ErrorState error={state.error} onRetry={state.refetch} />}
    {state.status === "success" && <>
      <section className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4" aria-label="Portfolio summary">
        <Metric title="Completed batches" value={state.data.total_batches.completed} />
        <Metric title="Ledger records" value={state.data.total_records.ledger} />
        <Metric title="Open reviews" value={state.data.open_review_backlog} />
        <Metric title="Exceptions" value={state.data.exception_record_count} />
      </section>
      <Card><CardHeader><CardTitle>Financial volume</CardTitle></CardHeader><CardContent>
        <dl className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
          <Money label="Ledger total" value={state.data.financial_volume.ledger_total_amount} />
          <Money label="Matched" value={state.data.financial_volume.matched_amount} />
          <Money label="In review" value={state.data.financial_volume.review_amount} />
          <Money label="Exceptions" value={state.data.financial_volume.exception_amount} />
        </dl>
      </CardContent></Card>
      <Card><CardHeader><CardTitle>Batch history</CardTitle></CardHeader><CardContent>
        {state.data.batch_history.length === 0 ? <p className="text-sm text-slate-500">No batches have been processed.</p> :
          <div className="overflow-x-auto"><table className="w-full text-left text-sm"><thead><tr className="border-b text-slate-500">
            <th className="p-2">Batch</th><th className="p-2">Status</th><th className="p-2">Ledger rows</th><th className="p-2">Matched</th><th className="p-2">Review</th><th className="p-2">Exceptions</th>
          </tr></thead><tbody>{state.data.batch_history.map((batch) => <tr key={batch.batch_id} className="border-b last:border-0">
            <td className="p-2 font-mono">{batch.batch_id}</td><td className="p-2">{batch.status ?? "Unknown"}</td><td className="p-2">{batch.ledger_record_count}</td>
            <td className="p-2">{money(batch.matched_amount)}</td><td className="p-2">{money(batch.review_amount)}</td><td className="p-2">{money(batch.exception_amount)}</td>
          </tr>)}</tbody></table></div>}
      </CardContent></Card>
    </>}
  </main>;
}

function Metric({ title, value }: { title: string; value: number }) {
  return <Card><CardContent className="p-4"><p className="text-sm text-slate-500">{title}</p><p className="mt-2 text-2xl font-semibold">{value.toLocaleString()}</p></CardContent></Card>;
}
function Money({ label, value }: { label: string; value: number }) {
  return <div><dt className="text-xs text-slate-500">{label}</dt><dd className="mt-1 font-semibold">{money(value)}</dd></div>;
}
