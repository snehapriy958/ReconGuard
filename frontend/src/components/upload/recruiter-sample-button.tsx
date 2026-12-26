"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";
import { processDemoDataset } from "@/lib/api-client";

export function RecruiterSampleButton() {
  const router = useRouter();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  async function run() {
    setBusy(true);
    setError("");
    try {
      const batch = await processDemoDataset("recruiter-sample");
      if (batch.status !== "COMPLETED") throw new Error("Processing did not complete. Check the batch status.");
      router.push(`/batches/${batch.batch_id}`);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Could not run the sample. Check your batches before retrying.");
    } finally { setBusy(false); }
  }
  return <div className="space-y-2">
    <button type="button" disabled={busy} onClick={run} className="rounded-lg border border-slate-300 bg-white px-4 py-2.5 text-sm font-semibold hover:bg-slate-50 disabled:opacity-60">
      {busy ? "Reconciling sample…" : "Run 250-record sample"}
    </button>
    {busy && <p role="status" className="text-sm text-slate-600">Matching and saving evidence. This may take a minute.</p>}
    {error && <p role="alert" className="text-sm text-red-700">{error}</p>}
  </div>;
}
