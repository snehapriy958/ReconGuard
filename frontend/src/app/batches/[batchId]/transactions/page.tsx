"use client";
import { use } from "react";
import { BatchRecordBrowser } from "@/components/dashboard/batch-record-browser";
export default function TransactionsPage({ params }: { params: Promise<{ batchId: string }> }) {
  return <BatchRecordBrowser batchId={use(params).batchId} kind="transactions" />;
}
