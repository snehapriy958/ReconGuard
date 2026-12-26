"use client";

import Link from "next/link";
import { listBatches } from "@/lib/api-client";
import { useApi } from "@/lib/use-api";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { LoadingState, ErrorState, EmptyState } from "@/components/dashboard/states";
import { BatchStatusBadge } from "@/components/dashboard/batch-status-badge";
import { DemoScenarioSelector } from "@/components/upload/demo-scenario-selector";
import { RecruiterSampleButton } from "@/components/upload/recruiter-sample-button";

export default function Home() {
  const state = useApi(() => listBatches(), []);

  return (
    <div className="mx-auto max-w-5xl px-5 py-8 sm:px-8">
      <section className="mb-8 rounded-2xl border border-slate-200 bg-white p-6 shadow-sm sm:p-8">
        <p className="text-xs font-semibold uppercase tracking-widest text-emerald-700">Recruiter walkthrough</p>
        <h1 className="mt-2 text-3xl font-bold tracking-tight text-slate-950">Reconciliation workspace</h1>
        <p className="mt-2 max-w-2xl text-sm leading-6 text-slate-600">Explore a synthetic, read-only showcase, inspect a decision and its audit trail, or run a sample in your own isolated session.</p>
        <div className="mt-5 flex flex-wrap items-start gap-3">
          {state.status === "success" && state.data.batches.find(b => b.read_only) &&
            <Link href={`/batches/${state.data.batches.find(b => b.read_only)!.batch_id}`} className="rounded-lg bg-slate-950 px-4 py-2.5 text-sm font-semibold text-white">Open shared showcase</Link>}
          <RecruiterSampleButton />
        </div>
        <p className="mt-4 text-xs text-slate-500">Suggested route · Showcase → Decisions → Evidence & audit → Review queue</p>
      </section>
      <div className="mb-6 flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <h1 className="mb-1 text-xl font-semibold text-slate-900">ReconGuard</h1>
          <p className="text-sm text-slate-500">
            Select a batch to see how it was reconciled, or open the{" "}
            <Link href="/reviews" className="underline hover:text-slate-700">
              review queue
            </Link>{" "}
            or{" "}
            <Link href="/exceptions" className="underline hover:text-slate-700">
              exception intelligence
            </Link>
            .
          </p>
        </div>
        <Link
          href="/upload"
          className="inline-flex shrink-0 items-center justify-center rounded-lg bg-slate-950 px-4 py-2 text-sm font-semibold text-white shadow-xs transition hover:bg-slate-800"
        >
          Upload Batch
        </Link>
      </div>

      {state.status === "loading" && <LoadingState label="Loading batches…" />}
      {state.status === "error" && (
        <ErrorState error={state.error} onRetry={state.refetch} />
      )}
      {state.status === "success" && state.data.batches.length === 0 && (
        <div className="space-y-6">
          <EmptyState>
            No batches have been processed yet.{" "}
            <Link href="/upload" className="underline font-medium hover:text-slate-900">
              Upload CSV files
            </Link>{" "}
            or select a demonstration scenario below to run one immediately.
          </EmptyState>

          <div className="pt-2">
            <div className="mb-4">
              <h2 className="text-base font-semibold text-slate-900">
                Or Quick-Start with a Demonstration Scenario
              </h2>
              <p className="text-xs text-slate-500">
                Run a curated reconciliation batch without uploading your own CSV files.
              </p>
            </div>
            <DemoScenarioSelector />
          </div>
        </div>
      )}

      {state.status === "success" && state.data.batches.length > 0 && (
        <div className="space-y-3">
          {state.data.batches.map((b) => (
            <Link key={b.batch_id} href={`/batches/${b.batch_id}`}>
              <Card className="transition-colors hover:border-slate-300">
                <CardHeader className="flex-row items-center justify-between space-y-0">
                  <CardTitle className="font-mono text-slate-900">
                    {b.read_only ? "Shared showcase" : b.batch_id}
                  </CardTitle>
                  <BatchStatusBadge status={b.status} />
                </CardHeader>
                <CardContent className="text-sm text-slate-600">
                  {b.n_ledger_records} ledger + {b.n_settlement_records} settlement
                  records
                  {b.summary && (
                    <span>
                      {" "}
                      · {b.summary.candidates_generated} candidates ·{" "}
                      {b.summary.high_confidence_matches} auto-matched ·{" "}
                      {b.summary.needs_review} in review
                    </span>
                  )}
                </CardContent>
              </Card>
            </Link>
          ))}
        </div>
      )}
    </div>
  );
}
