import type { PageInfo } from "@/lib/api-types";

export function PageControls({ page, onOffset }: { page?: PageInfo; onOffset: (offset: number) => void }) {
  if (!page || page.total <= page.limit) return null;
  return <nav aria-label="Result pages" className="my-5 flex flex-wrap items-center gap-3 text-sm text-slate-600">
    <button className="rounded border bg-white px-3 py-2 disabled:opacity-40" disabled={page.offset === 0}
      onClick={() => onOffset(Math.max(0, page.offset - page.limit))}>Previous</button>
    <span aria-live="polite">{page.offset + 1}–{Math.min(page.offset + page.limit, page.total)} of {page.total.toLocaleString()}</span>
    <button className="rounded border bg-white px-3 py-2 disabled:opacity-40" disabled={page.offset + page.limit >= page.total}
      onClick={() => onOffset(page.offset + page.limit)}>Next</button>
  </nav>;
}
