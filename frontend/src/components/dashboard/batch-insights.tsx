import type { BatchInsights } from "@/lib/api-client";

export function BatchInsightsPanel({ data }: { data: BatchInsights }) {
  const buckets = Array.from({ length: 10 }, (_, i) => ({
    label: `${i * 10}–${(i + 1) * 10}%`, count: data.confidence_buckets.find(b => b.bucket === i)?.count ?? 0,
  }));
  const max = Math.max(1, ...buckets.map(b => b.count));
  return <>
    <section className="rounded-xl border bg-white p-5">
      <h3 className="font-semibold">Confidence distribution</h3>
      <p className="mb-4 text-xs text-slate-600">Estimated match probabilities across all candidates. Confidence does not guarantee correctness.</p>
      <ul className="space-y-1">{buckets.map(b => <li key={b.label} className="flex items-center gap-2 text-xs">
        <span className="w-16 shrink-0">{b.label}</span><span className="h-2 flex-1 rounded bg-slate-100"><span className="block h-2 rounded bg-blue-600" style={{ width: `${b.count / max * 100}%` }} /></span>
        <span className="w-12 text-right">{b.count.toLocaleString()}</span>
      </li>)}</ul>
    </section>
    <section className="rounded-xl border bg-white p-5">
      <h3 className="font-semibold">Exception categories</h3>
      {data.exception_categories.length ? <ul className="mt-4 space-y-2 text-sm">{data.exception_categories.map(c =>
        <li key={c.category} className="flex justify-between gap-2"><span>{c.category.replaceAll("_", " ")}</span><strong>{c.count.toLocaleString()}</strong></li>)}</ul> :
        <p className="mt-3 text-sm text-slate-600">No exceptions in this batch.</p>}
    </section>
  </>;
}
