import Link from "next/link";

export function AnalyticsNav({ current }: { current: "portfolio" | "model" }) {
  return (
    <nav aria-label="Analytics views" className="flex flex-wrap gap-2 border-b border-slate-200 pb-3">
      {([['portfolio', '/portfolio', 'Portfolio'], ['model', '/model-evaluation', 'Model evaluation']] as const).map(([key, href, label]) => (
        <Link key={key} href={href} aria-current={current === key ? "page" : undefined}
          className={`rounded-lg px-3 py-2 text-sm font-medium ${current === key ? "bg-slate-900 text-white" : "text-slate-600 hover:bg-slate-100"}`}>
          {label}
        </Link>
      ))}
    </nav>
  );
}
